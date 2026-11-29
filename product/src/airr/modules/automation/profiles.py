"""Named OpenAI-compatible provider configurations; credentials never enter read views."""

from dataclasses import replace

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from ...core.identifiers import new_id, now_utc
from ...core.problem import APIProblem
from ...core.secrets import decrypt_secret, encrypt_secret
from ...core.transactions import locked
from ..audit.models import AuditEvent
from ..classification.config_lock import lock_ai_config
from ..classification.config_service import resolve_effective_ai_config, validate_ai_base_url
from .models import ProviderProfile
from .schemas import ProfileInput


def view(row):
    return {
        key: getattr(row, key)
        for key in (
            "id",
            "name",
            "base_url",
            "model",
            "capabilities",
            "instructions",
            "enabled",
            "allow_private_endpoint",
            "operator_consent",
            "input_cost_microunits",
            "output_cost_microunits",
            "price_reference",
            "version",
        )
    } | {"api_key_configured": bool(row.api_key_ciphertext)}


def list_profiles(sf):
    with sf() as db:
        return {
            "items": [
                view(row)
                for row in db.scalars(
                    select(ProviderProfile).order_by(ProviderProfile.name).limit(50)
                )
            ]
        }


def save_profile(sf, settings, payload: ProfileInput, actor_id, profile_id=None):
    url = validate_ai_base_url(
        payload.base_url, allow_private_endpoint=payload.allow_private_endpoint
    )
    if payload.api_key and payload.clear_api_key:
        raise APIProblem(422, "INVALID_INPUT", "Cannot replace and clear the same key")
    try:
        with sf.begin() as db:
            lock_ai_config(db)
            row = locked(db, ProviderProfile, profile_id) if profile_id else None
            if profile_id and row is None:
                raise APIProblem(404, "NOT_FOUND", "Provider profile not found")
            if payload.expected_version != (row.version if row else 0):
                raise APIProblem(409, "VERSION_CONFLICT", "Refresh provider profile")
            if row is None:
                if db.scalar(select(ProviderProfile.id).limit(50).offset(49)):
                    raise APIProblem(422, "PROFILE_LIMIT", "Maximum 50 provider profiles")
                row = ProviderProfile(id=new_id(), name=payload.name.strip())
                db.add(row)
            elif (
                row.api_key_ciphertext
                and not payload.api_key
                and not payload.clear_api_key
                and row.base_url != url
            ):
                raise APIProblem(
                    422,
                    "NEW_CREDENTIAL_REQUIRED",
                    "Changing the provider URL requires a new key or explicit removal",
                )
            for key in (
                "model",
                "capabilities",
                "instructions",
                "enabled",
                "allow_private_endpoint",
                "operator_consent",
                "input_cost_microunits",
                "output_cost_microunits",
                "price_reference",
            ):
                setattr(row, key, getattr(payload, key))
            row.name, row.base_url = payload.name.strip(), url
            if not row.name or not row.model.strip():
                raise APIProblem(422, "INVALID_INPUT", "Name and model cannot be blank")
            if payload.clear_api_key:
                row.api_key_ciphertext = None
            elif payload.api_key:
                row.api_key_ciphertext = encrypt_secret(
                    payload.api_key, settings.protection_key, context=f"provider_profile:{row.id}"
                )
            if row.enabled and (not row.api_key_ciphertext or not row.operator_consent):
                raise APIProblem(
                    422, "CONSENT_REQUIRED", "Enabled profiles require a key and processing consent"
                )
            row.version = (row.version or 0) + 1
            row.updated_at = now_utc()
            db.add(
                AuditEvent(
                    event_type="PROVIDER_PROFILE_SAVED",
                    actor_type="admin",
                    actor_id=actor_id,
                    evidence_ref=row.id,
                )
            )
            db.flush()
            return view(row)
    except IntegrityError:
        raise APIProblem(409, "ALREADY_EXISTS", "Provider profile name already exists") from None


def effective_profile(db, settings, profile_id, base, expected_version=None):
    row = db.get(ProviderProfile, profile_id)
    if row is None or not row.enabled or not row.operator_consent or not row.api_key_ciphertext:
        raise APIProblem(409, "PROFILE_NOT_READY", "Provider profile needs configuration")
    if expected_version is not None and row.version != expected_version:
        raise APIProblem(
            409, "PROFILE_CHANGED", "Preview and activate the updated profile configuration"
        )
    try:
        secret = decrypt_secret(
            row.api_key_ciphertext, settings.protection_key, context=f"provider_profile:{row.id}"
        )
    except ValueError:
        raise APIProblem(
            503, "CONFIG_DECRYPT_FAILED", "Stored profile credential is unavailable"
        ) from None
    return replace(
        base,
        classifier_mode="hybrid",
        llm_base_url=row.base_url,
        llm_model=row.model,
        allow_private_endpoint=row.allow_private_endpoint,
        llm_api_key=secret,
        llm_input_cost=row.input_cost_microunits,
        llm_output_cost=row.output_cost_microunits,
        llm_price_reference=row.price_reference,
        operator_consent=base.operator_consent
        and row.operator_consent
        and base.classifier_mode != "rules",
    ), row


def import_current(sf, settings, name, actor_id):
    with sf() as db:
        current = resolve_effective_ai_config(db, settings)
    if not current.llm_api_key:
        raise APIProblem(422, "API_KEY_NOT_CONFIGURED", "Configure the current provider first")
    payload = ProfileInput(
        name=name,
        base_url=current.llm_base_url,
        model=current.llm_model,
        api_key=current.llm_api_key,
        allow_private_endpoint=current.allow_private_endpoint,
        operator_consent=current.operator_consent,
        enabled=current.operator_consent,
        input_cost_microunits=max(1, current.llm_input_cost),
        output_cost_microunits=max(1, current.llm_output_cost),
        price_reference=current.llm_price_reference or "Same accounting units as global budget",
    )
    return save_profile(sf, settings, payload, actor_id)

"""Administrator-only policy management. All changes require recent reauthentication."""

from fastapi import APIRouter, Depends, Request
from pydantic import Field

from ...core.dependencies import auth_admin, auth_admin_reauth, get_session_factory, get_settings
from ...core.limits import consume_limit
from ..audit.models import AuditEvent
from . import profiles, service
from .live_preview import live_preview
from .probe import test_profile
from .schemas import (
    ActivatePolicy,
    CompilePolicy,
    CompileView,
    PolicyView,
    PreviewPolicy,
    PreviewView,
    ProfileInput,
    ProfileProbeView,
    ProfilesView,
    ProfileView,
    SavePolicy,
    Strict,
)
from .text_draft import compile_draft

router = APIRouter(prefix="/api/v1/system", dependencies=[Depends(auth_admin)])


class ImportProfile(Strict):
    name: str = Field(min_length=1, max_length=80)


@router.get("/provider-profiles", response_model=ProfilesView)
def list_profiles(sf=Depends(get_session_factory)):
    return profiles.list_profiles(sf)


@router.post("/provider-profiles", response_model=ProfileView)
def create_profile(
    payload: ProfileInput,
    principal=Depends(auth_admin_reauth),
    settings=Depends(get_settings),
    sf=Depends(get_session_factory),
):
    return profiles.save_profile(sf, settings, payload, principal.id)


@router.put("/provider-profiles/{profile_id}", response_model=ProfileView)
def update_profile(
    profile_id: str,
    payload: ProfileInput,
    principal=Depends(auth_admin_reauth),
    settings=Depends(get_settings),
    sf=Depends(get_session_factory),
):
    return profiles.save_profile(sf, settings, payload, principal.id, profile_id)


@router.post("/provider-profiles/import-current", response_model=ProfileView)
def import_profile(
    payload: ImportProfile,
    principal=Depends(auth_admin_reauth),
    settings=Depends(get_settings),
    sf=Depends(get_session_factory),
):
    return profiles.import_current(sf, settings, payload.name, principal.id)


@router.get("/automation", response_model=PolicyView)
def get_policy(sf=Depends(get_session_factory)):
    return service.view(sf)


@router.put("/automation/draft", response_model=PolicyView)
def save_policy(
    payload: SavePolicy,
    principal=Depends(auth_admin_reauth),
    settings=Depends(get_settings),
    sf=Depends(get_session_factory),
):
    return service.save(
        sf, settings, payload.expected_version, payload.document.model_dump(), principal.id
    )


@router.post("/automation/preview", response_model=PreviewView)
def preview_policy(
    payload: PreviewPolicy,
    principal=Depends(auth_admin_reauth),
    settings=Depends(get_settings),
    sf=Depends(get_session_factory),
):
    if payload.live:
        consume_limit(sf, settings.protection_key, "policy-live-preview", principal.id, 5, 300)
        return live_preview(sf, settings, payload.expected_version, payload.sample, principal.id)
    return service.preview(sf, settings, payload.expected_version, payload.sample, principal.id)


@router.post("/automation/activate", response_model=PolicyView)
def activate_policy(
    payload: ActivatePolicy,
    principal=Depends(auth_admin_reauth),
    settings=Depends(get_settings),
    sf=Depends(get_session_factory),
):
    return service.activate(sf, settings, payload.expected_version, principal.id)


@router.post("/automation/suspend", response_model=PolicyView)
def suspend_policy(
    payload: ActivatePolicy, principal=Depends(auth_admin_reauth), sf=Depends(get_session_factory)
):
    return service.suspend(sf, payload.expected_version, principal.id)


@router.post("/automation/compile", response_model=CompileView)
def compile_policy(
    payload: CompilePolicy,
    request: Request,
    principal=Depends(auth_admin_reauth),
    settings=Depends(get_settings),
    sf=Depends(get_session_factory),
):
    consume_limit(sf, settings.protection_key, "policy-compile", principal.id, 5, 300)
    result = compile_draft(sf, settings, payload.instructions)
    with sf.begin() as db:
        db.add(
            AuditEvent(
                event_type="POLICY_DRAFT_COMPILED",
                actor_type="admin",
                actor_id=principal.id,
                reason_digest=service.digest(result["document"]),
            )
        )
    return result


@router.post("/provider-profiles/{profile_id}/test", response_model=ProfileProbeView)
def test_provider_profile(
    profile_id: str,
    payload: ActivatePolicy,
    principal=Depends(auth_admin_reauth),
    settings=Depends(get_settings),
    sf=Depends(get_session_factory),
):
    consume_limit(sf, settings.protection_key, "profile-probe", principal.id, 5, 300)
    result = test_profile(sf, settings, profile_id, payload.expected_version)
    with sf.begin() as db:
        db.add(
            AuditEvent(
                event_type="PROVIDER_PROFILE_TESTED",
                actor_type="admin",
                actor_id=principal.id,
                evidence_ref=profile_id,
                new_status="OK" if result["ok"] else "FAILED",
            )
        )
    return result

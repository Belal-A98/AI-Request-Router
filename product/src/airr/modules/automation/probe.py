"""Conservatively precharged profile probes; API cannot arbitrarily alter budget rows."""

from types import SimpleNamespace

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from ...core.problem import APIProblem
from ..classification.budget import reserve, settle
from ..classification.category_service import load_categories
from ..classification.config_service import resolve_effective_ai_config
from ..classification.llm import LLMClassifier, prompt_cost_bound
from ..classification.probe_budget import PROBE_MESSAGE, PROBE_SUBJECT
from .profiles import effective_profile

PROFILE_PROBE_SQL = """
CREATE OR REPLACE FUNCTION public.airr_charge_profile_probe(p_id text, p_version integer, p_config_version integer)
RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE cfg public.ai_provider_configs%ROWTYPE; pr public.provider_profiles%ROWTYPE; changed integer; today date;
BEGIN
 PERFORM pg_advisory_xact_lock(810052, 1);
 SELECT * INTO cfg FROM public.ai_provider_configs WHERE id='default' FOR SHARE;
 IF NOT FOUND OR cfg.version <> p_config_version OR NOT cfg.operator_consent
    OR cfg.reservation_microunits <= 0 OR cfg.daily_budget_microunits <= 0 THEN
   RAISE EXCEPTION 'AI accounting configuration is unavailable' USING ERRCODE='22023';
 END IF;
 SELECT * INTO pr FROM public.provider_profiles WHERE id=p_id FOR SHARE;
 IF NOT FOUND OR pr.version <> p_version OR NOT pr.enabled OR NOT pr.operator_consent
    OR pr.api_key_ciphertext IS NULL THEN
   RAISE EXCEPTION 'Provider profile is not ready' USING ERRCODE='22023';
 END IF;
 today := (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date;
 INSERT INTO public.provider_budget_buckets(provider_id,day_utc,reserved_microunits,used_microunits,overrun_microunits,limit_microunits,version)
 SELECT 'instance',today,0,cfg.reservation_microunits,0,cfg.daily_budget_microunits,1
 WHERE cfg.reservation_microunits <= cfg.daily_budget_microunits
 ON CONFLICT(provider_id,day_utc) DO UPDATE
 SET used_microunits=provider_budget_buckets.used_microunits+cfg.reservation_microunits,
     limit_microunits=cfg.daily_budget_microunits,version=provider_budget_buckets.version+1
 WHERE provider_budget_buckets.used_microunits+provider_budget_buckets.reserved_microunits+cfg.reservation_microunits <= cfg.daily_budget_microunits;
 GET DIAGNOSTICS changed=ROW_COUNT;
 IF changed=1 THEN
  INSERT INTO public.ai_budget_reservations(id,kind,attempt_no,provider_id,model,day_utc,status,reserved_microunits,settled_microunits,overrun_microunits,settled_at,created_at,updated_at)
  VALUES(gen_random_uuid()::text,'profile_probe',1,'instance',pr.model,today,'SETTLED',cfg.reservation_microunits,cfg.reservation_microunits,0,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP,CURRENT_TIMESTAMP);
 END IF;
 RETURN changed;
END $$;
REVOKE ALL ON FUNCTION public.airr_charge_profile_probe(text,integer,integer) FROM PUBLIC;
"""


def test_profile(
    sf, settings, profile_id, expected_version, subject=PROBE_SUBJECT, message=PROBE_MESSAGE
):
    with sf() as db:
        base = resolve_effective_ai_config(db, settings)
        effective, profile = effective_profile(db, settings, profile_id, base, expected_version)
        categories = load_categories(db, only_enabled=True)
        instructions = profile.instructions
    if not effective.operator_consent:
        raise APIProblem(
            422, "CONSENT_REQUIRED", "Global and profile processing consent are required"
        )
    if (
        prompt_cost_bound(
            subject,
            message,
            categories,
            effective.llm_input_cost,
            effective.llm_output_cost,
            instructions,
        )
        > effective.llm_reservation
    ):
        raise APIProblem(
            422, "PRICE_NOT_CONFIGURED", "Reservation must cover this profile's prompt and output"
        )
    try:
        with sf.begin() as db:
            if db.get_bind().dialect.name == "postgresql":
                charged = db.scalar(
                    text("SELECT public.airr_charge_profile_probe(:id,:version,:config)"),
                    dict(id=profile_id, version=expected_version, config=base.config_version),
                )
                if charged != 1:
                    raise APIProblem(
                        429, "PROVIDER_BUDGET_EXHAUSTED", "Daily provider budget exhausted"
                    )
            else:
                reservation = reserve(db, effective, SimpleNamespace(), kind="profile_probe")
                settle(db, reservation)
    except DBAPIError:
        raise APIProblem(
            503, "PROBE_BUDGET_UNAVAILABLE", "Profile changed or probe accounting is unavailable"
        ) from None
    try:
        classifier = LLMClassifier(
            effective.llm_base_url,
            effective.llm_api_key,
            effective.llm_model,
            allow_private_endpoint=effective.allow_private_endpoint,
            extra_instructions=instructions,
        )
        result = classifier.classify(subject, message, categories=categories)
        return dict(
            ok=True,
            category=result.category,
            priority=result.priority,
            confidence=result.confidence,
            note="Synthetic live probe; full reservation conservatively charged to the shared daily budget.",
        )
    except Exception:
        return dict(
            ok=False,
            category=None,
            priority=None,
            confidence=None,
            note="Provider unavailable or invalid output. Credential values are never returned.",
        )

"""Conservative precharging for synthetic provider probes without API ledger writes."""

from types import SimpleNamespace

from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from ...core.problem import APIProblem
from .budget import reserve, settle
from .llm import prompt_cost_bound

PROBE_SUBJECT = "Synthetic billing invoice check"
PROBE_MESSAGE = "Customer requests copy of invoice #1001 for reconciliation."

# No arbitrary debit/refund SQL is exposed to the API role. This function only adds
# one configured reservation to today's consumption, bounded by the saved cap.
CHARGE_PROBE_SQL = """
CREATE OR REPLACE FUNCTION public.airr_charge_probe(p_model text, p_amount integer, p_limit integer, p_version integer)
RETURNS integer LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE cfg public.ai_provider_configs%ROWTYPE; changed integer; v_today date;
BEGIN
 PERFORM pg_advisory_xact_lock(810052, 1);
 v_today := (CURRENT_TIMESTAMP AT TIME ZONE 'UTC')::date;
 SELECT * INTO cfg FROM public.ai_provider_configs WHERE id = 'default' FOR SHARE;
 IF NOT FOUND OR cfg.version <> p_version OR NOT cfg.operator_consent OR cfg.model <> p_model
    OR cfg.reservation_microunits <> p_amount OR cfg.daily_budget_microunits <> p_limit
    OR p_amount <= 0 OR p_limit <= 0 OR cfg.input_cost_microunits <= 0
    OR cfg.output_cost_microunits <= 0 OR cfg.price_reference = '' THEN
   RAISE EXCEPTION 'Probe budget configuration changed or missing' USING ERRCODE = '22023';
 END IF;
 INSERT INTO public.provider_budget_buckets(provider_id, day_utc, reserved_microunits, used_microunits, overrun_microunits, limit_microunits, version)
 SELECT 'instance', v_today, 0, p_amount, 0, p_limit, 1
 WHERE p_amount <= p_limit
 ON CONFLICT(provider_id, day_utc) DO UPDATE
 SET used_microunits = provider_budget_buckets.used_microunits + p_amount,
     limit_microunits = p_limit, version = provider_budget_buckets.version + 1
 WHERE provider_budget_buckets.used_microunits + provider_budget_buckets.reserved_microunits + p_amount <= p_limit;
 GET DIAGNOSTICS changed = ROW_COUNT;
 IF changed = 1 THEN
   INSERT INTO public.ai_budget_reservations(
     id, kind, job_id, request_id, attempt_no, provider_id, model, day_utc,
     status, reserved_microunits, settled_microunits, overrun_microunits,
     settled_at, created_at, updated_at
   ) VALUES (
     gen_random_uuid()::text, 'probe', NULL, NULL, 1, 'instance', p_model, v_today,
     'SETTLED', p_amount, p_amount, 0,
     CURRENT_TIMESTAMP, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
   );
 END IF;
 RETURN changed;
END $$;
REVOKE ALL ON FUNCTION public.airr_charge_probe(text, integer, integer, integer) FROM PUBLIC;
"""


def charge_probe(sf, effective, categories, *, model, base_url):
    if (
        effective.source != "database"
        or model != effective.llm_model
        or base_url != effective.llm_base_url
    ):
        raise APIProblem(
            422,
            "SAVE_CONFIG_REQUIRED",
            "Save this provider and model with pricing and budget before testing",
        )
    if (
        not effective.operator_consent
        or effective.llm_input_cost <= 0
        or effective.llm_output_cost <= 0
    ):
        raise APIProblem(
            422,
            "BUDGET_NOT_CONFIGURED",
            "Save consent, pricing and a positive probe budget before testing",
        )
    upper = prompt_cost_bound(
        PROBE_SUBJECT,
        PROBE_MESSAGE,
        categories,
        effective.llm_input_cost,
        effective.llm_output_cost,
    )
    if effective.llm_reservation < upper:
        raise APIProblem(
            422,
            "PRICE_NOT_CONFIGURED",
            "Reservation must cover the full synthetic prompt and output bound",
        )
    try:
        with sf.begin() as db:
            if db.get_bind().dialect.name == "postgresql":
                charged = db.scalar(
                    text("SELECT public.airr_charge_probe(:model, :amount, :cap, :version)"),
                    {
                        "model": model,
                        "amount": effective.llm_reservation,
                        "cap": effective.llm_daily_budget,
                        "version": effective.config_version,
                    },
                )
                if charged != 1:
                    raise APIProblem(
                        429, "PROVIDER_BUDGET_EXHAUSTED", "Daily provider budget is exhausted"
                    )
            else:
                reservation = reserve(db, effective, SimpleNamespace(), kind="probe")
                settle(db, reservation)
    except DBAPIError:
        raise APIProblem(
            503, "PROBE_BUDGET_UNAVAILABLE", "Probe budget is unavailable or configuration changed"
        ) from None

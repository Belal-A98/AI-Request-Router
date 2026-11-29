"""Generate a bounded, inactive policy draft; model output is never executed."""

import json
import logging
import time
import urllib.request

from pydantic import ValidationError
from sqlalchemy import select

from ...core.problem import APIProblem
from ...public_prompts import policy_prompt
from ..classification.category_service import load_categories
from ..classification.config_service import resolve_effective_ai_config
from ..classification.llm import open_provider
from ..classification.probe_budget import charge_probe
from ..destinations.models import Destination
from ..sources.models import Source
from .models import ProviderProfile
from .schemas import PolicyDocument
from .service import references

logger = logging.getLogger("airr.automation.text_draft")
DRAFT_COMPILE_DEADLINE_SECONDS = 60.0


def _extract_json_payload(content: str) -> str:
    cleaned = content.strip()
    fence_start = cleaned.find("```")
    if fence_start != -1:
        after_fence = cleaned[fence_start + 3 :]
        newline = after_fence.find("\n")
        if newline != -1:
            after_fence = after_fence[newline + 1 :]
        fence_end = after_fence.rfind("```")
        if fence_end != -1:
            cleaned = after_fence[:fence_end].strip()
    decoder = json.JSONDecoder()
    candidates: list[dict] = []
    idx = 0
    while idx < len(cleaned):
        pos = cleaned.find("{", idx)
        if pos == -1:
            break
        try:
            obj, end = decoder.raw_decode(cleaned, pos)
            if isinstance(obj, dict) and (
                "routing" in obj or "review" in obj or "instructions" in obj
            ):
                candidates.append(obj)
            idx = end
        except json.JSONDecodeError:
            idx = pos + 1
    if candidates:
        return json.dumps(candidates[-1], ensure_ascii=False)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        return cleaned[start : end + 1]
    return cleaned


def compile_draft(sf, settings, instructions):
    with sf() as db:
        effective = resolve_effective_ai_config(db, settings)
        categories = load_categories(db, only_enabled=True)
        profiles = [
            {"id": row.id, "name": row.name, "model": row.model, "capabilities": row.capabilities}
            for row in db.scalars(
                select(ProviderProfile).where(ProviderProfile.enabled.is_(True)).limit(50)
            )
        ]
        sources = [{"id": row.id, "name": row.name} for row in db.scalars(select(Source).limit(50))]
        destinations = [
            {"id": row.id, "name": row.name} for row in db.scalars(select(Destination).limit(50))
        ]
    if (
        effective.classifier_mode == "rules"
        or not effective.llm_api_key
        or not effective.operator_consent
    ):
        raise APIProblem(
            422,
            "CONSENT_REQUIRED",
            "Enable the current AI provider with consent and a budget to generate text drafts",
        )
    prompt = policy_prompt(
        {
            "providers": profiles,
            "sources": sources,
            "destinations": destinations,
            "categories": [row["id"] for row in categories],
            "operator_instructions": instructions,
        }
    )
    upper = (
        len(prompt.encode()) + 1024
    ) * effective.llm_input_cost + 2048 * effective.llm_output_cost
    if upper > effective.llm_reservation:
        raise APIProblem(
            422,
            "PRICE_NOT_CONFIGURED",
            "Increase the configured conservative reservation for this draft prompt",
        )
    charge_probe(
        sf, effective, categories, model=effective.llm_model, base_url=effective.llm_base_url
    )
    request = urllib.request.Request(
        effective.llm_base_url + "/chat/completions",
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Authorization": "Bearer " + effective.llm_api_key,
        },
        data=json.dumps(
            {
                "model": effective.llm_model,
                "temperature": 0,
                "max_tokens": 2048,
                "messages": [{"role": "user", "content": prompt}],
            }
        ).encode(),
    )
    request.allow_private_endpoint = effective.allow_private_endpoint
    try:
        with open_provider(
            request,
            timeout=DRAFT_COMPILE_DEADLINE_SECONDS,
            deadline=time.monotonic() + DRAFT_COMPILE_DEADLINE_SECONDS,
        ) as response:
            raw = response.read(65537)
        if len(raw) > 65536:
            raise ValueError()
        content = _extract_json_payload(json.loads(raw)["choices"][0]["message"]["content"])
        document = PolicyDocument.model_validate_json(content)
        document.instructions = instructions
        with sf() as db:
            document, _ = references(db, document.model_dump(), settings)
    except APIProblem as exc:
        logger.warning("Policy draft reference validation rejected: %s", exc.code)
        raise APIProblem(
            422,
            "INVALID_POLICY_DRAFT",
            "The model referenced an unknown or unready resource. Use the rule editor or revise the instructions.",
        ) from None
    except ValidationError as exc:
        logger.warning(
            "Policy draft output invalid (ValidationError): %s",
            [(e.get("loc"), e.get("type")) for e in exc.errors()],
        )
        raise APIProblem(
            422,
            "INVALID_POLICY_DRAFT",
            "The model did not return a valid bounded policy. Use the rule editor or revise the instructions.",
        ) from None
    except (ValueError, KeyError, TypeError, IndexError) as exc:
        logger.warning("Policy draft output invalid (%s)", type(exc).__name__)
        raise APIProblem(
            422,
            "INVALID_POLICY_DRAFT",
            "The model did not return a valid bounded policy. Use the rule editor or revise the instructions.",
        ) from None
    except Exception as exc:
        logger.warning("Policy draft provider call failed (%s)", type(exc).__name__)
        raise APIProblem(
            503, "PROVIDER_UNAVAILABLE", "Draft generation failed; no policy was saved or activated"
        ) from None
    return {
        "document": document.model_dump(),
        "warnings": [
            "AI-generated draft only. Verify that every instruction is represented before saving.",
            "Model capability descriptions are not verified. Test representative samples before activation.",
            "Save, preview and explicitly activate. Text generation never changes the active policy.",
        ],
    }

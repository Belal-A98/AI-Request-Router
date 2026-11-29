"""Strict provider adapter; the classification worker owns fallback policy."""

import json
import logging
import time
import urllib.error
import urllib.request
from urllib.parse import urlsplit

from ...public_prompts import classification_prompt
from ..destinations.sender import PinnedHTTPSConnection
from ..destinations.validation import resolved_public_ips
from .rules import DEFAULT_CATEGORY_SEEDS, Classification

logger = logging.getLogger("airr.classification.llm")
LLM_CALL_DEADLINE_SECONDS = 20.0


class NoProviderRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("PROVIDER_REDIRECT_FORBIDDEN")


class PinnedProviderResponse:
    def __init__(self, response, connection, deadline=None):
        self.response, self.connection, self.deadline = response, connection, deadline

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.response.close()
        self.connection.close()

    def read(self, limit=65537):
        chunks = []
        total = 0
        sock = getattr(self.connection, "sock", None) or getattr(
            getattr(getattr(self.response, "fp", None), "raw", None), "_sock", None
        )
        while total < limit:
            # HTTPResponse closes its socket after the declared body is consumed.
            if getattr(self.response, "isclosed", lambda: False)():
                break
            if self.deadline is not None:
                remaining = self.deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError("PROVIDER_DEADLINE_EXCEEDED")
                if sock is not None:
                    sock.settimeout(remaining)
            reader = getattr(self.response, "read1", self.response.read)
            chunk = reader(min(8192, limit - total))
            if not chunk:
                break
            chunks.append(chunk)
            total += len(chunk)
        return b"".join(chunks)


def open_provider(request, *, timeout, deadline=None):
    def _remaining():
        if deadline is None:
            return timeout
        left = deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError("PROVIDER_DEADLINE_EXCEEDED")
        return min(timeout, left)

    if getattr(request, "allow_private_endpoint", False):
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoProviderRedirect())
        raw_resp = opener.open(request, timeout=_remaining())
        return PinnedProviderResponse(
            raw_resp,
            type("_Closeable", (), {"close": lambda self: None, "sock": None})(),
            deadline=deadline,
        )
    hostname, pinned_ip = resolved_public_ips(request.full_url)
    connection = PinnedHTTPSConnection(hostname, pinned_ip, timeout=_remaining())
    try:
        path = urlsplit(request.full_url).path or "/"
        sock_timeout = _remaining()
        connection.timeout = sock_timeout
        connection.request("POST", path, body=request.data, headers=dict(request.header_items()))
        if connection.sock is not None:
            connection.sock.settimeout(_remaining())
        response = connection.getresponse()
        if not 200 <= response.status < 300:
            response.close()
            raise ValueError("PROVIDER_HTTP_REJECTED")
        return PinnedProviderResponse(response, connection, deadline=deadline)
    except Exception:
        connection.close()
        raise


def prompt_cost_bound(subject, message, categories, input_cost, output_cost, extra_instructions=""):
    # One token per UTF-8 byte plus framing overhead is deliberately conservative.
    return (
        len(build_prompt(subject, message, categories).encode("utf-8"))
        + len(extra_instructions.encode("utf-8"))
        + 1100
    ) * input_cost + 512 * output_cost


def build_prompt(subject: str, message: str, categories: list[dict] | None = None) -> str:
    pool = [
        item
        for item in (categories if categories is not None else DEFAULT_CATEGORY_SEEDS)
        if item.get("enabled", True)
    ]
    return classification_prompt(subject, message, pool or list(DEFAULT_CATEGORY_SEEDS))


class LLMClassifier:
    """Invokes one configured OpenAI-compatible endpoint without following redirects."""

    def __init__(
        self,
        base_url: str = "https://api.openai.com/v1",
        api_key: str = "",
        model: str = "",
        timeout_seconds: float = LLM_CALL_DEADLINE_SECONDS,
        allow_private_endpoint: bool = False,
        deadline_seconds: float | None = None,
        extra_instructions: str = "",
    ):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout = timeout_seconds
        self.deadline_seconds = (
            deadline_seconds if deadline_seconds is not None else timeout_seconds
        )
        self.allow_private_endpoint = allow_private_endpoint
        self.extra_instructions = extra_instructions

    def classify(
        self, subject: str, message: str, categories: list[dict] | None = None
    ) -> Classification:
        """Return one validated proposal; the worker owns retry and fallback policy."""
        self.usage = None
        return self._call_llm(subject, message, categories=categories)

    def _call_llm(
        self, subject: str, message: str, categories: list[dict] | None = None
    ) -> Classification:
        pool = [
            c
            for c in (categories if categories is not None else DEFAULT_CATEGORY_SEEDS)
            if c.get("enabled", True)
        ]
        allowed_categories = {c["id"].strip().casefold() for c in pool} or {
            "billing",
            "support",
            "sales",
            "other",
        }
        prompt = build_prompt(subject, message, pool)
        if self.extra_instructions:
            prompt += (
                "\nAdministrator classification guidance (keep the JSON schema and allowed categories):\n"
                + self.extra_instructions
            )
        payload = {
            "model": self.model,
            "messages": [
                {
                    "role": "system",
                    "content": "You are a precise JSON-only request routing assistant.",
                },
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.1,
            "max_tokens": 512,
        }

        headers = {
            "Content-Type": "application/json",
            "User-Agent": "AIRR-Classifier/1.0",
        }
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        req = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            headers=headers,
            data=json.dumps(payload).encode("utf-8"),
            method="POST",
        )

        req.allow_private_endpoint = self.allow_private_endpoint
        deadline = time.monotonic() + self.deadline_seconds
        try:
            with open_provider(req, timeout=self.timeout, deadline=deadline) as resp:
                raw = resp.read(65537)
        except TypeError:
            # Backwards compatibility for tests mocking open_provider(req, timeout=...)
            with open_provider(req, timeout=self.timeout) as resp:
                raw = resp.read(65537)
        if len(raw) > 65536:
            raise ValueError("PROVIDER_RESPONSE_TOO_LARGE")
        data = json.loads(raw.decode("utf-8"))
        self.usage = data.get("usage")

        content = data["choices"][0]["message"]["content"].strip()
        # Handle markdown fences if returned
        if content.startswith("```"):
            lines = content.splitlines()
            if lines[0].startswith("```"):
                lines = lines[1:]
            if lines and lines[-1].startswith("```"):
                lines = lines[:-1]
            content = "\n".join(lines).strip()

        parsed = json.loads(content)
        if not isinstance(parsed, dict) or set(parsed) != {
            "category",
            "priority",
            "confidence",
            "reason",
        }:
            raise ValueError("INVALID_PROVIDER_SCHEMA")
        raw_category = parsed.get("category")
        if not raw_category or not isinstance(raw_category, str):
            raise ValueError(f"LLM output missing valid category: {raw_category}")
        category = raw_category.strip().casefold()
        if category not in allowed_categories:
            raise ValueError(f"LLM output category outside allowed enum: {raw_category}")

        raw_priority = parsed.get("priority")
        if not raw_priority or not isinstance(raw_priority, str):
            raise ValueError(f"LLM output missing valid priority: {raw_priority}")
        priority = raw_priority.strip().casefold()
        if priority not in {"high", "normal", "low"}:
            raise ValueError(f"LLM output priority outside allowed enum: {raw_priority}")

        if parsed["confidence"] is None:
            confidence = None
        elif type(parsed["confidence"]) not in (int, float):
            raise ValueError("INVALID_PROVIDER_CONFIDENCE")
        elif "confidence" in parsed:
            try:
                confidence = float(parsed["confidence"])
            except (ValueError, TypeError):
                raise ValueError(
                    f"LLM output invalid confidence: {parsed.get('confidence')}"
                ) from None
            if not (0.0 <= confidence <= 1.0):
                raise ValueError(f"LLM output confidence out of [0.0, 1.0] range: {confidence}")
        else:
            confidence = 0.9

        if not isinstance(parsed["reason"], str) or not 1 <= len(parsed["reason"].strip()) <= 255:
            raise ValueError("INVALID_PROVIDER_REASON")
        reason = parsed["reason"].strip()

        return Classification(
            category=category,
            priority=priority,
            reason=reason,
            mode="llm",
            confidence=confidence,
        )

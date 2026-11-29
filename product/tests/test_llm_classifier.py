"""Tests for live LLM classifier and graceful deterministic fallback."""

from unittest.mock import MagicMock, patch

import pytest

from airr.modules.classification.llm import LLMClassifier


def test_llm_classifier_success():
    classifier = LLMClassifier()
    fake_cm = MagicMock()
    fake_resp = MagicMock()
    fake_resp.read.return_value = b"""{
        "choices": [{
            "message": {
                "content": "{\\"category\\": \\"billing\\", \\"priority\\": \\"high\\", \\"confidence\\": 0.98, \\"reason\\": \\"Payment dispute detected\\"}"
            }
        }]
    }"""
    fake_cm.__enter__.return_value = fake_resp

    with patch("airr.modules.classification.llm.open_provider", return_value=fake_cm):
        result = classifier.classify(
            "Invoice disputed", "The charge on my corporate card is incorrect."
        )

    assert result.category == "billing"
    assert result.priority == "high"
    assert result.confidence == 0.98
    assert result.mode == "llm"
    assert "dispute" in result.reason.lower()


def test_llm_classifier_fallback_on_network_error():
    classifier = LLMClassifier()
    with patch(
        "airr.modules.classification.llm.open_provider",
        side_effect=TimeoutError("Connection timed out"),
    ):
        # Provider calls propagate failure; the worker alone decides llm retry versus hybrid fallback.
        with pytest.raises(TimeoutError):
            classifier.classify("Invoice query", "Can you send the invoice copy?")


def test_provider_redirect_is_never_forwarded_with_credentials():
    from airr.modules.classification.llm import NoProviderRedirect

    with pytest.raises(ValueError, match="PROVIDER_REDIRECT_FORBIDDEN"):
        NoProviderRedirect().redirect_request(
            None, None, 302, "Moved", {}, "https://other.example/api"
        )

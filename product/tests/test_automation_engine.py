"""Policy text cannot become authority until bounded conditions are reviewed."""

import pytest
from pydantic import ValidationError

from airr.modules.automation.engine import review, route
from airr.modules.automation.schemas import Match, PolicyDocument, ReviewRule, RouteRule, Sample


def sample(**overrides):
    return Sample.model_validate(
        dict(
            subject="Invoice copy",
            message="Please send invoice",
            category="billing",
            priority="normal",
            confidence=0.99,
        )
        | overrides
    )


def automatic(**overrides):
    return ReviewRule.model_validate(
        dict(
            id="routine",
            name="Routine invoices",
            action="auto_approve",
            match=dict(categories=["billing"], priorities=["normal"]),
        )
        | overrides
    )


def test_default_is_manual_and_confidence_alone_never_approves():
    assert review(PolicyDocument(), sample())["action"] == "manual"


def test_manual_rule_overrides_earlier_auto_rule():
    doc = PolicyDocument(
        review=[
            automatic(),
            ReviewRule(
                id="refund",
                name="Refund review",
                action="manual",
                match=Match(keywords_any=["refund"]),
            ),
        ]
    )
    assert review(doc, sample())["action"] == "auto_approve"
    assert review(doc, sample(message="Please refund invoice"))["reason"] == "MANUAL_RULE"


@pytest.mark.parametrize(
    "override",
    [
        dict(confidence=None),
        dict(confidence=0.7),
        dict(fallback=True),
        dict(mode="rules"),
        dict(category="support"),
        dict(priority="high"),
    ],
)
def test_auto_requires_all_conditions(override):
    assert review(PolicyDocument(review=[automatic()]), sample(**override))["action"] == "manual"


def test_rules_mode_can_be_explicitly_opted_in_but_fallback_still_needs_review():
    doc = PolicyDocument(review=[automatic(allowed_modes=["rules"])])
    assert review(doc, sample(mode="rules"))["action"] == "auto_approve"
    assert review(doc, sample(mode="rules", fallback=True))["action"] == "manual"


def test_invalid_unbounded_automatic_rule_is_rejected():
    with pytest.raises(ValidationError):
        automatic(match={})


def test_route_uses_only_preclassification_inputs_and_explicit_order():
    doc = PolicyDocument(
        routing=[
            RouteRule(
                id="billing",
                name="Billing model",
                profile_id="profile-a",
                match=Match(keywords_any=["invoice"]),
            ),
            RouteRule(id="default", name="General model", profile_id="profile-b"),
        ]
    )
    assert route(doc, sample()).profile_id == "profile-a"
    assert route(doc, sample(subject="Help", message="Cannot sign in")).profile_id == "profile-b"
    with pytest.raises(ValidationError):
        RouteRule(
            id="invalid",
            name="Cannot route after classification",
            profile_id="profile-a",
            match=Match(categories=["billing"]),
        )

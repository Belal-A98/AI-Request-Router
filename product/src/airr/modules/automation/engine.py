"""Deterministic policy evaluation: manual rules override every automatic rule."""

from .schemas import Match, PolicyDocument, Sample


def matches(condition: Match, sample: Sample) -> bool:
    text = (sample.subject + "\n" + sample.message).casefold()
    return (
        (not condition.source_ids or sample.source_id in condition.source_ids)
        and (not condition.categories or sample.category in condition.categories)
        and (not condition.priorities or sample.priority in condition.priorities)
        and condition.min_characters
        <= len(sample.subject) + len(sample.message)
        <= condition.max_characters
        and (
            not condition.keywords_any
            or any(word.casefold() in text for word in condition.keywords_any)
        )
        and all(word.casefold() in text for word in condition.keywords_all)
        and not any(word.casefold() in text for word in condition.keywords_none)
    )


def route(document: PolicyDocument, sample: Sample):
    return next((rule for rule in document.routing if matches(rule.match, sample)), None)


def review(document: PolicyDocument, sample: Sample) -> dict:
    rules = [rule for rule in document.review if matches(rule.match, sample)]
    manual = next((rule for rule in rules if rule.action == "manual"), None)
    if manual:
        return dict(action="manual", reason="MANUAL_RULE", rule_id=manual.id)
    if sample.fallback:
        return dict(action="manual", reason="PROVIDER_FALLBACK", rule_id=None)
    for rule in rules:
        if rule.profile_ids and sample.profile_id not in rule.profile_ids:
            continue
        if sample.mode not in rule.allowed_modes:
            continue
        if sample.confidence is None or sample.confidence < rule.min_confidence:
            continue
        return dict(
            action="auto_approve",
            reason="MATCHED_AUTO_RULE",
            rule_id=rule.id,
            destination_id=rule.destination_id,
            destination_revision=rule.destination_revision,
        )
    return dict(action="manual", reason="NO_ELIGIBLE_AUTO_RULE", rule_id=None)

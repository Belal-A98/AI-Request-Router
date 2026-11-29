"""Worker policy snapshots; automatic decisions reuse the immutable approval transaction."""

from dataclasses import dataclass, replace

from ...core.problem import APIProblem
from ...core.transactions import locked
from ..classification.category_service import allowed_category_ids
from ..classification.config_service import resolve_effective_ai_config
from ..destinations.models import Destination
from ..destinations.service import evaluate_destination_readiness
from ..reviews.schemas import Approval
from ..reviews.service import approve_locked
from ..sources.models import Source
from .engine import review, route
from .models import AutomationDecision, ProviderProfile
from .profiles import effective_profile
from .schemas import PolicyDocument, Sample
from .service import active


@dataclass
class Selection:
    effective: object
    revision_id: str | None = None
    profile_id: str | None = None
    profile_version: int | None = None
    route_id: str | None = None
    instructions: str = ""
    fallback_available: bool = False
    error: str | None = None

    def classification_fields(self):
        return dict(
            provider_profile_id=self.profile_id,
            provider_profile_version=self.profile_version,
            policy_revision_id=self.revision_id,
            route_rule_id=self.route_id,
        )


def select_provider(db, settings, base, request, attempt_index=0):
    revision = active(db)
    selected = Selection(base, revision_id=revision.id if revision else None)
    if revision is None:
        return selected
    document = PolicyDocument.model_validate(revision.document)
    rule = route(
        document,
        Sample(source_id=request.source_id, subject=request.subject, message=request.message),
    )
    if rule is None:
        return selected
    selected.route_id = rule.id
    selected.profile_id = (
        rule.fallback_profile_id if attempt_index and rule.fallback_profile_id else rule.profile_id
    )
    selected.fallback_available = bool(rule.fallback_profile_id and not attempt_index)
    try:
        effective, profile = effective_profile(
            db,
            settings,
            selected.profile_id,
            base,
            revision.profile_versions.get(selected.profile_id),
        )
        selected.effective, selected.profile_version, selected.instructions = (
            effective,
            profile.version,
            profile.instructions,
        )
    except APIProblem as exc:
        selected.effective, selected.error = replace(base, classifier_mode="hybrid"), exc.code
    return selected


def profile_still_current(db, selected):
    if selected.profile_id is None:
        return True
    profile = db.get(ProviderProfile, selected.profile_id)
    return bool(
        profile
        and profile.enabled
        and profile.operator_consent
        and profile.version == selected.profile_version
    )


def maybe_approve(db, settings, request, proposal, selected, had_failure=False):
    revision = active(db)
    if revision is None and selected.revision_id is None:
        return
    decision = dict(action="manual", reason="POLICY_CHANGED", rule_id=None)
    current = resolve_effective_ai_config(db, settings)
    if revision and revision.id == selected.revision_id:
        sample = Sample(
            source_id=request.source_id,
            subject=request.subject,
            message=request.message,
            category=proposal.category,
            priority=proposal.priority,
            confidence=proposal.confidence,
            mode=proposal.mode,
            profile_id=selected.profile_id,
            fallback=had_failure,
        )
        decision = review(PolicyDocument.model_validate(revision.document), sample)
        if current.config_version != selected.effective.config_version or not profile_still_current(
            db, selected
        ):
            decision = dict(
                action="manual", reason="PROFILE_CHANGED", rule_id=decision.get("rule_id")
            )
    if decision["action"] == "auto_approve":
        source = db.get(Source, request.source_id)
        destination_id = decision.get("destination_id")
        destination = locked(db, Destination, destination_id) if destination_id else None
        if not source or not source.enabled:
            decision.update(action="manual", reason="SOURCE_DISABLED")
        elif request.category not in allowed_category_ids(db, only_enabled=True):
            decision.update(action="manual", reason="CATEGORY_DISABLED")
        elif destination_id and (
            not destination
            or destination.revision != decision.get("destination_revision")
            or not evaluate_destination_readiness(destination, settings)[0]
        ):
            decision.update(action="manual", reason="DESTINATION_NOT_READY")
        else:
            try:
                with db.begin_nested():
                    approval = Approval(
                        expected_version=request.version,
                        category=request.category,
                        priority=request.priority,
                        destination_id=destination_id,
                        destination_revision=decision.get("destination_revision"),
                    )
                    approve_locked(
                        db,
                        request,
                        destination,
                        approval,
                        None,
                        approval_mode="policy",
                        policy_revision=revision.id,
                    )
            except APIProblem as exc:
                decision.update(action="manual", reason=exc.code)
    db.add(
        AutomationDecision(
            request_id=request.id,
            policy_revision_id=revision.id if revision else selected.revision_id,
            action=decision["action"],
            reason=decision["reason"],
            rule_id=decision.get("rule_id"),
            profile_id=selected.profile_id,
        )
    )

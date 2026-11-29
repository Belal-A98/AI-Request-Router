"""Serialize the read model without exposing internal payload hashes or secrets."""

from ...core.transactions import aware
from .models import Request


def request_to_dict(
    request: Request, detail: bool = True, *, include_subject: bool = False
) -> dict:
    result = {
        "id": request.id,
        "request_id": request.id,
        "external_id": request.external_id,
        "source_id": getattr(request, "source_id", "default"),
        "subject": request.subject,
        "message": request.message,
        "status": request.status,
        "category": request.category,
        "priority": request.priority,
        "reason": request.reason,
        "rejection_reason": request.rejection_reason,
        "classifier_mode": request.classifier_mode,
        "version": request.version,
        "created_at": aware(request.created_at).isoformat()
        if getattr(request, "created_at", None)
        else None,
        "updated_at": aware(request.updated_at).isoformat()
        if getattr(request, "updated_at", None)
        else None,
    }
    if not detail:
        hidden = [
            "message",
            "external_id",
            "reason",
            "rejection_reason",
            "classifier_mode",
        ]
        if not include_subject:
            hidden.append("subject")
        for name in hidden:
            result.pop(name, None)
    else:
        result["approval_mode"] = request.approval_mode
        result["approval_policy_revision"] = request.approval_policy_revision
        result["failure_stage"] = request.failure_stage
        result["approved_by"] = request.approved_by
        result["approved_at"] = (
            aware(request.approved_at).isoformat() if request.approved_at else None
        )
    return result

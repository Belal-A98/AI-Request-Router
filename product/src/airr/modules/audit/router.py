"""Administrator-only audit events query endpoint."""

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select

from ...core.dependencies import auth_admin, get_session_factory
from ...core.problem import APIProblem
from .models import AuditEvent

router = APIRouter(prefix="/api/v1/audit-events", dependencies=[Depends(auth_admin)])


@router.get("")
def list_audit_events(
    request: Request,
    request_id: str | None = None,
    actor_type: str | None = None,
    event_type: str | None = None,
    limit: int = 50,
    offset: int = 0,
    sf=Depends(get_session_factory),
):
    if not 1 <= limit <= 100 or offset < 0:
        raise APIProblem(422, "INVALID_INPUT", "Invalid pagination")
    with sf() as session:
        query = select(AuditEvent)
        if request_id:
            query = query.where(AuditEvent.request_id == request_id)
        if actor_type:
            query = query.where(AuditEvent.actor_type == actor_type)
        if event_type:
            query = query.where(AuditEvent.event_type == event_type)
        rows = session.scalars(
            query.order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
            .limit(limit)
            .offset(offset)
        ).all()
        return {
            "items": [
                {
                    "id": r.id,
                    "request_id": r.request_id,
                    "event_type": r.event_type,
                    "actor_type": r.actor_type,
                    "actor_id": r.actor_id,
                    "trace_id": r.trace_id,
                    "previous_status": r.previous_status,
                    "new_status": r.new_status,
                    "created_at": r.created_at.isoformat(),
                }
                for r in rows
            ],
            "next_cursor": None,
            "trace_id": getattr(request.state, "trace_id", None),
        }

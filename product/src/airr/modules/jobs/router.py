"""Administrator-only jobs queue query endpoint."""

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select

from ...core.dependencies import auth_admin, get_session_factory
from ...core.problem import APIProblem
from .models import Job

router = APIRouter(prefix="/api/v1/jobs", dependencies=[Depends(auth_admin)])


@router.get("")
def list_jobs(
    request: Request,
    kind: str | None = None,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
    sf=Depends(get_session_factory),
):
    if not 1 <= limit <= 100 or offset < 0:
        raise APIProblem(422, "INVALID_INPUT", "Invalid pagination")
    with sf() as session:
        query = select(Job)
        if kind:
            query = query.where(Job.kind == kind)
        if status:
            query = query.where(Job.status == status)
        rows = session.scalars(query.order_by(Job.id.desc()).limit(limit).offset(offset)).all()
        return {
            "items": [
                {
                    "id": r.id,
                    "request_id": r.request_id,
                    "kind": r.kind,
                    "status": r.status,
                    "attempts_total": getattr(r, "attempts_total", r.attempts),
                    "cycle_attempts": getattr(r, "cycle_attempts", 0),
                    "next_run_at": r.next_run_at.isoformat() if r.next_run_at else None,
                    "lease_expires_at": r.lease_expires_at.isoformat()
                    if r.lease_expires_at
                    else None,
                    "last_error_code": getattr(r, "last_error_code", r.last_error),
                }
                for r in rows
            ],
            "next_cursor": None,
            "trace_id": getattr(request.state, "trace_id", None),
        }

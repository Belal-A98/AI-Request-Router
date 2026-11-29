"""Reviewer-only HTTP decisions and review options."""

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select

from ...core.contracts import ReviewOptions
from ...core.dependencies import auth_reviewer, get_session_factory
from ...core.problem import APIProblem
from ..classification.category_service import load_categories
from ..destinations.models import Destination
from ..destinations.service import evaluate_destination_readiness
from ..sources.models import Source
from .schemas import Approval, Rejection
from .service import approve_request, reject_request

router = APIRouter(dependencies=[Depends(auth_reviewer)])


@router.post("/api/v1/requests/{request_id}/approve")
def approve(
    request_id: str,
    payload: Approval,
    request: Request,
    principal=Depends(auth_reviewer),
    sf=Depends(get_session_factory),
):
    if principal.method != "session":
        raise APIProblem(
            403, "HUMAN_SESSION_REQUIRED", "External routing requires a named human reviewer"
        )
    return approve_request(
        sf,
        request_id,
        payload,
        actor_id=principal.id,
        trace_id=request.state.trace_id,
        settings=getattr(request.app.state, "settings", None),
    )


@router.post("/api/v1/requests/{request_id}/reject")
def reject(
    request_id: str,
    payload: Rejection,
    request: Request,
    principal=Depends(auth_reviewer),
    sf=Depends(get_session_factory),
):
    if principal.method != "session":
        raise APIProblem(
            403, "HUMAN_SESSION_REQUIRED", "Review decisions require a named human reviewer session"
        )
    return reject_request(
        sf,
        request_id,
        payload,
        actor_id=principal.id,
        trace_id=request.state.trace_id,
    )


@router.get("/api/v1/review-options", response_model=ReviewOptions)
def review_options(request: Request, sf=Depends(get_session_factory)):
    settings = getattr(request.app.state, "settings", None)
    with sf() as db:
        srcs = db.scalars(select(Source).where(Source.enabled.is_(True)).order_by(Source.id)).all()
        dests = db.scalars(
            select(Destination).where(Destination.enabled.is_(True)).order_by(Destination.name)
        ).all()
        cats = load_categories(db, only_enabled=True)
        dest_options = []
        for d in dests:
            ready, reasons = evaluate_destination_readiness(d, settings)
            dest_options.append(
                {
                    "id": d.id,
                    "name": d.name,
                    "revision": getattr(d, "revision", 1),
                    "connector_type": getattr(d, "connector_type", "webhook") or "webhook",
                    "payload_policy": getattr(d, "payload_policy", "metadata_only"),
                    "shared_fields": getattr(d, "shared_fields", {}),
                    "ready": ready,
                    "blocking_reasons": reasons,
                }
            )
        return {
            "sources": [{"id": s.id, "name": getattr(s, "name", s.id)} for s in srcs],
            "destinations": dest_options,
            "categories": [
                {
                    "id": c["id"],
                    "name_en": c["name_en"],
                    "name_ar": c["name_ar"],
                    "default_priority": c["default_priority"],
                    "default_destination_id": c["default_destination_id"],
                }
                for c in cats
            ],
            "internal_delivery_available": True,
            "trace_id": getattr(request.state, "trace_id", None),
        }

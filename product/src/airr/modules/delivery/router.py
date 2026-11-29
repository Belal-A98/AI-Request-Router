"""Administrator-only delivery management and recovery with recorded evidence."""

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from ...core.dependencies import auth_admin, get_session_factory
from .service import cancel_delivery, get_delivery_detail, list_deliveries, reconcile_delivery

router = APIRouter(prefix="/api/v1/deliveries", dependencies=[Depends(auth_admin)])


class ReconciliationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: str
    reason: str = Field(min_length=8, max_length=500)
    expected_request_version: int = Field(ge=0)
    expected_delivery_version: int = Field(ge=0)
    evidence_ref: str = Field(min_length=1, max_length=200)
    quiescence_receipt: str | None = Field(default=None, min_length=1, max_length=200)


class CancelDeliveryInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=8, max_length=500)
    expected_request_version: int = Field(ge=1)
    expected_delivery_version: int = Field(ge=0)


@router.get("")
def deliveries(
    status: str | None = None,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    principal=Depends(auth_admin),
    sf=Depends(get_session_factory),
):
    return list_deliveries(sf, status, limit=limit, offset=offset)


@router.get("/{delivery_id}")
def delivery_detail(
    delivery_id: str,
    request: Request,
    principal=Depends(auth_admin),
    sf=Depends(get_session_factory),
):
    return get_delivery_detail(sf, delivery_id, trace_id=request.state.trace_id)


@router.post("/{delivery_id}/reconcile")
def reconcile(
    delivery_id: str,
    payload: ReconciliationInput,
    request: Request,
    principal=Depends(auth_admin),
    sf=Depends(get_session_factory),
):
    return reconcile_delivery(
        sf,
        delivery_id=delivery_id,
        decision=payload.decision,
        reason=payload.reason,
        actor_id=principal.id,
        trace_id=request.state.trace_id,
        expected_request_version=payload.expected_request_version,
        expected_delivery_version=payload.expected_delivery_version,
        evidence_ref=payload.evidence_ref,
        quiescence_receipt=payload.quiescence_receipt,
    )


@router.post("/{delivery_id}/cancel")
def cancel(
    delivery_id: str,
    payload: CancelDeliveryInput,
    request: Request,
    principal=Depends(auth_admin),
    sf=Depends(get_session_factory),
):
    return cancel_delivery(
        sf,
        delivery_id=delivery_id,
        reason=payload.reason,
        actor_id=principal.id,
        expected_request_version=payload.expected_request_version,
        expected_delivery_version=payload.expected_delivery_version,
        trace_id=request.state.trace_id,
    )

"""Authenticated HTTP endpoints for request ingestion, overview, and admin retry."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from ...core.contracts import (
    Overview,
    Page,
    RequestDetail,
    RequestSummary,
    RequestTriageSummary,
)
from ...core.dependencies import (
    auth_admin,
    auth_reviewer,
    auth_source,
    get_session_factory,
    get_settings,
)
from ...core.json_body import decode_object
from ...core.limits import consume_limit
from ...core.problem import APIProblem
from ..sources.connectors import extract_mapped_intake
from ..sources.models import Source
from .queries import export_requests_csv
from .schemas import Intake
from .service import (
    create_request,
    get_overview,
    get_request,
    get_request_events,
    retry_request,
)
from .service import (
    list_requests as list_request_records,
)

router = APIRouter()


class RetryInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["classification", "delivery"]
    expected_version: int = Field(ge=0)
    expected_delivery_version: int | None = Field(default=None, ge=0)
    reason: str = Field(min_length=8, max_length=500)
    evidence_ref: str | None = Field(default=None, min_length=1, max_length=200)
    quiescence_receipt: str | None = Field(default=None, min_length=1, max_length=200)


@router.post("/api/v1/requests", status_code=202)
def intake(
    payload: Intake,
    request: Request,
    source_id: str = Depends(auth_source),
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    sf=Depends(get_session_factory),
):
    return create_request(
        sf,
        payload,
        source_id=source_id,
        trace_id=request.state.trace_id,
        idempotency_key=idempotency_key,
        dedupe_key=request.app.state.settings.dedupe_key,
    )


@router.post("/api/v1/requests/mapped", status_code=202)
async def mapped_intake(
    request: Request,
    source_id: str = Depends(auth_source),
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
    sf=Depends(get_session_factory),
):
    try:
        raw_obj = decode_object(await request.body())
    except (UnicodeError, ValueError):
        raise APIProblem(422, "INVALID_INPUT", "Invalid JSON payload") from None
    with sf() as db:
        source = db.get(Source, source_id)
        mapping = dict(getattr(source, "field_mapping", None) or {}) if source else {}
    try:
        normalized = extract_mapped_intake(raw_obj, mapping)
    except ValueError:
        raise APIProblem(422, "INVALID_INPUT", "Invalid mapped request fields") from None
    return create_request(
        sf,
        normalized,
        source_id=source_id,
        trace_id=request.state.trace_id,
        idempotency_key=idempotency_key,
        dedupe_key=request.app.state.settings.dedupe_key,
    )


def _list_request_page(
    request: Request,
    *,
    limit: int,
    offset: int,
    status: str | None,
    category: str | None,
    priority: str | None,
    source_id: str | None,
    created_from: str | None,
    created_to: str | None,
    q: str | None,
    cursor: str | None,
    principal,
    sf,
    include_subject: bool,
):
    return list_request_records(
        sf,
        limit,
        offset,
        status,
        category,
        priority=priority,
        source_id=source_id,
        created_from=created_from,
        created_to=created_to,
        q=q,
        cursor=cursor,
        principal_id=principal.id or "legacy-readonly",
        cursor_key=request.app.state.settings.cursor_key,
        include_subject=include_subject,
    )


@router.get("/api/v1/requests", response_model=Page[RequestSummary])
def list_requests(
    request: Request,
    limit: int = 25,
    offset: int = 0,
    status: str | None = None,
    category: str | None = None,
    priority: str | None = None,
    source_id: str | None = None,
    created_from: str | None = None,
    created_to: str | None = None,
    q: str | None = None,
    cursor: str | None = None,
    principal=Depends(auth_reviewer),
    sf=Depends(get_session_factory),
):
    return _list_request_page(
        request,
        limit=limit,
        offset=offset,
        status=status,
        category=category,
        priority=priority,
        source_id=source_id,
        created_from=created_from,
        created_to=created_to,
        q=q,
        cursor=cursor,
        principal=principal,
        sf=sf,
        include_subject=False,
    )


@router.get("/api/v1/requests/triage", response_model=Page[RequestTriageSummary])
def list_triage_requests(
    request: Request,
    limit: int = 25,
    offset: int = 0,
    status: str | None = None,
    category: str | None = None,
    priority: str | None = None,
    source_id: str | None = None,
    created_from: str | None = None,
    created_to: str | None = None,
    q: str | None = None,
    cursor: str | None = None,
    principal=Depends(auth_reviewer),
    sf=Depends(get_session_factory),
):
    return _list_request_page(
        request,
        limit=limit,
        offset=offset,
        status=status,
        category=category,
        priority=priority,
        source_id=source_id,
        created_from=created_from,
        created_to=created_to,
        q=q,
        cursor=cursor,
        principal=principal,
        sf=sf,
        include_subject=True,
    )


@router.get("/api/v1/requests/export")
def export_requests(
    limit: int = Query(default=500, ge=1, le=1000),
    status: str | None = None,
    category: str | None = None,
    priority: str | None = None,
    source_id: str | None = None,
    created_from: str | None = None,
    created_to: str | None = None,
    q: str | None = None,
    principal=Depends(auth_reviewer),
    settings=Depends(get_settings),
    sf=Depends(get_session_factory),
):
    consume_limit(
        sf,
        settings.protection_key,
        "requests-export",
        principal.id or "legacy-readonly",
        20,
        300,
    )
    csv_body = export_requests_csv(
        sf,
        limit=limit,
        status=status,
        category=category,
        priority=priority,
        source_id=source_id,
        created_from=created_from,
        created_to=created_to,
        q=q,
    )
    return Response(
        content=csv_body,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="airr-requests.csv"',
            "Cache-Control": "no-store",
        },
    )


@router.get(
    "/api/v1/requests/{request_id}",
    dependencies=[Depends(auth_reviewer)],
    response_model=RequestDetail,
)
def detail(request_id: str, sf=Depends(get_session_factory)):
    return get_request(sf, request_id)


@router.get("/api/v1/requests/{request_id}/events", dependencies=[Depends(auth_reviewer)])
def request_events(
    request_id: str, limit: int = 50, offset: int = 0, sf=Depends(get_session_factory)
):
    return get_request_events(sf, request_id, limit=limit, offset=offset)


@router.post("/api/v1/requests/{request_id}/retry")
def retry_endpoint(
    request_id: str,
    payload: RetryInput,
    request: Request,
    principal=Depends(auth_admin),
    sf=Depends(get_session_factory),
):
    return retry_request(
        sf,
        request_id=request_id,
        kind=payload.kind,
        expected_version=payload.expected_version,
        reason=payload.reason,
        actor_id=principal.id,
        trace_id=request.state.trace_id,
        expected_delivery_version=payload.expected_delivery_version,
        evidence_ref=payload.evidence_ref,
        quiescence_receipt=payload.quiescence_receipt,
    )


@router.get("/api/v1/overview", dependencies=[Depends(auth_reviewer)], response_model=Overview)
def overview_endpoint(
    request: Request,
    status: str | None = None,
    category: str | None = None,
    priority: str | None = None,
    source_id: str | None = None,
    created_from: str | None = None,
    created_to: str | None = None,
    q: str | None = None,
    sf=Depends(get_session_factory),
):
    return get_overview(
        sf,
        trace_id=getattr(request.state, "trace_id", None),
        status=status,
        category=category,
        priority=priority,
        source_id=source_id,
        created_from=created_from,
        created_to=created_to,
        q=q,
    )

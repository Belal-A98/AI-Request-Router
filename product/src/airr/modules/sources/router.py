"""Administrator-only sources management API."""

from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from ...core.contracts import (
    Page,
    SourceCredential,
    SourceView,
    SourceWebhookSecret,
)
from ...core.dependencies import (
    auth_admin,
    auth_admin_reauth,
    get_session_factory,
    get_settings,
)
from ...core.limits import consume_limit
from .service import (
    clear_source_webhook_secret,
    create_source,
    list_sources,
    rotate_source_key,
    rotate_source_webhook_secret,
    set_source_enabled,
    update_source_connector,
)

router = APIRouter(prefix="/api/v1/sources")


class FieldMappingInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    external_id: str | None = Field(default=None, max_length=155)
    subject: str | None = Field(default=None, max_length=155)
    message: str | None = Field(default=None, max_length=155)


class SourceCreatePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,49}$")
    name: str = Field(min_length=1, max_length=80)
    connector_type: Literal["api_webhook", "mapped_webhook"] = "api_webhook"
    field_mapping: FieldMappingInput | None = None


class SourceConnectorInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=0)
    connector_type: Literal["api_webhook", "mapped_webhook"] = "api_webhook"
    field_mapping: FieldMappingInput | None = None


class VersionPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=0)


@router.get("", dependencies=[Depends(auth_admin)], response_model=Page[SourceView])
def sources_list(sf=Depends(get_session_factory)):
    return list_sources(sf)


@router.post("", status_code=201, response_model=SourceCredential)
def source_create(
    payload: SourceCreatePayload,
    request: Request,
    principal=Depends(auth_admin_reauth),
    settings=Depends(get_settings),
    sf=Depends(get_session_factory),
):
    return create_source(
        sf,
        source_id=payload.source_id,
        name=payload.name,
        actor_id=principal.id,
        trace_id=request.state.trace_id,
        connector_type=payload.connector_type,
        field_mapping=(
            payload.field_mapping.model_dump(exclude_none=True) if payload.field_mapping else None
        ),
        protection_key=settings.protection_key,
    )


@router.post("/{source_id}/rotate", response_model=SourceCredential)
def source_rotate(
    source_id: str,
    payload: VersionPayload,
    request: Request,
    principal=Depends(auth_admin_reauth),
    sf=Depends(get_session_factory),
):
    return rotate_source_key(
        sf,
        source_id=source_id,
        expected_version=payload.expected_version,
        actor_id=principal.id,
        trace_id=request.state.trace_id,
    )


@router.post("/{source_id}/disable")
def source_disable(
    source_id: str,
    payload: VersionPayload,
    request: Request,
    principal=Depends(auth_admin_reauth),
    sf=Depends(get_session_factory),
):
    return set_source_enabled(
        sf,
        source_id=source_id,
        enabled=False,
        expected_version=payload.expected_version,
        actor_id=principal.id,
        trace_id=request.state.trace_id,
    )


@router.post("/{source_id}/enable")
def source_enable(
    source_id: str,
    payload: VersionPayload,
    request: Request,
    principal=Depends(auth_admin_reauth),
    sf=Depends(get_session_factory),
):
    return set_source_enabled(
        sf,
        source_id=source_id,
        enabled=True,
        expected_version=payload.expected_version,
        actor_id=principal.id,
        trace_id=request.state.trace_id,
    )


@router.post("/{source_id}/webhook-secret", response_model=SourceWebhookSecret)
def source_rotate_webhook_secret(
    source_id: str,
    payload: VersionPayload,
    request: Request,
    principal=Depends(auth_admin_reauth),
    settings=Depends(get_settings),
    sf=Depends(get_session_factory),
):
    consume_limit(sf, settings.protection_key, "sources-webhook", principal.id, 30, 300)
    return rotate_source_webhook_secret(
        sf,
        settings.protection_key,
        source_id=source_id,
        expected_version=payload.expected_version,
        actor_id=principal.id,
        trace_id=request.state.trace_id,
    )


@router.post("/{source_id}/webhook-secret/clear", response_model=SourceView)
def source_clear_webhook_secret(
    source_id: str,
    payload: VersionPayload,
    request: Request,
    principal=Depends(auth_admin_reauth),
    settings=Depends(get_settings),
    sf=Depends(get_session_factory),
):
    consume_limit(sf, settings.protection_key, "sources-webhook", principal.id, 30, 300)
    return clear_source_webhook_secret(
        sf,
        source_id=source_id,
        expected_version=payload.expected_version,
        actor_id=principal.id,
        trace_id=request.state.trace_id,
    )


@router.put("/{source_id}/connector", response_model=SourceView)
def source_update_connector(
    source_id: str,
    payload: SourceConnectorInput,
    request: Request,
    principal=Depends(auth_admin_reauth),
    settings=Depends(get_settings),
    sf=Depends(get_session_factory),
):
    consume_limit(sf, settings.protection_key, "sources-connector", principal.id, 30, 300)
    return update_source_connector(
        sf,
        settings.protection_key,
        source_id=source_id,
        expected_version=payload.expected_version,
        connector_type=payload.connector_type,
        field_mapping=(
            payload.field_mapping.model_dump(exclude_none=True) if payload.field_mapping else None
        ),
        actor_id=principal.id,
        trace_id=request.state.trace_id,
    )

"""Administrator-only destination API."""

from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from ...core.contracts import DestinationPingResult, DestinationView, Page
from ...core.dependencies import (
    auth_admin,
    auth_admin_reauth,
    get_session_factory,
    get_settings,
)
from ...core.limits import consume_limit
from .models import Destination
from .service import (
    configure_destination_security,
    create_destination,
    evaluate_destination_readiness,
    list_destinations,
    ping_destination,
    record_receiver_proof,
    set_destination_enabled,
    update_destination_connector,
)


def _attach_readiness(sf, view: dict, settings) -> dict:
    dest_id = view.get("id")
    if dest_id:
        with sf() as db:
            dest = db.get(Destination, dest_id)
            if dest is not None:
                ready, reasons = evaluate_destination_readiness(dest, settings)
                view["ready"] = ready
                view["blocking_reasons"] = reasons
    return view


router = APIRouter(prefix="/api/v1/destinations", dependencies=[Depends(auth_admin)])


class ConnectorConfigInput(BaseModel):
    model_config = ConfigDict(extra="forbid")


class DestinationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=80)
    url: str | None = Field(default=None, max_length=2048)
    secret_ref: str | None = Field(default=None, max_length=80)
    signing_secret: str | None = Field(default=None, max_length=512)
    host_approved: bool = False
    connector_type: Literal["webhook"] = "webhook"
    connector_config: ConnectorConfigInput | None = None
    payload_policy: Literal["metadata_only", "approved_details"] = "metadata_only"
    shared_fields: dict[str, bool] = Field(default_factory=dict)
    sharing_basis: str | None = Field(default=None, min_length=8, max_length=200)


class DestinationConnectorInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=0)
    connector_type: Literal["webhook"] = "webhook"
    url: str | None = Field(default=None, max_length=2048)
    connector_config: ConnectorConfigInput | None = None


class DestinationSecurityInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=0)
    secret_ref: str | None = Field(default=None, max_length=80)
    signing_secret: str | None = Field(default=None, max_length=512)
    clear_signing_secret: bool = False
    host_approved: bool = False


class VersionPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=0)


class ReceiverProofPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=0)
    supported: bool
    proof_ref: str = Field(min_length=1, max_length=200)
    dedupe_retention_seconds: int = Field(default=604800, ge=604800)
    expires_at: str | None = None


@router.get("", response_model=Page[DestinationView])
def destinations(settings=Depends(get_settings), sf=Depends(get_session_factory)):
    return list_destinations(sf, settings=settings)


@router.post("", status_code=201, response_model=DestinationView)
def create(
    payload: DestinationInput,
    request: Request,
    principal=Depends(auth_admin_reauth),
    settings=Depends(get_settings),
    sf=Depends(get_session_factory),
):
    return _attach_readiness(
        sf,
        create_destination(
            sf,
            payload.name,
            payload.url,
            principal.id,
            request.state.trace_id,
            payload.secret_ref,
            payload.payload_policy,
            payload.shared_fields,
            payload.sharing_basis,
            signing_secret=payload.signing_secret,
            host_approved=payload.host_approved,
            protection_key=settings.protection_key,
            connector_type=payload.connector_type,
            connector_config=(
                payload.connector_config.model_dump(exclude_none=True)
                if payload.connector_config
                else None
            ),
        ),
        settings,
    )


@router.post("/{destination_id}/disable")
def disable(
    destination_id: str,
    payload: VersionPayload,
    request: Request,
    principal=Depends(auth_admin_reauth),
    settings=Depends(get_settings),
    sf=Depends(get_session_factory),
):
    return _attach_readiness(
        sf,
        set_destination_enabled(
            sf,
            destination_id,
            False,
            principal.id,
            request.state.trace_id,
            payload.expected_version,
        ),
        settings,
    )


@router.post("/{destination_id}/enable")
def enable(
    destination_id: str,
    payload: VersionPayload,
    request: Request,
    principal=Depends(auth_admin_reauth),
    settings=Depends(get_settings),
    sf=Depends(get_session_factory),
):
    return _attach_readiness(
        sf,
        set_destination_enabled(
            sf, destination_id, True, principal.id, request.state.trace_id, payload.expected_version
        ),
        settings,
    )


@router.post("/{destination_id}/receiver-proof")
def receiver_proof(
    destination_id: str,
    payload: ReceiverProofPayload,
    request: Request,
    principal=Depends(auth_admin_reauth),
    settings=Depends(get_settings),
    sf=Depends(get_session_factory),
):
    return _attach_readiness(
        sf,
        record_receiver_proof(
            sf,
            destination_id=destination_id,
            expected_version=payload.expected_version,
            supported=payload.supported,
            proof_ref=payload.proof_ref,
            dedupe_retention_seconds=payload.dedupe_retention_seconds,
            actor_id=principal.id,
            trace_id=request.state.trace_id,
        ),
        settings,
    )


@router.put("/{destination_id}/security", response_model=DestinationView)
def update_security(
    destination_id: str,
    payload: DestinationSecurityInput,
    request: Request,
    principal=Depends(auth_admin_reauth),
    settings=Depends(get_settings),
    sf=Depends(get_session_factory),
):
    consume_limit(sf, settings.protection_key, "destinations-security", principal.id, 30, 300)
    return _attach_readiness(
        sf,
        configure_destination_security(
            sf,
            settings.protection_key,
            destination_id=destination_id,
            expected_version=payload.expected_version,
            secret_ref=payload.secret_ref,
            signing_secret=payload.signing_secret,
            clear_signing_secret=payload.clear_signing_secret,
            host_approved=payload.host_approved,
            actor_id=principal.id,
            trace_id=request.state.trace_id,
        ),
        settings,
    )


@router.put("/{destination_id}/connector", response_model=DestinationView)
def update_connector(
    destination_id: str,
    payload: DestinationConnectorInput,
    request: Request,
    principal=Depends(auth_admin_reauth),
    settings=Depends(get_settings),
    sf=Depends(get_session_factory),
):
    consume_limit(sf, settings.protection_key, "destinations-connector", principal.id, 30, 300)
    return _attach_readiness(
        sf,
        update_destination_connector(
            sf,
            settings.protection_key,
            destination_id=destination_id,
            expected_version=payload.expected_version,
            connector_type=payload.connector_type,
            url=payload.url,
            connector_config=(
                payload.connector_config.model_dump(exclude_none=True)
                if payload.connector_config
                else None
            ),
            actor_id=principal.id,
            trace_id=request.state.trace_id,
        ),
        settings,
    )


@router.post("/{destination_id}/ping", response_model=DestinationPingResult)
def ping(
    destination_id: str,
    request: Request,
    principal=Depends(auth_admin_reauth),
    settings=Depends(get_settings),
    sf=Depends(get_session_factory),
):
    consume_limit(sf, settings.protection_key, "destinations-ping", principal.id, 15, 300)
    return ping_destination(
        sf,
        settings,
        destination_id=destination_id,
        actor_id=principal.id,
        trace_id=request.state.trace_id,
    )

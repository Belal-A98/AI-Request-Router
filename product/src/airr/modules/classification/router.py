"""Administrator-only runtime AI BYOK configuration and routing category endpoints."""

from typing import Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from ...core.contracts import (
    AIConfigView,
    AIConnectionTestResult,
    CategoryView,
    Page,
)
from ...core.dependencies import (
    auth_admin,
    auth_admin_reauth,
    auth_reviewer,
    get_session_factory,
    get_settings,
)
from ...core.limits import consume_limit
from .category_service import create_category, list_categories_view, update_category
from .config_service import get_ai_config_view, save_ai_config, test_ai_connection

router = APIRouter()


class AIConfigUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=0)
    classifier_mode: Literal["rules", "llm", "hybrid"]
    base_url: str = Field(min_length=8, max_length=500)
    model: str = Field(min_length=1, max_length=120)
    allow_private_endpoint: bool = False
    api_key: str | None = Field(default=None, max_length=512)
    clear_api_key: bool = False
    daily_budget_microunits: int = Field(ge=0, le=2_000_000_000)
    reservation_microunits: int = Field(ge=0, le=100_000_000)
    input_cost_microunits: int = Field(ge=0, le=1_000_000)
    output_cost_microunits: int = Field(ge=0, le=1_000_000)
    price_reference: str = Field(default="", max_length=120)
    operator_consent: bool = False


class AIConnectionTestInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    base_url: str | None = Field(default=None, max_length=500)
    model: str | None = Field(default=None, max_length=120)
    api_key: str | None = Field(default=None, max_length=512)
    allow_private_endpoint: bool | None = None


class CategoryCreateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,49}$")
    name_en: str = Field(min_length=1, max_length=80)
    name_ar: str = Field(min_length=1, max_length=80)
    keywords: list[str] = Field(default_factory=list, max_length=50)
    prompt_instruction: str = Field(default="", max_length=400)
    default_priority: Literal["low", "normal", "high"] = "normal"
    default_destination_id: str | None = Field(default=None, max_length=36)
    enabled: bool = True
    display_order: int = Field(default=100, ge=0, le=10000)


class CategoryUpdateInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)
    name_en: str = Field(min_length=1, max_length=80)
    name_ar: str = Field(min_length=1, max_length=80)
    keywords: list[str] = Field(default_factory=list, max_length=50)
    prompt_instruction: str = Field(default="", max_length=400)
    default_priority: Literal["low", "normal", "high"] = "normal"
    default_destination_id: str | None = Field(default=None, max_length=36)
    enabled: bool = True
    display_order: int = Field(default=100, ge=0, le=10000)


@router.get(
    "/api/v1/system/ai-config", dependencies=[Depends(auth_admin)], response_model=AIConfigView
)
def read_ai_config(
    request: Request,
    settings=Depends(get_settings),
    sf=Depends(get_session_factory),
):
    return get_ai_config_view(sf, settings, trace_id=getattr(request.state, "trace_id", None))


@router.put("/api/v1/system/ai-config", response_model=AIConfigView)
def update_ai_config(
    payload: AIConfigUpdate,
    request: Request,
    principal=Depends(auth_admin_reauth),
    settings=Depends(get_settings),
    sf=Depends(get_session_factory),
):
    consume_limit(sf, settings.protection_key, "ai-config", principal.id, 20, 300)
    return save_ai_config(
        sf,
        settings,
        expected_version=payload.expected_version,
        classifier_mode=payload.classifier_mode,
        base_url=payload.base_url,
        model=payload.model,
        allow_private_endpoint=payload.allow_private_endpoint,
        api_key=payload.api_key,
        clear_api_key=payload.clear_api_key,
        daily_budget_microunits=payload.daily_budget_microunits,
        reservation_microunits=payload.reservation_microunits,
        input_cost_microunits=payload.input_cost_microunits,
        output_cost_microunits=payload.output_cost_microunits,
        price_reference=payload.price_reference,
        operator_consent=payload.operator_consent,
        actor_id=principal.id,
        trace_id=getattr(request.state, "trace_id", None),
    )


@router.post("/api/v1/system/ai-config/test", response_model=AIConnectionTestResult)
def probe_ai_connection(
    payload: AIConnectionTestInput,
    request: Request,
    principal=Depends(auth_admin_reauth),
    settings=Depends(get_settings),
    sf=Depends(get_session_factory),
):
    consume_limit(sf, settings.protection_key, "ai-config-test", principal.id, 10, 300)
    return test_ai_connection(
        sf,
        settings,
        base_url=payload.base_url,
        model=payload.model,
        api_key=payload.api_key,
        allow_private_endpoint=payload.allow_private_endpoint,
        actor_id=principal.id,
        trace_id=getattr(request.state, "trace_id", None),
    )


@router.get(
    "/api/v1/categories", dependencies=[Depends(auth_reviewer)], response_model=Page[CategoryView]
)
def list_categories(request: Request, sf=Depends(get_session_factory)):
    return list_categories_view(sf, trace_id=getattr(request.state, "trace_id", None))


@router.post("/api/v1/categories", status_code=201, response_model=CategoryView)
def add_category(
    payload: CategoryCreateInput,
    request: Request,
    principal=Depends(auth_admin_reauth),
    settings=Depends(get_settings),
    sf=Depends(get_session_factory),
):
    consume_limit(sf, settings.protection_key, "categories", principal.id, 30, 300)
    return create_category(
        sf,
        category_id=payload.id,
        name_en=payload.name_en,
        name_ar=payload.name_ar,
        keywords=payload.keywords,
        prompt_instruction=payload.prompt_instruction,
        default_priority=payload.default_priority,
        default_destination_id=payload.default_destination_id,
        enabled=payload.enabled,
        display_order=payload.display_order,
        actor_id=principal.id,
        trace_id=getattr(request.state, "trace_id", None),
    )


@router.put("/api/v1/categories/{category_id}", response_model=CategoryView)
def edit_category(
    category_id: str,
    payload: CategoryUpdateInput,
    request: Request,
    principal=Depends(auth_admin_reauth),
    settings=Depends(get_settings),
    sf=Depends(get_session_factory),
):
    consume_limit(sf, settings.protection_key, "categories", principal.id, 30, 300)
    return update_category(
        sf,
        category_id,
        expected_version=payload.expected_version,
        name_en=payload.name_en,
        name_ar=payload.name_ar,
        keywords=payload.keywords,
        prompt_instruction=payload.prompt_instruction,
        default_priority=payload.default_priority,
        default_destination_id=payload.default_destination_id,
        enabled=payload.enabled,
        display_order=payload.display_order,
        actor_id=principal.id,
        trace_id=getattr(request.state, "trace_id", None),
    )

"""Bounded policy language. User text is never executable policy code."""

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    @field_validator("*")
    @classmethod
    def no_nul(cls, value):
        if isinstance(value, str) and "\x00" in value:
            raise ValueError("NUL characters are not allowed")
        return value


class Match(Strict):
    source_ids: list[str] = Field(default_factory=list, max_length=20)
    categories: list[str] = Field(default_factory=list, max_length=20)
    priorities: list[str] = Field(default_factory=list, max_length=3)
    keywords_any: list[str] = Field(default_factory=list, max_length=30)
    keywords_all: list[str] = Field(default_factory=list, max_length=15)
    keywords_none: list[str] = Field(default_factory=list, max_length=15)
    min_characters: int = Field(default=0, ge=0, le=10200)
    max_characters: int = Field(default=10200, ge=1, le=10200)

    @model_validator(mode="after")
    def bounded(self):
        if self.min_characters > self.max_characters:
            raise ValueError("Character bounds are reversed")
        for key in (
            "source_ids",
            "categories",
            "priorities",
            "keywords_any",
            "keywords_all",
            "keywords_none",
        ):
            values = getattr(self, key)
            if any("\x00" in value or not value.strip() or len(value) > 120 for value in values):
                raise ValueError("Conditions require nonempty values up to 120 characters")
        if not set(self.priorities) <= {"low", "normal", "high"}:
            raise ValueError("Unknown priority")
        return self


class RouteRule(Strict):
    id: str = Field(min_length=1, max_length=80, pattern=r"^[a-zA-Z0-9_-]+$")
    name: str = Field(min_length=1, max_length=120)
    match: Match = Field(default_factory=Match)
    profile_id: str = Field(min_length=1, max_length=36)
    fallback_profile_id: str | None = Field(default=None, max_length=36)

    @model_validator(mode="after")
    def input_only(self):
        if self.match.categories or self.match.priorities:
            raise ValueError("Provider routing runs before category and priority exist")
        if self.profile_id == self.fallback_profile_id:
            raise ValueError("Fallback must be a different profile")
        return self


class ReviewRule(Strict):
    id: str = Field(min_length=1, max_length=80, pattern=r"^[a-zA-Z0-9_-]+$")
    name: str = Field(min_length=1, max_length=120)
    action: str = Field(pattern=r"^(manual|auto_approve)$")
    match: Match = Field(default_factory=Match)
    min_confidence: float = Field(default=0.95, ge=0.5, le=1)
    allowed_modes: list[str] = Field(default_factory=lambda: ["llm"], min_length=1, max_length=2)
    profile_ids: list[str] = Field(default_factory=list, max_length=20)
    destination_id: str | None = Field(default=None, max_length=36)
    destination_revision: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def explicit_auto_scope(self):
        if not set(self.allowed_modes) <= {"llm", "rules"}:
            raise ValueError("Unknown classification mode")
        if self.action == "auto_approve" and (
            not self.match.categories or not self.match.priorities
        ):
            raise ValueError("Automatic approval requires explicit categories and priorities")
        if self.action == "manual" and self.destination_id:
            raise ValueError("Manual review does not dispatch to a destination")
        return self


class PolicyDocument(Strict):
    instructions: str = Field(default="", max_length=4000)
    routing: list[RouteRule] = Field(default_factory=list, max_length=20)
    review: list[ReviewRule] = Field(default_factory=list, max_length=30)

    @model_validator(mode="after")
    def unique_rules(self):
        ids = [rule.id for rule in [*self.routing, *self.review]]
        if len(ids) != len(set(ids)):
            raise ValueError("Policy rule identifiers must be unique")
        return self


class SavePolicy(Strict):
    expected_version: int = Field(ge=0)
    document: PolicyDocument


class ActivatePolicy(Strict):
    expected_version: int = Field(ge=0)


class Sample(Strict):
    source_id: str = Field(default="default", min_length=1, max_length=50)
    subject: str = Field(min_length=1, max_length=200)
    message: str = Field(min_length=1, max_length=10000)
    category: str | None = Field(default=None, max_length=50)
    priority: str | None = Field(default=None, max_length=20)
    confidence: float | None = Field(default=None, ge=0, le=1)
    mode: str = Field(default="llm", pattern=r"^(llm|rules)$")
    profile_id: str | None = Field(default=None, max_length=36)
    fallback: bool = False


class PreviewPolicy(Strict):
    expected_version: int = Field(ge=0)
    sample: Sample
    live: bool = False


class CompilePolicy(Strict):
    instructions: str = Field(min_length=10, max_length=4000)


class ProfileInput(Strict):
    expected_version: int = Field(default=0, ge=0)
    name: str = Field(min_length=1, max_length=80)
    base_url: str = Field(min_length=8, max_length=500)
    model: str = Field(min_length=1, max_length=120)
    capabilities: str = Field(default="", max_length=1500)
    instructions: str = Field(default="", max_length=2000)
    api_key: str | None = Field(default=None, min_length=1, max_length=4096)
    clear_api_key: bool = False
    allow_private_endpoint: bool = False
    enabled: bool = False
    operator_consent: bool = False
    input_cost_microunits: int = Field(default=1, ge=1, le=1000000)
    output_cost_microunits: int = Field(default=1, ge=1, le=1000000)
    price_reference: str = Field(min_length=1, max_length=500)

    @model_validator(mode="after")
    def valid_credentials(self):
        if not self.name.strip() or not self.model.strip() or not self.price_reference.strip():
            raise ValueError("Name, model and accounting reference cannot be blank")
        if self.api_key and any(character in self.api_key for character in ("\r", "\n")):
            raise ValueError("API keys cannot contain line breaks")
        return self


class ProfileView(Strict):
    id: str
    name: str
    base_url: str
    model: str
    capabilities: str
    instructions: str
    api_key_configured: bool
    allow_private_endpoint: bool
    enabled: bool
    operator_consent: bool
    input_cost_microunits: int
    output_cost_microunits: int
    price_reference: str
    version: int


class ProfilesView(Strict):
    items: list[ProfileView]


class RevisionView(Strict):
    id: str
    created_at: str
    document: PolicyDocument


class PolicyView(Strict):
    version: int
    draft: PolicyDocument
    active_revision_id: str | None
    active: PolicyDocument | None
    history: list[RevisionView]


class ReviewDecisionView(Strict):
    action: str
    reason: str
    rule_id: str | None
    destination_id: str | None = None
    destination_revision: int | None = None


class PreviewView(Strict):
    version: int
    routing: RouteRule | None
    review: ReviewDecisionView
    notice: str
    classification: Sample | None = None


class ProfileProbeView(Strict):
    ok: bool
    category: str | None
    priority: str | None
    confidence: float | None
    note: str


class CompileView(Strict):
    document: PolicyDocument
    warnings: list[str]

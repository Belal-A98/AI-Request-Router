"""Versioned reviewer decision input contracts."""

import re

from pydantic import BaseModel, ConfigDict, Field, field_validator

_CATEGORY_SLUG = re.compile(r"^[a-z][a-z0-9_-]{0,49}\Z")


class Approval(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)
    category: str
    priority: str
    destination_id: str | None = Field(default=None, max_length=36)
    destination_revision: int | None = Field(default=None, ge=1)

    @field_validator("category")
    @classmethod
    def allowed_category(cls, value):
        if not isinstance(value, str) or not _CATEGORY_SLUG.fullmatch(value):
            raise ValueError("Unsupported category")
        return value

    @field_validator("priority")
    @classmethod
    def allowed_priority(cls, value):
        if value not in {"low", "normal", "high"}:
            raise ValueError("Unsupported priority")
        return value


class Rejection(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_version: int = Field(ge=1)
    reason: str = Field(min_length=3, max_length=255)

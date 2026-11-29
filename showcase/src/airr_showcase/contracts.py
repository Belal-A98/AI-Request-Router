"""Bounded input contracts shared by HTTP handlers and workflow tests."""

import unicodedata
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Category = Literal["billing", "support", "sales", "other"]
Priority = Literal["low", "normal", "high"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    @field_validator("*", mode="before")
    @classmethod
    def normalize(cls, value):
        if isinstance(value, str):
            if "\x00" in value:
                raise ValueError("NUL characters are not allowed")
            return unicodedata.normalize("NFKC", value).strip()
        return value


class Intake(Input):
    external_id: str = Field(min_length=1, max_length=100)
    subject: str = Field(min_length=1, max_length=200)
    message: str = Field(min_length=1, max_length=6000)


class Decision(Input):
    expected_version: int = Field(ge=0)
    action: Literal["approve", "reject"]
    category: Category
    priority: Priority
    reason: str = Field(min_length=3, max_length=500)


class Policy(Input):
    categories: list[Category] = Field(
        default_factory=lambda: ["billing"], min_length=1, max_length=4
    )
    priorities: list[Priority] = Field(
        default_factory=lambda: ["normal"], min_length=1, max_length=3
    )
    minimum_score: float = Field(default=0.95, ge=0.8, le=1)
    manual_keywords: list[str] = Field(
        default_factory=lambda: ["refund", "chargeback", "security"], min_length=1, max_length=15
    )

    @field_validator("manual_keywords")
    @classmethod
    def bounded_keywords(cls, values):
        result = [unicodedata.normalize("NFKC", value).strip().casefold() for value in values]
        if any(not value or len(value) > 80 or "\x00" in value for value in result):
            raise ValueError("Review phrases must contain 1–80 characters")
        return list(dict.fromkeys(result))


class SavePolicy(Input):
    expected_version: int = Field(ge=0)
    document: Policy


class Version(Input):
    expected_version: int = Field(ge=0)


class Sample(Input):
    subject: str = Field(min_length=1, max_length=200)
    message: str = Field(min_length=1, max_length=6000)

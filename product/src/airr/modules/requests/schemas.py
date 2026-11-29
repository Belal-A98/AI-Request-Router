"""Request intake contract (shared by API and signed webhook)."""

import unicodedata

from pydantic import BaseModel, ConfigDict, Field, field_validator


class Intake(BaseModel):
    model_config = ConfigDict(extra="forbid")
    external_id: str = Field(min_length=1, max_length=120)
    subject: str = Field(min_length=1, max_length=200)
    message: str = Field(min_length=1, max_length=10000)

    @field_validator("external_id", "subject", "message", mode="before")
    @classmethod
    def trimmed(cls, value):
        if not isinstance(value, str) or "\x00" in value:
            raise ValueError("Expected text without NUL characters")
        cleaned = unicodedata.normalize("NFC", value).strip()
        if not cleaned:
            raise ValueError("May not be blank")
        return cleaned

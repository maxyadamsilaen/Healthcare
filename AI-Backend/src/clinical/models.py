from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class ClinicalNoteIn(StrictModel):
    id: str = Field(min_length=1, max_length=128)
    language: Literal["de", "de-DE", "de-AT", "de-CH"]
    text: str = Field(min_length=1, max_length=20_000)

    @field_validator("id", "text")
    @classmethod
    def not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("blank value")
        return value


def filled(value):
    if value is not None and (not value.strip() or "\x00" in value):
        raise ValueError("invalid string")
    return value


class Medication(StrictModel):
    name: str
    dose: str | None
    status: Literal["active", "stopped", "prescribed", "uncertain"]

    _validate = field_validator("name", "dose")(filled)


class ClinicalNoteResult(StrictModel):
    symptoms: list[str]
    medications: list[Medication]
    allergies_or_warnings: list[str]
    follow_up_actions: list[str]
    uncertainty_flags: list[str]

    @field_validator(
        "symptoms", "allergies_or_warnings", "follow_up_actions", "uncertainty_flags"
    )
    @classmethod
    def check_items(cls, items):
        for item in items:
            filled(item)
        return items

"""One schema for the prompt and the Python validator."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Note(StrictModel):
    id: Text
    language: Literal["de"]
    text: Text


class Medication(StrictModel):
    name: Text
    dose: Text | None
    status: Literal["active", "stopped", "prescribed", "uncertain"]


class Result(StrictModel):
    symptoms: list[Text]
    medications: list[Medication]
    allergies_or_warnings: list[Text]
    follow_up_actions: list[Text]
    uncertainty_flags: list[Text]


"""T2: Conference and reviewer assignment models."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    AwareDatetime,
    model_validator,
)


NonEmptyText = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=250
    )
]

PositiveId = Annotated[int, Field(gt=0)]


class T2Model(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        str_strip_whitespace=True
    )


# Conference creation
class CriterionCreate(T2Model):
    name: NonEmptyText
    min_score: int = Field(default=1, ge=-32768, le=32767)
    max_score: int = Field(default=5, ge=-32768, le=32767)

    @model_validator(mode="after")
    def validate_score_range(self):
        if self.min_score >= self.max_score:
            raise ValueError(
                "min_score must be less than max_score"
            )

        return self


class ConferenceCreate(T2Model):
    name: NonEmptyText
    year: int = Field(gt=0, le=9999)

    tracks: list[NonEmptyText] = Field(
        min_length=1,
        max_length=100
    )

    criteria: list[CriterionCreate] = Field(
        min_length=1,
        max_length=100
    )

    @model_validator(mode="after")
    def validate_unique_names(self):
        track_names = [
            name.casefold()
            for name in self.tracks
        ]

        if len(track_names) != len(set(track_names)):
            raise ValueError("Duplicate track names")

        criterion_names = [
            criterion.name.casefold()
            for criterion in self.criteria
        ]

        if len(criterion_names) != len(set(criterion_names)):
            raise ValueError("Duplicate criterion names")

        return self


# Conference policy
class PolicyUpdate(T2Model):
    grace_minutes: int | None = Field(
        default=None,
        ge=0,
        le=2147483647
    )

    max_pdf_mb: int | None = Field(
        default=None,
        gt=0,
        le=2147483647
    )

    k: int = Field(gt=0)
    l: int = Field(gt=0)
    n: int = Field(ge=0)

    max_revision_rounds: int = Field(
        default=1,
        ge=0,
        le=1
    )


# Deadline management
class DeadlineUpdate(T2Model):
    deadline_type: Literal[
        "SUBMISSION",
        "REVIEW",
        "REVISION",
        "CAMERA_READY"
    ]
    due_at: AwareDatetime


# Reviewer or co-chair invitation
class InvitationCreate(T2Model):
    person_id: PositiveId

    role: Literal[
        "CHAIR",
        "REVIEWER"
    ] = "REVIEWER"

    valid_hours: int = Field(
        default=72,
        ge=1,
        le=720
    )


class InvitationResponse(T2Model):
    conference_id: PositiveId

    token: str = Field(
        min_length=1,
        max_length=256
    )

    accept: bool


# Reviewer assignment
class AssignmentCreate(T2Model):
    reviewer_id: PositiveId

    round: int = Field(
        default=1,
        ge=1,
        le=2
    )

    is_additional: bool = False

    reason: str | None = Field(
        default=None,
        max_length=2000
    )

    @model_validator(mode="after")
    def validate_reason(self):
        if self.is_additional:
            if not self.reason or not self.reason.strip():
                raise ValueError(
                    "Additional assignments require a reason"
                )

        return self


# Response models
class ConferenceCreated(T2Model):
    conference_id: PositiveId


class AssignmentCreated(T2Model):
    assignment_id: PositiveId


class HistoryCreated(T2Model):
    valid_from: datetime


class EmailInvitationCreate(T2Model):
    full_name: str = Field(min_length=1, max_length=200)
    email: str = Field(min_length=3, max_length=254)
    role: Literal["CHAIR", "REVIEWER"] = "REVIEWER"
    valid_hours: int = Field(default=72, ge=1, le=720)


class InvitationActivate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    conference_id: PositiveId
    email: str = Field(min_length=3, max_length=254)
    token: str = Field(min_length=1, max_length=256)
    password: str = Field(min_length=8, max_length=72)
    accept: bool = True

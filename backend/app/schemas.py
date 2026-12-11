"""Pydantic request/response schemas for the ИШЕНИМ API.

Keep these field names compatible with the existing web site, Telegram bot,
admin panel, department portal, and SQLAlchemy models.
"""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


# Keep older values accepted so previously created drafts/integrations do not
# fail validation when a client still submits one of the earlier categories.
Category = Literal[
    "corruption",
    "crime",
    "abuse",
    "cybercrime",
    "cyberstalking",
    "bullying",
    "domestic_violence",
    "fraud",
    "theft",
    "drug_crime",
    "rape",
    "robbery",
    "extortion",
    "murder",
    "other",
]

ReportStatusValue = Literal[
    "new",
    "review",
    "referred",
    "need_info",
    "closed",
]

ApplicantUpdateType = Literal["progress", "final"]
ApplicantMessageSender = Literal["applicant", "staff"]


class ReportCreate(BaseModel):
    """Public report submission from the website or Telegram bot."""

    language: Literal["ru", "ky"] = "ru"
    category: Category
    region: str | None = Field(default=None, max_length=100)
    district: str | None = Field(default=None, max_length=100)
    description: str = Field(min_length=30, max_length=10000)


class ReportCreated(BaseModel):
    public_code: str
    status: str
    message: str
    upload_token: str


class StatusUpdate(BaseModel):
    status: ReportStatusValue


class StaffCreate(BaseModel):
    full_name: str = Field(min_length=3, max_length=160)
    position: str = Field(min_length=2, max_length=120)
    department: str | None = Field(default=None, max_length=160)


class AssignmentUpdate(BaseModel):
    staff_id: str | None = None


class NoteCreate(BaseModel):
    author: str = Field(min_length=2, max_length=160)
    body: str = Field(min_length=1, max_length=5000)


class ApplicantUpdateCreate(BaseModel):
    """Progress notice or final response intended for the applicant."""

    update_type: ApplicantUpdateType = "progress"
    message: str = Field(min_length=3, max_length=5000)


class ApplicantUpdatePublish(BaseModel):
    """Publish or unpublish an existing applicant-facing update."""

    is_published: bool


class ApplicantUpdateResponse(BaseModel):
    """Safe public update; internal author details are deliberately omitted."""

    id: str
    update_type: ApplicantUpdateType
    message: str
    created_at: datetime


class ApplicantStatusResponse(BaseModel):
    """Only data intended to be visible to the applicant."""

    public_code: str
    status: ReportStatusValue
    created_at: datetime
    updated_at: datetime
    updates: list[ApplicantUpdateResponse] = Field(default_factory=list)
    final_response: str | None = None
    final_response_at: datetime | None = None
    department: str | None = None


class ApplicantMessageCreate(BaseModel):
    """Message body; sender identity and report are always resolved server-side."""

    message: str = Field(min_length=2, max_length=5000)


class ApplicantMessageResponse(BaseModel):
    id: str
    sender_type: ApplicantMessageSender
    message: str
    created_at: datetime


class ApplicantConversationResponse(BaseModel):
    public_code: str
    messages: list[ApplicantMessageResponse] = Field(default_factory=list)

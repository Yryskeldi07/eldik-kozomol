from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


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


class ReportCreate(BaseModel):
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


# Публичное обновление для заявителя.
# author намеренно не передаётся в публичной схеме, чтобы не раскрывать
# персональные данные сотрудника.
class ApplicantUpdateCreate(BaseModel):
    update_type: ApplicantUpdateType = "progress"
    message: str = Field(min_length=3, max_length=5000)


class ApplicantUpdatePublish(BaseModel):
    is_published: bool


class ApplicantUpdateResponse(BaseModel):
    id: str
    update_type: ApplicantUpdateType
    message: str
    created_at: datetime


class ApplicantStatusResponse(BaseModel):
    public_code: str
    status: ReportStatusValue
    created_at: datetime
    updated_at: datetime
    updates: list[ApplicantUpdateResponse] = Field(default_factory=list)
    final_response: str | None = None
    final_response_at: datetime | None = None
    department: str | None = None

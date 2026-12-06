from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, ConfigDict


# Категории сохранены из исходного файла пользователя.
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


# Публичное обновление для заявителя. Имя сотрудника в публичную схему не включается.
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


# Сообщение в двусторонней переписке. Отправителя и report_id определяет сервер,
# поэтому клиент не может подменить роль отправителя или привязать сообщение к другому делу.
class ApplicantMessageCreate(BaseModel):
    message: str = Field(min_length=2, max_length=5000)


class ApplicantMessageResponse(BaseModel):
    id: str
    sender_type: Literal["applicant", "staff"]
    message: str
    created_at: datetime


class ApplicantConversationResponse(BaseModel):
    public_code: str
    messages: list[ApplicantMessageResponse] = Field(default_factory=list)


# Запрещаем случайно принимать дополнительные поля в критичных входных схемах.
# При этом не меняем существующие имена полей, чтобы сохранить совместимость API.
for _schema in (
    ReportCreate,
    StatusUpdate,
    StaffCreate,
    AssignmentUpdate,
    NoteCreate,
    ApplicantUpdateCreate,
    ApplicantUpdatePublish,
    ApplicantMessageCreate,
):
    _schema.model_config = ConfigDict(extra="forbid")

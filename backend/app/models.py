import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    DateTime,
    Enum,
    String,
    Text,
    ForeignKey,
    Boolean,
    Integer,
    Index,
    CheckConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


class Status(str, enum.Enum):
    new = 'new'
    review = 'review'
    referred = 'referred'
    need_info = 'need_info'
    closed = 'closed'


class Report(Base):
    __tablename__ = 'reports'

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    public_code: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    language: Mapped[str] = mapped_column(String(2), default='ru')
    category: Mapped[str] = mapped_column(String(40), index=True)
    region: Mapped[str | None] = mapped_column(String(100), nullable=True)
    district: Mapped[str | None] = mapped_column(String(100), nullable=True)
    description: Mapped[str] = mapped_column(Text)
    status: Mapped[Status] = mapped_column(Enum(Status), default=Status.new, index=True)
    assigned_staff_id: Mapped[str | None] = mapped_column(String(36), ForeignKey('staff.id'), nullable=True)
    priority: Mapped[str] = mapped_column(String(20), default='normal', index=True)
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)


class Staff(Base):
    __tablename__ = 'staff'

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    full_name: Mapped[str] = mapped_column(String(160), nullable=False)
    position: Mapped[str] = mapped_column(String(120), nullable=False)
    department: Mapped[str | None] = mapped_column(String(160), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class AdminUser(Base):
    __tablename__ = 'admin_users'

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    username: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(160), default='')
    password_hash: Mapped[str] = mapped_column(String(300))
    role: Mapped[str] = mapped_column(String(30), default='operator', index=True)
    # Для department_user — точное имя подразделения-получателя, например СОБ или ГУУР МВД КР.
    department_code: Mapped[str | None] = mapped_column(String(160), nullable=True, index=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class AuditEvent(Base):
    __tablename__ = 'audit_events'

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    report_id: Mapped[str] = mapped_column(String(36), ForeignKey('reports.id', ondelete='CASCADE'), index=True)
    actor: Mapped[str] = mapped_column(String(160), default='Администратор')
    action: Mapped[str] = mapped_column(String(80))
    details: Mapped[str] = mapped_column(Text, default='')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class InternalNote(Base):
    __tablename__ = 'internal_notes'

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    report_id: Mapped[str] = mapped_column(String(36), ForeignKey('reports.id', ondelete='CASCADE'), index=True)
    author: Mapped[str] = mapped_column(String(160), default='Администратор')
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class ApplicantUpdate(Base):
    """Публичное обновление по обращению, доступное заявителю по номеру EK."""

    __tablename__ = 'applicant_updates'
    __table_args__ = (
        CheckConstraint("update_type IN ('progress', 'final')", name='ck_applicant_updates_type'),
        Index('ix_applicant_updates_report_created', 'report_id', 'created_at'),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    report_id: Mapped[str] = mapped_column(
        String(36), ForeignKey('reports.id', ondelete='CASCADE'), nullable=False, index=True
    )
    update_type: Mapped[str] = mapped_column(String(20), nullable=False, default='progress')
    message: Mapped[str] = mapped_column(Text, nullable=False)
    # Имя сотрудника хранится для внутреннего аудита, но не должно публиковаться API заявителя.
    author: Mapped[str] = mapped_column(String(160), nullable=False, default='Администратор')
    is_published: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class Attachment(Base):
    __tablename__ = 'attachments'

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    report_id: Mapped[str] = mapped_column(String(36), ForeignKey('reports.id', ondelete='CASCADE'), index=True)
    original_name: Mapped[str] = mapped_column(String(255))
    stored_name: Mapped[str] = mapped_column(String(255), unique=True)
    content_type: Mapped[str] = mapped_column(String(120), default='application/octet-stream')
    size: Mapped[int] = mapped_column(Integer)
    uploaded_by: Mapped[str] = mapped_column(String(160))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)


class InteragencyTransfer(Base):
    __tablename__ = 'interagency_transfers'

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    report_id: Mapped[str] = mapped_column(String(36), ForeignKey('reports.id', ondelete='CASCADE'), index=True)
    recipient_department: Mapped[str] = mapped_column(String(160), nullable=False)
    recipient_person: Mapped[str] = mapped_column(String(160), default='')
    # Сохраняем ID выбранного сотрудника, а не только его отображаемое имя.
    recipient_staff_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey('staff.id', ondelete='SET NULL'), nullable=True
    )
    # Внутреннее подразделение/отдел получателя из формы передачи.
    receiving_unit: Mapped[str] = mapped_column(String(160), nullable=False, default='')
    transfer_type: Mapped[str] = mapped_column(String(30), default='review')
    legal_basis: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    priority: Mapped[str] = mapped_column(String(20), default='normal')
    deadline: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(30), default='pending', index=True)
    created_by: Mapped[str] = mapped_column(String(160), nullable=False)
    last_comment: Mapped[str] = mapped_column(Text, default='')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, onupdate=utc_now)


class ApplicantMessage(Base):
    """Двусторонняя переписка заявителя и уполномоченных сотрудников."""
    __tablename__ = 'applicant_messages'
    __table_args__ = (Index('ix_applicant_messages_report_created', 'report_id', 'created_at'),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    report_id: Mapped[str] = mapped_column(String(36), ForeignKey('reports.id', ondelete='CASCADE'), nullable=False, index=True)
    sender_type: Mapped[str] = mapped_column(String(20), nullable=False)  # applicant / staff
    body: Mapped[str] = mapped_column(Text, nullable=False)
    author: Mapped[str] = mapped_column(String(160), nullable=False, default='Заявитель')
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    read_by_staff_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    read_by_applicant_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

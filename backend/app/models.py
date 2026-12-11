"""SQLAlchemy models for the ИШЕНИМ case-management system.

This revision keeps the existing table names and column names compatible with
main.py, the public site, the Telegram bot, and the department workspaces.
Indexes are added for the common department, status, deadline, and case-history
queries. No existing records are deleted or renamed.
"""

import enum
import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base


def utc_now() -> datetime:
    """Return a timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


class Status(str, enum.Enum):
    new = "new"
    review = "review"
    referred = "referred"
    need_info = "need_info"
    closed = "closed"


class Report(Base):
    __tablename__ = "reports"
    __table_args__ = (
        # Dashboard and registry queries normally exclude archived reports,
        # then filter by status and sort by date.
        Index(
            "ix_reports_status_archived_created",
            "status",
            "archived_at",
            "created_at",
        ),
        Index("ix_reports_assigned_staff_status", "assigned_staff_id", "status"),
        Index("ix_reports_priority_due", "priority", "due_at"),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    public_code: Mapped[str] = mapped_column(String(20), unique=True, index=True)
    language: Mapped[str] = mapped_column(String(2), default="ru")
    category: Mapped[str] = mapped_column(String(40), index=True)
    region: Mapped[str | None] = mapped_column(String(100), nullable=True)
    district: Mapped[str | None] = mapped_column(String(100), nullable=True)
    description: Mapped[str] = mapped_column(Text)
    status: Mapped[Status] = mapped_column(
        Enum(Status), default=Status.new, index=True
    )
    assigned_staff_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("staff.id"), nullable=True
    )
    priority: Mapped[str] = mapped_column(String(20), default="normal", index=True)
    due_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )
    archived_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )


class Staff(Base):
    __tablename__ = "staff"
    __table_args__ = (
        Index("ix_staff_department_active_name", "department", "active", "full_name"),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    full_name: Mapped[str] = mapped_column(String(160), nullable=False)
    position: Mapped[str] = mapped_column(String(120), nullable=False)
    # For department employees, use the exact code ГУУР or СВР.
    department: Mapped[str | None] = mapped_column(String(160), nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )


class AdminUser(Base):
    __tablename__ = "admin_users"
    __table_args__ = (
        Index("ix_admin_users_department_role_active", "department_code", "role", "active"),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    username: Mapped[str] = mapped_column(String(80), unique=True, index=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    full_name: Mapped[str] = mapped_column(String(160), default="")
    password_hash: Mapped[str] = mapped_column(String(300))
    role: Mapped[str] = mapped_column(String(30), default="operator", index=True)
    # department_user accounts are limited in backend to ГУУР or СВР.
    department_code: Mapped[str | None] = mapped_column(
        String(160), nullable=True, index=True
    )
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )
    last_login_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (
        Index("ix_audit_events_report_created", "report_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    report_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("reports.id", ondelete="CASCADE"), index=True
    )
    actor: Mapped[str] = mapped_column(String(160), default="Администратор")
    action: Mapped[str] = mapped_column(String(80))
    details: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )


class InternalNote(Base):
    __tablename__ = "internal_notes"
    __table_args__ = (
        Index("ix_internal_notes_report_created", "report_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    report_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("reports.id", ondelete="CASCADE"), index=True
    )
    author: Mapped[str] = mapped_column(String(160), default="Администратор")
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )


class ApplicantUpdate(Base):
    """Applicant-facing progress or final update; never expose author publicly."""

    __tablename__ = "applicant_updates"
    __table_args__ = (
        CheckConstraint(
            "update_type IN ('progress', 'final')",
            name="ck_applicant_updates_type",
        ),
        Index("ix_applicant_updates_report_created", "report_id", "created_at"),
        Index(
            "ix_applicant_updates_report_published_created",
            "report_id",
            "is_published",
            "created_at",
        ),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    report_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("reports.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    update_type: Mapped[str] = mapped_column(
        String(20), nullable=False, default="progress"
    )
    message: Mapped[str] = mapped_column(Text, nullable=False)
    # Kept for internal audit; public API does not return this field.
    author: Mapped[str] = mapped_column(
        String(160), nullable=False, default="Администратор"
    )
    is_published: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )


class Attachment(Base):
    __tablename__ = "attachments"
    __table_args__ = (
        Index("ix_attachments_report_created", "report_id", "created_at"),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    report_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("reports.id", ondelete="CASCADE"), index=True
    )
    original_name: Mapped[str] = mapped_column(String(255))
    stored_name: Mapped[str] = mapped_column(String(255), unique=True)
    content_type: Mapped[str] = mapped_column(
        String(120), default="application/octet-stream"
    )
    size: Mapped[int] = mapped_column(Integer)
    uploaded_by: Mapped[str] = mapped_column(String(160))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )


class InteragencyTransfer(Base):
    __tablename__ = "interagency_transfers"
    __table_args__ = (
        Index(
            "ix_transfers_department_status_created",
            "recipient_department",
            "status",
            "created_at",
        ),
        Index("ix_transfers_report_created", "report_id", "created_at"),
        Index("ix_transfers_recipient_staff_status", "recipient_staff_id", "status"),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    report_id: Mapped[str] = mapped_column(
        String(36), ForeignKey("reports.id", ondelete="CASCADE"), index=True
    )
    recipient_department: Mapped[str] = mapped_column(String(160), nullable=False)
    recipient_person: Mapped[str] = mapped_column(String(160), default="")
    recipient_staff_id: Mapped[str | None] = mapped_column(
        String(36), ForeignKey("staff.id", ondelete="SET NULL"), nullable=True
    )
    # Optional internal unit inside the recipient department.
    receiving_unit: Mapped[str] = mapped_column(
        String(160), nullable=False, default=""
    )
    transfer_type: Mapped[str] = mapped_column(String(30), default="review")
    legal_basis: Mapped[str] = mapped_column(Text, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    priority: Mapped[str] = mapped_column(String(20), default="normal")
    deadline: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    status: Mapped[str] = mapped_column(String(30), default="pending", index=True)
    created_by: Mapped[str] = mapped_column(String(160), nullable=False)
    last_comment: Mapped[str] = mapped_column(Text, default="")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now
    )


class ApplicantMessage(Base):
    """Two-way conversation linked to a report; sender identity is server-set."""

    __tablename__ = "applicant_messages"
    __table_args__ = (
        CheckConstraint(
            "sender_type IN ('applicant', 'staff')",
            name="ck_applicant_messages_sender_type",
        ),
        Index("ix_applicant_messages_report_created", "report_id", "created_at"),
        Index(
            "ix_applicant_messages_report_sender_staff_read",
            "report_id",
            "sender_type",
            "read_by_staff_at",
        ),
        Index(
            "ix_applicant_messages_report_sender_applicant_read",
            "report_id",
            "sender_type",
            "read_by_applicant_at",
        ),
    )

    id: Mapped[str] = mapped_column(
        String(36), primary_key=True, default=lambda: str(uuid.uuid4())
    )
    report_id: Mapped[str] = mapped_column(
        String(36),
        ForeignKey("reports.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    sender_type: Mapped[str] = mapped_column(String(20), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False)
    author: Mapped[str] = mapped_column(
        String(160), nullable=False, default="Заявитель"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, nullable=False
    )
    read_by_staff_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    read_by_applicant_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )

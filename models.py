from datetime import datetime

from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import (
    CheckConstraint, 
    DateTime, 
    ForeignKey, 
    Index, 
    Integer,
    String, 
    Text, 
    func, 
    text, 
    true
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

db = SQLAlchemy()

class User(db.Model):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(150))
    role: Mapped[str] = mapped_column(
        String(20), 
        default="requester", 
        server_default="requester"
    )

    tickets: Mapped[list["Ticket"]] = relationship(
        back_populates="user", 
        passive_deletes="all"
    )

    __table_args__ = (
        # Match the whitespace recognized by Python's str.split().
        CheckConstraint(
            "name <> '' AND name = btrim(regexp_replace(name, "
            r"U&'[\0009-\000D\001C-\0020\0085\00A0\1680\2000-\200A\2028\2029\202F\205F\3000]+', ' ', 'g'))",
            name="ck_users_name",
        ),
        CheckConstraint("role IN ('requester', 'staff')", name="ck_users_role"),
        Index("uq_users_name_ci", func.lower(name), unique=True),
    )

class Service(db.Model):
    __tablename__ = "services"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    active: Mapped[bool] = mapped_column(default=True, server_default=true())

    tickets: Mapped[list["Ticket"]] = relationship(
        back_populates="service", 
        passive_deletes="all"
    )

    __table_args__ = (
        CheckConstraint("length(trim(name)) > 0", name="ck_services_name"),
    )

class Ticket(db.Model):
    __tablename__ = "tickets"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"), index=True
    )
    service_id: Mapped[int] = mapped_column(
        ForeignKey("services.id", ondelete="RESTRICT")
    )
    file_name: Mapped[str] = mapped_column(String(255))
    stored_name: Mapped[str | None] = mapped_column(String(36), unique=True)
    color_mode: Mapped[str] = mapped_column(String(10))
    copies: Mapped[int] = mapped_column(default=1, server_default="1")
    page_range: Mapped[str | None] = mapped_column(String(150))
    page_count: Mapped[int | None] = mapped_column(Integer)
    paper_type: Mapped[str] = mapped_column(String(50))
    paper_size: Mapped[str] = mapped_column(String(50))
    side_mode: Mapped[str] = mapped_column(String(10), default="single", server_default="single")

    notes: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(
        String(20), default="waiting", server_default="waiting"
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now()
    )
    printing_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ready_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    user: Mapped["User"] = relationship(back_populates="tickets")
    service: Mapped["Service"] = relationship(back_populates="tickets")

    __table_args__ = (
        CheckConstraint("length(trim(file_name)) > 0", name="ck_tickets_file_name"),
        CheckConstraint(r"stored_name ~ '^[0-9a-f]{32}\.pdf$'", name="ck_tickets_stored_name"),
        CheckConstraint("color_mode IN ('Grayscale', 'Colored')", name="ck_tickets_color_mode"),
        CheckConstraint("copies BETWEEN 1 AND 100", name="ck_tickets_copies"),
        CheckConstraint(
            "paper_type IN ('Bond Paper', 'Photo Paper', 'Sticker Paper', 'Vellum Paper', 'Cardstock')",
            name="ck_tickets_paper_type",
        ),
        CheckConstraint("paper_size IN ('Short', 'A4', 'Long')", name="ck_tickets_paper_size"),
        CheckConstraint(
            "page_range IS NULL OR length(trim(page_range)) BETWEEN 1 AND 150",
            name="ck_tickets_page_range",
        ),
        CheckConstraint(
            "page_count IS NULL OR page_count >= 1",
            name="ck_tickets_page_count",
        ),
        CheckConstraint(
            "page_range IS NULL OR page_count IS NOT NULL",
            name="ck_tickets_page_range_has_page_count",
        ),
        CheckConstraint(
            "side_mode IN ('single', 'double')",
            name="ck_tickets_side_mode",
        ),
        CheckConstraint(
            "side_mode = 'single' OR paper_type IN ('Bond Paper', 'Vellum Paper', 'Cardstock')",
            name="ck_tickets_side_mode_paper_compatibility",
        ),
        CheckConstraint("notes IS NULL OR length(notes) <= 300", name="ck_tickets_notes"),
        CheckConstraint(
            "status IN ('waiting', 'printing', 'ready', 'done', 'cancelled')",
            name="ck_tickets_status",
        ),
        CheckConstraint(
            "printing_at IS NULL OR printing_at >= created_at",
            name="ck_tickets_printing_at_after_created",
        ),
        CheckConstraint(
            "ready_at IS NULL OR ready_at >= created_at",
            name="ck_tickets_ready_at_after_created",
        ),
        CheckConstraint(
            "finished_at IS NULL OR finished_at >= created_at",
            name="ck_tickets_finished_at_after_created",
        ),
        Index(
            "ix_tickets_waiting",
            "service_id",
            "created_at",
            postgresql_where=text("status = 'waiting'"),
        ),
        Index("ix_tickets_created_at", "created_at"),
        Index(
            "uq_tickets_one_printing",
            "service_id",
            unique=True,
            postgresql_where=text("status = 'printing'"),
        ),
    )
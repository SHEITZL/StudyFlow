from datetime import datetime
from enum import StrEnum

from sqlalchemy import Boolean, ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base, UtcDateTime, utcnow


class Role(StrEnum):
    ADMIN = "admin"
    SUPERUSER = "superuser"
    USER = "user"


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(200), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(200), default="")
    role: Mapped[str] = mapped_column(String(20), default=Role.USER.value)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Standardgruppe: Vorbelegung bei neuen Studien und Vorfilter von Übersicht und Studienliste
    group_id: Mapped[int | None] = mapped_column(ForeignKey("study_groups.id"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    created_by: Mapped[str] = mapped_column(String(200), default="system")


def normalize_username(name: str) -> str:
    return name.strip().upper()

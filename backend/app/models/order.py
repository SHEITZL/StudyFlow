from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import Date, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base, DecimalType, UtcDateTime, utcnow


class OrderStatus(StrEnum):
    DRAFT = "draft"  # Bestellvorschlag in Bearbeitung
    FORM_FILLED = "form_filled"  # Formular ausgefüllt
    FORM_SENT = "form_sent"  # Formular versendet = Bestellung ausgelöst


class OrderKind(StrEnum):
    INITIAL = "initial"
    FOLLOW_UP = "follow_up"


class Order(Base):
    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(primary_key=True)
    order_no: Mapped[str] = mapped_column(String(30), unique=True, default="")
    # Bestell-ID aus dem Bestellsystem, falls abweichend von der StudyFlow-ID
    external_ref: Mapped[str] = mapped_column(String(100), default="")
    kind: Mapped[str] = mapped_column(String(20), default=OrderKind.INITIAL.value)
    status: Mapped[str] = mapped_column(String(20), default=OrderStatus.DRAFT.value)
    comment: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    sent_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    sent_by: Mapped[str] = mapped_column(String(200), default="")

    lines: Mapped[list["OrderLine"]] = relationship(
        back_populates="order", cascade="all, delete-orphan", order_by="OrderLine.id"
    )


class OrderLine(Base):
    """Bestellposition je Studie, Reagenz, Gerätetyp und Plan-Lot (URS-023, 044)."""

    __tablename__ = "order_lines"
    __table_args__ = (UniqueConstraint("order_id", "study_id", "article_id", "device_type", "plan_lot"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), index=True)
    study_id: Mapped[int] = mapped_column(ForeignKey("studies.id"), index=True)
    article_id: Mapped[int] = mapped_column(ForeignKey("articles.id"), index=True)
    device_type: Mapped[str] = mapped_column(String(50), default="")
    plan_lot: Mapped[str] = mapped_column(String(50), default="Lot 1")
    quantity_unit: Mapped[str] = mapped_column(String(30), default="")
    # Gesamtbedarf, bereits gedeckte Menge und rechnerischer Vorschlag zum Zeitpunkt der Anlage
    demand_quantity: Mapped[Decimal] = mapped_column(DecimalType)
    covered_quantity: Mapped[Decimal] = mapped_column(DecimalType, default=Decimal(0))
    calculated_quantity: Mapped[Decimal] = mapped_column(DecimalType)
    # Manuelle Bestellmenge, getrennt vom Vorschlag gespeichert; None = Vorschlag übernehmen
    manual_quantity: Mapped[Decimal | None] = mapped_column(DecimalType, nullable=True)
    needed_by: Mapped[date | None] = mapped_column(Date, nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    # Restmenge als geklärt geschlossen (nicht mehr erwartet)
    closed_reason: Mapped[str] = mapped_column(Text, default="")
    closed_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)

    order: Mapped[Order] = relationship(back_populates="lines")

    @property
    def ordered_quantity(self) -> Decimal:
        return self.calculated_quantity if self.manual_quantity is None else self.manual_quantity

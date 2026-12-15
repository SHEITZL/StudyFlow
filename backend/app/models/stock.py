from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import Date, ForeignKey, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base, DecimalType, UtcDateTime, utcnow


class MovementKind(StrEnum):
    RECEIPT = "receipt"  # Wareneingang: physischer Bestand +
    ASSIGN = "assign"  # Zuordnung/Reservierung zu einer Studie
    RELEASE = "release"  # Freigabe einer Zuordnung
    CONSUME = "consume"  # Verbrauch aus dem Geräteimport
    REVERSAL = "reversal"  # Gegenbuchung zu einer früheren Buchung


class Batch(Base):
    """Physische Charge eines Artikels; FR- und UA-Kennzeichnung bezeichnen dieselbe Charge (URS-030)."""

    __tablename__ = "batches"
    __table_args__ = (UniqueConstraint("article_id", "lot_fr"), UniqueConstraint("article_id", "lot_ua"))

    id: Mapped[int] = mapped_column(primary_key=True)
    article_id: Mapped[int] = mapped_column(ForeignKey("articles.id"), index=True)
    lot_fr: Mapped[str | None] = mapped_column(String(50), nullable=True)
    lot_ua: Mapped[str | None] = mapped_column(String(50), nullable=True)
    # Verfall der Flasche und Herstellung des Produktionsbulks getrennt und zunächst manuell (URS-056)
    expiry_date: Mapped[date] = mapped_column(Date)
    bulk_manufacture_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    dates_source: Mapped[str] = mapped_column(String(20), default="manual")
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    created_by: Mapped[str] = mapped_column(String(200), default="")

    @property
    def label(self) -> str:
        return " / ".join(x for x in (self.lot_fr, self.lot_ua) if x)

    def has_lot(self, lot: str) -> bool:
        lot = lot.strip().upper()
        return lot in {(self.lot_fr or "").upper(), (self.lot_ua or "").upper()} - {""}


class Delivery(Base):
    __tablename__ = "deliveries"

    id: Mapped[int] = mapped_column(primary_key=True)
    delivery_no: Mapped[str] = mapped_column(String(30), unique=True, default="")
    delivered_on: Mapped[date] = mapped_column(Date)
    reference: Mapped[str] = mapped_column(String(100), default="")  # Lieferschein o. Ä.
    comment: Mapped[str] = mapped_column(Text, default="")
    received_by: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)

    lines: Mapped[list["DeliveryLine"]] = relationship(
        back_populates="delivery", cascade="all, delete-orphan", order_by="DeliveryLine.id"
    )


class DeliveryLine(Base):
    __tablename__ = "delivery_lines"

    id: Mapped[int] = mapped_column(primary_key=True)
    delivery_id: Mapped[int] = mapped_column(ForeignKey("deliveries.id"), index=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("batches.id"), index=True)
    quantity: Mapped[Decimal] = mapped_column(DecimalType)
    unit: Mapped[str] = mapped_column(String(30))
    material_units: Mapped[Decimal] = mapped_column(DecimalType)
    location: Mapped[str] = mapped_column(String(100), default="")

    delivery: Mapped[Delivery] = relationship(back_populates="lines")
    batch: Mapped[Batch] = relationship()


class StockMovement(Base):
    """Unveränderliches Bestandsjournal; Mengen in Materialeinheiten (URS-029, 032, 033, 055).

    delta_physical ändert den physischen Bestand der Charge, delta_assigned die Zuordnung zu `study_id`.
    """

    __tablename__ = "stock_movements"

    id: Mapped[int] = mapped_column(primary_key=True)
    ts: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow, index=True)
    actor: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(20))
    batch_id: Mapped[int] = mapped_column(ForeignKey("batches.id"), index=True)
    delta_physical: Mapped[Decimal] = mapped_column(DecimalType, default=Decimal(0))
    delta_assigned: Mapped[Decimal] = mapped_column(DecimalType, default=Decimal(0))
    study_id: Mapped[int | None] = mapped_column(ForeignKey("studies.id"), nullable=True, index=True)
    plan_lot: Mapped[str] = mapped_column(String(50), default="")
    device_type: Mapped[str] = mapped_column(String(50), default="")
    order_line_id: Mapped[int | None] = mapped_column(ForeignKey("order_lines.id"), nullable=True, index=True)
    delivery_line_id: Mapped[int | None] = mapped_column(ForeignKey("delivery_lines.id"), nullable=True)
    reverses_id: Mapped[int | None] = mapped_column(ForeignKey("stock_movements.id"), nullable=True)
    # Verbrauchsbuchung aus einer importierten Ergebniszeile (URS-054)
    result_row_id: Mapped[int | None] = mapped_column(ForeignKey("result_rows.id"), nullable=True, index=True)
    reason: Mapped[str] = mapped_column(Text, default="")

    batch: Mapped[Batch] = relationship()

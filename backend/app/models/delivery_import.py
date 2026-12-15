from datetime import datetime

from sqlalchemy import JSON, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base, UtcDateTime, utcnow


class RowStatus:
    OPEN = "open"
    BOOKED = "booked"
    IGNORED = "ignored"


class DeliveryForm(Base):
    """Erzeugtes Excel-Lieferformular; seine Positionen verweisen eindeutig auf Bestellpositionen (URS-051)."""

    __tablename__ = "delivery_forms"

    id: Mapped[int] = mapped_column(primary_key=True)
    form_no: Mapped[str] = mapped_column(String(30), unique=True, default="")
    created_by: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)

    positions: Mapped[list["DeliveryFormPosition"]] = relationship(
        back_populates="form", cascade="all, delete-orphan", order_by="DeliveryFormPosition.pos_no"
    )


class DeliveryFormPosition(Base):
    __tablename__ = "delivery_form_positions"
    __table_args__ = (UniqueConstraint("form_id", "pos_no"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    form_id: Mapped[int] = mapped_column(ForeignKey("delivery_forms.id"), index=True)
    pos_no: Mapped[int] = mapped_column(Integer)
    order_line_id: Mapped[int] = mapped_column(ForeignKey("order_lines.id"), index=True)

    form: Mapped[DeliveryForm] = relationship(back_populates="positions")


class DeliveryImport(Base):
    """Importierte Lieferformular-Datei; die Datei-Prüfsumme verhindert den doppelten Import derselben Datei (URS-051)."""

    __tablename__ = "delivery_imports"

    id: Mapped[int] = mapped_column(primary_key=True)
    filename: Mapped[str] = mapped_column(String(255))
    file_hash: Mapped[str] = mapped_column(String(64), unique=True)
    form_id: Mapped[int | None] = mapped_column(ForeignKey("delivery_forms.id"), nullable=True)
    uploaded_by: Mapped[str] = mapped_column(String(200))
    uploaded_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)

    form: Mapped[DeliveryForm | None] = relationship()
    rows: Mapped[list["DeliveryImportRow"]] = relationship(
        back_populates="delivery_import", cascade="all, delete-orphan", order_by="DeliveryImportRow.row_no"
    )


class DeliveryImportRow(Base):
    """Zeile der Quelldatei; `source` hält die Originalwerte, `data` die geprüften beziehungsweise ergänzten Werte (URS-053)."""

    __tablename__ = "delivery_import_rows"

    id: Mapped[int] = mapped_column(primary_key=True)
    import_id: Mapped[int] = mapped_column(ForeignKey("delivery_imports.id"), index=True)
    row_no: Mapped[int] = mapped_column(Integer)
    position_id: Mapped[int | None] = mapped_column(ForeignKey("delivery_form_positions.id"), nullable=True, index=True)
    source: Mapped[dict] = mapped_column(JSON, default=dict)
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    # Bestätigte Zuordnung [{order_line_id, quantity}] in der Lieferungseinheit; None = Vorschlag des Systems
    allocations: Mapped[list | None] = mapped_column(JSON, nullable=True)
    allocations_confirmed_by: Mapped[str] = mapped_column(String(200), default="")
    status: Mapped[str] = mapped_column(String(20), default=RowStatus.OPEN)
    delivery_line_id: Mapped[int | None] = mapped_column(ForeignKey("delivery_lines.id"), nullable=True)
    booked_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)

    delivery_import: Mapped[DeliveryImport] = relationship(back_populates="rows")
    position: Mapped[DeliveryFormPosition | None] = relationship()

from datetime import datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import Boolean, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base, DecimalType, UtcDateTime, utcnow


class ReagentRole(StrEnum):
    WELL = "well"
    CALIBRATOR_WELL = "calibrator_well"
    CALIBRATOR = "calibrator"
    CURVE_CONTROL = "curve_control"
    CONJUGATE = "conjugate"
    DEVELOPMENT = "development"
    STOP_SOLUTION = "stop_solution"
    POSITIVE_CONTROL = "positive_control"
    NEGATIVE_CONTROL = "negative_control"
    WASHING_CONCENTRATE = "washing_concentrate"
    WASHING_ADDITIVE = "washing_additive"
    SAMPLE_DILUENT = "sample_diluent"
    OTHER = "other"


class DeterminationType(StrEnum):
    SAMPLE = "sample"
    POSITIVE_CONTROL = "positive_control"
    NEGATIVE_CONTROL = "negative_control"
    CALIBRATOR = "calibrator"
    CURVE_CONTROL = "curve_control"


class StudyGroup(Base):
    __tablename__ = "study_groups"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(20), unique=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)


class Article(Base):
    __tablename__ = "articles"

    id: Mapped[int] = mapped_column(primary_key=True)
    article_no: Mapped[str] = mapped_column(String(50), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(300))
    category: Mapped[str] = mapped_column(String(50), default="")
    platform: Mapped[str] = mapped_column(String(50), default="")
    is_placeholder: Mapped[bool] = mapped_column(Boolean, default=False)
    is_semi_finished: Mapped[bool] = mapped_column(Boolean, default=False)
    # FR-/UA-Lotkennzeichnung gilt für diese Materialstufe (URS-030)
    dual_lot: Mapped[bool] = mapped_column(Boolean, default=False)
    # Verbrauchseinheit -> Materialeinheit -> Verpackungseinheit (URS-017)
    consumption_unit: Mapped[str] = mapped_column(String(30), default="Bestimmung")
    material_unit: Mapped[str] = mapped_column(String(30), default="")
    package_unit: Mapped[str] = mapped_column(String(30), default="Kit")
    consumption_per_material_unit: Mapped[Decimal] = mapped_column(DecimalType, default=Decimal(1))
    material_units_per_package: Mapped[Decimal] = mapped_column(DecimalType, default=Decimal(1))
    lead_time_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class Assay(Base):
    """Test (Assay), z. B. RNP70."""

    __tablename__ = "assays"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(50), unique=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)

    assay_sets: Mapped[list["AssaySet"]] = relationship(back_populates="assay")


class AssaySet(Base):
    """Hinterlegte Reagenzienkombination eines Tests je Gerätetyp (URS-010)."""

    __tablename__ = "assay_sets"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(50), unique=True)
    assay_id: Mapped[int] = mapped_column(ForeignKey("assays.id"))
    device_type: Mapped[str] = mapped_column(String(50), default="")
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    # Zählt jede Änderung; der alte Stand steht im Änderungsprotokoll
    version: Mapped[int] = mapped_column(Integer, default=1)

    assay: Mapped[Assay] = relationship(back_populates="assay_sets")
    items: Mapped[list["AssaySetItem"]] = relationship(
        back_populates="assay_set", cascade="all, delete-orphan", order_by="AssaySetItem.id"
    )


class AssaySetItem(Base):
    __tablename__ = "assay_set_items"
    __table_args__ = (UniqueConstraint("assay_set_id", "role"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    assay_set_id: Mapped[int] = mapped_column(ForeignKey("assay_sets.id"))
    role: Mapped[str] = mapped_column(String(30))
    article_id: Mapped[int] = mapped_column(ForeignKey("articles.id"))

    assay_set: Mapped[AssaySet] = relationship(back_populates="items")
    article: Mapped[Article] = relationship()


class ConsumptionRule(Base):
    """Verbrauch je Bestimmung: Test x Gerätetyp x Reagenz x Bestimmungsart (URS-016)."""

    __tablename__ = "consumption_rules"
    __table_args__ = (UniqueConstraint("assay_id", "device_type", "article_id", "determination_type"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    assay_id: Mapped[int] = mapped_column(ForeignKey("assays.id"))
    device_type: Mapped[str] = mapped_column(String(50))
    article_id: Mapped[int] = mapped_column(ForeignKey("articles.id"))
    determination_type: Mapped[str] = mapped_column(String(30))
    amount_per_determination: Mapped[Decimal] = mapped_column(DecimalType)
    unit: Mapped[str] = mapped_column(String(30), default="Bestimmung")

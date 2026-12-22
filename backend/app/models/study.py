from datetime import date, datetime
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import JSON, Boolean, Date, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base, DecimalType, UtcDateTime, utcnow


class StartCondition(StrEnum):
    FULL = "full"  # gesamter Studienbedarf verfügbar
    PER_RUN = "per_run"  # runweise Verfügbarkeit ausreichend


class ParamType(StrEnum):
    INT = "int"
    DECIMAL = "decimal"
    TEXT = "text"
    BOOL = "bool"
    CHOICE = "choice"
    DATE = "date"


class ParamEffect(StrEnum):
    """Rechenwirkung eines Templateparameters (URS-045); `none` wirkt nicht auf die Berechnung."""

    NONE = "none"
    GENERAL_BUFFER_PCT = "general_buffer_pct"
    SAMPLE_DILUENT_UL = "sample_diluent_ul"
    ROUNDING_LEVEL = "rounding_level"
    ROUND_TO = "round_to"


class StudyStatus(StrEnum):
    DRAFT = "draft"
    DESIGN_DONE = "design_done"
    ORDERED = "ordered"
    MATERIALS_AVAILABLE = "materials_available"
    RUNNING = "running"
    DONE = "done"


class StudyTemplate(Base):
    __tablename__ = "study_templates"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    # Kürzel für die systemvergebene Studien-ID; leer = noch nicht gepflegt
    id_prefix: Mapped[str] = mapped_column(String(12), default="")
    # Vorbelegung neuer Run-Zeilen je Zählfeld, z. B. {"calib_points": 12}
    run_defaults: Mapped[dict] = mapped_column(JSON, default=dict)
    run_plan: Mapped[list[dict]] = mapped_column(JSON, default=list)
    description: Mapped[str] = mapped_column(Text, default="")
    start_condition: Mapped[str] = mapped_column(String(20), default=StartCondition.FULL.value)
    version: Mapped[int] = mapped_column(Integer, default=1)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str] = mapped_column(String(200), default="system")
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)

    parameters: Mapped[list["TemplateParameter"]] = relationship(
        back_populates="template", cascade="all, delete-orphan", order_by="TemplateParameter.position"
    )


class TemplateParameter(Base):
    __tablename__ = "template_parameters"
    __table_args__ = (UniqueConstraint("template_id", "key"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    template_id: Mapped[int] = mapped_column(ForeignKey("study_templates.id"))
    key: Mapped[str] = mapped_column(String(50))
    label: Mapped[str] = mapped_column(String(200))
    datatype: Mapped[str] = mapped_column(String(20))
    unit: Mapped[str] = mapped_column(String(30), default="")
    default_value: Mapped[str | None] = mapped_column(String(200), nullable=True)
    choices: Mapped[list | None] = mapped_column(JSON, nullable=True)
    effect: Mapped[str] = mapped_column(String(30), default=ParamEffect.NONE.value)
    position: Mapped[int] = mapped_column(Integer, default=0)

    template: Mapped[StudyTemplate] = relationship(back_populates="parameters")


class Study(Base):
    __tablename__ = "studies"

    id: Mapped[int] = mapped_column(primary_key=True)
    code: Mapped[str] = mapped_column(String(100), unique=True)
    template_id: Mapped[int] = mapped_column(ForeignKey("study_templates.id"))
    # Stand der Vorlage bei Anlage; spätere Vorlagenänderungen berühren die Studie nicht (URS-002/003)
    template_snapshot: Mapped[dict] = mapped_column(JSON)
    assay_id: Mapped[int | None] = mapped_column(ForeignKey("assays.id"), nullable=True)
    group_id: Mapped[int | None] = mapped_column(ForeignKey("study_groups.id"), nullable=True)
    owner: Mapped[str] = mapped_column(String(200))
    planned_start: Mapped[date | None] = mapped_column(Date, nullable=True)
    comment: Mapped[str] = mapped_column(Text, default="")
    parameters: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(30), default=StudyStatus.DRAFT.value)
    version: Mapped[int] = mapped_column(Integer, default=1)
    created_by: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    deleted_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    archived_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    # Aus Bestellungen und Bestand abgeleitet (URS-034, 037)
    material_status: Mapped[str] = mapped_column(String(20), default="none")
    start_ready: Mapped[bool] = mapped_column(Boolean, default=False)

    template: Mapped[StudyTemplate] = relationship()
    runs: Mapped[list["StudyRun"]] = relationship(
        back_populates="study", cascade="all, delete-orphan", order_by="StudyRun.position"
    )
    materials: Mapped[list["StudyMaterial"]] = relationship(
        back_populates="study", cascade="all, delete-orphan", order_by="StudyMaterial.position"
    )


class StudyRun(Base):
    """Ein geplanter Run = ein Messblock (Zeile des Studiendesigns, URS-047)."""

    __tablename__ = "study_runs"

    id: Mapped[int] = mapped_column(primary_key=True)
    study_id: Mapped[int] = mapped_column(ForeignKey("studies.id"))
    position: Mapped[int] = mapped_column(Integer, default=0)
    # Eindeutigkeit der Run-ID wird als Designprüfung gemeldet, damit Entwürfe speicherbar bleiben
    run_id: Mapped[str] = mapped_column(String(50))
    run_group_id: Mapped[str] = mapped_column(String(50), default="")
    block_id: Mapped[str] = mapped_column(String(50), default="")
    plan_lot: Mapped[str] = mapped_column(String(50), default="Lot 1")
    timepoint: Mapped[str] = mapped_column(String(100), default="")
    condition: Mapped[str] = mapped_column(String(100), default="")
    instrument: Mapped[str] = mapped_column(String(100), default="")
    device_type: Mapped[str] = mapped_column(String(50), default="")
    # None = fehlend, 0 = bewusst keine (URS-004)
    samples: Mapped[int | None] = mapped_column(Integer, nullable=True)
    sample_replicates: Mapped[int | None] = mapped_column(Integer, nullable=True)
    pos_controls: Mapped[int | None] = mapped_column(Integer, nullable=True)
    pos_replicates: Mapped[int | None] = mapped_column(Integer, nullable=True)
    neg_controls: Mapped[int | None] = mapped_column(Integer, nullable=True)
    neg_replicates: Mapped[int | None] = mapped_column(Integer, nullable=True)
    calib_curves: Mapped[int | None] = mapped_column(Integer, nullable=True)
    calib_points: Mapped[int | None] = mapped_column(Integer, nullable=True)
    calib_replicates: Mapped[int | None] = mapped_column(Integer, nullable=True)
    curve_controls: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cc_replicates: Mapped[int | None] = mapped_column(Integer, nullable=True)

    study: Mapped[Study] = relationship(back_populates="runs")


class StudyMaterial(Base):
    """Reagenz einer Studie je Gerätetyp mit Buffer-, Totvolumen- und Ganze-Einheiten-Vorgaben (OF-02 Designregeln)."""

    __tablename__ = "study_materials"

    id: Mapped[int] = mapped_column(primary_key=True)
    study_id: Mapped[int] = mapped_column(ForeignKey("studies.id"))
    position: Mapped[int] = mapped_column(Integer, default=0)
    article_id: Mapped[int] = mapped_column(ForeignKey("articles.id"))
    role: Mapped[str] = mapped_column(String(30))
    device_type: Mapped[str] = mapped_column(String(50), default="")
    material_buffer_pct: Mapped[Decimal] = mapped_column(DecimalType, default=Decimal(0))
    source: Mapped[str] = mapped_column(Text, default="")
    dead_volume_amount: Mapped[Decimal | None] = mapped_column(DecimalType, nullable=True)
    dead_volume_unit: Mapped[str] = mapped_column(String(10), default="")
    dead_volume_scope: Mapped[str] = mapped_column(String(30), default="study")
    dead_volume_included: Mapped[bool] = mapped_column(Boolean, default=False)
    whole_unit_mode: Mapped[str] = mapped_column(String(20), default="none")
    whole_unit_scope: Mapped[str] = mapped_column(String(30), default="timepoint")
    whole_unit_type: Mapped[str] = mapped_column(String(20), default="Flasche")
    whole_unit_count: Mapped[int] = mapped_column(Integer, default=0)
    # Verbindlich vorgegebene konkrete Charge je Plan-Lot: {"Lot 1": "FR123"} (URS-013, 049)
    lot_binding: Mapped[dict] = mapped_column(JSON, default=dict)

    study: Mapped[Study] = relationship(back_populates="materials")


class StudyVersion(Base):
    """Stand des Studiendesigns je gespeicherter Änderung (URS-008)."""

    __tablename__ = "study_versions"
    __table_args__ = (UniqueConstraint("study_id", "version"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    study_id: Mapped[int] = mapped_column(ForeignKey("studies.id"), index=True)
    version: Mapped[int] = mapped_column(Integer)
    ts: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    actor: Mapped[str] = mapped_column(String(200))
    reason: Mapped[str] = mapped_column(Text, default="")
    snapshot: Mapped[dict] = mapped_column(JSON)


class StudyStatusEvent(Base):
    """Statushistorie mit Zeitstempel, getrennt vom Änderungsprotokoll (URS-042)."""

    __tablename__ = "study_status_events"

    id: Mapped[int] = mapped_column(primary_key=True)
    study_id: Mapped[int] = mapped_column(ForeignKey("studies.id"), index=True)
    ts: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)
    actor: Mapped[str] = mapped_column(String(200))
    from_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    to_status: Mapped[str] = mapped_column(String(30))
    study_version: Mapped[int] = mapped_column(Integer)
    trigger: Mapped[str] = mapped_column(String(20), default="manual")
    reason: Mapped[str] = mapped_column(Text, default="")

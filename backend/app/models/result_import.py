from datetime import datetime

from sqlalchemy import JSON, ForeignKey, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db import Base, UtcDateTime, utcnow
from app.models.delivery_import import RowStatus


class ResultMapping(Base):
    """Gepflegtes Importprofil: Testcode -> Test, Typcode -> Bestimmungsart (URS-052)."""

    __tablename__ = "result_mappings"
    __table_args__ = (UniqueConstraint("kind", "code"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(20))  # test | type
    code: Mapped[str] = mapped_column(String(100))
    value: Mapped[str] = mapped_column(String(100))
    created_by: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)


class ResultImport(Base):
    """Hochgeladene Ergebnisdatei; die Prüfsumme verhindert den doppelten Import derselben Datei (URS-054)."""

    __tablename__ = "result_imports"

    id: Mapped[int] = mapped_column(primary_key=True)
    filename: Mapped[str] = mapped_column(String(255))
    file_hash: Mapped[str] = mapped_column(String(64), unique=True)
    file_format: Mapped[str] = mapped_column(String(100), default="")
    study_id: Mapped[int] = mapped_column(ForeignKey("studies.id"), index=True)
    # Werte aus [INFORMATION] des Gerätes
    meta: Mapped[dict] = mapped_column(JSON, default=dict)
    # Auflösungen dieses Imports: {"test": {code: assay_code}, "type": {code: determination}, "lot": {"<article_id>|<lot>": batch_id}}
    overrides: Mapped[dict] = mapped_column(JSON, default=dict)
    uploaded_by: Mapped[str] = mapped_column(String(200))
    uploaded_at: Mapped[datetime] = mapped_column(UtcDateTime, default=utcnow)

    rows: Mapped[list["ResultRow"]] = relationship(
        back_populates="result_import", cascade="all, delete-orphan", order_by="ResultRow.seq"
    )


class ResultRow(Base):
    """Einzelbestimmung der Ergebnisdatei; `source` hält alle Originalwerte (URS-052, 054)."""

    __tablename__ = "result_rows"

    id: Mapped[int] = mapped_column(primary_key=True)
    import_id: Mapped[int] = mapped_column(ForeignKey("result_imports.id"), index=True)
    seq: Mapped[int] = mapped_column(Integer)
    det_key: Mapped[str] = mapped_column(String(64), index=True)
    source: Mapped[dict] = mapped_column(JSON, default=dict)
    study_id: Mapped[int | None] = mapped_column(ForeignKey("studies.id"), nullable=True, index=True)
    run_id: Mapped[str] = mapped_column(String(50), default="")
    status: Mapped[str] = mapped_column(String(20), default=RowStatus.OPEN)
    booked_at: Mapped[datetime | None] = mapped_column(UtcDateTime, nullable=True)
    booked_by: Mapped[str] = mapped_column(String(200), default="")

    result_import: Mapped[ResultImport] = relationship(back_populates="rows")

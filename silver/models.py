"""Schéma `silver` en 3FN. Les modèles Bronze ne changent pas ; ces tables s'ajoutent au même `Base.metadata`.

Granularité d'une ligne :
  machine            une machine du référentiel
  telemetry          une observation (machine, heure locale) après la règle de consolidation DED-01
  telemetry_source   une ligne Bronze de télémétrie -> l'observation Silver qu'elle alimente (N -> 1)
  incident           un incident rapporté ; incident_type : un type de cet incident (multi-étiquettes)
  maintenance        une intervention
  *_ref / shift      petites tables de référence issues de dépendances fonctionnelles vérifiées
Traçabilité : build_run (une construction), transformation_log (une règle appliquée), transformation_event
(une cellule touchée), dedup_decision (un groupe dédupliqué), missing_value (une mesure absente).
"""

import datetime as dt
from decimal import Decimal
from uuid import UUID

from sqlalchemy import (
    CHAR, BigInteger, CheckConstraint, Date, DateTime, ForeignKey, ForeignKeyConstraint, Integer,
    Numeric, SmallInteger, String, Text, UniqueConstraint, Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column

from bronze.models import Base

S = "silver"
MESURES = ["temperature_c", "pressure_bar", "voltage_mean_v", "rotation_mean_rpm"]


def _lineage(bronze_table: str) -> tuple:
    """Lien 1-1 vers la ligne Bronze : (batch_id, source_record_index) est une clé candidate, le checksum en dépend."""
    return (
        ForeignKeyConstraint(["bronze_batch_id", "source_record_index"],
                             [f"bronze.{bronze_table}.batch_id", f"bronze.{bronze_table}.source_record_index"]),
        UniqueConstraint("bronze_batch_id", "source_record_index"),
    )


class Lineage:
    bronze_batch_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_record_index: Mapped[int] = mapped_column(Integer, nullable=False)
    row_checksum: Mapped[str] = mapped_column(CHAR(64), nullable=False)


# ---------- Construction ----------

class BuildRun(Base):
    __tablename__ = "build_run"
    __table_args__ = {"schema": S}
    silver_run_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    bronze_batch_id: Mapped[UUID] = mapped_column(ForeignKey("bronze.ingestion_batch.batch_id"), nullable=False)
    rules_version: Mapped[str] = mapped_column(Text, nullable=False)
    started_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    ended_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(Text, nullable=False)  # RUNNING / SUCCEEDED / FAILED
    summary: Mapped[str | None] = mapped_column(Text)  # JSON


# ---------- Référentiels ----------

class Machine(Lineage, Base):
    __tablename__ = "machine"
    __table_args__ = (*_lineage("machine"),
                      CheckConstraint("criticality IN ('LOW','MEDIUM','HIGH')", name="ck_machine_criticality"),
                      {"schema": S})
    machine_code: Mapped[str] = mapped_column(String(16), primary_key=True)
    commissioning_date: Mapped[dt.date | None] = mapped_column(Date)
    max_daily_capacity: Mapped[int | None] = mapped_column(Integer)
    max_hourly_capacity_pieces: Mapped[int | None] = mapped_column(Integer)
    model: Mapped[str | None] = mapped_column(String(32))
    production_line: Mapped[str | None] = mapped_column(String(16))
    location: Mapped[str | None] = mapped_column(String(16))
    criticality: Mapped[str | None] = mapped_column(String(8))


class MaintenanceType(Base):
    """maintenance_type -> action_type (DF vérifiée sur 115 lignes) : sortie de `maintenance` pour la 3FN."""
    __tablename__ = "maintenance_type"
    __table_args__ = {"schema": S}
    maintenance_type: Mapped[str] = mapped_column(String(16), primary_key=True)
    action_type: Mapped[str] = mapped_column(String(32), nullable=False, unique=True)


class Shift(Base):
    """Équipe déduite de l'heure (DF vérifiée sur 1 245 incidents) : la colonne `shift` n'est pas recopiée."""
    __tablename__ = "shift"
    __table_args__ = {"schema": S}
    shift_code: Mapped[str] = mapped_column(String(16), primary_key=True)
    start_hour: Mapped[int] = mapped_column(SmallInteger, nullable=False)  # inclus
    end_hour: Mapped[int] = mapped_column(SmallInteger, nullable=False)    # inclus (nuit : 22 -> 5)


class IncidentTypeRef(Base):
    __tablename__ = "incident_type_ref"
    __table_args__ = {"schema": S}
    type_code: Mapped[str] = mapped_column(String(32), primary_key=True)
    source_column: Mapped[str] = mapped_column(String(48), nullable=False, unique=True)


# ---------- Faits ----------

class Telemetry(Base):
    __tablename__ = "telemetry"
    __table_args__ = (
        # Posée après la décision DED-01 (une observation par machine et par heure) ; sans elle, pas d'unicité.
        UniqueConstraint("machine_code", "observed_at_local", name="uq_telemetry_machine_heure"),
        {"schema": S},
    )
    telemetry_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)  # déterministe : rang (machine, heure)
    machine_code: Mapped[str] = mapped_column(ForeignKey("silver.machine.machine_code"), nullable=False)
    observed_at_local: Mapped[dt.datetime] = mapped_column(DateTime(timezone=False), nullable=False)
    temperature_c: Mapped[Decimal | None] = mapped_column(Numeric(10, 3))
    pressure_bar: Mapped[Decimal | None] = mapped_column(Numeric(10, 3))
    voltage_mean_v: Mapped[Decimal | None] = mapped_column(Numeric(10, 3))
    rotation_mean_rpm: Mapped[Decimal | None] = mapped_column(Numeric(10, 3))
    pieces_produced: Mapped[int | None] = mapped_column(Integer)


class TelemetrySource(Base):
    __tablename__ = "telemetry_source"
    __table_args__ = (
        ForeignKeyConstraint(["bronze_batch_id", "source_record_index"],
                             ["bronze.telemetry.batch_id", "bronze.telemetry.source_record_index"]),
        {"schema": S},
    )
    bronze_batch_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    source_record_index: Mapped[int] = mapped_column(Integer, primary_key=True)
    row_checksum: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    telemetry_id: Mapped[int] = mapped_column(ForeignKey("silver.telemetry.telemetry_id"), nullable=False, index=True)


class Incident(Lineage, Base):
    __tablename__ = "incident"
    __table_args__ = (*_lineage("releves_incidents"),
                      CheckConstraint("severity BETWEEN 1 AND 5", name="ck_incident_severity"),
                      {"schema": S})
    incident_id: Mapped[str] = mapped_column(String(16), primary_key=True)
    machine_code: Mapped[str] = mapped_column(ForeignKey("silver.machine.machine_code"), nullable=False)
    occurred_at_local: Mapped[dt.datetime] = mapped_column(DateTime(timezone=False), nullable=False)
    severity: Mapped[int | None] = mapped_column(SmallInteger)  # ordinale


class IncidentType(Base):
    __tablename__ = "incident_type"
    __table_args__ = {"schema": S}
    incident_id: Mapped[str] = mapped_column(ForeignKey("silver.incident.incident_id"), primary_key=True)
    type_code: Mapped[str] = mapped_column(ForeignKey("silver.incident_type_ref.type_code"), primary_key=True)


class Maintenance(Lineage, Base):
    __tablename__ = "maintenance"
    __table_args__ = (*_lineage("maintenance"), {"schema": S})
    maintenance_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    machine_code: Mapped[str] = mapped_column(ForeignKey("silver.machine.machine_code"), nullable=False)
    maintenance_at: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    maintenance_type: Mapped[str] = mapped_column(ForeignKey("silver.maintenance_type.maintenance_type"),
                                                  nullable=False)
    component: Mapped[str | None] = mapped_column(String(64))
    related_incident_id: Mapped[str | None] = mapped_column(ForeignKey("silver.incident.incident_id"))
    duration_hours: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))


# ---------- Traçabilité ----------

class TransformationLog(Base):
    """Journal : une ligne par règle appliquée lors d'une construction (avant/après, volumes, justification)."""
    __tablename__ = "transformation_log"
    __table_args__ = {"schema": S}
    log_id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    silver_run_id: Mapped[UUID] = mapped_column(ForeignKey("silver.build_run.silver_run_id"), nullable=False)
    rule_id: Mapped[str] = mapped_column(String(16), nullable=False)
    rules_version: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)  # typage / absence / suppression / normalisation / dedup / imputation…
    source: Mapped[str] = mapped_column(Text, nullable=False)
    target: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    example: Mapped[str | None] = mapped_column(Text)  # avant -> après
    rows_in: Mapped[int] = mapped_column(Integer, nullable=False)
    rows_affected: Mapped[int] = mapped_column(Integer, nullable=False)
    rows_failed: Mapped[int] = mapped_column(Integer, nullable=False)
    justification: Mapped[str] = mapped_column(Text, nullable=False)
    validation: Mapped[str] = mapped_column(Text, nullable=False)


class TransformationEvent(Base):
    """Détail cellule par cellule des cas non triviaux : vide -> NULL, échec de conversion, conflit."""
    __tablename__ = "transformation_event"
    __table_args__ = {"schema": S}
    event_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    silver_run_id: Mapped[UUID] = mapped_column(ForeignKey("silver.build_run.silver_run_id"), nullable=False)
    rule_id: Mapped[str] = mapped_column(String(16), nullable=False)
    bronze_table: Mapped[str] = mapped_column(Text, nullable=False)
    bronze_batch_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    source_record_index: Mapped[int] = mapped_column(Integer, nullable=False)
    row_checksum: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    column_name: Mapped[str] = mapped_column(Text, nullable=False)
    value_before: Mapped[str | None] = mapped_column(Text)
    value_after: Mapped[str | None] = mapped_column(Text)
    outcome: Mapped[str] = mapped_column(Text, nullable=False)


class DedupDecision(Base):
    """Un groupe (machine, heure) à plusieurs lignes Bronze : décision, motif, écarts. Les lignes : telemetry_source."""
    __tablename__ = "dedup_decision"
    __table_args__ = {"schema": S}
    telemetry_id: Mapped[int] = mapped_column(ForeignKey("silver.telemetry.telemetry_id"), primary_key=True)
    silver_run_id: Mapped[UUID] = mapped_column(ForeignKey("silver.build_run.silver_run_id"), nullable=False)
    rule_id: Mapped[str] = mapped_column(String(16), nullable=False)
    decision: Mapped[str] = mapped_column(Text, nullable=False)  # copie_exacte / consolide_moyenne / consolide_avec_conflit
    n_sources: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    max_spread: Mapped[Decimal | None] = mapped_column(Numeric(10, 3))  # plus grand écart max-min, toutes mesures
    motivation: Mapped[str] = mapped_column(Text, nullable=False)


class MissingValue(Base):
    """Registre des absences : aucune n'est imputée (IMP-00), chacune est expliquée et située dans sa séquence."""
    __tablename__ = "missing_value"
    __table_args__ = {"schema": S}
    telemetry_id: Mapped[int] = mapped_column(ForeignKey("silver.telemetry.telemetry_id"), primary_key=True)
    variable: Mapped[str] = mapped_column(String(32), primary_key=True)
    silver_run_id: Mapped[UUID] = mapped_column(ForeignKey("silver.build_run.silver_run_id"), nullable=False)
    cause: Mapped[str] = mapped_column(Text, nullable=False)  # vide_source / conversion_echouee
    gap_start_local: Mapped[dt.datetime] = mapped_column(DateTime(timezone=False), nullable=False)
    gap_hours: Mapped[int] = mapped_column(Integer, nullable=False)
    decision: Mapped[str] = mapped_column(Text, nullable=False)

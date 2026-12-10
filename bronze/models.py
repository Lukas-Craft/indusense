"""Tables du schéma `bronze` : une table par structure source + le registre des lots."""

import datetime as dt
from decimal import Decimal
from uuid import UUID

from sqlalchemy import CHAR, DateTime, ForeignKey, Integer, Numeric, Text, Uuid
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

# Contrat de sources : table Bronze -> (fichier, structure, champs source dans l'ordre).
# Seule source de vérité des noms de colonnes, utilisée par les modèles, l'ingestion et le rapport.
SOURCES: dict[str, dict] = {
    "telemetry": {
        "file": "datas/telemetry.csv",
        "structure": "csv",
        "fields": [
            "machine_id", "timestamp", "temperature_c", "pressure_bar",
            "voltage_mean_v", "rotation_mean_rpm", "pieces_produced",
        ],
    },
    "releves_incidents": {
        "file": "datas/releves_incidents.csv",
        "structure": "csv",
        "fields": [
            "incident_id", "date", "time", "operator_name", "machine_id", "severity",
            "operator_badge", "comment", "shift", "type_surchauffe", "type_baisse_pression",
            "type_vibration", "type_bruit_mecanique", "type_surconsommation",
            "type_blocage_mecanique", "type_alarme_capteur", "type_arret_urgence",
            "type_defaut_qualite",
        ],
    },
    "machine": {
        "file": "datas/machine.sql",
        "structure": "INSERT INTO machine",
        "fields": [
            "machine_code", "commissioning_date", "max_daily_capacity",
            "max_hourly_capacity_pieces", "model", "production_line", "location", "criticality",
        ],
    },
    "maintenance": {
        "file": "datas/machine.sql",
        "structure": "INSERT INTO maintenance",
        "fields": [
            "maintenance_id", "machine_code", "maintenance_at", "maintenance_type", "action_type",
            "component", "description", "related_incident_id", "duration_hours",
        ],
    },
}

# Données personnelles / texte libre : jamais affichées en exemple (RGPD).
SENSITIVE_FIELDS = {"operator_name", "operator_badge", "comment"}

TECHNICAL = {"batch_id", "source_record_index", "row_checksum", "completeness_ratio"}


class Base(DeclarativeBase):
    pass


class IngestionBatch(Base):
    __tablename__ = "ingestion_batch"
    __table_args__ = {"schema": "bronze"}

    batch_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True)
    # `dt.datetime` : l'attribut `datetime` masquerait le type dans le corps de la classe (ended_at deviendrait NOT NULL)
    datetime: Mapped[dt.datetime] = mapped_column(DateTime(timezone=True), nullable=False)  # début UTC
    ended_at: Mapped[dt.datetime | None] = mapped_column(DateTime(timezone=True))
    total_duration: Mapped[Decimal | None] = mapped_column(Numeric(12, 3))  # secondes
    status: Mapped[str] = mapped_column(Text, nullable=False)  # RUNNING/SUCCEEDED/PARTIAL/FAILED
    sources_summary: Mapped[str | None] = mapped_column(Text)  # JSON sérialisé


class BronzeRow:
    """Colonnes techniques communes aux quatre tables source."""

    batch_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("bronze.ingestion_batch.batch_id"), primary_key=True
    )
    source_record_index: Mapped[int] = mapped_column(Integer, primary_key=True)
    row_checksum: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    completeness_ratio: Mapped[Decimal] = mapped_column(Numeric(6, 5), nullable=False)


def _bronze_model(class_name: str, table: str) -> type[Base]:
    """Trois colonnes par champ source : valeur TEXT brute + types orthogonal / sémantique proposés."""
    attrs: dict = {"__tablename__": table, "__table_args__": {"schema": "bronze"}}
    for field in SOURCES[table]["fields"]:
        names = (field, f"{field}__orthogonal", f"{field}__semantic")
        if TECHNICAL & set(names):
            raise ValueError(f"Collision avec une colonne technique : {table}.{field}")
        attrs[field] = mapped_column(Text, nullable=True)
        attrs[f"{field}__orthogonal"] = mapped_column(Text, nullable=False)
        attrs[f"{field}__semantic"] = mapped_column(Text, nullable=False)
    return type(class_name, (BronzeRow, Base), attrs)


Telemetry = _bronze_model("Telemetry", "telemetry")
ReleveIncident = _bronze_model("ReleveIncident", "releves_incidents")
Machine = _bronze_model("Machine", "machine")
Maintenance = _bronze_model("Maintenance", "maintenance")

MODELS: dict[str, type[Base]] = {
    "telemetry": Telemetry,
    "releves_incidents": ReleveIncident,
    "machine": Machine,
    "maintenance": Maintenance,
}

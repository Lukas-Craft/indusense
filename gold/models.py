"""Schéma `gold` : le jeu d'apprentissage canonique et son découpage, séparés.

  build_run         une construction Gold (run Silver lu, configuration, résumé)
  observation       une ligne = (machine, instant de décision t) : features connues à t + label et son statut
  split_assignment  la partition de chaque ligne pour une version de découpage (pas une vérité Gold)
Pas de FK vers silver : un rebuild Silver remplace ses tables ; le lien est silver_run_id dans build_run.
"""

from sqlalchemy import Column, DateTime, Float, ForeignKey, Integer, SmallInteger, String, Table, Text, Uuid

from bronze.models import Base
from gold.rules import CAT_FEATURES, NUM_FEATURES

S = "gold"

build_run = Table(
    "build_run", Base.metadata,
    Column("gold_run_id", Uuid(as_uuid=True), primary_key=True),
    Column("silver_run_id", Uuid(as_uuid=True), nullable=False),
    Column("rules_version", Text, nullable=False),
    Column("started_at", DateTime(timezone=True), nullable=False),
    Column("ended_at", DateTime(timezone=True)),
    Column("status", Text, nullable=False),
    Column("summary", Text),  # JSON : configuration, comptes, contrôles
    schema=S,
)

observation = Table(
    "observation", Base.metadata,
    Column("machine_code", String(16), primary_key=True),
    Column("prediction_at", DateTime(timezone=False), primary_key=True),  # t, heure locale comme la télémétrie
    Column("gold_run_id", ForeignKey("gold.build_run.gold_run_id"), nullable=False),
    *[Column(c, String(32)) for c in CAT_FEATURES],
    *[Column(c, Float) for c in NUM_FEATURES],
    Column("label", SmallInteger),  # 1 / 0 seulement si le statut est final, sinon NULL
    Column("label_status", String(40), nullable=False),
    Column("label_event_id", Integer),  # silver.maintenance.maintenance_id de la panne visée
    Column("horizon_end", DateTime(timezone=False), nullable=False),
    Column("label_mature_at", DateTime(timezone=False), nullable=False),
    schema=S,
)

split_assignment = Table(
    "split_assignment", Base.metadata,
    Column("machine_code", String(16), primary_key=True),
    Column("prediction_at", DateTime(timezone=False), primary_key=True),
    Column("split_version", String(16), primary_key=True),
    Column("partition", String(16), nullable=False),  # train / validation / test / purge
    schema=S,
)

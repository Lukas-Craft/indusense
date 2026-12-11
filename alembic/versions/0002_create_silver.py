"""create silver

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-11 12:38:52.017961

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0002'
down_revision: Union[str, Sequence[str], None] = '0001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Crée le schéma silver et ses tables 3FN + traçabilité (squelette autogénéré, relu à la main).

    Aucune table Bronze n'est modifiée : les FK de lignage pointent vers les clés (batch_id, source_record_index)
    existantes du Bronze.
    """
    op.execute("CREATE SCHEMA IF NOT EXISTS silver")
    op.create_table('incident_type_ref',
    sa.Column('type_code', sa.String(length=32), nullable=False),
    sa.Column('source_column', sa.String(length=48), nullable=False),
    sa.PrimaryKeyConstraint('type_code'),
    sa.UniqueConstraint('source_column'),
    schema='silver'
    )
    op.create_table('maintenance_type',
    sa.Column('maintenance_type', sa.String(length=16), nullable=False),
    sa.Column('action_type', sa.String(length=32), nullable=False),
    sa.PrimaryKeyConstraint('maintenance_type'),
    sa.UniqueConstraint('action_type'),
    schema='silver'
    )
    op.create_table('shift',
    sa.Column('shift_code', sa.String(length=16), nullable=False),
    sa.Column('start_hour', sa.SmallInteger(), nullable=False),
    sa.Column('end_hour', sa.SmallInteger(), nullable=False),
    sa.PrimaryKeyConstraint('shift_code'),
    schema='silver'
    )
    op.create_table('build_run',
    sa.Column('silver_run_id', sa.Uuid(), nullable=False),
    sa.Column('bronze_batch_id', sa.Uuid(), nullable=False),
    sa.Column('rules_version', sa.Text(), nullable=False),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('ended_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('status', sa.Text(), nullable=False),
    sa.Column('summary', sa.Text(), nullable=True),
    sa.ForeignKeyConstraint(['bronze_batch_id'], ['bronze.ingestion_batch.batch_id'], ),
    sa.PrimaryKeyConstraint('silver_run_id'),
    schema='silver'
    )
    op.create_table('machine',
    sa.Column('machine_code', sa.String(length=16), nullable=False),
    sa.Column('commissioning_date', sa.Date(), nullable=True),
    sa.Column('max_daily_capacity', sa.Integer(), nullable=True),
    sa.Column('max_hourly_capacity_pieces', sa.Integer(), nullable=True),
    sa.Column('model', sa.String(length=32), nullable=True),
    sa.Column('production_line', sa.String(length=16), nullable=True),
    sa.Column('location', sa.String(length=16), nullable=True),
    sa.Column('criticality', sa.String(length=8), nullable=True),
    sa.Column('bronze_batch_id', sa.Uuid(), nullable=False),
    sa.Column('source_record_index', sa.Integer(), nullable=False),
    sa.Column('row_checksum', sa.CHAR(length=64), nullable=False),
    sa.CheckConstraint("criticality IN ('LOW','MEDIUM','HIGH')", name='ck_machine_criticality'),
    sa.ForeignKeyConstraint(['bronze_batch_id', 'source_record_index'], ['bronze.machine.batch_id', 'bronze.machine.source_record_index'], ),
    sa.PrimaryKeyConstraint('machine_code'),
    sa.UniqueConstraint('bronze_batch_id', 'source_record_index'),
    schema='silver'
    )
    op.create_table('transformation_event',
    sa.Column('event_id', sa.BigInteger(), autoincrement=True, nullable=False),
    sa.Column('silver_run_id', sa.Uuid(), nullable=False),
    sa.Column('rule_id', sa.String(length=16), nullable=False),
    sa.Column('bronze_table', sa.Text(), nullable=False),
    sa.Column('bronze_batch_id', sa.Uuid(), nullable=False),
    sa.Column('source_record_index', sa.Integer(), nullable=False),
    sa.Column('row_checksum', sa.CHAR(length=64), nullable=False),
    sa.Column('column_name', sa.Text(), nullable=False),
    sa.Column('value_before', sa.Text(), nullable=True),
    sa.Column('value_after', sa.Text(), nullable=True),
    sa.Column('outcome', sa.Text(), nullable=False),
    sa.ForeignKeyConstraint(['silver_run_id'], ['silver.build_run.silver_run_id'], ),
    sa.PrimaryKeyConstraint('event_id'),
    schema='silver'
    )
    op.create_table('transformation_log',
    sa.Column('log_id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('silver_run_id', sa.Uuid(), nullable=False),
    sa.Column('rule_id', sa.String(length=16), nullable=False),
    sa.Column('rules_version', sa.Text(), nullable=False),
    sa.Column('kind', sa.Text(), nullable=False),
    sa.Column('source', sa.Text(), nullable=False),
    sa.Column('target', sa.Text(), nullable=False),
    sa.Column('description', sa.Text(), nullable=False),
    sa.Column('example', sa.Text(), nullable=True),
    sa.Column('rows_in', sa.Integer(), nullable=False),
    sa.Column('rows_affected', sa.Integer(), nullable=False),
    sa.Column('rows_failed', sa.Integer(), nullable=False),
    sa.Column('justification', sa.Text(), nullable=False),
    sa.Column('validation', sa.Text(), nullable=False),
    sa.ForeignKeyConstraint(['silver_run_id'], ['silver.build_run.silver_run_id'], ),
    sa.PrimaryKeyConstraint('log_id'),
    schema='silver'
    )
    op.create_table('incident',
    sa.Column('incident_id', sa.String(length=16), nullable=False),
    sa.Column('machine_code', sa.String(length=16), nullable=False),
    sa.Column('occurred_at_local', sa.DateTime(), nullable=False),
    sa.Column('severity', sa.SmallInteger(), nullable=True),
    sa.Column('bronze_batch_id', sa.Uuid(), nullable=False),
    sa.Column('source_record_index', sa.Integer(), nullable=False),
    sa.Column('row_checksum', sa.CHAR(length=64), nullable=False),
    sa.CheckConstraint('severity BETWEEN 1 AND 5', name='ck_incident_severity'),
    sa.ForeignKeyConstraint(['bronze_batch_id', 'source_record_index'], ['bronze.releves_incidents.batch_id', 'bronze.releves_incidents.source_record_index'], ),
    sa.ForeignKeyConstraint(['machine_code'], ['silver.machine.machine_code'], ),
    sa.PrimaryKeyConstraint('incident_id'),
    sa.UniqueConstraint('bronze_batch_id', 'source_record_index'),
    schema='silver'
    )
    op.create_table('telemetry',
    sa.Column('telemetry_id', sa.BigInteger(), nullable=False),
    sa.Column('machine_code', sa.String(length=16), nullable=False),
    sa.Column('observed_at_local', sa.DateTime(), nullable=False),
    sa.Column('temperature_c', sa.Numeric(precision=10, scale=3), nullable=True),
    sa.Column('pressure_bar', sa.Numeric(precision=10, scale=3), nullable=True),
    sa.Column('voltage_mean_v', sa.Numeric(precision=10, scale=3), nullable=True),
    sa.Column('rotation_mean_rpm', sa.Numeric(precision=10, scale=3), nullable=True),
    sa.Column('pieces_produced', sa.Integer(), nullable=True),
    sa.ForeignKeyConstraint(['machine_code'], ['silver.machine.machine_code'], ),
    sa.PrimaryKeyConstraint('telemetry_id'),
    sa.UniqueConstraint('machine_code', 'observed_at_local', name='uq_telemetry_machine_heure'),
    schema='silver'
    )
    op.create_table('dedup_decision',
    sa.Column('telemetry_id', sa.BigInteger(), nullable=False),
    sa.Column('silver_run_id', sa.Uuid(), nullable=False),
    sa.Column('rule_id', sa.String(length=16), nullable=False),
    sa.Column('decision', sa.Text(), nullable=False),
    sa.Column('n_sources', sa.SmallInteger(), nullable=False),
    sa.Column('max_spread', sa.Numeric(precision=10, scale=3), nullable=True),
    sa.Column('motivation', sa.Text(), nullable=False),
    sa.ForeignKeyConstraint(['silver_run_id'], ['silver.build_run.silver_run_id'], ),
    sa.ForeignKeyConstraint(['telemetry_id'], ['silver.telemetry.telemetry_id'], ),
    sa.PrimaryKeyConstraint('telemetry_id'),
    schema='silver'
    )
    op.create_table('incident_type',
    sa.Column('incident_id', sa.String(length=16), nullable=False),
    sa.Column('type_code', sa.String(length=32), nullable=False),
    sa.ForeignKeyConstraint(['incident_id'], ['silver.incident.incident_id'], ),
    sa.ForeignKeyConstraint(['type_code'], ['silver.incident_type_ref.type_code'], ),
    sa.PrimaryKeyConstraint('incident_id', 'type_code'),
    schema='silver'
    )
    op.create_table('maintenance',
    sa.Column('maintenance_id', sa.Integer(), nullable=False),
    sa.Column('machine_code', sa.String(length=16), nullable=False),
    sa.Column('maintenance_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('maintenance_type', sa.String(length=16), nullable=False),
    sa.Column('component', sa.String(length=64), nullable=True),
    sa.Column('related_incident_id', sa.String(length=16), nullable=True),
    sa.Column('duration_hours', sa.Numeric(precision=6, scale=2), nullable=True),
    sa.Column('bronze_batch_id', sa.Uuid(), nullable=False),
    sa.Column('source_record_index', sa.Integer(), nullable=False),
    sa.Column('row_checksum', sa.CHAR(length=64), nullable=False),
    sa.ForeignKeyConstraint(['bronze_batch_id', 'source_record_index'], ['bronze.maintenance.batch_id', 'bronze.maintenance.source_record_index'], ),
    sa.ForeignKeyConstraint(['machine_code'], ['silver.machine.machine_code'], ),
    sa.ForeignKeyConstraint(['maintenance_type'], ['silver.maintenance_type.maintenance_type'], ),
    sa.ForeignKeyConstraint(['related_incident_id'], ['silver.incident.incident_id'], ),
    sa.PrimaryKeyConstraint('maintenance_id'),
    sa.UniqueConstraint('bronze_batch_id', 'source_record_index'),
    schema='silver'
    )
    op.create_table('missing_value',
    sa.Column('telemetry_id', sa.BigInteger(), nullable=False),
    sa.Column('variable', sa.String(length=32), nullable=False),
    sa.Column('silver_run_id', sa.Uuid(), nullable=False),
    sa.Column('cause', sa.Text(), nullable=False),
    sa.Column('gap_start_local', sa.DateTime(), nullable=False),
    sa.Column('gap_hours', sa.Integer(), nullable=False),
    sa.Column('decision', sa.Text(), nullable=False),
    sa.ForeignKeyConstraint(['silver_run_id'], ['silver.build_run.silver_run_id'], ),
    sa.ForeignKeyConstraint(['telemetry_id'], ['silver.telemetry.telemetry_id'], ),
    sa.PrimaryKeyConstraint('telemetry_id', 'variable'),
    schema='silver'
    )
    op.create_table('telemetry_source',
    sa.Column('bronze_batch_id', sa.Uuid(), nullable=False),
    sa.Column('source_record_index', sa.Integer(), nullable=False),
    sa.Column('row_checksum', sa.CHAR(length=64), nullable=False),
    sa.Column('telemetry_id', sa.BigInteger(), nullable=False),
    sa.ForeignKeyConstraint(['bronze_batch_id', 'source_record_index'], ['bronze.telemetry.batch_id', 'bronze.telemetry.source_record_index'], ),
    sa.ForeignKeyConstraint(['telemetry_id'], ['silver.telemetry.telemetry_id'], ),
    sa.PrimaryKeyConstraint('bronze_batch_id', 'source_record_index'),
    schema='silver'
    )
    op.create_index(op.f('ix_silver_telemetry_source_telemetry_id'), 'telemetry_source', ['telemetry_id'], unique=False, schema='silver')


def downgrade() -> None:
    """Supprime tout le schéma silver ; le Bronze est intact."""
    op.drop_index(op.f('ix_silver_telemetry_source_telemetry_id'), table_name='telemetry_source', schema='silver')
    op.drop_table('telemetry_source', schema='silver')
    op.drop_table('missing_value', schema='silver')
    op.drop_table('maintenance', schema='silver')
    op.drop_table('incident_type', schema='silver')
    op.drop_table('dedup_decision', schema='silver')
    op.drop_table('telemetry', schema='silver')
    op.drop_table('incident', schema='silver')
    op.drop_table('transformation_log', schema='silver')
    op.drop_table('transformation_event', schema='silver')
    op.drop_table('machine', schema='silver')
    op.drop_table('build_run', schema='silver')
    op.drop_table('shift', schema='silver')
    op.drop_table('maintenance_type', schema='silver')
    op.drop_table('incident_type_ref', schema='silver')
    op.execute("DROP SCHEMA IF EXISTS silver")

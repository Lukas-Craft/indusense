"""create gold

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-16 14:14:28.839096

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0003'
down_revision: Union[str, Sequence[str], None] = '0002'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Crée le schéma gold : build_run, observation (jeu canonique), split_assignment (squelette autogénéré, relu).

    Aucune FK vers silver : un rebuild Silver remplace ses tables ; le lien passe par build_run.silver_run_id.
    """
    op.execute("CREATE SCHEMA IF NOT EXISTS gold")
    op.create_table('build_run',
    sa.Column('gold_run_id', sa.Uuid(), nullable=False),
    sa.Column('silver_run_id', sa.Uuid(), nullable=False),
    sa.Column('rules_version', sa.Text(), nullable=False),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('ended_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('status', sa.Text(), nullable=False),
    sa.Column('summary', sa.Text(), nullable=True),
    sa.PrimaryKeyConstraint('gold_run_id'),
    schema='gold'
    )
    op.create_table('split_assignment',
    sa.Column('machine_code', sa.String(length=16), nullable=False),
    sa.Column('prediction_at', sa.DateTime(), nullable=False),
    sa.Column('split_version', sa.String(length=16), nullable=False),
    sa.Column('partition', sa.String(length=16), nullable=False),
    sa.PrimaryKeyConstraint('machine_code', 'prediction_at', 'split_version'),
    schema='gold'
    )
    op.create_table('observation',
    sa.Column('machine_code', sa.String(length=16), nullable=False),
    sa.Column('prediction_at', sa.DateTime(), nullable=False),
    sa.Column('gold_run_id', sa.Uuid(), nullable=False),
    sa.Column('model', sa.String(length=32), nullable=True),
    sa.Column('criticality', sa.String(length=32), nullable=True),
    sa.Column('temperature_c_last', sa.Float(), nullable=True),
    sa.Column('temperature_c_mean_6h', sa.Float(), nullable=True),
    sa.Column('temperature_c_std_6h', sa.Float(), nullable=True),
    sa.Column('temperature_c_trend_6h', sa.Float(), nullable=True),
    sa.Column('temperature_c_mean_24h', sa.Float(), nullable=True),
    sa.Column('temperature_c_n_missing_6h', sa.Float(), nullable=True),
    sa.Column('pressure_bar_last', sa.Float(), nullable=True),
    sa.Column('pressure_bar_mean_6h', sa.Float(), nullable=True),
    sa.Column('pressure_bar_std_6h', sa.Float(), nullable=True),
    sa.Column('pressure_bar_trend_6h', sa.Float(), nullable=True),
    sa.Column('pressure_bar_mean_24h', sa.Float(), nullable=True),
    sa.Column('pressure_bar_n_missing_6h', sa.Float(), nullable=True),
    sa.Column('voltage_mean_v_last', sa.Float(), nullable=True),
    sa.Column('voltage_mean_v_mean_6h', sa.Float(), nullable=True),
    sa.Column('voltage_mean_v_std_6h', sa.Float(), nullable=True),
    sa.Column('voltage_mean_v_trend_6h', sa.Float(), nullable=True),
    sa.Column('voltage_mean_v_mean_24h', sa.Float(), nullable=True),
    sa.Column('voltage_mean_v_n_missing_6h', sa.Float(), nullable=True),
    sa.Column('rotation_mean_rpm_last', sa.Float(), nullable=True),
    sa.Column('rotation_mean_rpm_mean_6h', sa.Float(), nullable=True),
    sa.Column('rotation_mean_rpm_std_6h', sa.Float(), nullable=True),
    sa.Column('rotation_mean_rpm_trend_6h', sa.Float(), nullable=True),
    sa.Column('rotation_mean_rpm_mean_24h', sa.Float(), nullable=True),
    sa.Column('rotation_mean_rpm_n_missing_6h', sa.Float(), nullable=True),
    sa.Column('pieces_sum_6h', sa.Float(), nullable=True),
    sa.Column('machine_age_days', sa.Float(), nullable=True),
    sa.Column('hours_since_maintenance', sa.Float(), nullable=True),
    sa.Column('hours_since_reactive', sa.Float(), nullable=True),
    sa.Column('incidents_24h', sa.Float(), nullable=True),
    sa.Column('incidents_7d', sa.Float(), nullable=True),
    sa.Column('max_severity_24h', sa.Float(), nullable=True),
    sa.Column('label', sa.SmallInteger(), nullable=True),
    sa.Column('label_status', sa.String(length=40), nullable=False),
    sa.Column('label_event_id', sa.Integer(), nullable=True),
    sa.Column('horizon_end', sa.DateTime(), nullable=False),
    sa.Column('label_mature_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['gold_run_id'], ['gold.build_run.gold_run_id'], ),
    sa.PrimaryKeyConstraint('machine_code', 'prediction_at'),
    schema='gold'
    )


def downgrade() -> None:
    """Supprime le schéma gold (bronze et silver intacts)."""
    op.drop_table('observation', schema='gold')
    op.drop_table('split_assignment', schema='gold')
    op.drop_table('build_run', schema='gold')
    op.execute("DROP SCHEMA IF EXISTS gold")

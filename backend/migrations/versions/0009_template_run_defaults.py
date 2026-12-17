"""template run defaults

Revision ID: 0009
Revises: 0008
Create Date: 2026-12-17 13:30:00
"""
import json

from alembic import op
import sqlalchemy as sa

from app.domain.templates import STANDARD_RUN_DEFAULTS


revision = '0009'
down_revision = '0008'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('study_templates', schema=None) as batch_op:
        batch_op.add_column(sa.Column('run_defaults', sa.JSON(), nullable=False, server_default='{}'))
    op.execute(sa.text("UPDATE study_templates SET run_defaults = :d").bindparams(d=json.dumps(STANDARD_RUN_DEFAULTS)))


def downgrade() -> None:
    with op.batch_alter_table('study_templates', schema=None) as batch_op:
        batch_op.drop_column('run_defaults')

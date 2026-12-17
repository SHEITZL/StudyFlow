"""assay set version

Revision ID: 0008
Revises: 0007
Create Date: 2026-12-17 12:00:00
"""
from alembic import op
import sqlalchemy as sa


revision = '0008'
down_revision = '0007'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('assay_sets', schema=None) as batch_op:
        batch_op.add_column(sa.Column('version', sa.Integer(), nullable=False, server_default='1'))


def downgrade() -> None:
    with op.batch_alter_table('assay_sets', schema=None) as batch_op:
        batch_op.drop_column('version')

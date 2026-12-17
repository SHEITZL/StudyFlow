"""template id prefix for system-generated study codes

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-17 11:30:00
"""
from alembic import op
import sqlalchemy as sa

from app.domain.study_code import suggest_prefix


revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table('study_templates', schema=None) as batch_op:
        batch_op.add_column(sa.Column('id_prefix', sa.String(length=12), nullable=False, server_default=''))

    # Vorhandene Vorlagen erhalten einen Kürzelvorschlag, der im Vorlagen-Editor geändert werden kann
    conn = op.get_bind()
    taken: set[str] = set()
    for tid, name in conn.execute(sa.text("SELECT id, name FROM study_templates ORDER BY id")).fetchall():
        prefix = suggest_prefix(name, taken)
        taken.add(prefix)
        conn.execute(sa.text("UPDATE study_templates SET id_prefix = :p WHERE id = :id"), {"p": prefix, "id": tid})


def downgrade() -> None:
    with op.batch_alter_table('study_templates', schema=None) as batch_op:
        batch_op.drop_column('id_prefix')

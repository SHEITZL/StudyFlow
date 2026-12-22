"""Persist planning groups on individual study runs."""

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("study_runs", sa.Column("run_group_id", sa.String(50), nullable=False, server_default=""))


def downgrade() -> None:
    with op.batch_alter_table("study_runs") as batch_op:
        batch_op.drop_column("run_group_id")

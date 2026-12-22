"""Optional run plan for study templates."""

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("study_templates", sa.Column("run_plan", sa.JSON(), nullable=False, server_default="[]"))


def downgrade() -> None:
    with op.batch_alter_table("study_templates") as batch_op:
        batch_op.drop_column("run_plan")

"""checkpoint timing for the trace waterfall

Revision ID: 0002
Revises: 0001
"""
import sqlalchemy as sa

from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("agent_checkpoints", sa.Column("started_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("agent_checkpoints", sa.Column("duration_ms", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("agent_checkpoints", "duration_ms")
    op.drop_column("agent_checkpoints", "started_at")

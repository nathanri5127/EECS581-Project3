"""add goals table (Req 30 - Financial Goals Creation)

Revision ID: a7c3e9d2f1b4
Revises: 9c1f5a2e8b7d
Create Date: 2026-12-11

The name and amounts are encrypted (stored as LargeBinary), like the
transaction columns from 9c1f5a2e8b7d. The target date is a plain date.
"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "a7c3e9d2f1b4"
down_revision = "9c1f5a2e8b7d"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "goals",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.LargeBinary(), nullable=False),
        sa.Column("target_amount", sa.LargeBinary(), nullable=False),
        sa.Column("saved_amount", sa.LargeBinary(), nullable=False),
        sa.Column("target_date", sa.Date(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_goals_user_id", "goals", ["user_id"])


def downgrade():
    op.drop_index("ix_goals_user_id", table_name="goals")
    op.drop_table("goals")

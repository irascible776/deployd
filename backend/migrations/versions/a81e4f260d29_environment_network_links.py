"""Persist explicitly permitted production environment callers.

Revision ID: a81e4f260d29
Revises: d527982dffaa
"""

from alembic import op
import sqlalchemy as sa

revision = "a81e4f260d29"
down_revision = "d527982dffaa"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "environments",
        sa.Column(
            "allowed_caller_environment_ids",
            sa.JSON(),
            nullable=False,
            server_default=sa.text("'[]'::json"),
        ),
    )


def downgrade() -> None:
    op.drop_column("environments", "allowed_caller_environment_ids")

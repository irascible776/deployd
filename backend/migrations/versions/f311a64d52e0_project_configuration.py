"""Project build defaults and versioned variable deletion."""

from alembic import op
import sqlalchemy as sa

revision = "f311a64d52e0"
down_revision = "a81e4f260d29"


def upgrade() -> None:
    op.add_column("projects", sa.Column("rollout_timeout_seconds", sa.Integer()))
    op.add_column("projects", sa.Column("public_build_args", sa.JSON(), nullable=False,
                                        server_default=sa.text("'{}'::json")))
    op.drop_constraint("ck_env_var_kind", "environment_variables", type_="check")
    op.create_check_constraint("ck_env_var_kind", "environment_variables",
                               "kind IN ('config', 'secret', 'deleted')")


def downgrade() -> None:
    # Retain earlier versions only when the current key has not been deleted.
    op.execute("""DELETE FROM environment_variables v USING environment_variables d
                  WHERE d.kind = 'deleted' AND d.environment_id = v.environment_id
                  AND d.key = v.key AND v.version <= d.version""")
    op.drop_constraint("ck_env_var_kind", "environment_variables", type_="check")
    op.create_check_constraint("ck_env_var_kind", "environment_variables",
                               "kind IN ('config', 'secret')")
    op.drop_column("projects", "public_build_args")
    op.drop_column("projects", "rollout_timeout_seconds")

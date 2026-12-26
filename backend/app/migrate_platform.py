"""Upgrade the schema and reject restored data with incompatible keys."""

from alembic import command
from alembic.config import Config
from sqlalchemy import select

from app.auth.secrets_cipher import decrypt_secret_value
from app.db.database import get_session_factory
from app.db.models import EnvironmentVariable


def main() -> None:
    command.upgrade(Config("alembic.ini"), "head")
    with get_session_factory()() as session:
        secrets = select(EnvironmentVariable.encrypted_value).where(
            EnvironmentVariable.kind == "secret"
        )
        for encrypted in session.scalars(secrets):
            decrypt_secret_value(encrypted)


if __name__ == "__main__":
    main()

"""Symmetric encryption for secret values stored in PostgreSQL (ADR 004)."""

from __future__ import annotations

import base64
import hashlib

from cryptography.fernet import Fernet, InvalidToken

from app.config import GhostShipSettings, get_settings
from app.errors import PermanentDeploymentError


def build_fernet_cipher(settings: GhostShipSettings | None = None) -> Fernet:
    cfg = settings or get_settings()
    raw_key = cfg.secrets_master_key.strip()
    if not raw_key:
        if cfg.environment != "local":
            raise PermanentDeploymentError(
                "MISSING_SECRETS_MASTER_KEY",
                "SECRETS_MASTER_KEY must be configured outside local development",
            )
        # Derive a deterministic local-only Fernet key from session signing key.
        digest = hashlib.sha256(f"local-secrets:{cfg.session_signing_key}".encode()).digest()
        return Fernet(base64.urlsafe_b64encode(digest))

    return Fernet(raw_key.encode("utf-8"))


def encrypt_secret_value(plain_value: str, settings: GhostShipSettings | None = None) -> str:
    cipher = build_fernet_cipher(settings)
    return cipher.encrypt(plain_value.encode("utf-8")).decode("ascii")


def decrypt_secret_value(encrypted_value: str, settings: GhostShipSettings | None = None) -> str:
    cipher = build_fernet_cipher(settings)
    try:
        return cipher.decrypt(encrypted_value.encode("ascii")).decode("utf-8")
    except InvalidToken as error:
        raise PermanentDeploymentError(
            "SECRET_DECRYPTION_FAILED",
            "Stored secret could not be decrypted with the current SECRETS_MASTER_KEY",
        ) from error


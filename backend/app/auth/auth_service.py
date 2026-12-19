"""Single-operator authentication using scrypt password hashing and signed session cookies."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
import uuid

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import GhostShipSettings, get_settings
from app.db.database import get_db_session
from app.db.models import User


def hash_password(plain_password: str) -> str:
    """Hash password with per-user random salt using Python stdlib scrypt."""
    salt = secrets.token_bytes(16)
    derived = hashlib.scrypt(
        plain_password.encode("utf-8"),
        salt=salt,
        n=2**14,
        r=8,
        p=1,
        dklen=32,
    )
    return f"scrypt${base64.b64encode(salt).decode()}${base64.b64encode(derived).decode()}"


def verify_password(plain_password: str, stored_hash: str) -> bool:
    parts = stored_hash.split("$")
    if len(parts) != 3 or parts[0] != "scrypt":
        return False

    salt = base64.b64decode(parts[1])
    expected = base64.b64decode(parts[2])
    derived = hashlib.scrypt(
        plain_password.encode("utf-8"),
        salt=salt,
        n=2**14,
        r=8,
        p=1,
        dklen=len(expected),
    )
    return hmac.compare_digest(derived, expected)


def create_signed_session_token(
    user_id: uuid.UUID,
    email: str,
    settings: GhostShipSettings,
    *,
    now_timestamp: int | None = None,
) -> str:
    issued_at = int(time.time()) if now_timestamp is None else now_timestamp
    payload = {
        "uid": str(user_id),
        "email": email,
        "iat": issued_at,
        "exp": issued_at + settings.session_ttl_seconds,
    }
    encoded_payload = base64.urlsafe_b64encode(
        json.dumps(payload, separators=(",", ":")).encode("utf-8")
    ).decode("ascii")
    signature = hmac.new(
        settings.session_signing_key.encode("utf-8"),
        encoded_payload.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    return f"{encoded_payload}.{signature}"


def verify_signed_session_token(
    token: str,
    settings: GhostShipSettings,
    *,
    now_timestamp: int | None = None,
) -> dict[str, str | int] | None:
    if "." not in token:
        return None
    encoded_payload, provided_sig = token.rsplit(".", 1)
    expected_sig = hmac.new(
        settings.session_signing_key.encode("utf-8"),
        encoded_payload.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(provided_sig, expected_sig):
        return None

    try:
        payload = json.loads(base64.urlsafe_b64decode(encoded_payload.encode("ascii")).decode())
    except (ValueError, UnicodeDecodeError):
        return None

    current_time = int(time.time()) if now_timestamp is None else now_timestamp
    if int(payload.get("exp", 0)) < current_time:
        return None
    return payload


def seed_default_operator_user(session: Session, settings: GhostShipSettings) -> User:
    """Ensure the configured operator account exists (idempotent on startup/CLI seed)."""
    existing = session.execute(
        select(User).where(User.email == settings.operator_email)
    ).scalar_one_or_none()
    if existing is not None:
        return existing

    user = User(
        email=settings.operator_email,
        password_hash=hash_password(settings.operator_password),
        role="operator",
    )
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


def get_current_operator(
    request: Request,
    db_session: Session = Depends(get_db_session),
) -> User:
    settings = get_settings()
    token = request.cookies.get(settings.session_cookie_name)
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )

    payload = verify_signed_session_token(token, settings)
    if payload is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired or invalid",
        )

    try:
        user_id = uuid.UUID(str(payload["uid"]))
    except ValueError as error:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Malformed session identity",
        ) from error

    user = db_session.get(User, user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Account no longer exists",
        )
    return user


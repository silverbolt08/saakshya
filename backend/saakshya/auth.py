"""Users, scrypt password hashes, HS256 JWTs and per-route permissions."""

import base64
import hashlib
import hmac
import os
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Literal

import jwt
import yaml
from fastapi import Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from saakshya.api.app import get_session
from saakshya.audit import append_event
from saakshya.domain import Role
from saakshya.models import User
from saakshya.settings import Settings

DEV_JWT_SECRET = "saakshya-dev-only-secret-not-for-production-0123456789"
MIN_SECRET_BYTES = 32

Permission = Literal["read", "run", "comment", "review", "submit", "approve"]

_MAKER: frozenset[Permission] = frozenset({"read", "run", "comment", "submit"})
ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.analyst: _MAKER,
    Role.reviewer: _MAKER | {"review"},
    Role.approver: _MAKER | {"review", "approve"},
    Role.viewer: frozenset({"read"}),
}

_SCRYPT_N, _SCRYPT_R, _SCRYPT_P = 16384, 8, 1


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=32)


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    digest = _scrypt(password, salt, _SCRYPT_N, _SCRYPT_R, _SCRYPT_P)
    return (
        f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}"
        f"${base64.b64encode(salt).decode('ascii')}${base64.b64encode(digest).decode('ascii')}"
    )


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt, digest = stored.split("$")
        if scheme != "scrypt":
            return False
        want = base64.b64decode(digest)
        got = _scrypt(password, base64.b64decode(salt), int(n), int(r), int(p))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got, want)


# Verified against when the user is unknown, so both login failures cost the same.
_DUMMY_HASH = hash_password("not-a-real-password")


def jwt_secret(settings: Settings) -> str:
    configured = settings.jwt_secret.get_secret_value() if settings.jwt_secret else ""
    if configured.strip():
        secret = configured
    elif settings.dev:
        secret = DEV_JWT_SECRET
    else:
        raise RuntimeError("SAAKSHYA_JWT_SECRET is not set (set SAAKSHYA_DEV=1 for the dev default)")
    if len(secret.encode("utf-8")) < MIN_SECRET_BYTES:
        raise RuntimeError(f"SAAKSHYA_JWT_SECRET must be at least {MIN_SECRET_BYTES} bytes")
    return secret


def issue_token(user: User, settings: Settings, *, now: datetime | None = None) -> str:
    now = now or datetime.now(UTC)
    claims = {
        "sub": user.username,
        "role": user.role.value,
        "iat": now,
        "exp": now + timedelta(minutes=settings.jwt_ttl_minutes),
    }
    return jwt.encode(claims, jwt_secret(settings), algorithm="HS256")


def decode_token(token: str, settings: Settings) -> dict:
    return jwt.decode(
        token,
        jwt_secret(settings),
        algorithms=["HS256"],
        options={"require": ["exp", "sub", "role"]},
    )


@dataclass(frozen=True)
class CurrentUser:
    username: str
    display_name: str
    role: Role

    @property
    def clearance(self) -> Literal["internal", "dcm_only"]:
        return "internal" if self.role == Role.viewer else "dcm_only"

    def can(self, p: Permission) -> bool:
        return p in ROLE_PERMISSIONS[self.role]

    def public(self) -> dict:
        return {
            "username": self.username,
            "display_name": self.display_name,
            "role": self.role.value,
            "clearance": self.clearance,
        }


def current_user(request: Request, session: Session = Depends(get_session)) -> CurrentUser:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(401, "not authenticated", headers={"WWW-Authenticate": "Bearer"})
    try:
        claims = decode_token(token.strip(), request.app.state.settings)
    except jwt.PyJWTError:
        raise HTTPException(
            401, "invalid token", headers={"WWW-Authenticate": "Bearer"}
        ) from None
    user = session.scalars(select(User).where(User.username == claims["sub"])).first()
    if user is None or not user.active:
        raise HTTPException(401, "invalid token", headers={"WWW-Authenticate": "Bearer"})
    return CurrentUser(user.username, user.display_name, user.role)


def require(p: Permission) -> Callable[..., CurrentUser]:
    def dependency(user: CurrentUser = Depends(current_user)) -> CurrentUser:
        if not user.can(p):
            raise HTTPException(403, f"role {user.role.value} lacks permission {p}")
        return user

    return dependency


class _UserEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    username: str
    display_name: str
    role: Role
    password_hash: str
    active: bool = True


class _UsersFile(BaseModel):
    model_config = ConfigDict(extra="forbid")

    users: list[_UserEntry]


def sync_users(session: Session, path: Path) -> list[str]:
    """Insert or update users from the YAML file; returns the usernames that changed.

    Writes one `user.synced` event per change (never the hash); caller commits.
    """
    with open(path, encoding="utf-8") as f:
        entries = _UsersFile.model_validate(yaml.safe_load(f)).users
    changed: list[str] = []
    for e in entries:
        user = session.scalars(select(User).where(User.username == e.username)).first()
        before = None
        if user is None:
            user = User(username=e.username)
            session.add(user)
        else:
            if (user.display_name, user.role, user.password_hash, user.active) == (
                e.display_name, e.role, e.password_hash, e.active,
            ):  # fmt: skip
                continue
            before = {"username": user.username, "role": user.role.value, "active": user.active}
        user.display_name = e.display_name
        user.role = e.role
        user.password_hash = e.password_hash
        user.active = e.active
        session.flush()
        append_event(
            session,
            case_id=None,
            actor="system",
            action="user.synced",
            entity_type="user",
            entity_id=e.username,
            before=before,
            after={"username": e.username, "role": e.role.value, "active": e.active},
        )
        changed.append(e.username)
    return changed

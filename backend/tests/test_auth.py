from datetime import UTC, datetime, timedelta
from pathlib import Path

import jwt
import pytest

from saakshya.api.app import create_app
from saakshya.auth import (
    ROLE_PERMISSIONS,
    decode_token,
    hash_password,
    issue_token,
    sync_users,
    verify_password,
)
from saakshya.domain import Role
from saakshya.models import AuditEvent, User

USERS = Path(__file__).resolve().parents[2] / "config" / "users.yaml"


def _user(role=Role.reviewer) -> User:
    return User(username="vikram.reviewer", display_name="V", role=role, password_hash="x")


def test_hash_roundtrip_and_salted():
    a, b = hash_password("s3cret"), hash_password("s3cret")
    assert a != b and a.startswith("scrypt$16384$8$1$")
    assert verify_password("s3cret", a) and verify_password("s3cret", b)
    assert not verify_password("other", a)
    assert not verify_password("s3cret", "garbage")


def test_token_roundtrip(settings):
    claims = decode_token(issue_token(_user(), settings), settings)
    assert claims["sub"] == "vikram.reviewer" and claims["role"] == "reviewer"
    assert {"iat", "exp"} <= claims.keys()


def test_expired_token_rejected(settings):
    old = datetime.now(UTC) - timedelta(minutes=481)
    with pytest.raises(jwt.PyJWTError):
        decode_token(issue_token(_user(), settings, now=old), settings)


def test_alg_none_and_wrong_secret_rejected(settings):
    now = datetime.now(UTC)
    claims = {"sub": "x", "role": "approver", "iat": now, "exp": now + timedelta(minutes=5)}
    forged = jwt.encode(claims, "another-secret-of-at-least-32-bytes!!", algorithm="HS256")
    unsigned = jwt.encode(claims, None, algorithm="none")
    for bad in (forged, unsigned):
        with pytest.raises(jwt.PyJWTError):
            decode_token(bad, settings)


def test_no_secret_without_dev_flag(settings):
    with pytest.raises(RuntimeError, match="SAAKSHYA_JWT_SECRET is not set"):
        create_app(settings.model_copy(update={"jwt_secret": None, "dev": False}))
    assert create_app(settings.model_copy(update={"dev": True})) is not None


def test_blank_secret_is_unset(settings):
    from saakshya.settings import Settings

    blank = Settings(_env_file=None, jwt_secret="  ", dev=False,
                     storage_dir=settings.storage_dir, db_url=settings.db_url)  # fmt: skip
    assert blank.jwt_secret is None
    with pytest.raises(RuntimeError, match="not set"):
        create_app(blank)


def test_short_secret_rejected(settings):
    from pydantic import SecretStr

    with pytest.raises(RuntimeError, match="at least 32"):
        create_app(settings.model_copy(update={"jwt_secret": SecretStr("x" * 16)}))


def test_sync_users_inserts_then_noop(session):
    assert len(sync_users(session, USERS)) == 5
    session.commit()
    assert session.query(AuditEvent).filter_by(action="user.synced").count() == 5
    assert sync_users(session, USERS) == []
    session.commit()
    events = session.query(AuditEvent).all()
    assert len(events) == 5
    assert not any("scrypt$" in (e.after_json or "") + (e.before_json or "") for e in events)


def test_permissions_table():
    base = {"read", "run", "comment", "submit"}
    assert ROLE_PERMISSIONS == {
        Role.analyst: frozenset(base),
        Role.reviewer: frozenset(base | {"review"}),
        Role.approver: frozenset(base | {"review", "approve"}),
        Role.viewer: frozenset({"read"}),
    }

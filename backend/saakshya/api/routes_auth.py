from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from saakshya.api.app import get_session
from saakshya.auth import _DUMMY_HASH, CurrentUser, current_user, issue_token, verify_password
from saakshya.models import User

router = APIRouter(tags=["auth"])


class LoginIn(BaseModel):
    username: str
    password: str


@router.get("/health")
def health() -> dict:
    return {"ok": True}


@router.post("/auth/login")
def login(body: LoginIn, request: Request, session: Session = Depends(get_session)) -> dict:
    user = session.scalars(select(User).where(User.username == body.username)).first()
    ok = verify_password(body.password, user.password_hash if user else _DUMMY_HASH)
    if user is None or not user.active or not ok:
        raise HTTPException(401, "invalid credentials")
    me = CurrentUser(user.username, user.display_name, user.role)
    return {
        "access_token": issue_token(user, request.app.state.settings),
        "token_type": "bearer",
        "user": me.public(),
    }


@router.get("/auth/me")
def me(user: CurrentUser = Depends(current_user)) -> dict:
    return user.public()

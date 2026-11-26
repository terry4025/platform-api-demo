from __future__ import annotations

from fastapi import APIRouter, Depends
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select
from sqlalchemy.orm import Session

from ..db import get_db
from ..errors import AppError
from ..models import User
from ..schemas import LoginIn, TokenOut, UserOut
from ..security import create_access_token, get_current_user, verify_password

router = APIRouter(prefix="/auth", tags=["인증"])


def _authenticate(db: Session, email: str, password: str) -> User:
    user = db.scalar(select(User).where(User.email == email.strip().lower()))
    if user is None or not verify_password(password, user.password_hash):
        raise AppError(401, "INVALID_CREDENTIALS", "이메일 또는 비밀번호가 올바르지 않습니다")
    return user


@router.post("/login", response_model=TokenOut, summary="로그인 (JSON)")
def login(body: LoginIn, db: Session = Depends(get_db)) -> TokenOut:
    """이메일·비밀번호로 로그인해 JWT 액세스 토큰을 발급합니다.

    데모 계정: `admin@demo.kr` / `ops@demo.kr` / `supplier@demo.kr` / `customer@demo.kr` (비밀번호 `demo1234`)
    """
    user = _authenticate(db, body.email, body.password)
    return TokenOut(access_token=create_access_token(user), user=UserOut.model_validate(user))


@router.post("/token", response_model=TokenOut, summary="로그인 (OAuth2 폼 · Swagger Authorize 용)")
def token(form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)) -> TokenOut:
    """Swagger 상단 **Authorize** 버튼에서 username 칸에 이메일을 입력하면 됩니다."""
    user = _authenticate(db, form.username, form.password)
    return TokenOut(access_token=create_access_token(user), user=UserOut.model_validate(user))


@router.get("/me", response_model=UserOut, summary="내 정보")
def me(user: User = Depends(get_current_user)) -> User:
    return user

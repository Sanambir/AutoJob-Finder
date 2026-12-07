"""
Auth router: register, login, /me, email verification, forgot/reset password.
"""
import hashlib
import hmac
import secrets
from datetime import datetime, timedelta

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, EmailStr
from typing import Optional
from sqlalchemy.orm import Session

from config import ACCESS_TOKEN_EXPIRE_MINUTES, COOKIE_SECURE
from database import get_db
from limiter import limiter
from models import User
from services.auth_service import (
    _hash_token, authenticate_user, create_access_token, create_user,
    generate_verification_token, get_current_user, hash_password,
    revoke_sessions, validate_new_password,
)
from services.email_service import send_reset_email, send_verification_email

router = APIRouter(prefix="/auth", tags=["Auth"])

RESET_CODE_TTL_MINUTES = 15
MAX_RESET_ATTEMPTS     = 5


def set_auth_cookie(response: Response, user: User) -> None:
    """Issue a JWT for the user's current token_version as an httpOnly cookie."""
    token = create_access_token({"sub": user.id, "tv": user.token_version or 0})
    response.set_cookie(
        key="access_token",
        value=token,
        httponly=True,
        secure=COOKIE_SECURE,       # True in production (HTTPS), False in local dev
        samesite="lax",
        max_age=ACCESS_TOKEN_EXPIRE_MINUTES * 60,
        path="/",
    )


def _hash_reset_code(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


# Kept for existing imports (user_router uses it for email changes).
_send_verification_email = send_verification_email


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str
    name: str


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class TokenResponse(BaseModel):
    user_id: str
    name: str
    email: str


class UserResponse(BaseModel):
    id: str
    email: str
    name: str
    match_threshold: int
    is_verified: bool
    is_admin: bool
    tier: str = "free"
    daily_searches_used: int = 0
    target_title: Optional[str] = None


@router.post("/register", response_model=TokenResponse, status_code=201)
@limiter.limit("5/minute")
def register(
    request: Request,
    payload: RegisterRequest,
    response: Response,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Name cannot be empty")
    user, raw_token = create_user(db, email=payload.email, name=name[:100], password=payload.password)
    set_auth_cookie(response, user)
    background_tasks.add_task(send_verification_email, user.email, user.name, raw_token)
    return TokenResponse(user_id=user.id, name=user.name, email=user.email)


@router.post("/login", response_model=TokenResponse)
@limiter.limit("10/minute")
def login(request: Request, payload: LoginRequest, response: Response, db: Session = Depends(get_db)):
    user = authenticate_user(db, email=payload.email, password=payload.password)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect email or password",
        )
    set_auth_cookie(response, user)
    return TokenResponse(user_id=user.id, name=user.name, email=user.email)


@router.post("/logout")
def logout(
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Invalidate every session for this user and clear the auth cookie."""
    revoke_sessions(current_user)
    db.commit()
    response.delete_cookie(
        key="access_token",
        path="/",
        httponly=True,
        secure=COOKIE_SECURE,
        samesite="lax",
    )
    return {"message": "Logged out"}


@router.get("/me", response_model=UserResponse)
def me(current_user: User = Depends(get_current_user)):
    return UserResponse(
        id=current_user.id,
        email=current_user.email,
        name=current_user.name,
        match_threshold=current_user.match_threshold,
        is_verified=bool(current_user.is_verified),
        is_admin=bool(current_user.is_admin),
        tier=current_user.tier or "free",
        daily_searches_used=current_user.daily_searches_used or 0,
        target_title=current_user.target_title,
    )


# ── Email Verification ────────────────────────────────────────────────────────

@router.get("/verify-email")
def verify_email(token: str, db: Session = Depends(get_db)):
    """Verify a user's email address using the token from the link."""
    user = db.query(User).filter(User.verification_token == _hash_token(token)).first()
    if not user:
        raise HTTPException(status_code=400, detail="Invalid or expired verification link")
    user.is_verified = True
    user.verification_token = None
    db.commit()
    return {"message": "Email verified! You're all set."}


@router.post("/resend-verification")
@limiter.limit("3/10minute")
def resend_verification(
    request: Request,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Resend the verification email for the logged-in user."""
    if current_user.is_verified:
        return {"message": "Email is already verified"}
    raw_token, hashed_token = generate_verification_token()
    current_user.verification_token = hashed_token
    db.commit()
    background_tasks.add_task(send_verification_email, current_user.email, current_user.name, raw_token)
    return {"message": "Verification email sent"}


# ── Password Reset ───────────────────────────────────────────────────────────

class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    email: EmailStr
    code: str
    new_password: str


_GENERIC_FORGOT_MESSAGE = "If an account exists for that email, a reset code has been sent."


@router.post("/forgot-password")
@limiter.limit("3/10minute")
def forgot_password(
    request: Request,
    payload: ForgotPasswordRequest,
    background_tasks: BackgroundTasks,
    db: Session = Depends(get_db),
):
    """Send a 6-digit reset code to the user's email."""
    user = db.query(User).filter(User.email == payload.email).first()
    if not user:
        return {"message": _GENERIC_FORGOT_MESSAGE}   # don't reveal whether the email exists

    code = str(secrets.randbelow(900000) + 100000)
    user.password_reset_token = _hash_reset_code(code)
    user.reset_token_expiry   = datetime.utcnow() + timedelta(minutes=RESET_CODE_TTL_MINUTES)
    user.reset_attempts       = 0
    db.commit()

    background_tasks.add_task(send_reset_email, user.email, code)
    return {"message": _GENERIC_FORGOT_MESSAGE}


@router.post("/reset-password")
@limiter.limit("10/minute")
def reset_password(request: Request, payload: ResetPasswordRequest, db: Session = Depends(get_db)):
    """Validate the 6-digit code and set a new password.

    A code allows MAX_RESET_ATTEMPTS wrong guesses, then it is destroyed and
    the user has to request a new one.
    """
    invalid = HTTPException(status_code=400, detail="Invalid or expired reset code")

    user = db.query(User).filter(User.email == payload.email).first()
    if not user or not user.password_reset_token:
        raise invalid

    if user.reset_token_expiry and datetime.utcnow() > user.reset_token_expiry.replace(tzinfo=None):
        user.password_reset_token = None
        user.reset_token_expiry = None
        db.commit()
        raise invalid

    if not hmac.compare_digest(user.password_reset_token, _hash_reset_code(payload.code.strip())):
        user.reset_attempts = (user.reset_attempts or 0) + 1
        if user.reset_attempts >= MAX_RESET_ATTEMPTS:
            user.password_reset_token = None
            user.reset_token_expiry = None
            db.commit()
            raise HTTPException(
                status_code=400,
                detail="Too many incorrect codes. Request a new reset code.",
            )
        db.commit()
        raise invalid

    validate_new_password(payload.new_password)

    user.hashed_password      = hash_password(payload.new_password)
    user.password_reset_token = None
    user.reset_token_expiry   = None
    user.reset_attempts       = 0
    user.failed_login_attempts = 0
    user.locked_until          = None
    revoke_sessions(user)      # log out every existing session
    db.commit()

    return {"message": "Password updated successfully. You can now log in."}

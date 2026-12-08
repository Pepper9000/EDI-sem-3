import logging
import sqlite3
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from services import auth, db
from services.limiter import limiter
from services.profile_pictures import validate_and_normalize_profile_picture
from services.state import get_active_db_path, get_current_user

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["auth"])


class RegisterRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=50)
    password: str = Field(..., min_length=12, max_length=128)
    email: str | None = Field(default=None, max_length=120)


class LoginRequest(BaseModel):
    username: str
    password: str


class UserProfileResponse(BaseModel):
    id: int
    username: str
    email: str | None = None
    profile_picture: str | None = None
    created_at: str | None = None


class ProfilePictureUpdateRequest(BaseModel):
    image_data: str = Field(..., min_length=16, max_length=3_200_000)


def _build_user_profile(user: dict[str, Any]) -> UserProfileResponse:
    return UserProfileResponse(
        id=user["id"],
        username=user["username"],
        email=user.get("email"),
        profile_picture=user.get("profile_picture"),
        created_at=str(user.get("created_at") or ""),
    )


class TokenResponse(BaseModel):
    access_token: str
    refresh_token: str | None = None
    token_type: str = "bearer"
    user: UserProfileResponse


class RefreshTokenRequest(BaseModel):
    refresh_token: str


@router.post("/register", response_model=TokenResponse)
@limiter.limit("3/minute")
def register(request: Request, body: RegisterRequest):
    clean_username = auth.validate_username_policy(body.username)
    auth.validate_password_policy(body.password)

    active_db = get_active_db_path()
    db.init_db(active_db)

    # Consistent generic registration conflict response prevents account enumeration
    existing_user = db.get_user_by_username(clean_username, db_path=active_db)
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Username or email is already taken",
        )

    clean_email = body.email.strip() if body.email else None
    if clean_email:
        existing_email = db.get_user_by_email(clean_email, db_path=active_db)
        if existing_email:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Username or email is already taken",
            )

    hashed = auth.hash_password(body.password)

    try:
        user_id = db.create_user(
            username=clean_username,
            email=clean_email,
            hashed_password=hashed,
            is_active=True,
            db_path=active_db,
        )
    except sqlite3.IntegrityError as exc:
        err_msg = str(exc).lower()
        if "unique constraint failed" in err_msg and ("users.username" in err_msg or "users.email" in err_msg):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Username or email is already taken",
            ) from exc
        logger.error("Database integrity error during user creation: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Database error: An internal database error occurred.",
        ) from exc
    except Exception as exc:
        logger.error("Unexpected database error during user creation: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Database error: An internal database error occurred.",
        ) from exc

    # Initialize default settings for user
    db.init_user_default_settings(user_id, db_path=active_db)

    new_user = db.get_user_by_id(user_id, db_path=active_db)
    token_ver = new_user.get("token_version", 1) if new_user else 1

    # Issue access token for instant session
    token = auth.create_access_token(user_id=user_id, username=clean_username, token_version=token_ver)
    refresh_token = auth.create_refresh_token(user_id=user_id, username=clean_username, token_version=token_ver)

    return TokenResponse(
        access_token=token,
        refresh_token=refresh_token,
        token_type="bearer",
        user=_build_user_profile(new_user),
    )


@router.post("/login", response_model=TokenResponse)
@limiter.limit("5/minute")
def login(request: Request, body: LoginRequest):
    username = (body.username or "").strip()
    password = body.password or ""

    if not username or not password:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    active_db = get_active_db_path()
    db.init_db(active_db)
    user = db.get_user_by_username(username, db_path=active_db)

    # If user does not exist or has no password set (e.g. unclaimed legacy owner),
    # execute dummy password verification to ensure identical response timing.
    if not user or not user.get("hashed_password"):
        auth.verify_dummy_password(password)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not auth.verify_password(password, user["hashed_password"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if not user.get("is_active", 1):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account is inactive",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token_ver = user.get("token_version", 1)
    token = auth.create_access_token(user_id=user["id"], username=user["username"], token_version=token_ver)
    refresh_token = auth.create_refresh_token(user_id=user["id"], username=user["username"], token_version=token_ver)

    return TokenResponse(
        access_token=token,
        refresh_token=refresh_token,
        token_type="bearer",
        user=_build_user_profile(user),
    )


@router.post("/refresh", response_model=TokenResponse)
@limiter.limit("20/minute")
def refresh_session(request: Request, body: RefreshTokenRequest):
    payload = auth.decode_refresh_token(body.refresh_token)
    try:
        user_id = int(payload["sub"])
    except (KeyError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid refresh token claims",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    active_db = get_active_db_path()
    user = db.get_user_by_id(user_id, db_path=active_db)
    if not user or not user.get("is_active", 1):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User account is inactive or not found",
            headers={"WWW-Authenticate": "Bearer"},
        )

    expected_version = user.get("token_version", 1)
    if payload.get("token_version") != expected_version:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session has been revoked",
            headers={"WWW-Authenticate": "Bearer"},
        )

    new_access_token = auth.create_access_token(
        user_id=user["id"], username=user["username"], token_version=expected_version
    )
    new_refresh_token = auth.create_refresh_token(
        user_id=user["id"], username=user["username"], token_version=expected_version
    )

    return TokenResponse(
        access_token=new_access_token,
        refresh_token=new_refresh_token,
        token_type="bearer",
        user=_build_user_profile(user),
    )


@router.post("/logout")
def logout(current_user: dict[str, Any] = Depends(get_current_user)):
    """Invalidate all outstanding access tokens for the authenticated user by incrementing token_version.

    Note: This server-side token revocation invalidates all active sessions/tokens
    for this user across all devices and browser tabs, not just the current tab.
    """
    active_db = get_active_db_path()
    db.increment_token_version(current_user["id"], db_path=active_db)
    return {"message": "Successfully logged out. All active sessions have been invalidated."}


@router.get("/me", response_model=UserProfileResponse)
def get_me(current_user: dict[str, Any] = Depends(get_current_user)):
    return _build_user_profile(current_user)


@router.put("/profile-picture", response_model=UserProfileResponse)
def update_profile_picture(
    body: ProfilePictureUpdateRequest,
    current_user: dict[str, Any] = Depends(get_current_user),
):
    """Validate and save a profile picture strictly for the authenticated user."""
    try:
        normalized_picture = validate_and_normalize_profile_picture(body.image_data)
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
        ) from exc

    active_db = get_active_db_path()
    updated = db.update_user_profile_picture(
        current_user["id"], normalized_picture, db_path=active_db
    )
    if not updated:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User account not found",
        )

    refreshed_user = db.get_user_by_id(current_user["id"], db_path=active_db)
    if not refreshed_user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User account not found",
        )
    return _build_user_profile(refreshed_user)


@router.delete("/profile-picture", response_model=UserProfileResponse)
def delete_profile_picture(
    current_user: dict[str, Any] = Depends(get_current_user),
):
    """Remove the authenticated user's profile picture and revert to default initials."""
    active_db = get_active_db_path()
    db.update_user_profile_picture(current_user["id"], None, db_path=active_db)
    refreshed_user = db.get_user_by_id(current_user["id"], db_path=active_db)
    if not refreshed_user:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User account not found",
        )
    return _build_user_profile(refreshed_user)

import sqlite3
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel, Field

from services import auth, db
from services.limiter import limiter
from services.state import get_active_db_path, get_current_user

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
    created_at: str | None = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserProfileResponse


@router.post("/register", response_model=TokenResponse)
@limiter.limit("3/minute")
def register(request: Request, body: RegisterRequest):
    clean_username = auth.validate_username_policy(body.username)
    auth.validate_password_policy(body.password)

    active_db = get_active_db_path()
    db.init_db(active_db)

    # Case-insensitive duplicate check
    existing = db.get_user_by_username(clean_username, db_path=active_db)
    if existing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Username is already taken",
        )

    clean_email = body.email.strip() if body.email else None
    hashed = auth.hash_password(body.password)

    try:
        user_id = db.create_user(
            username=clean_username,
            email=clean_email,
            hashed_password=hashed,
            is_active=True,
            db_path=active_db,
        )
    except sqlite3.IntegrityError:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Username is already taken",
        )

    # Initialize default settings for user
    db.init_user_default_settings(user_id, db_path=active_db)

    # Issue access token for instant session
    token = auth.create_access_token(user_id=user_id, username=clean_username)
    new_user = db.get_user_by_id(user_id, db_path=active_db)

    return TokenResponse(
        access_token=token,
        token_type="bearer",
        user=UserProfileResponse(
            id=new_user["id"],
            username=new_user["username"],
            email=new_user.get("email"),
            created_at=str(new_user.get("created_at") or ""),
        ),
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

    token = auth.create_access_token(user_id=user["id"], username=user["username"])

    return TokenResponse(
        access_token=token,
        token_type="bearer",
        user=UserProfileResponse(
            id=user["id"],
            username=user["username"],
            email=user.get("email"),
            created_at=str(user.get("created_at") or ""),
        ),
    )


@router.get("/me", response_model=UserProfileResponse)
def get_me(current_user: dict[str, Any] = Depends(get_current_user)):
    return UserProfileResponse(
        id=current_user["id"],
        username=current_user["username"],
        email=current_user.get("email"),
        created_at=str(current_user.get("created_at") or ""),
    )

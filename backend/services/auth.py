from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import secrets
from typing import Any

from fastapi import HTTPException, status
import jwt
from pwdlib import PasswordHash

from services import db

password_hash = PasswordHash.recommended()
ALGORITHM = "HS256"
DEFAULT_EXPIRE_MINUTES = 30
MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128
MIN_USERNAME_LENGTH = 3
MAX_USERNAME_LENGTH = 50


def hash_password(password: str) -> str:
    return password_hash.hash(password)


def verify_password(plain_password: str, hashed_password: str | None) -> bool:
    if not hashed_password:
        return False
    try:
        return password_hash.verify(plain_password, hashed_password)
    except Exception:
        return False


def get_jwt_secret(secret_file_path: Path | None = None) -> str:
    env_secret = os.getenv("DAYPLAN_JWT_SECRET")
    if env_secret and env_secret.strip():
        return env_secret.strip()

    if secret_file_path is None:
        db_path = db.get_default_db_path()
        secret_file_path = db_path.parent / ".jwt_secret"

    secret_file_path = Path(secret_file_path).resolve()
    if secret_file_path.is_file():
        try:
            with open(secret_file_path, "r", encoding="utf-8") as f:
                secret = f.read().strip()
                if secret:
                    return secret
        except Exception:
            pass

    secret = secrets.token_urlsafe(32)
    secret_file_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
        mode = 0o600
        fd = os.open(str(secret_file_path), flags, mode)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(secret)
    except Exception:
        with open(secret_file_path, "w", encoding="utf-8") as f:
            f.write(secret)

    return secret


def create_access_token(
    user_id: int,
    username: str,
    expires_delta: timedelta | None = None,
    secret: str | None = None,
) -> str:
    if expires_delta is None:
        try:
            minutes = int(os.getenv("DAYPLAN_JWT_EXPIRE_MINUTES", str(DEFAULT_EXPIRE_MINUTES)))
        except ValueError:
            minutes = DEFAULT_EXPIRE_MINUTES
        expires_delta = timedelta(minutes=minutes)

    now = datetime.now(timezone.utc)
    expire = now + expires_delta
    payload = {
        "sub": str(user_id),
        "username": username,
        "exp": int(expire.timestamp()),
        "iat": int(now.timestamp()),
    }
    jwt_secret = secret or get_jwt_secret()
    return jwt.encode(payload, jwt_secret, algorithm=ALGORITHM)


def decode_access_token(token: str, secret: str | None = None) -> dict[str, Any]:
    jwt_secret = secret or get_jwt_secret()
    try:
        payload = jwt.decode(token, jwt_secret, algorithms=[ALGORITHM])
        return payload
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has expired",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except jwt.PyJWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )


def validate_password_policy(password: str) -> None:
    if not password or len(password) < MIN_PASSWORD_LENGTH:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Password must be at least {MIN_PASSWORD_LENGTH} characters long.",
        )
    if len(password) > MAX_PASSWORD_LENGTH:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Password must not exceed {MAX_PASSWORD_LENGTH} characters.",
        )


def validate_username_policy(username: str) -> str:
    cleaned = (username or "").strip()
    if not cleaned or len(cleaned) < MIN_USERNAME_LENGTH:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Username must be at least {MIN_USERNAME_LENGTH} characters long.",
        )
    if len(cleaned) > MAX_USERNAME_LENGTH:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Username must not exceed {MAX_USERNAME_LENGTH} characters.",
        )
    return cleaned

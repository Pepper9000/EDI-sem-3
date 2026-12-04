from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import re
import secrets
from typing import Any

from fastapi import HTTPException, status
import jwt
from pwdlib import PasswordHash

from services import db

password_hash = PasswordHash.recommended()
ALGORITHM = "HS256"
DEFAULT_EXPIRE_MINUTES = 30
DEFAULT_REFRESH_EXPIRE_DAYS = 7
MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128
MIN_USERNAME_LENGTH = 3
MAX_USERNAME_LENGTH = 50
MIN_SECRET_LENGTH = 32

USERNAME_PATTERN = re.compile(r"^[a-zA-Z0-9_-]{3,50}$")

# Runtime dummy hash generated using disposable random data.
# Shares exact Argon2id parameters (m, t, p) as legitimate hashes for constant-time dummy verification.
_DUMMY_PASSWORD_HASH = password_hash.hash(secrets.token_hex(32))

# In-memory cache for loaded JWT secret to avoid disk reads on every authenticated request.
_CACHED_JWT_SECRET: str | None = None


def hash_password(password: str) -> str:
    return password_hash.hash(password)


def verify_password(plain_password: str, hashed_password: str | None) -> bool:
    if not hashed_password:
        return False
    try:
        return password_hash.verify(plain_password, hashed_password)
    except Exception:
        return False


def get_dummy_password_hash() -> str:
    """Return runtime-initialized dummy hash for constant-time comparisons."""
    return _DUMMY_PASSWORD_HASH


def verify_dummy_password(plain_password: str) -> bool:
    """Perform a dummy verification against an unmatchable hash to normalize response timing."""
    return verify_password(plain_password, _DUMMY_PASSWORD_HASH)


def reset_jwt_secret_cache() -> None:
    """Clear the cached JWT secret (used for tests and configuration changes)."""
    global _CACHED_JWT_SECRET
    _CACHED_JWT_SECRET = None


def validate_secret_strength(secret: str) -> None:
    """Validate that the secret meets cryptographic requirements for HS256."""
    cleaned = (secret or "").strip()
    if len(cleaned) < MIN_SECRET_LENGTH:
        raise ValueError(
            f"JWT secret must be at least {MIN_SECRET_LENGTH} characters long for secure HS256 signing."
        )
    if len(set(cleaned)) < 4:
        raise ValueError("JWT secret must have sufficient character variety (not trivial repetition).")


def get_jwt_secret(secret_file_path: Path | None = None) -> str:
    global _CACHED_JWT_SECRET
    if _CACHED_JWT_SECRET is not None and secret_file_path is None:
        return _CACHED_JWT_SECRET

    is_production = os.getenv("DAYPLAN_ENV", "").strip().lower() == "production"
    env_secret = os.getenv("DAYPLAN_JWT_SECRET")

    # In production, require DAYPLAN_JWT_SECRET; refuse fallback to files or generated keys
    if is_production:
        if not env_secret or not env_secret.strip():
            raise RuntimeError(
                "CRITICAL: DAYPLAN_ENV=production requires DAYPLAN_JWT_SECRET environment variable to be set. "
                "Refusing to start without a production JWT secret."
            )
        clean_secret = env_secret.strip()
        validate_secret_strength(clean_secret)
        if secret_file_path is None:
            _CACHED_JWT_SECRET = clean_secret
        return clean_secret

    # Non-production: check environment variable first
    if env_secret and env_secret.strip():
        clean_secret = env_secret.strip()
        validate_secret_strength(clean_secret)
        if secret_file_path is None:
            _CACHED_JWT_SECRET = clean_secret
        return clean_secret

    # Non-production: local persistent secret file
    if secret_file_path is None:
        db_path = db.get_default_db_path()
        secret_file_path = db_path.parent / ".jwt_secret"

    secret_file_path = Path(secret_file_path).resolve()
    if secret_file_path.is_file():
        try:
            with open(secret_file_path, "r", encoding="utf-8") as f:
                content = f.read().strip()
                if content:
                    validate_secret_strength(content)
                    if secret_file_path == (db.get_default_db_path().parent / ".jwt_secret").resolve():
                        _CACHED_JWT_SECRET = content
                    return content
        except ValueError:
            raise
        except Exception:
            pass

    # Generate new random 32-byte secret (43 URL-safe characters, >256 bits entropy)
    secret = secrets.token_urlsafe(32)
    validate_secret_strength(secret)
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

    if secret_file_path == (db.get_default_db_path().parent / ".jwt_secret").resolve():
        _CACHED_JWT_SECRET = secret
    return secret


def create_access_token(
    user_id: int,
    username: str,
    token_version: int = 1,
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
        "token_version": token_version,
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


def create_refresh_token(
    user_id: int,
    username: str,
    token_version: int = 1,
    expires_delta: timedelta | None = None,
    secret: str | None = None,
) -> str:
    if expires_delta is None:
        try:
            days = int(os.getenv("DAYPLAN_JWT_REFRESH_EXPIRE_DAYS", str(DEFAULT_REFRESH_EXPIRE_DAYS)))
        except ValueError:
            days = DEFAULT_REFRESH_EXPIRE_DAYS
        expires_delta = timedelta(days=days)

    now = datetime.now(timezone.utc)
    expire = now + expires_delta
    payload = {
        "sub": str(user_id),
        "username": username,
        "token_version": token_version,
        "type": "refresh",
        "exp": int(expire.timestamp()),
        "iat": int(now.timestamp()),
    }
    jwt_secret = secret or get_jwt_secret()
    return jwt.encode(payload, jwt_secret, algorithm=ALGORITHM)


def decode_refresh_token(token: str, secret: str | None = None) -> dict[str, Any]:
    jwt_secret = secret or get_jwt_secret()
    try:
        payload = jwt.decode(token, jwt_secret, algorithms=[ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Refresh token has expired",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except jwt.PyJWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Could not validate refresh credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )

    if payload.get("type") != "refresh":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid token type: refresh token required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return payload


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
    if not USERNAME_PATTERN.fullmatch(cleaned):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Username must contain only ASCII letters, digits, underscores, and hyphens.",
        )
    return cleaned

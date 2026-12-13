import re

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import User

USERNAME_PATTERN = re.compile(r"^[a-z0-9_]{3,30}$")
RESERVED_USERNAMES = {
    "admin",
    "administrator",
    "api",
    "account",
    "login",
    "logout",
    "signup",
    "setup",
    "dashboard",
    "contributions",
    "expenses",
    "projects",
    "invitations",
    "users",
    "user",
    "join",
    "healthz",
    "static",
    "me",
    "support",
    "root",
}


class UsernameError(ValueError):
    pass


class InvalidUsernameError(UsernameError):
    pass


class UsernameAlreadyInUseError(UsernameError):
    pass


def normalize_username(value: str) -> str:
    return value.strip().lower()


def is_valid_username(value: str) -> bool:
    normalized = normalize_username(value)
    return bool(USERNAME_PATTERN.fullmatch(normalized)) and normalized not in RESERVED_USERNAMES


def username_base(email: str) -> str:
    local_part = email.split("@", 1)[0].lower()
    cleaned = re.sub(r"[^a-z0-9_]+", "_", local_part).strip("_")
    if len(cleaned) < 3:
        cleaned = f"user_{cleaned}".strip("_")
    return cleaned[:24]


def generate_unique_username(db: Session, email: str) -> str:
    base = username_base(email)
    if base in RESERVED_USERNAMES:
        base = f"{base}_user"
    candidate = base
    suffix = 1
    while db.scalar(select(User.id).where(User.username == candidate).limit(1)) is not None:
        suffix += 1
        candidate = f"{base}{suffix}"[:30]
    return candidate

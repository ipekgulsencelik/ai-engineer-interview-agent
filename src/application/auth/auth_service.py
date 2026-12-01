"""User accounts: registration, login, bearer tokens, account deletion.

- Passwords: scrypt (see passwords.py).
- Tokens: 256 random bits handed to the client once; only their SHA-256 is
  stored, so a leaked database does not leak usable tokens. Tokens expire.
- Brute force: after MAX_FAILURES failed logins within LOCKOUT_WINDOW the
  account refuses logins until the window passes.
- Errors never reveal whether a username exists.
"""

from __future__ import annotations

import hashlib
import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol

from src.application.auth.passwords import (
    hash_password,
    validate_password,
    verify_password,
)

USERNAME = re.compile(r"^[a-z0-9][a-z0-9_.-]{2,31}$")
TOKEN_TTL = timedelta(days=7)
MAX_FAILURES = 5
LOCKOUT_WINDOW = timedelta(minutes=15)
# Verified against when the username does not exist, so a login for an
# unknown user costs the same time as a wrong password.
_DUMMY_HASH = hash_password("dummy-password-for-timing")


class AuthError(Exception):
    """Base class; the message is safe to show to the client."""


class InvalidCredentialsError(AuthError):
    pass


class UsernameTakenError(AuthError):
    pass


class AccountLockedError(AuthError):
    pass


class InvalidTokenError(AuthError):
    pass


@dataclass(frozen=True, slots=True)
class User:
    id: str
    username: str
    created_at: datetime


@dataclass(frozen=True, slots=True)
class IssuedToken:
    token: str
    expires_at: datetime
    user: User


class AuthRepository(Protocol):
    def create_user(self, *, user: User, password_hash: str) -> None: ...
    def find_user(self, username: str) -> tuple[User, str] | None: ...
    def get_user(self, user_id: str) -> User | None: ...
    def delete_user(self, user_id: str) -> None: ...
    def save_token(self, *, token_hash: str, user_id: str, expires_at: datetime) -> None: ...
    def find_token(self, token_hash: str) -> tuple[str, datetime] | None: ...
    def delete_token(self, token_hash: str) -> None: ...
    def record_failure(self, *, username: str, at: datetime) -> None: ...
    def count_failures(self, *, username: str, since: datetime) -> int: ...
    def clear_failures(self, username: str) -> None: ...


def _hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def normalize_username(username: str) -> str:
    return username.strip().lower()


class AuthService:
    def __init__(
        self,
        repository: AuthRepository,
        *,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._repo = repository
        self._now = now

    def register(self, *, username: str, password: str) -> IssuedToken:
        name = normalize_username(username)
        if not USERNAME.match(name):
            raise AuthError(
                "Username must be 3-32 characters: lowercase letters, digits, '.', '_' or '-'."
            )
        try:
            validate_password(password)
        except ValueError as exc:
            raise AuthError(str(exc)) from exc
        if self._repo.find_user(name) is not None:
            raise UsernameTakenError("This username is taken.")
        user = User(id=secrets.token_hex(16), username=name, created_at=self._now())
        self._repo.create_user(user=user, password_hash=hash_password(password))
        return self._issue(user)

    def login(self, *, username: str, password: str) -> IssuedToken:
        name = normalize_username(username)
        now = self._now()
        if self._repo.count_failures(username=name, since=now - LOCKOUT_WINDOW) >= MAX_FAILURES:
            raise AccountLockedError("Too many failed attempts. Try again in 15 minutes.")

        found = self._repo.find_user(name)
        stored_hash = found[1] if found else _DUMMY_HASH
        if not verify_password(password, stored_hash) or found is None:
            self._repo.record_failure(username=name, at=now)
            raise InvalidCredentialsError("Wrong username or password.")

        self._repo.clear_failures(name)
        return self._issue(found[0])

    def authenticate(self, token: str) -> User:
        record = self._repo.find_token(_hash_token(token)) if token else None
        if record is None:
            raise InvalidTokenError("Not signed in.")
        user_id, expires_at = record
        if expires_at <= self._now():
            self._repo.delete_token(_hash_token(token))
            raise InvalidTokenError("Session expired. Sign in again.")
        user = self._repo.get_user(user_id)
        if user is None:
            raise InvalidTokenError("Not signed in.")
        return user

    def logout(self, token: str) -> None:
        self._repo.delete_token(_hash_token(token))

    def delete_account(self, user: User) -> None:
        """Deletes the user, their tokens and their interview ownership rows.

        Interview contents live in the interview store; the caller deletes
        those (see InterviewOwnership.interviews_of) before calling this.
        """
        self._repo.delete_user(user.id)

    def _issue(self, user: User) -> IssuedToken:
        token = secrets.token_urlsafe(32)
        expires_at = self._now() + TOKEN_TTL
        self._repo.save_token(token_hash=_hash_token(token), user_id=user.id, expires_at=expires_at)
        return IssuedToken(token=token, expires_at=expires_at, user=user)

"""Accounts: hashing, tokens, expiry, lockout, deletion (real SQLite repository)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from src.application.auth.auth_service import (
    LOCKOUT_WINDOW,
    MAX_FAILURES,
    TOKEN_TTL,
    AccountLockedError,
    AuthError,
    AuthService,
    InvalidCredentialsError,
    InvalidTokenError,
    UsernameTakenError,
)
from src.infrastructure.persistence.app_database import (
    AppDatabase,
    InterviewOwnership,
    SqliteAuthRepository,
)

PASSWORD = "correct horse battery"


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2026, 12, 1, 12, tzinfo=UTC)

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture()
def env():
    db = AppDatabase(None)
    clock = Clock()
    return AuthService(SqliteAuthRepository(db), now=clock), db, clock


def test_register_login_and_authenticate(env) -> None:
    auth, _, _ = env
    registered = auth.register(username="  Ada.L ", password=PASSWORD)

    assert registered.user.username == "ada.l"
    assert auth.authenticate(registered.token).id == registered.user.id

    logged_in = auth.login(username="ADA.L", password=PASSWORD)
    assert logged_in.token != registered.token
    assert auth.authenticate(logged_in.token).username == "ada.l"


def test_passwords_and_tokens_are_not_stored_in_clear(env) -> None:
    auth, db, _ = env
    issued = auth.register(username="ada", password=PASSWORD)

    stored_hash = db.execute("SELECT password_hash FROM users")[0][0]
    stored_tokens = [row[0] for row in db.execute("SELECT token_hash FROM auth_tokens")]
    assert PASSWORD not in stored_hash and stored_hash.startswith("scrypt$")
    assert issued.token not in stored_tokens and len(stored_tokens) == 1


@pytest.mark.parametrize(
    ("username", "password"),
    [("ab", PASSWORD), ("has space", PASSWORD), ("ünicode", PASSWORD), ("ada", "short"), ("ada", "x" * 129)],
)
def test_invalid_registrations(env, username, password) -> None:
    auth, _, _ = env
    with pytest.raises(AuthError):
        auth.register(username=username, password=password)


def test_duplicate_username(env) -> None:
    auth, _, _ = env
    auth.register(username="ada", password=PASSWORD)
    with pytest.raises(UsernameTakenError):
        auth.register(username="ADA", password="another password")


def test_wrong_password_and_unknown_user_give_the_same_error(env) -> None:
    auth, _, _ = env
    auth.register(username="ada", password=PASSWORD)

    with pytest.raises(InvalidCredentialsError) as wrong:
        auth.login(username="ada", password="wrong password!")
    with pytest.raises(InvalidCredentialsError) as unknown:
        auth.login(username="nobody", password="wrong password!")
    assert str(wrong.value) == str(unknown.value)


def test_lockout_after_repeated_failures_then_window_passes(env) -> None:
    auth, _, clock = env
    auth.register(username="ada", password=PASSWORD)
    for _ in range(MAX_FAILURES):
        with pytest.raises(InvalidCredentialsError):
            auth.login(username="ada", password="wrong password!")

    with pytest.raises(AccountLockedError):
        auth.login(username="ada", password=PASSWORD)  # even the right password

    clock.now += LOCKOUT_WINDOW + timedelta(seconds=1)
    assert auth.login(username="ada", password=PASSWORD).user.username == "ada"


def test_success_resets_the_failure_count(env) -> None:
    auth, _, _ = env
    auth.register(username="ada", password=PASSWORD)
    for _ in range(MAX_FAILURES - 1):
        with pytest.raises(InvalidCredentialsError):
            auth.login(username="ada", password="wrong password!")
    auth.login(username="ada", password=PASSWORD)
    for _ in range(MAX_FAILURES - 1):
        with pytest.raises(InvalidCredentialsError):
            auth.login(username="ada", password="wrong password!")

    assert auth.login(username="ada", password=PASSWORD)


def test_tokens_expire(env) -> None:
    auth, _, clock = env
    token = auth.register(username="ada", password=PASSWORD).token

    clock.now += TOKEN_TTL + timedelta(seconds=1)

    with pytest.raises(InvalidTokenError, match="expired"):
        auth.authenticate(token)


def test_logout_revokes_only_that_token(env) -> None:
    auth, _, _ = env
    first = auth.register(username="ada", password=PASSWORD).token
    second = auth.login(username="ada", password=PASSWORD).token

    auth.logout(first)

    with pytest.raises(InvalidTokenError):
        auth.authenticate(first)
    assert auth.authenticate(second).username == "ada"


@pytest.mark.parametrize("token", ["", "garbage", "x" * 500])
def test_bad_tokens(env, token) -> None:
    auth, _, _ = env
    with pytest.raises(InvalidTokenError):
        auth.authenticate(token)


def test_delete_account_removes_tokens_and_ownership(env) -> None:
    auth, db, clock = env
    issued = auth.register(username="ada", password=PASSWORD)
    owners = InterviewOwnership(db)
    owners.assign(session_id="s1", user_id=issued.user.id, at=clock.now)

    auth.delete_account(issued.user)

    with pytest.raises(InvalidTokenError):
        auth.authenticate(issued.token)
    assert owners.owner_of("s1") is None
    assert db.execute("SELECT COUNT(*) FROM auth_tokens")[0][0] == 0
    # The username can be registered again.
    assert auth.register(username="ada", password=PASSWORD)

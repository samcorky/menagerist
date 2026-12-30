"""The `identity` CLI: same use cases as the API, run as the system actor."""

import asyncio
import getpass
import io
import json
import os
import stat
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, cast
from uuid import uuid7

import pytest
from pydantic import SecretStr

from app.entrypoints.api.shared.access_guard import get_access_guard
from app.modules.identity.adapters.cli import identity_app
from app.modules.identity.adapters.cli.identity_app import (
    create_account,
    disable,
    enable,
    list_accounts,
    reset_password,
    set_display_name,
    set_role,
    unlock,
)
from app.modules.identity.adapters.cli.session_app import (
    end as end_session,
    list_sessions,
)
from app.modules.identity.adapters.cli.token_app import (
    create as token_create,
    list_tokens as token_list,
    revoke as token_revoke,
)
from app.modules.identity.adapters.security.in_memory_password_hasher import (
    InMemoryPasswordHasher,
)
from app.modules.identity.application.sign_in_throttle import ip_key, username_key
from app.modules.identity.domain.api_token import ApiToken
from app.modules.identity.domain.session import Session
from app.modules.identity.domain.user import Role, User
from app.modules.identity.ports.existing_data_claim import ClaimReport
from app.modules.identity.ports.unit_of_work import IdentityRepos
from app.platform.cli_output import OutputFormat, Report, emit_result, set_format
from app.platform.config import IdentityCliSettings, IdentitySettings
from app.shared_kernel.access_guard import DenyAllAccessGuard

if TYPE_CHECKING:
    import uuid
    from collections.abc import Callable, Iterator

    from tests.modules.identity.conftest import MakeUser, World

PASSWORD = "a very secret passphrase"
PASSWORD_ENV_VAR = "MENAGERIST_IDENTITY_INITIAL_PASSWORD"


class _Session:
    """Stands in for an `AsyncSession`; the in-memory unit of work ignores it."""

    async def __aenter__(self) -> _Session:
        return self

    async def __aexit__(self, *_exc: object) -> None:
        return None


class _SpyClaim:
    def __init__(self) -> None:
        self.owners: list[uuid.UUID] = []

    async def claim(self, owner_id: uuid.UUID) -> ClaimReport:
        self.owners.append(owner_id)
        return ClaimReport(counts={"items": 3, "examples": 1})


@pytest.fixture
def claim(monkeypatch: pytest.MonkeyPatch) -> _SpyClaim:
    """Record who the CLI claims existing content for."""
    spy = _SpyClaim()
    monkeypatch.setattr(identity_app, "_claim_builder", lambda _session: spy)
    return spy


@pytest.fixture(autouse=True)
def _automatic_format() -> Iterator[None]:
    """Leave the output format as the test found it."""
    set_format(OutputFormat.AUTO)
    yield
    set_format(OutputFormat.AUTO)


@pytest.fixture(autouse=True)
def _wired(monkeypatch: pytest.MonkeyPatch, world: World) -> None:
    """Run the commands over the in-memory world and its fast hasher."""
    monkeypatch.delenv(PASSWORD_ENV_VAR, raising=False)
    monkeypatch.setattr(identity_app, "_guard", get_access_guard())
    monkeypatch.setattr(
        "app.platform.config._base.SECRETS_DIR", Path("/nonexistent-secrets")
    )
    repos = IdentityRepos(
        users=world.users,
        sessions=world.sessions,
        attempts=world.attempts,
        tokens=world.tokens,
        devices=world.devices,
    )
    monkeypatch.setattr("app.platform.database.get_session_factory", lambda: _Session)
    monkeypatch.setattr(
        "app.modules.identity.adapters.persistence.unit_of_work"
        + ".create_identity_uow_on_session",
        lambda _session: world.uow,
    )
    monkeypatch.setattr(
        "app.modules.identity.adapters.persistence.unit_of_work.build_identity_repos",
        lambda _session: repos,
    )
    monkeypatch.setattr(
        "app.modules.identity.adapters.api.dependencies.get_password_hasher",
        InMemoryPasswordHasher,
    )


def _prompts(monkeypatch: pytest.MonkeyPatch, *answers: str) -> list[str]:
    asked: list[str] = []
    remaining = list(answers)

    def fake(prompt: str = "") -> str:
        asked.append(prompt)
        return remaining.pop(0)

    monkeypatch.setattr(getpass, "getpass", fake)
    return asked


def test_first_admin_goes_through_setup_and_claims_existing_data(
    world: World,
    claim: _SpyClaim,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """With no accounts it is first-run setup: an admin, and the claim runs."""
    asked = _prompts(monkeypatch, PASSWORD, PASSWORD)

    result = create_account(username="Sam", role="admin")

    admin = next(iter(world.users._users.values()))
    assert (admin.username, admin.role, admin.password_expired) == (
        "sam",
        Role.ADMIN,
        False,
    )
    assert claim.owners == [admin.id]
    assert asked == ["Password: ", "Confirm password: "]
    assert "Created administrator 'sam'" in str(result["message"])
    assert "3 items, 1 examples" in str(result["message"])
    assert world.uow.committed


def test_password_is_never_echoed_or_stored_in_clear(
    world: World,
    claim: _SpyClaim,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Neither the password nor its hash appears in output or logs."""
    _prompts(monkeypatch, PASSWORD, PASSWORD)

    result = create_account(username="sam", role="admin")

    stored = next(iter(world.users._users.values())).password_hash
    out = capsys.readouterr()
    everything = out.out + out.err + caplog.text + str(result)
    assert PASSWORD not in everything
    assert stored not in everything
    assert stored != PASSWORD


def test_password_can_come_from_the_environment(
    world: World,
    claim: _SpyClaim,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """`MENAGERIST_IDENTITY_INITIAL_PASSWORD` skips the prompt and is not echoed."""
    monkeypatch.setenv(PASSWORD_ENV_VAR, PASSWORD)
    monkeypatch.setattr(getpass, "getpass", lambda _p="": pytest.fail("prompted"))

    create_account(username="sam", role="admin", display_name="Sam C")

    admin = next(iter(world.users._users.values()))
    assert admin.display_name == "Sam C"
    out = capsys.readouterr()
    assert PASSWORD not in out.out + out.err


def test_mismatched_confirmation_creates_nothing(
    world: World,
    claim: _SpyClaim,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Two different entries are refused before anything is written."""
    _prompts(monkeypatch, PASSWORD, "something else entirely")

    with pytest.raises(SystemExit) as stop:
        create_account(username="sam", role="admin")

    assert stop.value.code == 1
    assert "do not match" in capsys.readouterr().err
    assert world.users._users == {}
    assert claim.owners == []


def test_a_weak_password_is_refused_with_a_message(
    world: World,
    claim: _SpyClaim,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Application errors become a plain message and exit code 1."""
    monkeypatch.setenv(PASSWORD_ENV_VAR, "short")

    with pytest.raises(SystemExit) as stop:
        create_account(username="sam", role="admin")

    assert stop.value.code == 1
    assert "password" in capsys.readouterr().err.lower()
    assert world.users._users == {}


def test_a_further_admin_has_an_expired_password_and_claims_nothing(
    world: World,
    make_user: MakeUser,
    claim: _SpyClaim,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """On a server with accounts it adds an admin who must change the password."""
    existing = make_user("alice")
    world.users._users[existing.id] = existing
    monkeypatch.setenv(PASSWORD_ENV_VAR, PASSWORD)

    result = create_account(username="bob", role="admin")

    bob = next(u for u in world.users._users.values() if u.username == "bob")
    assert (bob.role, bob.password_expired) == (Role.ADMIN, True)
    assert claim.owners == []
    assert "must change the password" in str(result["message"])


def test_a_taken_username_is_refused(
    world: World,
    make_user: MakeUser,
    claim: _SpyClaim,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A clash is reported, not raised as a traceback."""
    existing = make_user("alice")
    world.users._users[existing.id] = existing
    monkeypatch.setenv(PASSWORD_ENV_VAR, PASSWORD)

    with pytest.raises(SystemExit) as stop:
        create_account(username="Alice", role="admin")

    assert stop.value.code == 1
    assert capsys.readouterr().err.strip()


def test_reset_password_sets_an_expired_password_and_ends_sessions(
    world: World,
    make_user: MakeUser,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The system actor passes the admin gate; sessions go; a change is forced."""
    alice = make_user("alice")
    old_hash = alice.password_hash
    world.users._users[alice.id] = alice
    session = Session.create(
        user_id=alice.id,
        token_hash="hash",
        now=datetime.now(UTC),
        ttl=timedelta(hours=1),
    )
    world.sessions._sessions[session.id] = session
    _prompts(monkeypatch, PASSWORD, PASSWORD)

    result = reset_password(username="ALICE")

    assert alice.password_hash != old_hash
    assert alice.password_expired is True
    assert world.sessions._sessions == {}
    out = capsys.readouterr()
    assert "Password reset for 'alice'" in str(result["message"])
    assert PASSWORD not in out.out + out.err + str(result)


def test_reset_password_prompts_even_when_a_bootstrap_password_is_configured(
    world: World, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A password left in the environment is never applied silently."""
    alice = make_user("alice")
    world.users._users[alice.id] = alice
    monkeypatch.setenv(PASSWORD_ENV_VAR, "bootstrap-password-1")
    asked = _prompts(monkeypatch, PASSWORD, PASSWORD)

    reset_password(username="alice")

    assert asked == ["Password: ", "Confirm password: "]


def test_reset_password_reads_settings_only_with_the_explicit_flag(
    world: World,
    make_user: MakeUser,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """`--from-settings` uses the configured password and does not prompt."""
    alice = make_user("alice")
    old_hash = alice.password_hash
    world.users._users[alice.id] = alice
    monkeypatch.setenv(PASSWORD_ENV_VAR, PASSWORD)
    monkeypatch.setattr(getpass, "getpass", lambda _p="": pytest.fail("prompted"))

    reset_password(username="alice", from_settings=True)

    assert alice.password_hash != old_hash
    assert alice.password_expired is True
    out = capsys.readouterr()
    assert PASSWORD not in out.out + out.err


def test_reset_password_for_an_unknown_account_fails(
    world: World, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A missing account is reported and nothing is written."""
    _prompts(monkeypatch, PASSWORD, PASSWORD)

    with pytest.raises(SystemExit) as stop:
        reset_password(username="nobody")

    assert stop.value.code == 1
    assert "does not exist" in capsys.readouterr().err
    assert not world.uow.committed


def test_password_can_come_from_a_secret_file(
    world: World,
    claim: _SpyClaim,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A `menagerist_identity_initial_password` secrets-directory file is read."""
    (tmp_path / "menagerist_identity_initial_password").write_text(PASSWORD)
    monkeypatch.setattr("app.platform.config._base.SECRETS_DIR", tmp_path)
    monkeypatch.setattr(getpass, "getpass", lambda _p="": pytest.fail("prompted"))

    create_account(username="sam", role="admin")

    assert next(iter(world.users._users.values())).username == "sam"
    out = capsys.readouterr()
    assert PASSWORD not in out.out + out.err


def test_the_prompt_is_the_fallback_without_env_or_secret_file(
    world: World, claim: _SpyClaim, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With no env var or secret file the hidden, confirmed prompt is used."""
    asked = _prompts(monkeypatch, PASSWORD, PASSWORD)

    create_account(username="sam", role="admin")

    assert asked == ["Password: ", "Confirm password: "]


def test_the_cli_settings_never_show_the_password() -> None:
    """The secret is masked in the settings object's repr."""
    settings = IdentityCliSettings(initial_password=SecretStr(PASSWORD))

    assert PASSWORD not in repr(settings)
    assert PASSWORD not in str(settings)


def test_server_settings_do_not_carry_the_initial_password() -> None:
    """The password setting exists only for the CLI."""
    assert "initial_password" not in IdentitySettings.model_fields


def _seed(world: World, make_user: MakeUser) -> tuple[User, User]:
    alice = make_user("alice", role=Role.ADMIN)
    alice.record_sign_in(datetime(2026, 10, 11, 8, 30, tzinfo=UTC))
    bob = make_user("bob")
    bob.disabled = True
    world.users._users[alice.id] = alice
    world.users._users[bob.id] = bob
    return alice, bob


def test_list_returns_accounts_but_never_hashes(
    world: World, make_user: MakeUser
) -> None:
    """Username, name, role, status and last sign-in; no secrets."""
    alice, bob = _seed(world, make_user)

    report = list_accounts()

    assert (report.title, report.empty) == ("Accounts", "No accounts yet.")
    rows = {row["username"]: row for row in report.value}  # type: ignore[attr-defined]
    assert rows["alice"]["role"] == "admin"
    assert rows["alice"]["status"] == "active"
    assert rows["alice"]["last_login_at"] == datetime(2026, 10, 11, 8, 30, tzinfo=UTC)
    assert rows["bob"]["role"] == "member"
    assert rows["bob"]["status"] == "disabled"
    assert rows["bob"]["last_login_at"] is None
    assert rows["bob"]["locked_until"] is None
    shown = str(report.value)
    assert alice.password_hash not in shown
    assert bob.password_hash not in shown
    assert "hash" not in shown


def test_list_marks_a_locked_username(world: World, make_user: MakeUser) -> None:
    """A username that is locked out carries the time its lock ends."""
    _seed(world, make_user)
    now = datetime.now(UTC)
    for _ in range(5):
        asyncio.run(
            world.attempts.record_failure(
                username_key("bob"), limit=5, window=timedelta(minutes=15), now=now
            )
        )

    rows = {row["username"]: row for row in list_accounts().value}  # type: ignore[attr-defined]

    assert rows["bob"]["locked_until"] is not None
    assert rows["alice"]["locked_until"] is None
    locked = list_accounts(locked=True)
    assert [row["username"] for row in locked.value] == ["bob"]  # type: ignore[attr-defined]
    assert locked.title == "Locked accounts"


def test_list_renders_as_plain_columns_and_as_json(
    world: World, make_user: MakeUser, capsys: pytest.CaptureFixture[str]
) -> None:
    """Piped output is aligned text; `--json` is a parseable array."""
    alice, _bob = _seed(world, make_user)
    report = list_accounts()

    emit_result(report)
    plain = capsys.readouterr().out
    assert plain.splitlines()[0].startswith("USERNAME")
    assert "alice" in plain
    assert "-" in next(line for line in plain.splitlines() if "bob" in line)

    set_format(OutputFormat.JSON)
    emit_result(report)
    out = capsys.readouterr().out
    rows = {row["username"]: row for row in json.loads(out)}
    assert rows["alice"]["last_login_at"] == "2026-10-11T08:30:00+00:00"
    assert alice.password_hash not in out


def test_set_display_name_renames_the_account(
    world: World, make_user: MakeUser
) -> None:
    """The system actor renames an account by username."""
    alice = make_user("alice")
    world.users._users[alice.id] = alice

    result = set_display_name(username="ALICE", display_name="  Alice Example ")

    assert alice.display_name == "Alice Example"
    assert "Alice Example" in str(result["message"])


def test_set_display_name_reports_unknown_accounts_and_bad_names(
    world: World, make_user: MakeUser, capsys: pytest.CaptureFixture[str]
) -> None:
    """Refusals become a message and exit code 1."""
    alice = make_user("alice")
    world.users._users[alice.id] = alice
    with pytest.raises(SystemExit) as stop:
        set_display_name(username="nobody", display_name="X")
    assert stop.value.code == 1
    with pytest.raises(SystemExit):
        set_display_name(username="alice", display_name="   ")
    assert alice.display_name == "Alice"
    assert capsys.readouterr().err.strip()


def test_unlock_clears_the_username_lock_only(
    world: World, make_user: MakeUser
) -> None:
    """Unlocking lifts the username counter and leaves the address one alone."""
    alice = make_user("alice")
    alice.disable()
    world.users._users[alice.id] = alice
    now = datetime.now(UTC)
    ip = ip_key("203.0.113.9")
    for key in (username_key("alice"), ip):
        asyncio.run(
            world.attempts.record_failure(
                key, limit=1, window=timedelta(minutes=15), now=now
            )
        )

    result = unlock(username="Alice")

    assert username_key("alice") not in world.attempts.windows
    assert ip in world.attempts.windows
    assert alice.disabled is True
    assert "cleared for 'alice'" in str(result["message"])


def test_unlock_for_an_unknown_account_fails(
    world: World, capsys: pytest.CaptureFixture[str]
) -> None:
    """A missing account is reported with exit code 1."""
    with pytest.raises(SystemExit) as stop:
        unlock(username="nobody")

    assert stop.value.code == 1
    assert "does not exist" in capsys.readouterr().err


def test_commands_fail_closed_when_authorisation_is_not_wired(
    world: World, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without the entrypoint's wiring the CLI refuses, as the default denies."""
    alice = make_user("alice")
    world.users._users[alice.id] = alice
    monkeypatch.setattr(identity_app, "_guard", DenyAllAccessGuard())

    with pytest.raises(SystemExit):
        unlock(username="alice")


# `identity token`: an account's personal access tokens.

MEMBER_GRANT = "collections:collection:read"


def _value(report: Report) -> dict[str, object]:
    return cast("dict[str, object]", report.value)


def _token_rows(report: Report) -> list[dict[str, object]]:
    return cast("list[dict[str, object]]", report.value)


def _member(world: World, make_user: MakeUser) -> User:
    user = make_user("tess")
    world.users._users[user.id] = user
    return user


def _stdin(monkeypatch: pytest.MonkeyPatch, text: str) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO(text))


def test_token_create_shows_the_token_once_and_stores_only_its_hash(
    world: World, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The account's password is asked for; the result carries the token itself."""
    user = _member(world, make_user)
    asked = _prompts(monkeypatch, "password-123")

    result = _value(
        token_create(username="tess", name="prometheus", grant=[MEMBER_GRANT])
    )

    assert asked == ["Account password: "]
    plaintext = str(result["token"])
    assert result["grants"] == [MEMBER_GRANT]
    assert "not be shown again" in str(result["message"])
    (stored,) = world.tokens._tokens.values()
    assert stored.user_id == user.id
    assert stored.name == "prometheus"
    assert plaintext not in stored.secret_hash


def test_token_create_reads_the_password_from_standard_input(
    world: World, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    """`--password-stdin` takes one line and never prompts."""
    _member(world, make_user)
    asked = _prompts(monkeypatch)
    _stdin(monkeypatch, "password-123\n")

    token_create(username="tess", name="ci", grant=[MEMBER_GRANT], password_stdin=True)

    assert asked == []
    assert len(world.tokens._tokens) == 1


def test_token_create_writes_an_owner_only_file_and_does_not_show_the_token(
    world: World,
    make_user: MakeUser,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    """The file holds the token; the result names the file instead."""
    _member(world, make_user)
    _prompts(monkeypatch, "password-123")
    target = tmp_path / "prometheus.token"

    result = _value(
        token_create(
            username="tess", name="prometheus", grant=[MEMBER_GRANT], output_file=target
        )
    )

    assert "token" not in result
    written = target.read_text(encoding="utf-8").strip()
    assert written.startswith("mnst_")
    assert str(target) in str(result["message"])
    if os.name == "posix":
        assert stat.S_IMODE(target.stat().st_mode) == 0o600


def test_token_create_refuses_an_existing_file_before_making_a_token(
    world: World,
    make_user: MakeUser,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """An existing file is never overwritten, and no token is left behind."""
    _member(world, make_user)
    _prompts(monkeypatch, "password-123")
    target = tmp_path / "taken"
    target.write_text("keep me", encoding="utf-8")

    with pytest.raises(SystemExit) as stop:
        token_create(
            username="tess", name="x", grant=[MEMBER_GRANT], output_file=target
        )

    assert stop.value.code == 1
    assert "already exists" in capsys.readouterr().err
    assert target.read_text(encoding="utf-8") == "keep me"
    assert world.tokens._tokens == {}


def test_token_create_with_a_wrong_password_makes_nothing_and_removes_the_file(
    world: World,
    make_user: MakeUser,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A refusal is a message and exit code 1; the reserved file is taken away."""
    _member(world, make_user)
    _prompts(monkeypatch, "not the password")
    target = tmp_path / "t.token"

    with pytest.raises(SystemExit) as stop:
        token_create(
            username="tess", name="x", grant=[MEMBER_GRANT], output_file=target
        )

    assert stop.value.code == 1
    assert capsys.readouterr().err.strip()
    assert not target.exists()
    assert world.tokens._tokens == {}


def test_token_create_refuses_a_permission_the_account_does_not_hold(
    world: World,
    make_user: MakeUser,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The same checks as the app: a member cannot grant an admin permission."""
    _member(world, make_user)
    _prompts(monkeypatch, "password-123")

    with pytest.raises(SystemExit):
        token_create(username="tess", name="x", grant=["system:metrics:read"])

    assert "permission" in capsys.readouterr().err
    assert world.tokens._tokens == {}


def test_token_commands_report_an_unknown_account(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """Every token command names a missing account plainly."""
    _prompts(monkeypatch, "password-123")

    for run in (
        lambda: token_create(username="nobody", name="x", grant=[MEMBER_GRANT]),
        lambda: token_list(username="nobody"),
        lambda: token_revoke(username="nobody", id=uuid7()),
    ):
        with pytest.raises(SystemExit) as stop:
            run()
        assert stop.value.code == 1
        assert "does not exist" in capsys.readouterr().err


def test_token_list_shows_the_tokens_but_never_a_secret(
    world: World,
    make_user: MakeUser,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Name, permissions, dates and id; `--json` parses; no token or hash."""
    _member(world, make_user)
    _prompts(monkeypatch, "password-123")
    plaintext = str(
        _value(token_create(username="tess", name="prometheus", grant=[MEMBER_GRANT]))[
            "token"
        ]
    )
    (stored,) = world.tokens._tokens.values()

    report = token_list(username="tess")

    assert report.title == "Tokens for tess"
    (row,) = _token_rows(report)
    assert row["name"] == "prometheus"
    assert row["grants"] == MEMBER_GRANT
    assert row["id"] == stored.id
    capsys.readouterr()
    set_format(OutputFormat.JSON)
    emit_result(report)
    out = capsys.readouterr().out
    assert out.lstrip().startswith("["), out
    assert json.loads(out)[0]["name"] == "prometheus"
    assert plaintext not in out
    assert stored.secret_hash not in out


def test_token_list_says_never_for_a_token_that_never_expires(
    world: World, make_user: MakeUser
) -> None:
    """A token with no expiry shows as `never`."""
    user = _member(world, make_user)
    token = ApiToken.create(
        token_id=uuid7(),
        user_id=user.id,
        name="forever",
        secret_hash="h",
        grants=[MEMBER_GRANT],
        now=datetime.now(UTC),
        expires_at=None,
    )
    world.tokens._tokens[token.id] = token

    (row,) = _token_rows(token_list(username="tess"))

    assert row["expires_at"] == "never"


def test_token_revoke_deletes_only_that_accounts_token(
    world: World,
    make_user: MakeUser,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Revoked tokens go at once; another account's token id is not found."""
    _member(world, make_user)
    other = make_user("otto")
    world.users._users[other.id] = other
    _prompts(monkeypatch, "password-123")
    token_create(username="tess", name="x", grant=[MEMBER_GRANT])
    (stored,) = world.tokens._tokens.values()

    with pytest.raises(SystemExit):
        token_revoke(username="otto", id=stored.id)
    assert "not found" in capsys.readouterr().err

    result = token_revoke(username="tess", id=stored.id)

    assert str(stored.id) in str(result["message"])
    assert world.tokens._tokens == {}


# `identity account`: members, roles, disabling; `identity session`.


def test_account_create_makes_a_member_by_default(
    world: World, make_user: MakeUser, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With accounts already there, `create` adds a member who must change it."""
    admin = make_user("sam", role=Role.ADMIN)
    world.users._users[admin.id] = admin
    _prompts(monkeypatch, PASSWORD, PASSWORD)

    result = create_account(username="mia")

    assert "member 'mia'" in str(result["message"])
    mia = next(u for u in world.users._users.values() if u.username == "mia")
    assert mia.role is Role.MEMBER
    assert mia.password_expired


def test_account_create_refuses_a_first_account_that_is_not_an_admin(
    world: World,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    claim: _SpyClaim,
) -> None:
    """First-run setup needs `--role admin`; nothing is created or claimed."""
    _prompts(monkeypatch, PASSWORD, PASSWORD)

    with pytest.raises(SystemExit) as stop:
        create_account(username="mia")

    assert stop.value.code == 1
    assert "--role admin" in capsys.readouterr().err
    assert world.users._users == {}
    assert claim.owners == []


def test_set_role_promotes_and_demotes(world: World, make_user: MakeUser) -> None:
    """A member becomes an admin and back again."""
    admin = make_user("sam", role=Role.ADMIN)
    mia = make_user("mia")
    world.users._users |= {admin.id: admin, mia.id: mia}

    assert "now admin" in str(set_role(username="mia", role="admin")["message"])
    assert world.users._users[mia.id].role is Role.ADMIN
    set_role(username="mia", role="member")
    assert world.users._users[mia.id].role is Role.MEMBER


def test_the_last_administrator_cannot_be_demoted_or_disabled(
    world: World, make_user: MakeUser, capsys: pytest.CaptureFixture[str]
) -> None:
    """There must always be one active administrator."""
    admin = make_user("sam", role=Role.ADMIN)
    world.users._users[admin.id] = admin

    runs: tuple[Callable[[], object], ...] = (
        lambda: set_role(username="sam", role="member"),
        lambda: disable(username="sam"),
    )
    for run in runs:
        with pytest.raises(SystemExit) as stop:
            run()
        assert stop.value.code == 1
        assert "at least one active administrator" in capsys.readouterr().err
    assert world.users._users[admin.id].role is Role.ADMIN
    assert not world.users._users[admin.id].disabled


def test_disable_ends_the_sessions_and_enable_lets_the_account_back(
    world: World, make_user: MakeUser
) -> None:
    """Disabling ends every session; enabling clears the flag."""
    admin = make_user("sam", role=Role.ADMIN)
    mia = make_user("mia")
    world.users._users |= {admin.id: admin, mia.id: mia}
    _add_session(world, mia)

    assert "sessions ended" in str(disable(username="mia")["message"])
    assert world.users._users[mia.id].disabled
    assert world.sessions._sessions == {}
    enable(username="mia")
    assert not world.users._users[mia.id].disabled


def _add_session(world: World, user: User) -> Session:
    now = datetime.now(UTC)
    session = Session.create(
        user_id=user.id,
        token_hash=f"hash-{uuid7()}",
        now=now,
        ttl=timedelta(days=1),
        client_ip="192.0.2.7",
    )
    world.sessions._sessions[session.id] = session
    return session


def test_session_list_shows_sessions_but_never_a_token_hash(
    world: World, make_user: MakeUser, capsys: pytest.CaptureFixture[str]
) -> None:
    """Every account's sessions, or one account's; `--json` parses."""
    mia, otto = make_user("mia"), make_user("otto")
    world.users._users |= {mia.id: mia, otto.id: otto}
    mine = _add_session(world, mia)
    _add_session(world, otto)

    everyone = _token_rows(list_sessions())
    only_mia = _token_rows(list_sessions(username="mia"))

    assert {row["username"] for row in everyone} == {"mia", "otto"}
    assert [(row["id"], row["address"]) for row in only_mia] == [(mine.id, "192.0.2.7")]
    set_format(OutputFormat.JSON)
    emit_result(list_sessions(username="mia"))
    out = capsys.readouterr().out
    assert json.loads(out)[0]["username"] == "mia"
    assert mine.token_hash not in out


def test_session_end_ends_one_or_all_of_an_accounts_sessions(
    world: World, make_user: MakeUser, capsys: pytest.CaptureFixture[str]
) -> None:
    """`--id` ends one; without it all go; another account's id is not found."""
    mia, otto = make_user("mia"), make_user("otto")
    world.users._users |= {mia.id: mia, otto.id: otto}
    first = _add_session(world, mia)
    _add_session(world, mia)
    _add_session(world, mia)
    others = _add_session(world, otto)

    with pytest.raises(SystemExit):
        end_session(username="mia", id=others.id)
    assert "not found" in capsys.readouterr().err

    assert end_session(username="mia", id=first.id)["message"] == (
        "Ended 1 session for 'mia'."
    )
    assert end_session(username="mia")["message"] == "Ended 2 sessions for 'mia'."
    assert set(world.sessions._sessions) == {others.id}


def test_session_commands_report_an_unknown_account(
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A missing account is named plainly."""
    for run in (
        lambda: list_sessions(username="nobody"),
        lambda: end_session(username="nobody"),
    ):
        with pytest.raises(SystemExit) as stop:
            run()
        assert stop.value.code == 1
        assert "does not exist" in capsys.readouterr().err

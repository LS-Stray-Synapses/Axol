import sqlite3

import pytest

from modules.accounts import (
    ABSOLUTE_SECONDS,
    IDLE_SECONDS,
    INVITE_SECONDS,
    Accounts,
    LastAdminError,
    PasswordTooShort,
    UsernameTaken,
)

PW = "correct horse battery"


class Clock:
    def __init__(self):
        self.now = 1_000_000.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def acc(tmp_path, clock):
    return Accounts(tmp_path / "axol.db", clock=clock)


def test_password_is_stored_as_argon2_hash(acc, tmp_path):
    acc.create_user("lenos", PW, "admin")
    row = sqlite3.connect(tmp_path / "axol.db").execute("select pw_hash from users").fetchone()

    assert PW not in row[0]
    assert row[0].startswith("$argon2id$")


def test_login_with_right_and_wrong_password(acc):
    u = acc.create_user("lenos", PW, "admin")

    assert acc.check_password("lenos", PW) == u
    assert acc.check_password("lenos", "wrong password!") is None
    assert acc.check_password("nobody", PW) is None


def test_usernames_ignore_case_and_spaces(acc):
    acc.create_user("Maria", PW, "user")

    assert acc.check_password("  MARIA ", PW).username == "maria"
    with pytest.raises(UsernameTaken):
        acc.create_user(" maria", PW, "user")


@pytest.mark.parametrize("bad", ["", "a b", "../x", "x" * 40, "-start"])
def test_odd_usernames_are_refused(acc, bad):
    with pytest.raises(ValueError):
        acc.create_user(bad, PW, "user")


def test_short_passwords_are_refused(acc):
    with pytest.raises(PasswordTooShort):
        acc.create_user("lenos", "short", "admin")


def test_session_round_trip_and_logout(acc):
    u = acc.create_user("lenos", PW, "admin")
    token = acc.start_session(u.id)

    assert acc.session_user(token) == u
    acc.end_session(token)
    assert acc.session_user(token) is None


def test_session_expires_after_idle_time(acc, clock):
    u = acc.create_user("lenos", PW, "admin")
    token = acc.start_session(u.id)

    clock.now += IDLE_SECONDS + 1

    assert acc.session_user(token) is None


def test_active_session_still_ends_at_the_absolute_limit(acc, clock):
    u = acc.create_user("lenos", PW, "admin")
    token = acc.start_session(u.id)
    for _ in range(int(ABSOLUTE_SECONDS // (IDLE_SECONDS / 2)) + 1):
        clock.now += IDLE_SECONDS / 2
        acc.session_user(token)

    assert acc.session_user(token) is None


def test_disabled_user_has_no_session_and_cannot_log_in(acc):
    acc.create_user("lenos", PW, "admin")
    u = acc.create_user("maria", PW, "user")
    token = acc.start_session(u.id)

    acc.set_disabled(u.id, True)

    assert acc.session_user(token) is None
    assert acc.check_password("maria", PW) is None


def test_end_sessions_logs_out_everywhere(acc):
    u = acc.create_user("lenos", PW, "admin")
    a, b = acc.start_session(u.id), acc.start_session(u.id)

    acc.end_sessions(u.id)

    assert acc.session_user(a) is None and acc.session_user(b) is None


def test_database_holds_no_raw_tokens(acc, tmp_path):
    u = acc.create_user("lenos", PW, "admin")
    session = acc.start_session(u.id)
    invite = acc.create_invite(u.id, "reset")
    dump = "\n".join(sqlite3.connect(tmp_path / "axol.db").iterdump())

    assert session not in dump and invite not in dump


def test_join_invite_sets_the_password_once(acc):
    acc.create_user("lenos", PW, "admin")
    maria = acc.create_user("maria", None, "user")
    token = acc.create_invite(maria.id, "join")

    assert acc.check_password("maria", PW) is None  # no password yet
    assert acc.use_invite(token, PW) == maria
    assert acc.check_password("maria", PW) == maria
    assert acc.use_invite(token, "another long password") is None


def test_invite_expires(acc, clock):
    maria = acc.create_user("maria", None, "user")
    token = acc.create_invite(maria.id, "join")

    clock.now += INVITE_SECONDS + 1

    assert acc.use_invite(token, PW) is None


def test_reset_invite_ends_old_sessions(acc):
    u = acc.create_user("lenos", PW, "admin")
    old = acc.start_session(u.id)
    token = acc.create_invite(u.id, "reset")

    acc.use_invite(token, "a brand new password")

    assert acc.session_user(old) is None
    assert acc.check_password("lenos", "a brand new password") == u


def test_new_invite_replaces_the_old_one(acc):
    maria = acc.create_user("maria", None, "user")
    first = acc.create_invite(maria.id, "join")
    acc.create_invite(maria.id, "join")

    assert acc.use_invite(first, PW) is None


def test_setup_token_only_while_there_are_no_users(acc):
    token = acc.setup_token()
    admin = acc.use_setup_token(token, "lenos", PW)

    assert admin.role == "admin"
    assert acc.setup_token() is None
    assert acc.use_setup_token(token, "again", PW) is None


def test_setup_token_expires(acc, clock):
    token = acc.setup_token()
    clock.now += INVITE_SECONDS + 1

    assert acc.use_setup_token(token, "lenos", PW) is None


def test_the_last_admin_cannot_be_removed(acc):
    admin = acc.create_user("lenos", PW, "admin")

    with pytest.raises(LastAdminError):
        acc.set_role(admin.id, "user")
    with pytest.raises(LastAdminError):
        acc.set_disabled(admin.id, True)
    with pytest.raises(LastAdminError):
        acc.delete_user(admin.id)


def test_an_admin_can_go_once_another_exists(acc):
    lenos = acc.create_user("lenos", PW, "admin")
    acc.create_user("stefanos", PW, "admin")

    acc.set_role(lenos.id, "user")

    assert acc.get(lenos.id).role == "user"


def test_delete_user_removes_them(acc):
    acc.create_user("lenos", PW, "admin")
    maria = acc.create_user("maria", PW, "user")
    token = acc.start_session(maria.id)

    acc.delete_user(maria.id)

    assert acc.get(maria.id) is None and acc.session_user(token) is None


def test_change_password_keeps_only_the_current_session(acc):
    u = acc.create_user("lenos", PW, "admin")
    here, elsewhere = acc.start_session(u.id), acc.start_session(u.id)

    acc.set_password(u.id, "another long password", keep_session=here)

    assert acc.session_user(here) == u
    assert acc.session_user(elsewhere) is None


def test_plugin_approvals(acc):
    assert acc.approved_plugins() == set()

    acc.approve_plugin("example-tab")
    acc.approve_plugin("example-tab")  # twice is fine

    assert acc.approved_plugins() == {"example-tab"}
    acc.unapprove_plugin("example-tab")
    assert acc.approved_plugins() == set()

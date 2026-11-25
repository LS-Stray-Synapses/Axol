import pytest

from modules.userspace import UserSpace, migrate_legacy

UID = "0123456789abcdef"


def test_each_user_gets_their_own_folders(tmp_path):
    a = UserSpace(tmp_path / "data", tmp_path / "ws", UID)
    b = UserSpace(tmp_path / "data", tmp_path / "ws", "fedcba9876543210")
    a.ensure(); b.ensure()

    assert a.memory_file == tmp_path / "data" / "users" / UID / "memory.md"
    assert a.workspace == tmp_path / "ws" / UID
    assert a.workspace != b.workspace and a.memory_file != b.memory_file
    assert a.workspace.is_dir() and a.sessions.root.parent == a.memory_file.parent


@pytest.mark.parametrize("bad", ["../x", "maria", "", "0123456789ABCDEF/.."])
def test_user_ids_must_look_like_ids(tmp_path, bad):
    with pytest.raises(ValueError):
        UserSpace(tmp_path / "data", tmp_path / "ws", bad)


def test_tools_write_inside_the_users_workspace(tmp_path):
    space = UserSpace(tmp_path / "data", tmp_path / "ws", UID)
    space.ensure()

    space.tools().write_file("note.md", "hi")

    assert (tmp_path / "ws" / UID / "note.md").read_text() == "hi"


def test_legacy_single_user_data_moves_to_the_first_admin(tmp_path):
    data, ws = tmp_path / "data", tmp_path / "ws"
    (data / "sessions").mkdir(parents=True)
    (data / "memory.md").write_text("- likes green\n")
    (data / "sessions" / "c1.jsonl").write_text('{"role": "user", "content": "hi"}\n')
    (ws / "ideas").mkdir(parents=True)
    (ws / "notes.md").write_text("mine")
    (ws / "ideas" / "x.md").write_text("idea")
    space = UserSpace(data, ws, UID)

    moved = migrate_legacy(data, ws, space)

    assert space.memory_file.read_text() == "- likes green\n"
    assert (space.sessions.root / "c1.jsonl").exists()
    assert (space.workspace / "notes.md").read_text() == "mine"
    assert (space.workspace / "ideas" / "x.md").read_text() == "idea"
    assert not (data / "memory.md").exists() and not (ws / "notes.md").exists()
    assert set(moved) >= {"memory.md", "sessions/c1.jsonl", "notes.md", "ideas"}


def test_migration_with_nothing_to_move_is_fine(tmp_path):
    space = UserSpace(tmp_path / "data", tmp_path / "ws", UID)

    assert migrate_legacy(tmp_path / "data", tmp_path / "ws", space) == []

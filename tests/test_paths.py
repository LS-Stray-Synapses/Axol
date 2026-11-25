import os

import pytest

from modules.paths import PathError, confined


@pytest.fixture
def root(tmp_path):
    r = tmp_path / "workspace"
    r.mkdir()
    return r


def test_plain_and_nested_names_stay_inside(root):
    assert confined(root, "notes.md") == root / "notes.md"
    assert confined(root, "ideas/today.md") == root / "ideas" / "today.md"


@pytest.mark.parametrize("name", ["../secret.txt", "a/../../secret.txt", "/etc/passwd", "..", ""])
def test_names_that_leave_the_folder_are_refused(root, name):
    with pytest.raises(PathError):
        confined(root, name)


def test_symlink_pointing_outside_is_refused(root, tmp_path):
    (tmp_path / "outside.txt").write_text("private")
    os.symlink(tmp_path / "outside.txt", root / "link.txt")

    with pytest.raises(PathError):
        confined(root, "link.txt")


def test_symlink_inside_is_allowed(root):
    (root / "real.txt").write_text("ok")
    os.symlink(root / "real.txt", root / "alias.txt")

    assert confined(root, "alias.txt") == (root / "real.txt")


def test_the_folder_itself_is_not_a_file_name(root):
    with pytest.raises(PathError):
        confined(root, ".")

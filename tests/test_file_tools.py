"""The file tools stand alone: they ship by themselves in the sandbox image."""

import ast
from pathlib import Path

from modules.file_tools import FILE_TOOL_NAMES, FILE_TOOL_SCHEMAS, FileTools
from modules.memory_tools import MemoryTools


def test_file_tools_have_only_the_four_file_tools(tmp_path):
    assert set(FileTools(tmp_path).registry()) == set(FILE_TOOL_NAMES)
    assert tuple(s["function"]["name"] for s in FILE_TOOL_SCHEMAS) == FILE_TOOL_NAMES


def test_file_tools_import_nothing_but_paths():
    tree = ast.parse((Path(__file__).parent.parent / "modules" / "file_tools.py").read_text())
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported |= {a.name for a in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add("." * node.level + (node.module or ""))

    assert imported <= {"pathlib", ".paths"}


def test_memory_tools_offer_only_save_memory(tmp_path):
    assert set(MemoryTools(tmp_path / "memory.md").registry()) == {"save_memory"}


# A tool's answer has to be true and explain itself: the model trusts it completely,
# and in the sandbox an exception would reach it only as "Error executing tool …".

def test_writing_onto_a_folder_explains_itself(tmp_path):
    (tmp_path / "folder").mkdir()
    result = FileTools(tmp_path).write_file("folder", "x")
    assert result.startswith("error:")
    assert "folder" in result


def test_reading_a_binary_file_says_it_isnt_text(tmp_path):
    (tmp_path / "pic.bin").write_bytes(b"\xff\xfe\x00\x81")
    result = FileTools(tmp_path).read_file("pic.bin")
    assert result == "error: pic.bin isn't a text file"


def test_deleting_says_what_happened(tmp_path):
    (tmp_path / "a.txt").write_text("hi")
    tools = FileTools(tmp_path)
    assert tools.delete_file("a.txt") == "deleted a.txt"
    assert not (tmp_path / "a.txt").exists()
    assert tools.delete_file("a.txt") == "error: no file named a.txt"


def test_deleting_a_folder_is_refused(tmp_path):
    (tmp_path / "folder").mkdir()
    assert FileTools(tmp_path).delete_file("folder") == "error: folder is a folder, not a file"
    assert (tmp_path / "folder").is_dir()


def test_listing_a_missing_folder_explains_itself(tmp_path):
    assert FileTools(tmp_path / "gone").list_files().startswith("error:")


def test_a_big_file_is_refused_with_its_size(tmp_path):
    (tmp_path / "big.txt").write_text("x" * (60 * 1024))
    assert FileTools(tmp_path).read_file("big.txt") == "error: big.txt is 60.0 KB, too big to read whole"


def test_a_file_just_under_the_limit_is_read(tmp_path):
    (tmp_path / "ok.txt").write_text("x" * (50 * 1024))
    assert len(FileTools(tmp_path).read_file("ok.txt")) == 50 * 1024

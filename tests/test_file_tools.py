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

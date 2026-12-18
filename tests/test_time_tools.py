import json
from pathlib import Path

from modules.file_tools import FILE_TOOL_NAMES

TOOLS = Path(__file__).parent.parent / "deploy" / "time" / "tools.json"


def test_time_tool_names_do_not_collide():
    tools = json.loads(TOOLS.read_text(encoding="utf-8"))
    names = [tool["function"]["name"] for tool in tools]
    assert names
    assert set(names).isdisjoint(FILE_TOOL_NAMES)
    assert "save_memory" not in names


def test_time_schemas_are_function_tools():
    tools = json.loads(TOOLS.read_text(encoding="utf-8"))
    for tool in tools:
        assert tool["type"] == "function"
        assert tool["function"]["name"]
"""The agent's file tools, on one folder.

This file ships on its own in the sandbox image (deploy/sandbox/Containerfile), next
to paths.py, so it imports nothing else. Every file name goes through confined():
anything that would leave the folder is refused with an error the model can read.
"""

from pathlib import Path

from .paths import PathError, confined

FILE_TOOL_NAMES = ("list_files", "read_file", "write_file", "delete_file")

_FILENAME = {"type": "object", "properties": {"filename": {"type": "string"}}, "required": ["filename"]}

FILE_TOOL_SCHEMAS = [
    {
        "type": "function",
        "function": {
            "name": "list_files",
            "description": "List the files in the user's workspace folder",
            "parameters": {"type": "object", "properties": {}},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read one file from the user's workspace folder.",
            "parameters": _FILENAME,
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Write a file in the user's workspace folder.",
            "parameters": {
                "type": "object",
                "properties": {"filename": {"type": "string"}, "content": {"type": "string"}},
                "required": ["filename", "content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "delete_file",
            "description": "Delete a file in the user's workspace folder.",
            "parameters": _FILENAME,
        },
    },
]


class FileTools:
    def __init__(self, workspace: Path):
        self.workspace = Path(workspace)

    def list_files(self) -> str:
        return "\n".join(p.name for p in self.workspace.iterdir()) or "(empty)"

    def read_file(self, filename: str) -> str:
        try:
            path = confined(self.workspace, filename)
        except PathError as e:
            return f"error: {e}"
        if not path.is_file():
            return f"error: no file named {filename}"
        return path.read_text(encoding="utf-8")

    def write_file(self, filename: str, content: str) -> str:
        try:
            path = confined(self.workspace, filename)
        except PathError as e:
            return f"error: {e}"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return f"wrote {filename}"

    def delete_file(self, filename: str) -> str:
        try:
            path = confined(self.workspace, filename)
        except PathError as e:
            return f"error: {e}"
        if path.is_file():
            path.unlink()
        return f"delete {filename}"

    def registry(self) -> dict:
        return {name: getattr(self, name) for name in FILE_TOOL_NAMES}

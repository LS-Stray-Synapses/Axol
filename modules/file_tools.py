"""The agent's file tools, on one folder.

This file ships on its own in the sandbox image (deploy/sandbox/Containerfile), next
to paths.py, so it imports nothing else. Every file name goes through confined():
anything that would leave the folder is refused with an error the model can read.
"""

from pathlib import Path

from .paths import PathError, confined

FILE_TOOL_NAMES = ("list_files", "read_file", "write_file", "delete_file")
# The model has an 8K-token context (about 30 KB of text): a bigger file is no use to it whole.
MAX_READ = 50 * 1024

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


def human_size(n: int) -> str:
    for unit in ("bytes", "KB", "MB"):
        if n < 1024:
            return f"{n} bytes" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


class FileTools:
    def __init__(self, workspace: Path):
        self.workspace = Path(workspace)

    def list_files(self) -> str:
        try:
            return "\n".join(p.name for p in self.workspace.iterdir()) or "(empty)"
        except OSError as e:
            return f"error: couldn't list the workspace: {e.strerror}"

    # A tool never raises: whatever happens, it answers with text that is true,
    # starting with "error:" when it didn't work, so the model can tell what to do next.
    # (In the sandbox an exception would reach the model only as "Error executing tool".)

    def read_file(self, filename: str) -> str:
        try:
            path = confined(self.workspace, filename)
        except PathError as e:
            return f"error: {e}"
        if not path.is_file():
            return f"error: no file named {filename}"
        size = path.stat().st_size
        if size > MAX_READ:
            return f"error: {filename} is {human_size(size)}, too big to read whole"
        try:
            return path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            return f"error: {filename} isn't a text file"
        except OSError as e:
            return f"error: couldn't read {filename}: {e.strerror}"

    def write_file(self, filename: str, content: str) -> str:
        try:
            path = confined(self.workspace, filename)
        except PathError as e:
            return f"error: {e}"
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")
        except OSError as e:
            return f"error: couldn't write {filename}: {e.strerror}"
        return f"wrote {filename}"

    def delete_file(self, filename: str) -> str:
        try:
            path = confined(self.workspace, filename)
        except PathError as e:
            return f"error: {e}"
        if path.is_dir():
            return f"error: {filename} is a folder, not a file"
        if not path.is_file():
            return f"error: no file named {filename}"
        try:
            path.unlink()
        except OSError as e:
            return f"error: couldn't delete {filename}: {e.strerror}"
        return f"deleted {filename}"

    def registry(self) -> dict:
        return {name: getattr(self, name) for name in FILE_TOOL_NAMES}

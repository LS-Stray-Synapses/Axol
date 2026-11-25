import datetime
from pathlib import Path

from .paths import PathError, confined

class LocalTools():
    def __init__(self, workspace:Path, memory_file:Path):
        self.workspace = workspace
        self.memory_file = memory_file
        self.source = ""  # where a saved memory came from, e.g. "chat c-123" (set per turn)

    def load_memory(self) -> str:
        if self.memory_file.is_file():
            return self.memory_file.read_text(encoding="utf-8")
        return "(nothing saved yet)"
    
    def save_memory(self, fact: str) -> str:
        # Every fact records when and where it was saved, so a strange one can be traced.
        origin = f"saved {datetime.date.today().isoformat()}" + (f", {self.source}" if self.source else "")
        self.memory_file.parent.mkdir(parents=True, exist_ok=True)
        with self.memory_file.open("a", encoding="utf-8") as f:
            f.write(f"- {fact} ({origin})\n")
        return f"saved: {fact}"
    
    def list_files(self) -> str:
        return "\n".join(p.name for p in self.workspace.iterdir()) or "(empty)"

    # Every file name goes through confined() (modules/paths.py): anything that
    # would leave the workspace is refused with an error the model can read.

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

    def tool_registry(self) -> dict[str, object]:
        return {
            "list_files": self.list_files,
            "read_file": self.read_file, 
            "write_file": self.write_file,
            "delete_file": self.delete_file,
            "save_memory": self.save_memory
        }
    def tool_schemas(self) -> list[dict]:
        return [
            {
                "type": "function",
                "function": {
                    "name": "list_files",
                    "description": "List the files in the user's workspace folder",
                    "parameters": {"type": "object", "properties": {}}
                }
            },
            {
                "type": "function",
                "function": {
                    "name": "read_file",
                    "description": "Read one file from the user's workspace folder.",
                    "parameters": {
                        "type": "object",
                        "properties": {"filename": {"type": "string"}},
                        "required": ["filename"]
                    }
                }
            },
            {
                "type": "function",
                "function": {
                    "name": "write_file",
                    "description": "Write a file in the user's workspace folder.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "filename": {"type": "string"},
                            "content": {"type": "string"}
                        },
                        "required": ["filename", "content"]
                    }
                }
            },
            {
                "type": "function",
                "function": {
                    "name": "delete_file",
                    "description": "Delete a file in the user's workspace folder.",
                    "parameters": {
                        "type": "object",
                        "properties": {
                            "filename": {"type": "string"}
                        },
                        "required": ["filename"]
                    }
                }
            },
            {
                "type": "function",
                "function": {
                    "name": "save_memory",
                    "description": (
                        "Save one short fact about the user to long-term memory. "
                        "Use whenever you learn something worth remembering: their"
                        "name, preferences, projects, recurring tasks."
                    ),
                    "parameters": {
                        "type": "object",
                        "properties": {"fact": {"type": "string"}},
                        "required": ["fact"]
                    }
                }
            }
        ]
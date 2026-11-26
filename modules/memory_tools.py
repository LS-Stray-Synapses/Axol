"""What Axol remembers about one person. Memory is core data: it stays in the harness,
never in a sandbox (part 4 adds the rule that internet-touched jobs can't write it)."""

import datetime
from pathlib import Path

SAVE_MEMORY_SCHEMA = {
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
            "required": ["fact"],
        },
    },
}


class MemoryTools:
    def __init__(self, memory_file: Path, source: str = ""):
        self.memory_file = Path(memory_file)
        self.source = source  # where a saved memory came from, e.g. "chat c-123"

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

    def registry(self) -> dict:
        return {"save_memory": self.save_memory}

    def schemas(self) -> list[dict]:
        return [SAVE_MEMORY_SCHEMA]

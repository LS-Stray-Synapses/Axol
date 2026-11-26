"""File tools and memory tools together, run in the harness itself.

Used in local mode (AXOL_JOBS=local, for development and tests). In sandbox mode
the file tools run in a container instead (modules/jobs.py); memory always stays here.
"""

from pathlib import Path

from .file_tools import FILE_TOOL_SCHEMAS, FileTools
from .memory_tools import MemoryTools


class LocalTools:
    def __init__(self, workspace: Path, memory_file: Path):
        self.files = FileTools(workspace)
        self.memory = MemoryTools(memory_file)
        self.workspace = self.files.workspace
        self.memory_file = self.memory.memory_file

    @property
    def source(self) -> str:
        return self.memory.source

    @source.setter
    def source(self, value: str) -> None:
        self.memory.source = value

    def load_memory(self) -> str:
        return self.memory.load_memory()

    def save_memory(self, fact: str) -> str:
        return self.memory.save_memory(fact)

    def list_files(self) -> str:
        return self.files.list_files()

    def read_file(self, filename: str) -> str:
        return self.files.read_file(filename)

    def write_file(self, filename: str, content: str) -> str:
        return self.files.write_file(filename, content)

    def delete_file(self, filename: str) -> str:
        return self.files.delete_file(filename)

    def tool_registry(self) -> dict[str, object]:
        return {**self.files.registry(), **self.memory.registry()}

    def tool_schemas(self) -> list[dict]:
        return [*FILE_TOOL_SCHEMAS, *self.memory.schemas()]

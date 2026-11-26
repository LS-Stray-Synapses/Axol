"""Where one person's things live.

    <data>/users/<user-id>/memory.md          what Axol remembers about them
    <data>/users/<user-id>/sessions/*.jsonl   what the model saw, per chat
    <workspace>/<user-id>/                    their files

The user id is the random id from accounts.py, never a username, and it comes
from the session, never from the browser. That's what keeps one person's
tools, chats and files away from another's.
"""

import re
import shutil
from pathlib import Path

from .local_tools import LocalTools
from .memory_tools import MemoryTools
from .sessions import SessionStore

_USER_ID = re.compile(r"^[0-9a-f]{16}$")


class UserSpace:
    def __init__(self, data_dir: Path, workspace_dir: Path, user_id: str):
        if not _USER_ID.match(user_id or ""):
            raise ValueError(f"not a user id: {user_id!r}")
        self.user_id = user_id
        self.root = Path(data_dir) / "users" / user_id
        self.memory_file = self.root / "memory.md"
        self.sessions = SessionStore(self.root / "sessions")
        self.workspace = Path(workspace_dir) / user_id

    def ensure(self) -> None:
        self.sessions.root.mkdir(parents=True, exist_ok=True)
        self.workspace.mkdir(parents=True, exist_ok=True)

    def tools(self, source: str = "") -> LocalTools:
        """File and memory tools that can only reach this person's folders."""
        tools = LocalTools(workspace=self.workspace, memory_file=self.memory_file)
        tools.source = source
        return tools

    def memory(self, source: str = "") -> MemoryTools:
        """Only the memory tools (the file tools may run in a sandbox, modules/jobs.py)."""
        return MemoryTools(self.memory_file, source)


def migrate_legacy(data_dir: Path, workspace_dir: Path, space: UserSpace) -> list[str]:
    """Move the single-user data from before accounts into the first admin's space.
    Returns what was moved (relative names), so it can be logged."""
    data_dir, workspace_dir = Path(data_dir), Path(workspace_dir)
    space.ensure()
    moved: list[str] = []

    old_memory = data_dir / "memory.md"
    if old_memory.is_file() and not space.memory_file.exists():
        shutil.move(old_memory, space.memory_file)
        moved.append("memory.md")

    old_sessions = data_dir / "sessions"
    if old_sessions.is_dir():
        for f in sorted(old_sessions.glob("*.jsonl")):
            target = space.sessions.root / f.name
            if not target.exists():
                shutil.move(f, target)
                moved.append(f"sessions/{f.name}")

    if workspace_dir.is_dir():
        for entry in sorted(workspace_dir.iterdir()):
            if entry.name == space.user_id or _USER_ID.match(entry.name):
                continue  # someone's own folder
            target = space.workspace / entry.name
            if not target.exists():
                shutil.move(entry, target)
                moved.append(entry.name)
    return moved

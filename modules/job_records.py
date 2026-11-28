"""A record of every job (one turn of the agent): who ran it, in which profile, how it ended.

Kept in axol.db next to the accounts. At start the harness marks jobs still `running`
as `interrupted`, because a restart ended them (design §7.1; resuming them is project 5).
"""

import sqlite3
import time
from contextlib import closing
from pathlib import Path

STATES = ("running", "done", "failed", "stopped", "interrupted")

_SCHEMA = """
create table if not exists jobs (
    id text primary key,
    user_id text not null,
    conversation text not null,
    profile text not null,
    state text not null,
    started real not null,
    ended real,
    tool_calls integer not null default 0,
    error text not null default ''
);
"""


class JobRecords:
    def __init__(self, db_path: Path, clock=time.time):
        self.db_path = Path(db_path)
        self.clock = clock
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as db, db:
            db.execute("pragma journal_mode = wal")
            db.executescript(_SCHEMA)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.db_path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    def _run(self, sql: str, args: tuple = ()) -> sqlite3.Cursor:
        with closing(self._connect()) as db, db:
            return db.execute(sql, args)

    def start(self, job: str, user: str, conversation: str, profile: str) -> None:
        self._run("insert into jobs (id, user_id, conversation, profile, state, started) "
                  "values (?, ?, ?, ?, 'running', ?)", (job, user, conversation, profile, self.clock()))

    def finish(self, job: str, state: str, tool_calls: int, error: str = "") -> None:
        if state not in STATES or state == "running":
            raise ValueError(f"not a finished state: {state!r}")
        self._run("update jobs set state = ?, ended = ?, tool_calls = ?, error = ? where id = ?",
                  (state, self.clock(), tool_calls, error, job))

    def get(self, job: str) -> dict | None:
        with closing(self._connect()) as db:
            row = db.execute("select * from jobs where id = ?", (job,)).fetchone()
        return dict(row) if row else None

    def latest(self, user: str) -> dict | None:
        with closing(self._connect()) as db:
            row = db.execute("select * from jobs where user_id = ? order by started desc, rowid desc limit 1",
                             (user,)).fetchone()
        return dict(row) if row else None

    def interrupt_running(self) -> int:
        return self._run("update jobs set state = 'interrupted', ended = ? where state = 'running'",
                         (self.clock(),)).rowcount

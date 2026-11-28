"""Every job leaves a record: who, which profile, how it ended."""

import pytest

from modules.job_records import JobRecords

JOB, USER = "a1b2c3d4e5f60718", "3f9a0c1d2e3b4a59"


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_a_job_runs_then_finishes(tmp_path):
    clock = Clock()
    records = JobRecords(tmp_path / "axol.db", clock=clock)
    records.start(JOB, USER, "c-123", "files")
    assert records.get(JOB)["state"] == "running"

    clock.now = 1012.5
    records.finish(JOB, "done", tool_calls=3)
    job = records.get(JOB)
    assert (job["user_id"], job["conversation"], job["profile"]) == (USER, "c-123", "files")
    assert (job["state"], job["tool_calls"], job["error"]) == ("done", 3, "")
    assert (job["started"], job["ended"]) == (1000.0, 1012.5)


def test_running_jobs_become_interrupted_at_start(tmp_path):
    records = JobRecords(tmp_path / "axol.db")
    records.start(JOB, USER, "c-1", "files")
    records.start("0" * 16, USER, "c-2", "files")
    records.finish("0" * 16, "done", tool_calls=0)

    assert records.interrupt_running() == 1                 # only the one still running
    assert records.get(JOB)["state"] == "interrupted"
    assert records.get("0" * 16)["state"] == "done"


def test_unknown_states_are_refused(tmp_path):
    records = JobRecords(tmp_path / "axol.db")
    records.start(JOB, USER, "c-1", "files")
    with pytest.raises(ValueError):
        records.finish(JOB, "sort of done", tool_calls=0)


def test_an_unknown_job_is_none(tmp_path):
    assert JobRecords(tmp_path / "axol.db").get(JOB) is None


def test_the_latest_job_of_a_user(tmp_path):
    clock = Clock()
    records = JobRecords(tmp_path / "axol.db", clock=clock)
    records.start("1" * 16, USER, "c-1", "files")
    clock.now += 1
    records.start("2" * 16, USER, "c-1", "files")
    records.start("3" * 16, "9" * 16, "c-9", "files")
    assert records.latest(USER)["id"] == "2" * 16
    assert records.latest("0" * 16) is None

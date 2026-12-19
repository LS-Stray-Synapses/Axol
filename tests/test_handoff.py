import pytest
from types import SimpleNamespace

from modules.handoff import Handoff, HandoffError, check_job


def job_with(*names):
    return SimpleNamespace(tools=set(names))


def test_files_and_time_are_allowed():
    assert check_job(job_with("read_file", "get_current_time")) is None
    assert check_job(job_with("read_file", "convert_time")) is None
    assert check_job(job_with("read_file", "get_time_ago")) is None


def test_research_alone_is_allowed():
    assert check_job(job_with("research")) is None


def test_research_and_a_file_tool_are_refused():
    with pytest.raises(ValueError, match="a job can't have both web and private tools"):
        check_job(job_with("research", "write_file"))


def test_research_and_memory_are_refused():
    with pytest.raises(ValueError, match="a job can't have both web and private tools"):
        check_job(job_with("research", "save_memory"))


RESEARCH = "Find the example.com page."
FILES = "Add a note about it."
FOUND = "ORIGINAL PAGE TEXT ONLY IN RESEARCH"


def ready():
    handoff = Handoff(RESEARCH, FILES)
    handoff.start_research()
    handoff.research_done(FOUND)
    return handoff


def test_send_before_research_finished_is_refused():
    with pytest.raises(HandoffError, match="can't send from new"):
        Handoff(RESEARCH, FILES).send("edited")


def test_send_twice_is_refused():
    handoff = ready()
    handoff.send("edited")
    with pytest.raises(HandoffError, match="can't send from sent"):
        handoff.send("edited")


def test_send_after_cancel_is_refused():
    handoff = ready()
    handoff.cancel()
    with pytest.raises(HandoffError, match="can't send from cancelled"):
        handoff.send("edited")


def test_research_starts_from_its_task_only():
    job = Handoff(RESEARCH, FILES).start_research()
    assert set(job.tools) == {"research"}
    assert [m["role"] for m in job.messages] == ["system", "user"]
    assert job.messages[1]["content"] == RESEARCH
    assert FILES not in job.messages[1]["content"]


def test_send_uses_the_text_the_person_sent():
    job = ready().send("edited")
    text = "\n".join(m["content"] for m in job.messages)
    assert "edited" in text
    assert FILES in text
    assert FOUND not in text
    assert "save_memory" not in job.tools
    assert set(job.tools) == {"list_files", "read_file", "write_file", "delete_file"}
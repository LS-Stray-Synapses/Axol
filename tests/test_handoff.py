import pytest
from types import SimpleNamespace

from modules.handoff import Handoff, HandoffError, check_job, start_checked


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


def test_run_turn_refuses_a_mixed_tool_list():
    started = []
    job = SimpleNamespace(tools={"research", "read_file"})
    with pytest.raises(ValueError, match="a job can't have both web and private tools"):
        start_checked(job, lambda: started.append("started"))
    assert started == []


def test_a_mixed_split_needs_both_halves():
    from modules.handoff import split_request
    assert split_request('{"research": "find the page", "files": "save a note"}') == {
        "research": "find the page",
        "files": "save a note",
    }
    with pytest.raises(ValueError, match="error:"):
        split_request("{}")


def test_a_mixed_request_starts_research_and_not_files():
    from modules.handoff import begin_mixed
    handoff, job = begin_mixed("find the page", "save a note")
    assert handoff.state == "researching"
    assert set(job.tools) == {"research"}
    assert job.messages[1]["content"] == "find the page"
    assert "save a note" not in job.messages[1]["content"]


def test_the_agent_can_ask_for_a_split_with_no_tools():
    from modules.agent import Agent
    assert hasattr(Agent, "split_request")
    

def test_run_turn_asks_the_model_to_split():
    import inspect
    import mock_server
    assert "split_request" in inspect.getsource(mock_server.run_turn)


def test_a_files_request_starts_one_files_job():
    from modules.handoff import split_request
    assert split_request('{"files": "save a note"}') == {"files": "save a note"}


def test_a_web_request_starts_one_research_job():
    from modules.handoff import split_request
    assert split_request('{"research": "find the page"}') == {"research": "find the page"}
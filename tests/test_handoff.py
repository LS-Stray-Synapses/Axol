import pytest
from types import SimpleNamespace

from modules.handoff import check_job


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
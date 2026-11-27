"""The launcher: the only part that starts containers, and only from a profile."""

import json

import pytest

from deploy.launcher.launcher import Refused, Request, parse_request

PROFILES = {"files": {}}
JOB = "a1b2c3d4e5f60718"
USER = "3f9a0c1d2e3b4a59"


def line(start: dict) -> bytes:
    return json.dumps({"start": start}).encode() + b"\n"


def test_a_good_request_is_accepted():
    req = parse_request(line({"job": JOB, "user": USER, "profile": "files"}), PROFILES)
    assert req == Request(job=JOB, user=USER, profile="files")


@pytest.mark.parametrize("bad", [
    b"not json\n",
    b'{"stop": {}}\n',                                                     # a different command
    json.dumps({"start": {"job": JOB, "user": USER, "profile": "files"},
                "extra": 1}).encode(),                                     # something next to start
    line({"job": JOB, "user": USER, "profile": "files", "mount": "/"}),   # sneaking in a mount
    line({"job": JOB, "user": USER}),                                      # missing the profile
    line({"job": JOB, "user": USER, "profile": "root"}),                   # unknown profile
    line({"job": JOB, "user": "../etc", "profile": "files"}),              # a path as user id
    line({"job": JOB, "user": USER.upper(), "profile": "files"}),          # uppercase
    line({"job": "x", "user": USER, "profile": "files"}),                  # too short
    line({"job": JOB, "user": 12345, "profile": "files"}),                 # a number, not text
    line({"job": JOB, "user": USER + "\n", "profile": "files"}),          # a hidden newline after the id
    b"[]\n",                                                              # JSON, but not an object
    b"\xff\xfe garbage\n",                                                # bytes that aren't text at all
])
def test_anything_but_the_one_good_shape_is_refused(bad):
    with pytest.raises(Refused):
        parse_request(bad, PROFILES)
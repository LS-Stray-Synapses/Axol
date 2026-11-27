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

# ------------------------------------------------------------- from request to command

from pathlib import Path

from deploy.launcher.launcher import load_profiles, podman_args, user_folder

FILES = {"image": "localhost/axol-sandbox:latest", "network": "none", "workspace": "rw",
         "memory": "512m", "cpus": "1", "pids": 64, "seconds": 600}
REQ = Request(job=JOB, user=USER, profile="files")


def test_podman_args_are_exactly_the_profile(tmp_path):
    folder = tmp_path / USER
    assert podman_args(FILES, REQ, folder) == [
        "run", "--rm", "-i",
        "--name", f"axol-job-{JOB}", "--label", f"axol.job={JOB}",
        "--network", "none",
        "--read-only", "--tmpfs", "/tmp:size=64m",
        "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--userns", "keep-id:uid=10001,gid=10001",
        "--memory", "512m", "--cpus", "1", "--pids-limit", "64",
        "-v", f"{folder}:/workspace:rw",
        "localhost/axol-sandbox:latest",
    ]


def test_the_only_mount_is_the_users_folder(tmp_path):
    args = podman_args(FILES, REQ, tmp_path / USER)
    assert args.count("-v") == 1


def test_a_user_without_a_folder_is_refused(tmp_path):
    with pytest.raises(Refused):
        user_folder(tmp_path, USER)


def test_a_users_folder_may_not_be_a_link(tmp_path):
    (tmp_path / "elsewhere").mkdir()
    (tmp_path / USER).symlink_to(tmp_path / "elsewhere")
    with pytest.raises(Refused):
        user_folder(tmp_path, USER)


def test_a_real_folder_is_found(tmp_path):
    (tmp_path / USER).mkdir()
    assert user_folder(tmp_path, USER) == tmp_path / USER


def test_the_files_profile_in_the_repo_has_no_network():
    profiles = load_profiles(Path(__file__).parent.parent / "deploy" / "launcher" / "profiles.json")
    assert profiles["files"]["network"] == "none"

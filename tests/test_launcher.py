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


# ------------------------------------------------------------- the socket and the pipe
# These run the launcher for real, but with a fake spawn: instead of podman it starts a
# tiny program that repeats every line back (like cat). The launcher can't tell.

import asyncio
import os
import stat
import sys
import tempfile

from deploy.launcher.launcher import Launcher, serve

ECHO = "import sys\nfor line in sys.stdin:\n    sys.stdout.write(line)\n    sys.stdout.flush()\n"
PROFILES_FILES = {"files": FILES}


class FakeSpawn:
    def __init__(self):
        self.calls: list[list[str]] = []
        self.procs = []

    async def __call__(self, args):
        self.calls.append(args)
        proc = await asyncio.create_subprocess_exec(
            sys.executable, "-c", ECHO, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
        self.procs.append(proc)
        return proc


@pytest.fixture
def place():
    """A short folder for the socket (socket paths must be under ~100 characters),
    with one user's workspace in it."""
    root = Path(tempfile.mkdtemp(prefix="axl"))
    (root / "ws" / USER).mkdir(parents=True)
    yield root


async def stop(server, writer):
    """Hang up, then wait for the launcher to finish every connection before the test ends."""
    writer.close()
    await writer.wait_closed()
    server.close()
    await server.wait_closed()


def run(coro):
    return asyncio.run(asyncio.wait_for(coro, timeout=10))


async def start(place, spawn):
    launcher = Launcher(PROFILES_FILES, place / "ws", spawn=spawn)
    server = await serve(place / "run" / "launcher.sock", launcher)
    reader, writer = await asyncio.open_unix_connection(place / "run" / "launcher.sock")
    return server, reader, writer


def test_a_good_request_starts_the_sandbox_and_relays(place):
    async def body():
        spawn = FakeSpawn()
        server, reader, writer = await start(place, spawn)
        writer.write(line({"job": JOB, "user": USER, "profile": "files"}))
        assert json.loads(await reader.readline()) == {"ok": True}

        writer.write(b"ping\n")
        assert await reader.readline() == b"ping\n"           # it went in and came back out

        assert spawn.calls == [podman_args(FILES, REQ, place / "ws" / USER)]
        await stop(server, writer)
    run(body())


def test_a_refused_request_gets_the_reason_and_no_sandbox(place):
    async def body():
        spawn = FakeSpawn()
        server, reader, writer = await start(place, spawn)
        writer.write(line({"job": JOB, "user": "0" * 16, "profile": "files"}))   # no folder

        assert json.loads(await reader.readline()) == {"error": "no workspace for this user"}
        assert await reader.read() == b""                      # and the line is hung up
        assert spawn.calls == []
        await stop(server, writer)
    run(body())


def test_a_huge_first_line_is_refused(place):
    async def body():
        spawn = FakeSpawn()
        server, reader, writer = await start(place, spawn)
        writer.write(b"x" * 5000)
        await writer.drain()

        assert json.loads(await reader.readline()) == {"error": "request too long"}
        assert spawn.calls == []
        await stop(server, writer)
    run(body())


def test_hanging_up_ends_the_sandbox(place):
    async def body():
        spawn = FakeSpawn()
        server, reader, writer = await start(place, spawn)
        writer.write(line({"job": JOB, "user": USER, "profile": "files"}))
        await reader.readline()

        writer.close()                                         # the harness hangs up
        await asyncio.wait_for(spawn.procs[0].wait(), timeout=3)
        assert spawn.procs[0].returncode is not None           # the sandbox is gone
        await stop(server, writer)
    run(body())


def test_the_socket_is_only_for_its_owner(place):
    async def body():
        server, _, writer = await start(place, FakeSpawn())
        sock = place / "run" / "launcher.sock"
        assert stat.S_IMODE(os.stat(sock).st_mode) == 0o600
        assert stat.S_IMODE(os.stat(sock.parent).st_mode) == 0o700
        await stop(server, writer)
    run(body())

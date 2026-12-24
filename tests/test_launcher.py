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
        "run", "--rm", "-i", "--log-driver", "none",
        "--name", f"axol-job-{JOB}", "--label", f"axol.job={JOB}",
        "--network", "none",
        "--read-only", "--tmpfs", "/tmp:size=64m",
        "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--userns", "keep-id:uid=10001,gid=10001",
        "--memory", "512m", "--cpus", "1", "--pids-limit", "64", "--timeout", "600",
        "-v", f"{folder}:/workspace:rw",
        "localhost/axol-sandbox:latest",
    ]


def test_a_profile_with_no_workspace_gets_no_mount(tmp_path):
    time = dict(FILES, workspace=None)
    args = podman_args(time, REQ, tmp_path / USER)
    assert "-v" not in args
    assert args[-1] == FILES["image"]


def test_a_sandboxs_output_is_never_logged(tmp_path):
    # Its output is the MCP traffic: file names and contents. Podman's default log
    # driver (journald) would keep a copy of every line in the system journal.
    args = podman_args(FILES, REQ, tmp_path / USER)
    assert args[args.index("--log-driver") + 1] == "none"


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


def test_the_time_profile_has_no_network_and_no_workspace():
    profiles = load_profiles(Path(__file__).parent.parent / "deploy" / "launcher" / "profiles.json")
    time = profiles["time"]
    assert time["network"] == "none"
    assert time["workspace"] is None
    assert time["image"] == "localhost/axol-time:latest"
    assert time["memory"] == "128m"
    assert time["cpus"] == "0.5"
    assert time["pids"] == 32
    assert time["seconds"] == 600


def test_the_files_profile_still_mounts_the_workspace():
    profiles = load_profiles(Path(__file__).parent.parent / "deploy" / "launcher" / "profiles.json")
    files = profiles["files"]
    assert files["workspace"] == "rw"
    assert files["network"] == "none"
    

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


class FakePodman:
    """Records the podman commands the launcher runs (rm -f, ps) instead of running them."""
    def __init__(self, ps_output=""):
        self.commands: list[list[str]] = []
        self.ps_output = ps_output

    async def __call__(self, args):
        self.commands.append(args)
        return self.ps_output if args[:1] == ["ps"] else ""


async def start(place, spawn, podman_cmd=None, profiles=PROFILES_FILES, **caps):
    launcher = Launcher(profiles, place / "ws", spawn=spawn, run=podman_cmd or FakePodman(), **caps)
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

TIME = dict(FILES, workspace=None)


def test_a_time_request_starts_without_a_user_folder(place):
    async def body():
        spawn = FakeSpawn()
        (place / "ws" / USER).rmdir()  # this person has no workspace
        server, reader, writer = await start(place, spawn, profiles={"time": TIME})
        writer.write(line({"job": JOB, "user": USER, "profile": "time"}))

        assert json.loads(await reader.readline()) == {"ok": True}
        assert spawn.calls == [podman_args(TIME, Request(JOB, USER, "time"), None)]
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


def test_a_huge_first_line_is_refused(place, capsys):
    async def body():
        spawn = FakeSpawn()
        server, reader, writer = await start(place, spawn)
        writer.write(b"x" * 5000)
        await writer.drain()

        assert json.loads(await reader.readline()) == {"error": "request too long"}
        assert spawn.calls == []
        await stop(server, writer)
    run(body())
    assert "[launcher] refused: request too long" in capsys.readouterr().out  # every refusal is logged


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


# ------------------------------------------------------------- limits and cleanup

def test_the_container_is_removed_when_the_job_ends(place):
    async def body():
        podman_cmd = FakePodman()
        server, reader, writer = await start(place, FakeSpawn(), podman_cmd)
        writer.write(line({"job": JOB, "user": USER, "profile": "files"}))
        await reader.readline()
        await stop(server, writer)
        assert ["rm", "-f", f"axol-job-{JOB}"] in podman_cmd.commands
    run(body())


def test_a_refused_request_removes_nothing(place):
    async def body():
        podman_cmd = FakePodman()
        server, reader, writer = await start(place, FakeSpawn(), podman_cmd)
        writer.write(b"nope\n")
        await reader.readline()
        await stop(server, writer)
        assert podman_cmd.commands == []
    run(body())


def test_the_time_limit_ends_the_sandbox(place):
    async def body():
        spawn, podman_cmd = FakeSpawn(), FakePodman()
        short = {"files": {**FILES, "seconds": 1}}
        server, reader, writer = await start(place, spawn, podman_cmd, profiles=short)
        writer.write(line({"job": JOB, "user": USER, "profile": "files"}))
        await reader.readline()

        assert await asyncio.wait_for(reader.read(), timeout=3) == b""   # hung up by the launcher
        assert ["rm", "-f", f"axol-job-{JOB}"] in podman_cmd.commands
        await stop(server, writer)
    run(body())


async def open_job(place, job, user):
    reader, writer = await asyncio.open_unix_connection(place / "run" / "launcher.sock")
    writer.write(line({"job": job, "user": user, "profile": "files"}))
    return json.loads(await reader.readline()), writer


def test_one_person_may_run_two_sandboxes_at_once(place):
    async def body():
        server, _, first = await start(place, FakeSpawn())
        a, w1 = await open_job(place, "1" * 16, USER)
        b, w2 = await open_job(place, "2" * 16, USER)
        c, w3 = await open_job(place, "3" * 16, USER)
        assert (a, b) == ({"ok": True}, {"ok": True})
        assert c == {"error": "busy: you already have 2 jobs running"}
        for w in (w1, w2, w3):
            w.close()
        await stop(server, first)
    run(body())


def test_axol_runs_at_most_four_sandboxes(place):
    async def body():
        users = [f"{i}" * 16 for i in "abcde"]
        for u in users:
            (place / "ws" / u).mkdir()
        server, _, first = await start(place, FakeSpawn())
        answers, writers = [], []
        for n, u in enumerate(users):
            answer, w = await open_job(place, f"{n}" * 16, u)
            answers.append(answer)
            writers.append(w)
        assert answers[:4] == [{"ok": True}] * 4
        assert answers[4] == {"error": "busy: Axol is running 4 jobs, try again in a moment"}
        for w in writers:
            w.close()
        await stop(server, first)
    run(body())


def test_a_finished_job_frees_its_place(place):
    async def body():
        server, _, first = await start(place, FakeSpawn(), per_user=1)
        a, w1 = await open_job(place, "1" * 16, USER)
        w1.close()
        await asyncio.sleep(0.3)                                   # let the launcher tidy up
        b, w2 = await open_job(place, "2" * 16, USER)
        assert (a, b) == ({"ok": True}, {"ok": True})
        w2.close()
        await stop(server, first)
    run(body())


def test_the_sweep_removes_leftovers_from_a_crash():
    async def body():
        podman_cmd = FakePodman(ps_output="aaa111\nbbb222\n")
        launcher = Launcher(PROFILES_FILES, Path("/nowhere"), run=podman_cmd)
        assert await launcher.sweep() == 2
        assert podman_cmd.commands == [
            ["ps", "-aq", "--filter", "label=axol.job"],
            ["rm", "-f", "aaa111"],
            ["rm", "-f", "bbb222"],
        ]
    run(body())


CHATTY = ("import sys\nsys.stdout.write('x' * 2_000_000); sys.stdout.flush()\n"   # lots of output nobody reads
          "sys.stdin.read()\n")


def test_a_sandbox_with_unread_output_still_frees_its_place(place):
    """Found in Task 4: killing a sandbox whose output nobody reads left proc.wait() waiting
    for the pipe to empty, forever, so the person's place was never given back."""
    async def body():
        class Chatty(FakeSpawn):
            async def __call__(self, args):
                self.calls.append(args)
                proc = await asyncio.create_subprocess_exec(
                    sys.executable, "-c", CHATTY, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
                self.procs.append(proc)
                return proc

        server, _, first = await start(place, Chatty(), per_user=1)
        a, w1 = await open_job(place, "1" * 16, USER)
        await asyncio.sleep(0.5)                       # the sandbox fills the pipe; we never read it
        w1.close()                                     # hang up
        await asyncio.sleep(1)
        b, w2 = await open_job(place, "2" * 16, USER)
        assert (a, b) == ({"ok": True}, {"ok": True})  # the place came back
        w2.close()
        await stop(server, first)
    run(body())


# A sandbox that stops reading its input at once but keeps running: writing to it fails
# with BrokenPipeError while the other direction is still waiting.
DEAF = "import os, time; os.close(0); time.sleep(5)"


class DeafSpawn(FakeSpawn):
    async def __call__(self, args):
        self.calls.append(args)
        proc = await asyncio.create_subprocess_exec(
            sys.executable, "-c", DEAF, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)
        self.procs.append(proc)
        return proc


def test_a_broken_pipe_is_handled_not_left_behind(place):
    """Every relay task is waited for and its error read, so asyncio never has to report
    'Task exception was never retrieved' (seen now and then after the test suite)."""
    import gc
    unretrieved = []

    async def body():
        def remember(loop, ctx):
            message = ctx.get("message", "")
            if "never retrieved" in message:
                unretrieved.append(message)
        asyncio.get_running_loop().set_exception_handler(remember)
        server, reader, writer = await start(place, DeafSpawn())
        writer.write(line({"job": JOB, "user": USER, "profile": "files"}))
        assert json.loads(await reader.readline()) == {"ok": True}
        try:
            writer.write(b"x" * 200_000)             # into a box that no longer reads
            await writer.drain()
            assert await reader.read() == b""           # the launcher ends the job and hangs up
        except (BrokenPipeError, ConnectionResetError):
            pass                                      # the launcher hung up while this write was still going out
        try:
            await stop(server, writer)
        except (BrokenPipeError, ConnectionResetError):
            pass

    run(body())
    gc.collect()        # a forgotten task reports only when it's freed, after the loop has closed
    assert unretrieved == []


def test_env_comes_from_the_profile(tmp_path):
    profile = dict(FILES, env={"HTTPS_PROXY": "http://axol-proxy:3128"})
    args = podman_args(profile, REQ, tmp_path / USER)
    assert args.count("--env") == 1
    assert "HTTPS_PROXY=http://axol-proxy:3128" in args
    assert args[-1] == FILES["image"]


def test_a_profile_without_env_gains_no_env_flag(tmp_path):
    args = podman_args(FILES, REQ, tmp_path / USER)
    assert "--env" not in args


def test_the_internet_profile_has_no_workspace_and_uses_the_proxy():
    profiles = load_profiles(Path(__file__).parent.parent / "deploy" / "launcher" / "profiles.json")
    internet = profiles["internet"]
    assert internet["workspace"] is None
    assert internet["network"] == "axol-egress"
    assert internet["image"] == "localhost/axol-internet:latest"
    assert internet["env"] == {
        "HTTPS_PROXY": "http://axol-proxy:3128",
        "HTTP_PROXY": "http://axol-proxy:3128",
    }
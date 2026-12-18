#!/usr/bin/env python3
"""The launcher: the only part of Axol that starts containers, and only a sandbox from an approved profile for one checked request."""

import asyncio
import json
import os
import re
import sys
from dataclasses import dataclass
from pathlib import Path

ID = re.compile(r"[0-9a-f]{16}")
MAX_REQUEST = 4096
CHUNK = 65536


@dataclass(frozen=True)
class Request:
    job: str
    user: str
    profile: str


class Refused(ValueError):
    """The request isn't exactly the allowed shape. Its text goes back to the harness."""


def parse_request(line: bytes, profiles: dict) -> Request:
    try:
        message = json.loads(line)
    except ValueError:  # bad JSON, and bytes that aren't text at all
        raise Refused("not JSON")

    if not isinstance(message, dict) or set(message) != {"start"}:
        raise Refused("only a start request is allowed")

    start = message["start"]
    if not isinstance(start, dict) or set(start) != {"job", "user", "profile"}:
        raise Refused("a start request has exactly job, user and profile")

    job, user, profile = start["job"], start["user"], start["profile"]
    for name, value in (("job", job), ("user", user)):
        if not isinstance(value, str) or not ID.fullmatch(value):
            raise Refused(f"bad {name} id")

    if profile not in profiles:
        raise Refused(f"unknown profile {profile!r}")
    return Request(job=job, user=user, profile=profile)


def load_profiles(path: Path) -> dict:
    """The launcher's own profiles (profiles.json): the only sandboxes it can start."""
    return json.loads(path.read_text(encoding="utf-8"))


def user_folder(root: Path, user: str) -> Path:
    """The user's folder must already exist and be a real folder: the launcher never
    creates folders, and a link could point anywhere."""
    folder = root / user
    if folder.is_symlink() or not folder.is_dir():
        raise Refused("no workspace for this user")
    return folder


def podman_args(profile: dict, req: Request, folder: Path | None) -> list[str]:
    """The exact `podman run` arguments for one sandbox, from the profile and the checked request."""
    args = [
        "run", "--rm", "-i",
        "--log-driver", "none",  # its output is file contents: never copy it into the journal
        "--name", f"axol-job-{req.job}", "--label", f"axol.job={req.job}",
        "--network", profile["network"],
        "--read-only", "--tmpfs", "/tmp:size=64m",
        "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--userns", "keep-id:uid=10001,gid=10001",
        "--memory", profile["memory"], "--cpus", profile["cpus"], "--pids-limit", str(profile["pids"]),
        "--timeout", str(profile["seconds"]),
    ]
    if profile["workspace"] is not None:
        args += ["-v", f"{folder}:/workspace:{profile['workspace']}"]
    for key, value in profile.get("env", {}).items():
        args += ["--env", f"{key}={value}"]
    args.append(profile["image"])
    return args


async def podman(args: list[str]) -> asyncio.subprocess.Process:
    return await asyncio.create_subprocess_exec(
        "podman", *args, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)


async def podman_quiet(args: list[str]) -> str:
    """Run a short podman command (rm, ps) and return what it printed."""
    proc = await asyncio.create_subprocess_exec(
        "podman", *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    out, _ = await proc.communicate()
    return out.decode()


async def pump(src: asyncio.StreamReader, dst: asyncio.StreamWriter) -> None:
    """Copy src to dst until src ends, then close dst so the other side sees the end too."""
    try:
        while True:
            chunk = await src.read(CHUNK)
            if not chunk:
                break
            dst.write(chunk)
            await dst.drain()
    finally:
        dst.close()


async def answer(writer: asyncio.StreamWriter, message: dict) -> None:
    writer.write(json.dumps(message).encode() + b"\n")
    await writer.drain()


class Launcher:
    def __init__(self, profiles: dict, workspace_root: Path, spawn=podman, run=podman_quiet,
                 per_user: int = 2, total: int = 4):
        self.profiles = profiles
        self.workspace_root = Path(workspace_root)
        self.spawn = spawn
        self.run = run
        self.per_user = per_user
        self.total = total
        self.running: dict[str, int] = {}

    def take_place(self, user: str) -> None:
        if self.running.get(user, 0) >= self.per_user:
            raise Refused(f"busy: you already have {self.per_user} jobs running")
        if sum(self.running.values()) >= self.total:
            raise Refused(f"busy: Axol is running {self.total} jobs, try again in a moment")
        self.running[user] = self.running.get(user, 0) + 1

    def give_back_place(self, user: str) -> None:
        self.running[user] -= 1
        if not self.running[user]:
            del self.running[user]

    async def sweep(self) -> int:
        """Remove every sandbox left from before (a crash, a power cut). Returns how many."""
        leftovers = (await self.run(["ps", "-aq", "--filter", "label=axol.job"])).split()
        for container in leftovers:
            await self.run(["rm", "-f", container])
        if leftovers:
            print(f"[launcher] removed {len(leftovers)} leftover sandbox(es)", flush=True)
        return len(leftovers)

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """One connection = one sandbox: check, answer, relay, tidy up."""
        req = proc = None
        has_place = False
        pumps: list[asyncio.Task] = []
        try:
            try:
                line = await reader.readline()
            except ValueError:  # longer than MAX_REQUEST
                print("[launcher] refused: request too long", flush=True)
                await answer(writer, {"error": "request too long"})
                return

            try:
                req = parse_request(line, self.profiles)
                profile = self.profiles[req.profile]
                folder = user_folder(self.workspace_root, req.user) if profile["workspace"] is not None else None
                self.take_place(req.user)
                has_place = True
            except Refused as e:
                print(f"[launcher] refused: {e}", flush=True)
                await answer(writer, {"error": str(e)})
                return

            proc = await self.spawn(podman_args(profile, req, folder))
            print(f"[launcher] started job {req.job} for user {req.user} ({req.profile})", flush=True)
            await answer(writer, {"ok": True})

            pumps = [asyncio.create_task(pump(reader, proc.stdin)),     # harness → sandbox
                     asyncio.create_task(pump(proc.stdout, writer))]    # sandbox → harness
            done, pending = await asyncio.wait(pumps, timeout=profile["seconds"],
                                               return_when=asyncio.FIRST_COMPLETED)
            if not done:
                print(f"[launcher] job {req.job} reached its time limit", flush=True)
            for task in pending:
                task.cancel()
        finally:
            try:
                if proc is not None:
                    await self.run(["rm", "-f", f"axol-job-{req.job}"])
                    if proc.returncode is None:
                        proc.kill()
                    try:
                        # communicate(), not wait(): wait() only returns once the output pipe is
                        # empty, and nobody reads it any more, so it could wait forever.
                        await asyncio.wait_for(proc.communicate(), timeout=10)
                    except (TimeoutError, OSError, ValueError):
                        pass
                    print(f"[launcher] stopped job {req.job}", flush=True)
                if has_place:
                    self.give_back_place(req.user)
            finally:
                # Even if this clean-up was cut short (the launcher stopping): wait for both
                # directions and read how each ended. A broken pipe is a normal way for a job
                # to end; left unread, asyncio would report it long after, as an error.
                for task in pumps:
                    task.cancel()  # nothing for one that finished
                await asyncio.gather(*pumps, return_exceptions=True)
                writer.close()


async def serve(socket_path: Path, launcher: Launcher) -> asyncio.Server:
    """Listen on socket_path, usable only by this user (folder 0700, socket 0600)."""
    socket_path = Path(socket_path)
    socket_path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(socket_path.parent, 0o700)
    if socket_path.exists():
        socket_path.unlink()  # left over from a crash, it would block the address
    server = await asyncio.start_unix_server(launcher.handle, path=socket_path, limit=MAX_REQUEST)
    os.chmod(socket_path, 0o600)
    return server


def main() -> None:
    """Run by systemd (axol-launcher.service): read this machine's settings, tidy up, serve."""
    repo = Path(__file__).resolve().parent.parent.parent
    sys.path.insert(0, str(repo))
    from deploy.axolctl import launcher_socket, read_env

    workspace = read_env(repo / ".env").get("AXOL_WORKSPACE_PATH")
    if not workspace:
        sys.exit("[launcher] no AXOL_WORKSPACE_PATH in .env: run ./axol setup first")
    socket_path = launcher_socket()
    launcher = Launcher(load_profiles(Path(__file__).with_name("profiles.json")), Path(workspace))

    async def run_forever() -> None:
        await launcher.sweep()
        server = await serve(socket_path, launcher)
        print(f"[launcher] listening on {socket_path} for {workspace}", flush=True)
        async with server:
            await server.serve_forever()

    asyncio.run(run_forever())


if __name__ == "__main__":
    main()

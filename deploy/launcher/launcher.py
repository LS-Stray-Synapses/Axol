#!/usr/bin/env python3
"""The launcher: the only part of Axol that starts containers, and only a sandbox from an approved profile for one checked request."""

import asyncio
import json
import os
import re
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


def podman_args(profile: dict, req: Request, folder: Path) -> list[str]:
    """The exact `podman run` arguments for one sandbox, from the profile and the checked request."""
    return [
        "run", "--rm", "-i",
        "--name", f"axol-job-{req.job}", "--label", f"axol.job={req.job}",
        "--network", profile["network"],
        "--read-only", "--tmpfs", "/tmp:size=64m",
        "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
        "--userns", "keep-id:uid=10001,gid=10001",
        "--memory", profile["memory"], "--cpus", profile["cpus"], "--pids-limit", str(profile["pids"]),
        "-v", f"{folder}:/workspace:{profile['workspace']}",
        profile["image"],
    ]


async def podman(args: list[str]) -> asyncio.subprocess.Process:
    return await asyncio.create_subprocess_exec(
        "podman", *args, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE)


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
    def __init__(self, profiles: dict, workspace_root: Path, spawn=podman):
        self.profiles = profiles
        self.workspace_root = Path(workspace_root)
        self.spawn = spawn

    async def handle(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """One connection = one sandbox: check, answer, relay, tidy up."""
        proc = None
        try:
            try:
                line = await reader.readline()
            except ValueError:  # longer than MAX_REQUEST
                await answer(writer, {"error": "request too long"})
                return

            try:
                req = parse_request(line, self.profiles)
                folder = user_folder(self.workspace_root, req.user)
            except Refused as e:
                print(f"[launcher] refused: {e}", flush=True)
                await answer(writer, {"error": str(e)})
                return

            proc = await self.spawn(podman_args(self.profiles[req.profile], req, folder))
            print(f"[launcher] started job {req.job} for user {req.user} ({req.profile})", flush=True)
            await answer(writer, {"ok": True})

            to_box = asyncio.create_task(pump(reader, proc.stdin))
            from_box = asyncio.create_task(pump(proc.stdout, writer))
            done, pending = await asyncio.wait({to_box, from_box}, return_when=asyncio.FIRST_COMPLETED)
            for task in pending:
                task.cancel()
        finally:
            if proc is not None and proc.returncode is None:
                proc.kill()
                await proc.wait()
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

#!/usr/bin/env python3
"""The launcher: the only part of Axol that starts containers, and only a sandbox from an approved profile for one checked request."""

import json
import re
from dataclasses import dataclass
from pathlib import Path

ID = re.compile(r"[0-9a-f]{16}")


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
    except ValueError:  # bad JSON, and bytes that aren't text at all (both are ValueErrors)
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
    """The launcher's own profiles (profiles.json, next to this file): the only sandboxes it can start."""
    return json.loads(path.read_text(encoding="utf-8"))


def user_folder(root: Path, user: str) -> Path:
    """The user's workspace folder. It must already exist and be a real folder, not a link:
    the launcher never creates folders, and a link could point anywhere."""
    folder = root / user
    if folder.is_symlink() or not folder.is_dir():
        raise Refused("no workspace for this user")
    return folder


def podman_args(profile: dict, req: Request, folder: Path) -> list[str]:
    """The exact `podman run` arguments for one sandbox. Everything comes from the profile
    and the checked request; nothing from the harness reaches here unchecked."""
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

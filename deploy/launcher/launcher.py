#!/usr/bin/env python3
"""The launcher: the only part of Axol that starts containers, and only a sandbox from an approved profile for one checked request."""

import json
import re
from dataclasses import dataclass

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

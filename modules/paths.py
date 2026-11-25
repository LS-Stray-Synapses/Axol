"""Keep file names inside one folder.

Every file a tool touches is passed through confined(root, name) first. The name
is resolved (following "..", absolute paths and symlinks) and refused unless the
result is still inside root. This is what stops "../.ssh/id_rsa" and a symlink
pointing out of the workspace, and, with users, one person's tools reaching
another person's folder.
"""

from pathlib import Path


class PathError(ValueError):
    pass


def confined(root: Path, name: str) -> Path:
    if not name or not name.strip():
        raise PathError("a file name is required")
    base = root.resolve()
    path = (base / name).resolve()
    if path == base or base not in path.parents:
        raise PathError(f"{name!r} is outside the workspace")
    return path

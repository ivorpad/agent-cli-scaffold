"""Where a CLI keeps things, and how it writes them without tearing.

Two rules, both learned the hard way:

Agents run in parallel. A session file rewritten on every invocation (because
the server rotated a token) will be read half-written by the sibling process,
and it surfaces as a bogus auth failure rather than as a file bug. Every write
here is mkstemp + os.replace, which is atomic within a filesystem.

User-authored config and machine-managed cache are different things with
different lifetimes. Keep them in separate files so `rm` on a poisoned cache
never takes the user's credentials with it.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

#: Owner-only. Config holds credentials often enough that the default should
#: assume it does.
SECRET_MODE = 0o600


def state_dir(app: str, env_var: str | None = None, *, create: bool = True) -> Path:
    """`~/.<app>`, relocatable by env var so tests and containers stay isolated.

    Without the env var, a test run writes to the developer's real config and
    the failure shows up days later in an unrelated session.
    """
    env_var = env_var or f"{app.upper().replace('-', '_')}_CONFIG_DIR"
    root = os.environ.get(env_var)
    path = Path(root).expanduser() if root else Path.home() / f".{app}"
    if create:
        path.mkdir(parents=True, exist_ok=True)
    return path


def write_atomic(path: Path, data: str | bytes, *, mode: int = SECRET_MODE) -> None:
    """Replace `path` in one step, or not at all.

    The temp file is created in the destination directory on purpose: os.replace
    is only atomic within a single filesystem, and /tmp is often a different one.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = data.encode() if isinstance(data, str) else data
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def write_json(path: Path, obj: Any, *, mode: int = SECRET_MODE) -> None:
    write_atomic(path, json.dumps(obj, indent=2) + "\n", mode=mode)


def read_json(path: Path, default: Any = None) -> Any:
    """Read, treating a corrupt file as absent.

    A cache that raises on read is worse than one that misses: the caller can
    always rebuild a miss, but a raise takes down a command that had nothing to
    do with the cache.
    """
    try:
        return json.loads(Path(path).read_text())
    except (OSError, json.JSONDecodeError):
        return default

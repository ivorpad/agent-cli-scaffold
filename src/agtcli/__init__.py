"""agtcli, the parts of an agent-facing CLI that should never be retyped.

Import these instead of copying them. A contract that lives in five projects as
five copies is five things that drift; here a fix reaches every tool that
depends on it.

The rules themselves, and the incident behind each, are in PLAYBOOK.md.
"""

from .app import Session, build, costly, main_for, run
from .errors import (
    AgtcliError,
    AuthError,
    NotFoundError,
    RefusedError,
    TimeoutedError,
    UpstreamError,
    UsageError,
)
from .exits import INTERRUPTED, ExitCode
from .guard import Guard, GuardNotConsulted
from .output import TOKEN_BUDGET, Output, estimate_tokens
from .state import read_json, state_dir, write_atomic, write_json
from .truncate import elide, is_marked, mark_truncation, trim

#: Read from the installed metadata, never written here. Two literals a bump
#: has to keep in step are two literals that drift, which is the same failure
#: as the exit-code table that was maintained in prose beside the enum.
try:
    from importlib.metadata import PackageNotFoundError, version as _version

    __version__ = _version("agent-cli-scaffold")
except PackageNotFoundError:  # a source tree nobody has installed
    __version__ = "0+unknown"

__all__ = [
    "AgtcliError",
    "AuthError",
    "ExitCode",
    "Guard",
    "GuardNotConsulted",
    "INTERRUPTED",
    "NotFoundError",
    "Output",
    "RefusedError",
    "Session",
    "TOKEN_BUDGET",
    "TimeoutedError",
    "UpstreamError",
    "UsageError",
    "build",
    "costly",
    "elide",
    "estimate_tokens",
    "is_marked",
    "main_for",
    "mark_truncation",
    "read_json",
    "run",
    "state_dir",
    "trim",
    "write_atomic",
    "write_json",
]

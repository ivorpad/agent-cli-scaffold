"""agentis, the parts of an agent-facing CLI that should never be retyped.

Import these instead of copying them. A contract that lives in five projects as
five copies is five things that drift; here a fix reaches every tool that
depends on it.

The rules themselves, and the incident behind each, are in PLAYBOOK.md.
"""

from .app import Session, build, costly, main_for, run
from .errors import (
    AgentisError,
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

__version__ = "0.1.0"

__all__ = [
    "AgentisError",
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

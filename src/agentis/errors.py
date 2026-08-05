"""Failures a caller can act on.

Every error carries its exit code and, more usefully, a `remedy`: the thing to
do next. An agent branching on `retryable` and reading `remedy` never has to
parse an error message, which is the only way error handling survives contact
with a model that is bad at reading.
"""

from __future__ import annotations

from .exits import ExitCode


class AgentisError(Exception):
    """Base for anything the CLI reports rather than crashes on."""

    code: ExitCode = ExitCode.ERROR
    remedy: str = ""

    def __init__(self, message: str, *, remedy: str | None = None):
        super().__init__(message)
        if remedy is not None:
            self.remedy = remedy

    @property
    def envelope(self) -> dict:
        """The `--json` error object. Keys are stable; treat them as API."""
        return {
            "error": self.code.kind,
            "message": str(self),
            "exit_code": int(self.code),
            "retryable": self.code.retryable,
            "remedy": self.remedy,
        }


class UsageError(AgentisError):
    code = ExitCode.USAGE
    remedy = "read --help and fix the command line"


class UpstreamError(AgentisError):
    """Network, 5xx, connection reset, the class of thing that flakes."""

    code = ExitCode.ERROR
    remedy = "retry once or twice with backoff; if it persists, the service is down"


class NotFoundError(AgentisError):
    code = ExitCode.NOT_FOUND
    remedy = "check the identifier; do not retry the same one"


class AuthError(AgentisError):
    code = ExitCode.AUTH
    remedy = "re-authenticate; retrying with the same credentials will fail the same way"


class TimeoutedError(AgentisError):
    """Named to avoid shadowing the builtin, which means something narrower."""

    code = ExitCode.TIMEOUT
    remedy = "the work may have been created anyway, go and read it before re-issuing"


class RefusedError(AgentisError):
    """A safety limit said no. Never retry: the answer will not change."""

    code = ExitCode.REFUSED
    remedy = "a limit refused this; raise the limit deliberately or ask a human"

"""The exit-code taxonomy, and the single place it is described.

An agent that has to read prose to decide retry-vs-pivot will get it wrong, so
every failure is a distinct integer. Each code carries its own name, blurb and
retryability, which means the table printed in `--help` is *generated from these
definitions* rather than typed out beside them. That is the whole point: in orly
the notes and the `EX_*` constants were two hand-maintained copies of the same
fact, and copies drift.
"""

from __future__ import annotations

from enum import Enum


class ExitCode(int, Enum):
    """An exit status plus what a caller should do about it."""

    def __new__(cls, value: int, kind: str, retryable: bool, blurb: str):
        obj = int.__new__(cls, value)
        obj._value_ = value
        obj.kind = kind
        obj.retryable = retryable
        obj.blurb = blurb
        return obj

    kind: str
    retryable: bool
    blurb: str

    OK = (0, "ok", False, "success")
    ERROR = (1, "error", True, "network or upstream failure; a retry may help")
    USAGE = (2, "usage", False, "bad flags or arguments; fix the command line")
    NOT_FOUND = (3, "not_found", False, "no such thing; retrying will not help")
    AUTH = (4, "auth", False, "credentials rejected; re-authenticate, do not retry")
    TIMEOUT = (5, "timeout", False, "took too long; the work may exist, go and read it")
    REFUSED = (6, "refused", False, "blocked by a safety limit; ask a human")

    def __str__(self) -> str:  # so f"{code}" is the number, not "ExitCode.OK"
        return str(self.value)


#: 2 is argparse's and click's own convention for usage errors; keeping it means
#: a caller's existing habits still work.
INTERRUPTED = 130

#: A defect in the CLI itself, not a condition the caller created. Deliberately
#: outside the taxonomy above and outside `1`, so nothing reads it as retryable
#: and tries again, the same bug would just happen twice. 70 is sysexits(3)'s
#: EX_SOFTWARE.
SOFTWARE_BUG = 70

_HELP_HEADER = "exit codes, so you can branch without parsing prose:"


def help_table(width: int = 76) -> str:
    """Render the taxonomy for a `--help` epilog.

    Generated, not transcribed, add a code to the enum and it appears here.
    """
    lines = [_HELP_HEADER, ""]
    pad = max(len(c.kind) for c in ExitCode)
    for code in ExitCode:
        head = f"  {code.value}  {code.kind:<{pad}}  "
        body = code.blurb
        # Wrap by hand: rich re-wraps anything wider than the terminal, and a
        # re-wrapped table stops looking like a table.
        room = width - len(head)
        if len(body) > room:
            cut = body.rfind(" ", 0, room)
            lines.append(head + body[:cut])
            lines.append(" " * len(head) + body[cut + 1 :])
        else:
            lines.append(head + body)
    return "\n".join(lines)


def retryable(code: int) -> bool:
    """Whether re-running the identical command could plausibly succeed."""
    try:
        return ExitCode(code).retryable
    except ValueError:
        return False

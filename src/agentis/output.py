"""What goes to stdout, what goes to stderr, and how much of it.

Three rules the caller can rely on:

Under `--json`, stdout carries JSON and nothing else. Not a progress line, not a
warning, not "done." A caller piping into a parser cannot skip your prose.

Compact is the default. The full upstream record is behind `--raw`. orly's
untrimmed record was ~14k tokens per invocation against ~2.4k trimmed, and the
untrimmed version was worse to read as well as more expensive.

Errors appear in both places. Human text on stderr, and, under `--json`, a
typed object on stdout too, because a caller parsing stdout cannot see stderr.
"""

from __future__ import annotations

import json
import sys
from typing import Any, Callable

from rich.console import Console

from .errors import AgentisError
from .exits import ExitCode
from .truncate import annotate_cuts

#: A single invocation costing more than this is a defect, not a preference.
#: Roughly a quarter of an agent's useful working memory spent on one tool call.
TOKEN_BUDGET = 5_000


def estimate_tokens(text: str) -> int:
    """Deliberately crude: ~4 chars per token. Good enough to catch a regression."""
    return len(text) // 4


#: Whether a JSON document has already gone to stdout this process.
#:
#: There is one stdout, and the error path usually runs on a different Output
#: instance from the one that emitted the result, so this cannot live on self.
#: A command that emits and *then* fails would otherwise write two concatenated
#: documents, and "stdout parses whole" quietly stops being true. Found by
#: piping `agentis check --json` into jq, which is exactly how a caller uses it.
_STDOUT_HAS_JSON = False


def _write_json(payload: Any) -> None:
    global _STDOUT_HAS_JSON
    json.dump(payload, sys.stdout, indent=2, default=str)
    sys.stdout.write("\n")
    _STDOUT_HAS_JSON = True


def stdout_has_json() -> bool:
    return _STDOUT_HAS_JSON


class Output:
    """The one thing a command writes through."""

    def __init__(self, *, as_json: bool = False, raw: bool = False):
        self.as_json = as_json
        self.raw = raw
        # soft_wrap when piped so URLs and quotes survive redirection intact;
        # rich would otherwise hard-wrap them at 80 columns and corrupt them.
        self.console = Console(soft_wrap=not sys.stdout.isatty())
        self.err = Console(stderr=True)

    def emit(
        self,
        record: Any,
        *,
        compact: Callable[[Any], Any] | None = None,
        render: Callable[[Any, Console], None] | None = None,
    ) -> None:
        """Write one result in whichever shape was asked for.

        `compact` trims the record for machines; `render` draws it for humans.
        A CLI that supplies neither still works, it just prints JSON.
        """
        # Sibling fields, not only the in-band mark: an agent that quotes a
        # phrase out of a cut string leaves `…[+N chars]` behind with the rest
        # of the string. See truncate.annotate_cuts for the round that paid for
        # this. Under --raw the record is compared against itself, which is the
        # right answer rather than a shortcut: raw is the most complete thing
        # this tool has, so a cut still present in it is one nothing can undo.
        if self.raw or compact is None:
            payload = annotate_cuts(record, record)
        else:
            payload = annotate_cuts(compact(record), record)
        if self.as_json:
            _write_json(payload)
            return
        if render is None:
            # No human renderer supplied: still print the trimmed record, not the
            # whole upstream blob. --raw is the only way to ask for everything.
            self.console.print_json(data=payload, default=str)
        else:
            render(payload, self.console)

    def note(self, message: str) -> None:
        """Progress and asides. Always stderr, stdout belongs to the result."""
        self.err.print(message)

    def fail(self, exc: AgentisError) -> ExitCode:
        """Report a failure in both channels and hand back its exit code.

        If a result already went to stdout, the envelope is withheld from it:
        one document, or the caller's parser breaks on the second. The failure
        still reaches them through stderr and, decisively, the exit code.
        """
        if self.as_json and not stdout_has_json():
            _write_json(exc.envelope)
        self.err.print(f"[red]{exc.code.kind.replace('_', ' ')}:[/] {exc}")
        if exc.remedy:
            self.err.print(f"[dim]-> {exc.remedy}[/]")
        return exc.code

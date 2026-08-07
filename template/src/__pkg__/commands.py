"""What each verb does. Replace these with the real ones.

Four subcommands belong in one file. Split when navigating starts to hurt, and
split along the seams already here, transport, credentials, presentation, not
along a layer diagram drawn in advance.
"""

from __future__ import annotations

import sys

from agentis import AuthError, RefusedError, trim

from . import api

#: Fields worth carrying to a caller. Everything else is markup nobody reads, #: orly's untrimmed record was ~14.5k tokens per call against ~2.4k trimmed.
KEEP = ("id", "title", "url", "excerpt")


def compact(record: dict) -> dict:
    """Trim one record to what a caller can act on, marking anything cut.

    `trim`, not `mark_truncation(elide(...))`: the latter leaves cut values
    exactly as they were and appends a truncation notice to whole ones. Its
    docstring has the incident.
    """
    out = {k: record.get(k) for k in KEEP if record.get(k) is not None}
    if excerpt := out.get("excerpt"):
        out["excerpt"] = trim(str(excerpt), 600)
    return out


def get(session, id: str) -> None:
    record = api.request(session, "GET", f"/records/{id}")
    session.out.emit(record, compact=compact)


def find(session, query: str, limit: int) -> None:
    results = api.request(session, "GET", "/search", params={"q": query, "n": limit})
    hits = results.get("hits", [])
    session.out.emit(
        {"query": query, "count": len(hits), "hits": hits},
        compact=lambda r: {**r, "hits": [compact(h) for h in r["hits"]]},
    )
    # Put the next step where the agent meets it. A hint in the output is read;
    # a man page is not.
    if hits:
        session.out.note(
            f"[dim]{len(hits)} results. Full record: __PKG__ get <id>[/]"
        )


def auth(session, *, paste: bool, status: bool) -> None:
    """Portable first: a pasted header works on every OS and browser.

    Browser-keychain extraction is the convenience path, added second, never
    the only path. And the CLI reads the secret itself, an assistant that
    pipes a cookie through its own transcript has leaked it.
    """
    if status:
        api.request(session, "GET", "/me")
        session.out.note("[green]ok[/], credentials work")
        return
    if not paste:
        session.out.note(
            "Copy the Cookie (or Authorization) header from DevTools, then:\n"
            "  __PKG__ auth --paste < header.txt\n"
            "Or set __PKG_UPPER___TOKEN in the environment for a one-off run."
        )
        return

    header = sys.stdin.read().strip()
    if not header or len(header) < 16:
        raise AuthError(
            "that does not look like a credential header",
            remedy="copy the whole header value, not just the name",
        )
    # Validate before saving: a credential that saves but does not work fails
    # later, somewhere less obvious.
    from agentis import write_atomic

    write_atomic(session.state / "credentials", header)
    api.request(session, "GET", "/me")
    session.out.note(f"[green]saved[/] to {session.state / 'credentials'}")


def submit(session, id: str, *, confirmed: bool) -> None:
    """The irreversible one. Two independent gates, both required."""
    if not confirmed:
        raise RefusedError(
            f"submitting {id} is irreversible and --yes was not given",
            remedy="re-run with --yes once a human has agreed",
        )
    preview = api.request(session, "GET", f"/records/{id}/total")
    # None when the total cannot be read, the guard then refuses rather than
    # letting this proceed blind.
    session.guard.check(preview.get("total"), f"submitting {id}")
    result = api.request(session, "POST", f"/records/{id}/submit")
    session.out.emit(result, compact=compact)

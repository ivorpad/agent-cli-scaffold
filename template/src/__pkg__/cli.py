"""Command surface for __PKG__.

AGENT_NOTES is the tool-specific half of `--help`. agentis appends the
exit-code table, so do not write one here, it would be a second copy of a fact
that already has a home, and the two would drift.

Keep every line under 76 characters: rich re-wraps anything wider and a
re-wrapped table stops looking like a table.
"""

from __future__ import annotations

import typer

import agentis
from agentis import Session

from . import commands

AGENT_NOTES = """\
examples:

  __PKG__ get <id>                 fetch one record
  __PKG__ get <id> --json          machine-readable, compact (~1k tokens)
  __PKG__ get <id> --json --raw    the untrimmed upstream record (large)
  __PKG__ find "<query>"           search
  __PKG__ auth --paste             set credentials; prints instructions

if you are an agent, this part matters:

  * Answer only from what comes back. Do not top it up from memory or the
    open web, and do not describe the result as confirmed by anything else.
  * A value marked "[... truncated" is cut. Quote it short or drop it.
    Do not write the missing words.
  * Ask narrow questions. Retrieval is better on each one separately than
    on all three at once.
  * Independent calls can run at once:
        __PKG__ get a >a.json & __PKG__ get b >b.json & wait
  * Nothing is lost on a timeout, the id is printed before the slow part,
    so re-read with `__PKG__ get <id>` rather than re-issuing the work.

with --json, stdout is only ever JSON, errors included; everything else is
stderr.
"""

app = agentis.build(
    "__PKG__",
    help="__DESC__",
    notes=AGENT_NOTES,
    # Give this a real unit if the tool spends something ("EUR", "calls").
    unit="",
)


@app.command()
def get(
    ctx: typer.Context,
    id: str = typer.Argument(..., help="record id"),
) -> None:
    """Fetch one record."""
    commands.get(Session.get(ctx), id)


@app.command()
def find(
    ctx: typer.Context,
    query: str = typer.Argument(..., help="what to search for"),
    limit: int = typer.Option(10, "--limit", "-n", help="how many results"),
) -> None:
    """Search for records."""
    commands.find(Session.get(ctx), query, limit)


@app.command()
def auth(
    ctx: typer.Context,
    paste: bool = typer.Option(False, "--paste", help="read a header from stdin"),
    status: bool = typer.Option(False, "--status", help="check saved credentials work"),
) -> None:
    """Manage credentials. Secrets are read from stdin or env, never as flags."""
    commands.auth(Session.get(ctx), paste=paste, status=status)


# Delete this command if the tool cannot cause an external effect. If you keep
# any command that spends, sends, deletes or hits a metered API, keep @costly on
# it: agentis then fails the command if it ever runs without consulting a limit.
@app.command()
@agentis.costly
def submit(
    ctx: typer.Context,
    id: str = typer.Argument(..., help="what to submit"),
    yes: bool = typer.Option(False, "--yes", help="required; this is irreversible"),
) -> None:
    """Do the irreversible thing. Gated by --yes and by --max-cost."""
    commands.submit(Session.get(ctx), id, confirmed=yes)


main = agentis.main_for(app)

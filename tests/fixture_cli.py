"""A CLI built the way the template builds one, used by the contract tests.

Run as a subprocess rather than through a test runner: the claim "under --json,
stdout is only ever JSON" is a claim about real file descriptors, and an
in-process runner that merges the streams cannot falsify it.
"""

from __future__ import annotations

import typer

import agentis
from agentis import Session

NOTES = """\
examples:

  fixture get <id>               fetch one
  fixture spend <amount>         costs money; capped by --max-cost

if you are an agent, this part matters:

  * A quote marked "[... truncated]" is cut. Do not complete it.
"""

app = agentis.build("fixture", help="Contract fixture.", notes=NOTES, unit="EUR")


@app.command()
def get(ctx: typer.Context, id: str) -> None:
    """Fetch one thing."""
    s = Session.get(ctx)
    s.out.note("looking it up...")  # must never reach stdout
    if id == "missing":
        raise agentis.NotFoundError(f"no such id: {id}")
    if id == "slow":
        raise agentis.TimeoutedError("gave up waiting")
    if id == "locked":
        raise agentis.AuthError("session rejected")
    if id == "flaky":
        raise agentis.UpstreamError("connection reset")
    record = {"id": id, "quote": "backup jobs at specifi", "junk": "x" * 400}
    s.out.emit(
        record,
        compact=lambda r: {"id": r["id"], "quote": agentis.mark_truncation(r["quote"])},
    )


@app.command()
def cut(ctx: typer.Context) -> None:
    """Emit a record whose long field this CLI trims itself.

    The whole value stays in the record, so `--raw` reaches it and the
    annotation must say so.
    """
    s = Session.get(ctx)
    record = {
        "id": "pc-1152",
        "excerpt": (
            "Alongside 14:05 with two tugs, bunkering deferred to the next "
            "rotation at the operator's request, and the hatch cover was "
            "repaired by the crew before the first lift."
        ),
    }
    s.out.emit(record, compact=lambda r: {"id": r["id"], "excerpt": agentis.elide(r["excerpt"], 60)})


@app.command()
def capped(ctx: typer.Context) -> None:
    """Emit a record the *source* already truncated, so --raw cannot undo it."""
    s = Session.get(ctx)
    record = {"id": "pc-1152", "excerpt": agentis.elide("word " * 90, 60)}
    s.out.emit(record, compact=lambda r: r)


@app.command()
@agentis.costly
def spend(ctx: typer.Context, amount: float) -> None:
    """Spend money, subject to the cap."""
    s = Session.get(ctx)
    s.guard.check(amount, "this purchase")
    s.out.emit({"spent": amount})


@app.command()
@agentis.costly
def blind(ctx: typer.Context) -> None:
    """Spend an amount it cannot determine, must fail closed under a cap."""
    s = Session.get(ctx)
    s.guard.check(None, "this purchase")
    s.out.emit({"spent": "unknown"})


@app.command()
def report(ctx: typer.Context) -> None:
    """Emit a result and then fail, the way `agentis check` does."""
    s = Session.get(ctx)
    s.out.emit({"results": [1, 2, 3], "failed": 1})
    raise agentis.UpstreamError("1 check failed")


@app.command()
@agentis.costly
def sloppy(ctx: typer.Context) -> None:
    """Deliberately forgets the guard. Should be caught as a CLI bug."""
    Session.get(ctx).out.emit({"ok": True})


if __name__ == "__main__":
    raise SystemExit(agentis.run(app))

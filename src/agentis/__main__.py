"""The `agentis` command: scaffold a CLI, then audit it.

Built with agentis, on purpose. A framework whose own CLI does not follow its
contract is advertising, not a contract.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

import typer

import agentis
from agentis import Session
from agentis.checks import CHECKS, run_checks

TEMPLATE = Path(__file__).resolve().parents[2] / "template"
REPO_ROOT = Path(__file__).resolve().parents[2]

NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")

AGENT_NOTES = """\
examples:

  agentis new mytool --description "One line." --triggers "what users type"
  agentis check ./mytool           audit a project against the checklist
  agentis check ./mytool --json    machine-readable, one object per check
  agentis rules                    the checklist itself, with nothing else

what `new` gives you:

  a working, installed, tested CLI that already has typed exit codes, a
  compact/--raw output split, atomic 0600 state, a rotation hook, a blast
  radius guard, a thin skill, and contract tests that pass. You start from a
  passing checklist and replace the API layer.

then, in order:

  1. src/<name>/api.py       point BASE at the service, implement rediscover()
  2. src/<name>/commands.py  replace get/find/submit with the real verbs
  3. src/<name>/cli.py       rewrite AGENT_NOTES; it is what --help prints
  4. skill/SKILL.md          real trigger phrases in the description
  5. delete `submit` only if the tool cannot cause an external effect

`check` exits 1 while anything is still failing, so it works in CI.
"""

app = agentis.build("agentis", help="Build CLIs an agent can drive.", notes=AGENT_NOTES)


@app.command()
def new(
    ctx: typer.Context,
    name: str = typer.Argument(..., help="package and command name, lowercase"),
    description: str = typer.Option(..., "--description", "-d", help="one line"),
    triggers: str = typer.Option(
        "", "--triggers", "-t", help="phrases a user would type; for the skill"
    ),
    dest: Path = typer.Option(Path("."), "--dest", help="where to create it"),
) -> None:
    """Scaffold a new agent-facing CLI."""
    session = Session.get(ctx)
    if not NAME_RE.match(name):
        raise agentis.UsageError(
            f"{name!r} is not usable as a Python package name",
            remedy="use lowercase letters, digits and underscores; start with a letter",
        )
    target = (dest / name).resolve()
    if target.exists():
        raise agentis.UsageError(
            f"{target} already exists",
            remedy="pick another name or --dest, or remove that directory yourself",
        )
    if not TEMPLATE.is_dir():
        raise agentis.NotFoundError(f"template missing at {TEMPLATE}")

    # `--dest` defaults to the working directory, and `uv run --directory
    # <agentis> agentis new ...` makes that the agentis checkout. Measured: a
    # weak model did exactly that, scaffolded into the framework's own tree,
    # then moved it by hand. Say so rather than let it look intentional.
    if REPO_ROOT in target.parents:
        session.out.note(
            f"[yellow]note:[/] creating {name} inside the agentis checkout at "
            f"{REPO_ROOT}.\nPass --dest to put it somewhere else."
        )

    written = _render(TEMPLATE, target, name, description, triggers)
    session.out.emit(
        {"created": str(target), "files": written, "name": name},
        compact=lambda r: {"created": r["created"], "files": len(r["files"])},
    )
    session.out.note(
        f"\n[green]{name}[/] scaffolded. Next:\n"
        f"  cd {target} && uv sync && uv run pytest -q\n"
        f"  uv tool install --editable . && {name} --help\n"
        f"  ln -s {target / 'skill'} ~/.claude/skills/{name}\n"
        f"\nThen replace src/{name}/api.py. Run [bold]agentis check {target}[/] "
        f"before you ship."
    )


@app.command()
def check(
    ctx: typer.Context,
    path: Path = typer.Argument(Path("."), help="project directory"),
) -> None:
    """Audit a project against the checklist. Non-zero while anything fails."""
    session = Session.get(ctx)
    results = run_checks(path.resolve())
    failed = [r for r in results if not r["ok"] and not r["manual"]]
    manual = [r for r in results if r["manual"]]

    def draw(payload, console) -> None:
        for r in payload["results"]:
            mark = "[dim]?[/]" if r["manual"] else ("[green]✓[/]" if r["ok"] else "[red]✗[/]")
            console.print(f"  {mark} {r['name']}: {r['detail']}")
        if manual:
            console.print(
                f"\n[dim]{len(manual)} item(s) cannot be checked mechanically; "
                f"verify them yourself.[/]"
            )

    session.out.emit(
        {"path": str(path), "results": results, "failed": len(failed)},
        render=draw,
    )

    if failed:
        raise agentis.UpstreamError(
            f"{len(failed)} check(s) failed",
            remedy="fix each ✗ above, then re-run agentis check",
        )


@app.command()
def rules(ctx: typer.Context) -> None:
    """Print the checklist, for pasting into a review."""
    session = Session.get(ctx)
    session.out.emit(
        [{"name": c.name, "why": c.why, "manual": c.manual} for c in CHECKS],
    )


def _render(src: Path, dst: Path, name: str, description: str, triggers: str) -> list[str]:
    """Copy the template, substituting tokens in paths and contents."""
    editable = (REPO_ROOT / "pyproject.toml").exists()
    tokens = {
        "__PKG__": name,
        # Also substituted in file *contents*, not just paths: a stray
        # `src/__pkg__` in pyproject.toml built an empty wheel that installed
        # cleanly and then failed at import. Caught by scaffolding for real.
        "__pkg__": name,
        # Environment variables. `build()` derives its prefix with
        # `name.upper().replace("-", "_")`, and the template had no token for
        # that, so every generated README documented `checkit_MAX_COST` while
        # the code read `CHECKIT_MAX_COST`. Following the instructions set
        # nothing and reported nothing.
        "__PKG_UPPER__": name.upper().replace("-", "_"),
        "__DESC__": description,
        "__TRIGGERS__": triggers or f"{name}, run {name}",
        "__AGENTIS_PATH__": str(REPO_ROOT),
    }
    written: list[str] = []
    for source in sorted(src.rglob("*")):
        if "__pycache__" in source.parts:
            continue
        relative = str(source.relative_to(src)).replace("__pkg__", name)
        out = dst / relative
        if source.is_dir():
            out.mkdir(parents=True, exist_ok=True)
            continue
        out.parent.mkdir(parents=True, exist_ok=True)
        body = source.read_text()
        for token, value in tokens.items():
            body = body.replace(token, value)
        if not editable:
            # Installed from a wheel: there is no local path to point uv at.
            body = re.sub(r"\n\[tool\.uv\.sources\][^\[]*", "\n", body)
        out.write_text(body)
        written.append(relative)
    shutil.copystat(src, dst)
    return written


main = agentis.main_for(app)

if __name__ == "__main__":
    main()

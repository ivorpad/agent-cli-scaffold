"""The `agtcli` command: scaffold a CLI, then audit it.

Built with agtcli, on purpose. A framework whose own CLI does not follow its
contract is advertising, not a contract.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import typer

import agtcli
from agtcli import Session
from agtcli.checks import CHECKS, run_checks

REPO_ROOT = Path(__file__).resolve().parents[2]

#: The name on an index, which is not the name you import. A dependency, a
#: `[tool.uv.sources]` key and `importlib.metadata` all want this one; every
#: `import` wants `agtcli`.
DIST = "agent-cli-scaffold"

#: Installed first, checkout second. The wheel force-includes `template/` next
#: to this module; `parents[2]/template` only exists when running from a clone.
_PACKAGED = Path(__file__).resolve().parent / "template"
TEMPLATE = _PACKAGED if _PACKAGED.is_dir() else REPO_ROOT / "template"

NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")

AGENT_NOTES = """\
examples:

  agtcli new mytool --description "One line." --triggers "what users type"
  agtcli check ./mytool           audit a project against the checklist
  agtcli check ./mytool --json    machine-readable, one object per check
  agtcli rules                    the checklist itself, with nothing else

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

app = agtcli.build("agtcli", help="Build CLIs an agent can drive.", notes=AGENT_NOTES)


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
        raise agtcli.UsageError(
            f"{name!r} is not usable as a Python package name",
            remedy="use lowercase letters, digits and underscores; start with a letter",
        )
    target = (dest / name).resolve()
    if target.exists():
        raise agtcli.UsageError(
            f"{target} already exists",
            remedy="pick another name or --dest, or remove that directory yourself",
        )
    if not TEMPLATE.is_dir():
        raise agtcli.NotFoundError(f"template missing at {TEMPLATE}")

    # `--dest` defaults to the working directory, and `uv run --directory
    # <agtcli> agtcli new ...` makes that the agtcli checkout. Measured: a
    # weak model did exactly that, scaffolded into the framework's own tree,
    # then moved it by hand. Say so rather than let it look intentional.
    if REPO_ROOT in target.parents:
        session.out.note(
            f"[yellow]note:[/] creating {name} inside the agtcli checkout at "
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
        f"\nThen replace src/{name}/api.py. Run [bold]agtcli check {target}[/] "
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
        raise agtcli.UpstreamError(
            f"{len(failed)} check(s) failed",
            remedy="fix each ✗ above, then re-run agtcli check",
        )


@app.command()
def rules(ctx: typer.Context) -> None:
    """Print the checklist, for pasting into a review."""
    session = Session.get(ctx)
    session.out.emit(
        [{"name": c.name, "why": c.why, "manual": c.manual} for c in CHECKS],
    )


def _direct_url() -> dict:
    """PEP 610: where this agtcli was installed from. Empty when from an index."""
    try:
        from importlib.metadata import Distribution

        raw = Distribution.from_name(DIST).read_text("direct_url.json")
    except Exception:  # not installed, or metadata we cannot read
        return {}
    try:
        return json.loads(raw) if raw else {}
    except ValueError:
        return {}


def _agtcli_source() -> str | None:
    """The `[tool.uv.sources]` line a generated project needs, or None.

    A generated project depends on `agent-cli-scaffold`, and that name resolves
    on its own only when this copy came from an index. From a clone it needs the
    local path; from `uv tool install git+...` it needs that same URL and
    commit, or `uv sync` in the new project looks for a package published
    nowhere and the scaffold's first instruction fails.
    """
    if (REPO_ROOT / "pyproject.toml").exists():
        return f'{DIST} = {{ path = "{REPO_ROOT}", editable = true }}'
    vcs = _direct_url().get("vcs_info") or {}
    if vcs.get("vcs") == "git":
        rev = vcs.get("commit_id") or vcs.get("requested_revision")
        return f'{DIST} = {{ git = "{_direct_url()["url"]}"' + (
            f', rev = "{rev}" }}' if rev else " }"
        )
    return None


def _render(src: Path, dst: Path, name: str, description: str, triggers: str) -> list[str]:
    """Copy the template, substituting tokens in paths and contents."""
    uv_source = _agtcli_source()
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
        "__AGTCLI_PATH__": str(REPO_ROOT),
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
        # Point the new project's `agtcli` at wherever this one came from. A
        # lambda replacement because the path is Windows-backslashed there and
        # re.sub reads `\g` in a replacement string.
        block = f"\n[tool.uv.sources]\n{uv_source}\n" if uv_source else "\n"
        body = re.sub(r"\n\[tool\.uv\.sources\][^\[]*", lambda _: block, body)
        out.write_text(body)
        written.append(relative)
    shutil.copystat(src, dst)
    return written


main = agtcli.main_for(app)

if __name__ == "__main__":
    main()

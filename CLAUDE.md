# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Commands

```bash
uv sync                                   # add --reinstall-package agent-cli-scaffold if imports fail
uv run pytest -q                          # whole suite (106 tests)
uv run pytest -q tests/test_contract.py   # one file
uv run pytest -q -k "guard"               # one group
uv run pytest -q tests/test_contract.py::TestGuard::test_fails_closed_when_the_total_is_unknown

uv run agtcli --help
uv run agtcli new <name> -d "One line." -t "trigger phrases" --dest <dir>
uv run agtcli check .                    # exits non-zero while any mechanical check fails
```

`uv sync` run before `src/<pkg>/` has any files caches an empty wheel that installs
cleanly and then fails at import. `--reinstall-package` fixes it.

## What this is

A library, not a template that copies code. Five CLIs (orly, mercadona-cli, sxr,
konpy, xcodebuildmcp-cli) each grew their own exit-code taxonomy, compact/`--raw`
split and atomic-write helper, and the copies disagree. `src/agtcli/` is that
contract imported once. `template/` is the thin project shell around it, and
`agtcli check` covers what only a human can confirm.

`PLAYBOOK.md` is the substance: every rule with the incident that paid for it.
Read it before changing behaviour, because most of what looks arbitrary here is
a bug someone already shipped.

## Invariants

These are enforced by tests and are the reason the code looks the way it does.
Breaking one is a contract change, not a refactor.

**The exit-code table in `--help` is generated from `ExitCode`.** `exits.help_table()`
builds it from the enum, so adding a code documents it. Never hand-write a second
copy in a tool's `AGENT_NOTES`; a template test fails if you do.

**`run()` decides every exit.** It calls Typer with `standalone_mode=False` on
purpose, so usage errors reach the same handler as everything else and still get
a JSON envelope. Do not let a command call `sys.exit`.

**stdout carries at most one JSON document.** `output._STDOUT_HAS_JSON` is
module-level because the error path usually runs on a different `Output` than the
one that emitted the result. A command that emits and then fails writes one
document; the failure travels by exit code and stderr.

**The epilog must stay escaped.** rich reads `[/]` as a closing tag and raises
`MarkupError`, taking `--help` down. `build()` escapes it. Keep `AGENT_NOTES`
lines under 76 characters or rich rewraps the table out of alignment.

**Help text stays greppable.** `_let_rich_detect_the_terminal()` resets typer's
`rich_utils.FORCE_TERMINAL`, which is `True` under `GITHUB_ACTIONS`. With it
set, rich's highlighter splits `--max-cost` into three styled spans and the
literal string is not in the output. Do not replace this with stripping colour
outright; `FORCE_COLOR` has to keep working.

**Global flags reach every level.** They are declared on the group callback, so
Typer would omit them from subcommand help and reject them after the subcommand.
`hoist_globals()` handles the argv side, and `build()` wraps `app.command` to
inject an epilog repeating them. Without both, `--max-cost` disappears at the command
that spends money.

**`@costly` cannot be skipped.** A command decorated with it that returns without
calling `guard.check()` raises `GuardNotConsulted`, exit 70. 70 is deliberately
outside the taxonomy so nothing reads it as retryable. `guard.waive(why)` is the
only escape and requires a reason.

**The guard is imported, never vendored.** The template tells you to delete the
costly command for a read-only tool. That instruction must leave the project
green; a test asserts it. This is why there is no `guard.py` inside `template/`.

**Manual checks are never passes.** `run_checks()` returns manual items with
`ok: False` and `manual: True`. A checker that silently drops what it cannot
verify reads as all-clear when it means "I did not look".

## Template mechanics

`agtcli new` substitutes `__PKG__`, `__pkg__`, `__DESC__`, `__TRIGGERS__` and
`__AGTCLI_PATH__` in both path names and file contents. Both case variants
matter: a stray `src/__pkg__` in `pyproject.toml` once built an empty wheel.
`tests/test_scaffold.py` asserts no token survives.

`template/` has to travel inside the wheel. It is force-included at
`agtcli/template`, and `TEMPLATE` resolves there first, falling back to the
sibling directory that only exists in a clone. The wheel shipped without it
once, which made `agtcli --help` and `agtcli check` work and `agtcli new`
fail for everyone who had not cloned the repo.

`_agtcli_source()` decides what a generated project pins `agent-cli-scaffold`
to — the distribution name, which is not the `agtcli` you import — because
that name resolves on its own only from an index: a path pin from a clone, the
same URL and commit from a git install, nothing at all otherwise. So a project
scaffolded from a clone breaks the moment this repo moves.

The generated test suite calls `run_checks()` on itself, so `pytest` fails when
someone strips a safety property while adapting the scaffold. That is deliberate:
a weak model deleted the name-coupled truncation tests rather than keep the
property, and pytest stayed green. Assert properties by reading source, not by
importing a symbol.

## Testing style

`tests/fixture_cli.py` is a real CLI built with `agtcli.build`, run as a
subprocess. "Under `--json`, stdout is only ever JSON" is a claim about file
descriptors, and an in-process runner that merges streams cannot falsify it.

Every test should be a rule from `PLAYBOOK.md` or a bug that actually happened.
When adding one, check it fails against the unfixed code rather than assuming.

## Environment

Typer 0.27 vendors click at `typer._click` and no longer depends on the package,
so `app.py` imports `ClickException`/`UsageError` from there with a fallback.
Verify library APIs with the `context7` skill rather than from memory.

The skill in `skill/` is symlinked to `~/.claude/skills/agtcli` so it versions
with the code. Its body stays a one-liner pointing at `--help`: a CLI is invoked,
not discovered, and what an agent works out for itself is the tool's capabilities,
progressively, from `--help`, then `<verb> --help`, then hints in the output.

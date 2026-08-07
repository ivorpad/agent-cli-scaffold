"""The Typer app factory: one place where every exit is decided.

A CLI built by hand ends up with the exit-code table written twice, once as
constants, once as prose in the help text, and they drift. Here `--help` is
generated from `exits.ExitCode`, so adding a code updates the documentation by
construction.

Typer vendors click as `typer._click` since 0.19; older versions use the real
package. Both are handled below rather than pinned around.
"""

from __future__ import annotations

import functools
import os
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Sequence

import typer
from rich.markup import escape

from . import exits
from .errors import AgtcliError, AuthError, NotFoundError, UpstreamError
from .errors import UsageError as AgtcliUsageError
from .exits import INTERRUPTED, SOFTWARE_BUG, ExitCode
from .guard import Guard, GuardNotConsulted
from .output import Output
from .state import state_dir

try:  # typer >= 0.19 vendors its parser
    from typer._click.exceptions import ClickException, UsageError
except ImportError:  # pragma: no cover - older typer depends on click proper
    from click.exceptions import ClickException, UsageError  # type: ignore[no-redef]


#: Flags that mean the same thing everywhere, so they are accepted everywhere.
GLOBAL_FLAGS = ("--json", "--raw")
GLOBAL_VALUE_FLAGS = ("--max-cost", "--max")


def _let_rich_detect_the_terminal() -> None:
    """Undo typer's "GITHUB_ACTIONS means colour" rule for help output.

    typer.rich_utils sets FORCE_TERMINAL=True whenever GITHUB_ACTIONS,
    FORCE_COLOR or PY_COLORS is set, and rich's highlighter then styles each
    part of a flag separately: `--max-cost` comes out as `-`, `-max`, `-cost`
    with escape sequences between them, so the literal string is not in the
    output at all. Help text is the only documentation an agent gets, and an
    agent in CI greps it. It stayed greppable on a developer's machine and
    stopped being greppable on every runner.

    Back to None, which is rich's own auto-detection: a real terminal still
    gets colour, a pipe does not, and FORCE_COLOR still forces it because rich
    reads that itself.
    """
    try:
        from typer import rich_utils
    except ImportError:  # pragma: no cover - rich extra not installed
        return
    if os.getenv("FORCE_COLOR") or os.getenv("PY_COLORS"):
        return  # asked for colour explicitly; that is not the accident
    rich_utils.FORCE_TERMINAL = None


@dataclass
class Session:
    """What every command needs and no command should construct itself."""

    out: Output
    guard: Guard
    state: Path

    @staticmethod
    def get(ctx: typer.Context) -> Session:
        return ctx.obj


def costly(func: Callable) -> Callable:
    """Mark a command as capable of spending or destroying something.

    The guard then becomes non-optional: if the command returns without having
    consulted it, that raises. A limit you forgot to check is worse than no
    limit, because the operator believes they have one.
    """
    @functools.wraps(func)
    def wrapper(ctx: typer.Context, *args: Any, **kwargs: Any):
        result = func(ctx, *args, **kwargs)
        session = ctx.obj
        if session is not None and not session.guard.consulted:
            raise GuardNotConsulted(
                f"{func.__name__} is marked @costly but never called "
                f"guard.check(); it could act without a limit"
            )
        return result

    wrapper.__agtcli_costly__ = True  # type: ignore[attr-defined]
    return wrapper


def hoist_globals(argv: Sequence[str]) -> list[str]:
    """Let global flags appear after the subcommand.

    An agent writes `tool ask "q" --json`, not `tool --json ask "q"`, and being
    told that is a usage error teaches it nothing useful. mercadona accepts them
    anywhere on the line; so does this.
    """
    argv = list(argv)
    front: list[str] = []
    rest: list[str] = []
    i = 0
    while i < len(argv):
        arg = argv[i]
        if arg == "--":  # everything after is positional; leave it alone
            rest.extend(argv[i:])
            break
        if arg in GLOBAL_FLAGS:
            front.append(arg)
        elif arg in GLOBAL_VALUE_FLAGS and i + 1 < len(argv):
            front.extend([arg, argv[i + 1]])
            i += 1
        elif any(arg.startswith(f"{f}=") for f in GLOBAL_VALUE_FLAGS):
            front.append(arg)
        else:
            rest.append(arg)
        i += 1
    return front + rest


def build(
    name: str,
    *,
    help: str,
    notes: str,
    unit: str = "",
    env_prefix: str | None = None,
) -> typer.Typer:
    """A Typer app already wired to the agent contract.

    `notes` is the tool-specific part of `--help`: what the verbs are and what an
    agent should know. The exit-code table is appended automatically.
    """
    _let_rich_detect_the_terminal()
    env_prefix = env_prefix or name.upper().replace("-", "_")
    epilog = f"{notes.rstrip()}\n\n{exits.help_table()}"

    app = typer.Typer(
        name=name,
        help=help,
        # Escaped, because rich reads `[/]` as a closing tag and raises
        # MarkupError, which would take down --help itself.
        epilog=escape(epilog),
        rich_markup_mode="rich",
        no_args_is_help=True,
        add_completion=False,
        context_settings={"help_option_names": ["-h", "--help"]},
    )

    # Global options are declared on the group callback, so Typer omits them
    # from every subcommand's help. An agent working downwards, `tool --help`
    # then `tool submit --help`, would lose --max-cost at exactly the command that
    # needs it most. Carry them down instead of relying on it having read up.
    sub_epilog = escape(
        f"these work here too, before or after the subcommand:\n\n"
        f"  --json     machine-readable; stdout is then only JSON\n"
        f"  --raw      with --json: the untrimmed record, usually large\n"
        f"  --max-cost N  refuse anything costing over N{' ' + unit if unit else ''}"
        f" (or {env_prefix}_MAX_COST)\n\n"
        f"exit codes and the rest of the rules: {name} --help"
    )
    _register = app.command

    def command(*args: Any, **kwargs: Any):
        kwargs.setdefault("epilog", sub_epilog)
        return _register(*args, **kwargs)

    app.command = command  # type: ignore[method-assign]

    @app.callback()
    def _root(
        ctx: typer.Context,
        as_json: bool = typer.Option(
            False, "--json", help="machine-readable output; stdout is then only JSON"
        ),
        raw: bool = typer.Option(
            False, "--raw", help="with --json: the untrimmed upstream record (large)"
        ),
        max_cost: float | None = typer.Option(
            None,
            "--max-cost",
            help=f"refuse any operation costing over this{' (' + unit + ')' if unit else ''}",
        ),
        max_legacy: float | None = typer.Option(
            None, "--max", hidden=True, help="removed; see --max-cost"
        ),
    ) -> None:
        # `--max` read as a page size. Three weak agents, hunting for the rest
        # of a truncated field, ran `--max 999999` and `--max 10000` to ask for
        # more data. In this library that flag is the spend cap, so an agent
        # that believes it is lifting a result limit is lifting the one control
        # standing between it and a large bill. Kept only to refuse loudly: a
        # silent alias would preserve the hazard exactly.
        if max_legacy is not None:
            raise AgtcliUsageError(
                "--max was renamed to --max-cost because it reads as a page size",
                remedy=(
                    "if you meant the spend cap, use --max-cost; if you wanted "
                    "more results, this flag was never that"
                ),
            )
        # The env var moved with the flag. Ignoring the old name would run the
        # tool uncapped for anyone who had set it, which is the one failure a
        # spend cap exists to prevent, so refuse instead.
        if os.environ.get(f"{env_prefix}_MAX") and not os.environ.get(f"{env_prefix}_MAX_COST"):
            raise AgtcliUsageError(
                f"{env_prefix}_MAX was renamed to {env_prefix}_MAX_COST and is "
                f"no longer read; this run would have been uncapped",
                remedy=f"export {env_prefix}_MAX_COST instead, then unset {env_prefix}_MAX",
            )
        ctx.obj = Session(
            out=Output(as_json=as_json, raw=raw),
            guard=Guard.resolve(flag=max_cost, env_var=f"{env_prefix}_MAX_COST", unit=unit),
            # Not created here: a tool that never writes should not leave a
            # directory in someone's home just for running --version.
            # write_atomic makes the parents when there is finally something
            # to put in it.
            state=state_dir(name, f"{env_prefix}_CONFIG_DIR", create=False),
        )

    return app


def run(app: typer.Typer, argv: Sequence[str] | None = None) -> int:
    """Execute, and turn every way it can end into an exit code.

    `standalone_mode=False` is what makes this possible: click would otherwise
    print usage errors and call sys.exit itself, so `--json` callers would get
    prose on stdout for the one failure they are most likely to cause.
    """
    argv = hoist_globals(sys.argv[1:] if argv is None else argv)
    # Only flags before `--` are ours. After it they are the caller's data, and
    # treating `tool get -- --json` as a request for JSON would corrupt the one
    # output an error handler has to get right.
    flags = argv[: argv.index("--")] if "--" in argv else argv
    out = Output(as_json="--json" in flags, raw="--raw" in flags)
    try:
        app(args=argv, standalone_mode=False)
        return ExitCode.OK
    except GuardNotConsulted as exc:
        # Not the caller's fault and not retryable: the tool shipped a costly
        # command that can act without consulting its limit. Say so loudly.
        out.err.print(f"[bold red]BUG in {app.info.name}:[/] {exc}")
        out.err.print("[dim]-> call guard.check(...) in that command, or drop @costly[/]")
        return SOFTWARE_BUG
    except AgtcliError as exc:
        return int(out.fail(exc))
    except UsageError as exc:
        return int(out.fail(AgtcliUsageError(exc.format_message())))
    except typer.Exit as exc:
        return int(exc.exit_code)
    except typer.Abort:
        return INTERRUPTED
    except KeyboardInterrupt:
        return INTERRUPTED
    except ClickException as exc:
        return int(out.fail(UpstreamError(exc.format_message())))
    except FileNotFoundError as exc:
        return int(out.fail(NotFoundError(str(exc))))
    except PermissionError as exc:
        return int(out.fail(AuthError(str(exc))))


def main_for(app: typer.Typer) -> Callable[[], None]:
    """Build a `[project.scripts]` entry point for this app."""

    def main() -> None:
        raise SystemExit(run(app))

    return main

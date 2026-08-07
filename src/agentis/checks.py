"""The checklist, as code.

A checklist in a markdown file gets skimmed and self-graded. Three of the items
below were things a previous session believed were fine and were not, so the
ones that can be tested are tested.

The ones that cannot are still listed, marked `manual`, and never counted as
passes. A checker that quietly drops what it cannot verify reads as "all clear"
when it means "I did not look", which is the same class of dishonesty as a
silently truncated quote.
"""

from __future__ import annotations

import ast
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable


@dataclass(frozen=True)
class Check:
    name: str
    why: str
    manual: bool = False
    fn: Callable[[Path], tuple[bool, str]] | None = field(default=None, repr=False)


def _source_paths(root: Path) -> list[Path]:
    src = root / "src"
    return sorted(src.rglob("*.py")) if src.is_dir() else sorted(root.glob("*.py"))


def _sources(root: Path) -> str:
    """Every Python source in the project, concatenated. Crude and sufficient.

    Concatenated text is fine for presence checks. Anything that has to tell a
    call from a mention of one parses per file instead, via `_source_paths`:
    the concatenation is not valid Python, several `from __future__` imports
    cannot share a module.
    """
    return "\n".join(f.read_text(errors="replace") for f in _source_paths(root))


def _skill(root: Path) -> Path | None:
    hits = sorted(root.glob("skill/SKILL.md")) + sorted(root.glob(".claude/skills/*/SKILL.md"))
    return hits[0] if hits else None


def _has_skill(root: Path) -> tuple[bool, str]:
    path = _skill(root)
    if not path:
        return False, "no skill/SKILL.md, ship the skill in the same repo as the tool"
    return True, f"{path.relative_to(root)}"


def _skill_is_thin(root: Path) -> tuple[bool, str]:
    path = _skill(root)
    if not path:
        return False, "no skill to measure"
    lines = len(path.read_text().splitlines())
    if lines >= 45:
        return False, f"{lines} lines; move the rules into --help (orly went 110 to 25)"
    return True, f"{lines} lines"


def _rules_not_duplicated_in_skill(root: Path) -> tuple[bool, str]:
    path = _skill(root)
    if not path:
        return False, "no skill to check"
    body = path.read_text().lower()
    # Pointing at --help ("exit codes are in --help") is the goal, so match a
    # transcribed *table*, a code next to its meaning, not the phrase itself.
    if re.search(r"\b[0-6]\s+(ok|usage|not.?found|auth|timeout|refused|error)\b", body):
        return False, "the skill restates the exit codes; --help already owns them"
    return True, "the skill defers to --help"


def _typed_exit_codes(root: Path) -> tuple[bool, str]:
    src = _sources(root)
    if "agentis.build" in src or "agentis import build" in src:
        return True, "inherited from agentis.build"
    if re.search(r"EX_\w+\s*=\s*\d", src):
        return True, "hand-rolled constants found"
    return False, "no typed exit codes, a caller cannot tell retry from never"


def _json_discipline(root: Path) -> tuple[bool, str]:
    src = _sources(root)
    if "agentis" not in src:
        return False, "not using agentis; verify stdout-is-only-JSON by hand"
    leaks = re.findall(r"^\s*print\(", src, re.M)
    if leaks:
        return False, f"{len(leaks)} bare print() call(s), they land on stdout"
    return True, "output goes through agentis; no bare print()"


def _compact_default(root: Path) -> tuple[bool, str]:
    src = _sources(root)
    if "compact" not in src:
        return False, "no compact view, the default will ship the whole record"
    return True, "a compact view exists; --raw is the escape hatch"


def _called_name(node: ast.Call) -> str | None:
    func = node.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        return func.attr
    return None


#: Calling any of these is what counts as marking a cut. `annotate_cuts` is
#: here because it is the disclosure step, not a cutter.
_TRUNCATION_HELPERS = {"trim", "elide", "mark_truncation", "annotate_cuts"}


@dataclass(frozen=True)
class _TruncationScan:
    unparsed: list[str]
    wrapped: list[str]
    marks: bool


def _elide_aliases(tree: ast.AST) -> set[str]:
    """Names bound directly to an `elide(...)` result.

    `v = elide(x, 600)` on one line and `mark_truncation(v)` on the next is the
    same composition as the nested spelling, and a check that only looked at
    `args[0]` passed it. Module-wide rather than per-scope: a name that holds an
    elided value anywhere in a file is worth flagging wherever it is marked.
    """
    names: set[str] = set()
    for node in ast.walk(tree):
        value = getattr(node, "value", None)
        if not isinstance(value, ast.Call) or _called_name(value) != "elide":
            continue
        targets = node.targets if isinstance(node, ast.Assign) else [getattr(node, "target", None)]
        names.update(t.id for t in targets if isinstance(t, ast.Name))
    return names


def _wraps_elide(call: ast.Call, aliases: set[str]) -> bool:
    """Whether an elided value reaches this call, however it is spelled.

    The whole argument subtree, not one position: `mark_truncation(elide(x, n)
    .strip())` and `mark_truncation(quote=elide(x, n))` are the same mistake.
    """
    for arg in [*call.args, *(kw.value for kw in call.keywords)]:
        for node in ast.walk(arg):
            if isinstance(node, ast.Call) and _called_name(node) == "elide":
                return True
            if isinstance(node, ast.Name) and node.id in aliases:
                return True
    return False


def _scan_truncation(root: Path) -> _TruncationScan:
    """Parsed, never grepped, in both directions.

    The words appear in agentis' own docstrings warning against the composition,
    so a substring match flagged the warning as the offence. The pass half has
    the same flaw pointing the other way, and it is the more dangerous one: the
    scaffold ships `mark_truncation(elide(...))` in a docstring telling you not
    to write it, and that prose alone satisfied a grep. A project that deleted
    its truncation entirely was reported as marking cuts.
    """
    unparsed: list[str] = []
    wrapped: list[str] = []
    marks = False
    for path in _source_paths(root):
        try:
            tree = ast.parse(path.read_text(errors="replace"))
        except (SyntaxError, ValueError):
            unparsed.append(path.name)
            continue
        aliases = _elide_aliases(tree)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = _called_name(node)
            if name in _TRUNCATION_HELPERS:
                marks = True
            if name == "mark_truncation" and _wraps_elide(node, aliases):
                wrapped.append(path.name)
    return _TruncationScan(unparsed, sorted(set(wrapped)), marks)


def _truncation_marked(root: Path) -> tuple[bool, str]:
    scan = _scan_truncation(root)
    # A file that would not parse is not a pass. This check exists to tell a
    # call from a mention of one, and the file it could not read holds either.
    if scan.unparsed:
        return False, f"cannot parse {', '.join(scan.unparsed)}; a mention would read as a call"
    # `mark_truncation(elide(...))` is the composition the scaffold used to
    # ship. It never helps and it falsely marks whole values, so it is called
    # out here rather than counted as a pass. See truncate.trim.
    if scan.wrapped:
        return False, f"{scan.wrapped[0]} wraps elide() in mark_truncation(), marking uncut values; use trim()"
    if not scan.marks:
        return False, "nothing marks a cut value; an agent will complete it and quote it"
    return True, "cuts are marked"


def _atomic_state(root: Path) -> tuple[bool, str]:
    src = _sources(root)
    naive = re.findall(r"\.write_text\(|open\([^)]*['\"]w['\"]", src)
    if naive and "write_atomic" not in src:
        return False, f"{len(naive)} non-atomic write(s), parallel agents tear these"
    if "write_atomic" in src or "write_json" in src:
        return True, "writes go through mkstemp + os.replace"
    return True, "no state written"


def _guard_present(root: Path) -> tuple[bool, str]:
    src = _sources(root)
    # Match the decorator where it is applied, not the word where it is
    # discussed. Substring matching passed agentis' own docstrings as if they
    # were capped commands, which is precisely the false all-clear this file
    # exists to avoid.
    if re.search(r"^\s*@(?:agentis\.)?costly\b", src, re.M):
        has_check = "guard.check" in src
        return has_check, (
            "costly commands consult the guard"
            if has_check
            else "a @costly command never calls guard.check()"
        )
    if (root / "NO_EXTERNAL_EFFECTS").exists():
        return True, "declared side-effect free (NO_EXTERNAL_EFFECTS)"
    return False, (
        "no capped command and no NO_EXTERNAL_EFFECTS marker, if the tool truly "
        "cannot spend, send or delete, add that file to say so deliberately"
    )


def _portable_auth(root: Path) -> tuple[bool, str]:
    src = _sources(root)
    if not re.search(r"auth|token|credential", src, re.I):
        return True, "no credentials handled"
    if re.search(r"--paste|import-har|import_har|stdin|environ", src):
        return True, "a paste/HAR/env path exists"
    return False, "only a browser-specific path; it will not work on another machine"


def _secrets_not_flags(root: Path) -> tuple[bool, str]:
    src = _sources(root)
    bad = re.findall(r"typer\.Option\([^)]*?[\"']--(?:token|password|secret|key)[\"']", src)
    if bad:
        return False, f"{len(bad)} secret(s) taken as flags, they land in shell history"
    return True, "secrets come from stdin, a file, or the environment"


def _rotation_path(root: Path) -> tuple[bool, str]:
    src = _sources(root)
    if not re.search(r"httpx|requests\.", src):
        return True, "no HTTP layer"
    if re.search(r"rediscover|refresh_|re_discover", src):
        return True, "a re-discovery path exists"
    return False, "captured parameters have no rotation path; they will go stale silently"


def _readme_recipes(root: Path) -> tuple[bool, str]:
    readme = root / "README.md"
    if not readme.exists():
        return False, "no README"
    if not re.search(r"^#+\s*Recipes", readme.read_text(), re.M | re.I):
        return False, "no Recipes section, agents lift these verbatim"
    return True, "Recipes section present"


def _script_entry(root: Path) -> tuple[str, str, str] | None:
    """(command, module, function) from [project.scripts], or None."""
    pyproject = root / "pyproject.toml"
    if not pyproject.exists():
        return None
    try:
        import tomllib
    except ModuleNotFoundError:  # < 3.11
        return None
    data = tomllib.loads(pyproject.read_text())
    scripts = (data.get("project") or {}).get("scripts") or {}
    for command, target in scripts.items():
        module, _, function = str(target).partition(":")
        return command, module, function or "main"
    return None


def _wheel_package_dirs(root: Path) -> list[str]:
    try:
        import tomllib
    except ModuleNotFoundError:
        return []
    data = tomllib.loads((root / "pyproject.toml").read_text())
    wheel = (
        (data.get("tool") or {}).get("hatch", {}).get("build", {}).get("targets", {}).get("wheel", {})
    )
    return list(wheel.get("packages") or [])


def _exists_case_sensitively(root: Path, relative: str) -> bool:
    """`Path.is_dir()` is not enough on macOS and Windows.

    Both ship case-insensitive filesystems by default, so a `packages` entry
    naming `src/__PKG__` where the directory is `src/__pkg__` looks present
    here and builds an empty wheel on a case-sensitive builder or CI box. The
    wrong-case variant is the exact incident this check exists for, so compare
    against the real directory listing rather than asking the filesystem.
    """
    current = root
    for part in Path(relative).parts:
        try:
            if part not in {entry.name for entry in current.iterdir()}:
                return False
        except OSError:
            return False
        current = current / part
    return True


def _installed_binary(root: Path, command: str) -> Path | None:
    """Absolute path, always: the check runs it from an unrelated directory."""
    root = root.resolve()
    for candidate in (
        root / ".venv" / "bin" / command,
        root / ".venv" / "Scripts" / f"{command}.exe",
    ):
        if candidate.exists():
            return candidate
    found = shutil.which(command)
    return Path(found).resolve() if found else None


def _entry_point_runs(root: Path) -> tuple[bool, str]:
    """The declared command must exist as code, and run once installed.

    Two incidents, two halves. A `packages` path that survives substitution in
    the wrong case builds a wheel with nothing in it; that is visible by
    reading. A `uv sync` run before `src/<pkg>/` had any files caches an empty
    wheel that installs cleanly and fails at import; that is invisible until
    something executes it. `command not found` is the single most common
    failure in real agent transcripts, so both halves are worth the seconds.
    """
    entry = _script_entry(root)
    if entry is None:
        return False, "no [project.scripts] entry, an agent has nothing to invoke"
    command, module, function = entry

    for declared in _wheel_package_dirs(root):
        if not _exists_case_sensitively(root, declared):
            return False, f"wheel packages lists {declared!r}, which does not exist: builds an empty wheel"

    target = root / "src" / Path(*module.split(".")).with_suffix(".py")
    if not target.exists():
        package_init = root / "src" / Path(*module.split(".")) / "__init__.py"
        if not package_init.exists():
            return False, f"{command} points at {module}, which is not under src/"
        target = package_init
    try:
        tree = ast.parse(target.read_text())
    except SyntaxError as exc:
        return False, f"{target.name} does not parse: {exc}"
    defined: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            defined.add(node.name)
        elif isinstance(node, ast.Assign):
            # `main = agentis.main_for(app)` is an assignment, not a def.
            defined.update(t.id for t in node.targets if isinstance(t, ast.Name))
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            defined.add(node.target.id)
    if function not in defined:
        return False, f"{module} does not define {function}(), the entry point is dangling"

    binary = _installed_binary(root, command)
    if binary is None:
        return True, f"{command} -> {module}:{function} resolves (not installed, so not executed)"

    with tempfile.TemporaryDirectory() as elsewhere:
        try:
            proc = subprocess.run(
                [str(binary), "--help"],
                capture_output=True,
                text=True,
                timeout=60,
                cwd=elsewhere,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            return False, f"{command} is installed but would not run: {exc}"
    if proc.returncode != 0:
        first = (proc.stderr or proc.stdout or "").strip().splitlines()
        hint = first[-1] if first else f"exit {proc.returncode}"
        return False, f"{command} --help failed from another directory: {hint}"
    if not proc.stdout.strip():
        return False, f"{command} --help printed nothing to stdout"
    return True, f"{binary.name} runs from an unrelated directory"


def _tests_exist(root: Path) -> tuple[bool, str]:
    tests = sorted((root / "tests").glob("test_*.py")) if (root / "tests").is_dir() else []
    if not tests:
        return False, "no tests/test_*.py"
    count = sum(len(re.findall(r"def test_", t.read_text())) for t in tests)
    return count > 0, f"{count} test(s) across {len(tests)} file(s)"


CHECKS: list[Check] = [
    Check("entry-point-runs", "`command not found` outnumbers every usage error ~10:1", fn=_entry_point_runs),
    Check("skill-shipped", "the skill versions with the tool it describes", fn=_has_skill),
    Check("skill-thin", "rules drift when they live outside the code", fn=_skill_is_thin),
    Check("rules-in-help", "--help cannot drift; a skill file can", fn=_rules_not_duplicated_in_skill),
    Check("exit-codes-typed", "an agent branches on these instead of parsing prose", fn=_typed_exit_codes),
    Check("json-only-on-stdout", "prose on stdout breaks the caller parsing it", fn=_json_discipline),
    Check("compact-by-default", "the full record evicts the caller's context", fn=_compact_default),
    Check("truncation-marked", "an agent completes a cut quote and calls it verbatim", fn=_truncation_marked),
    Check("state-written-atomically", "agents run in parallel; torn reads look like auth failures", fn=_atomic_state),
    Check("blast-radius-capped", "an agent stops at a limit; it does not negotiate", fn=_guard_present),
    Check("auth-portable", "a browser-specific path fails on someone else's machine", fn=_portable_auth),
    Check("secrets-not-flags", "flags land in shell history and in transcripts", fn=_secrets_not_flags),
    Check("params-can-rotate", "app ids, keys and filters all rotate eventually", fn=_rotation_path),
    Check("readme-recipes", "agents lift runnable examples verbatim", fn=_readme_recipes),
    Check("tests-exist", "every test should be a bug that actually happened", fn=_tests_exist),
    # Below here nothing can be proven by reading the source.
    Check("credentials-bisected", "assuming which cookie is the session is how orly got it wrong", manual=True),
    Check("credentials-validated-at-save", "a credential that saves but does not work fails somewhere less obvious", manual=True),
    Check("contract-tests-pass", "tests existing and tests passing are different facts", manual=True),
    Check("lifecycle-probed", "streaming vs polling, and whether a new resource 404s briefly", manual=True),
    Check("id-printed-before-slow-part", "makes a timeout recoverable instead of lost", manual=True),
    Check("safe-retry-path", "expensive non-idempotent work needs --reuse", manual=True),
    Check("output-budget-measured", "over ~5k tokens per invocation is a defect", manual=True),
    Check("dumb-subagent-test-run", "the only step that reliably finds what you missed", manual=True),
    Check("staged-diff-scanned", "scan the staged diff, not the working tree", manual=True),
]


def run_checks(root: Path) -> list[dict]:
    """Every check, in order, with manual items marked rather than dropped."""
    results = []
    for check in CHECKS:
        if check.manual or check.fn is None:
            results.append(
                {"name": check.name, "ok": False, "manual": True, "detail": check.why}
            )
            continue
        try:
            ok, detail = check.fn(root)
        except Exception as exc:  # a broken check must not read as a pass
            ok, detail = False, f"check errored: {exc}"
        results.append({"name": check.name, "ok": ok, "manual": False, "detail": detail})
    return results

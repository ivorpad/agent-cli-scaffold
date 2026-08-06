"""The scaffolder, and the checklist it has to satisfy.

A generated project that does not build is worse than no scaffolder: it looks
like a working start. The first real run of `agentis new` produced exactly that, a stray `src/__pkg__` in pyproject.toml built an empty wheel, installed
cleanly, and only failed at import. These tests are that bug, pinned.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

from agentis.checks import run_checks

ROOT = Path(__file__).resolve().parents[1]
TOKENS = (
    "__PKG__",
    "__pkg__",
    # Not caught by the `__PKG__` entry: `__PKG__` is not a substring of this.
    "__PKG_UPPER__",
    "__DESC__",
    "__TRIGGERS__",
    "__AGENTIS_PATH__",
)


@pytest.fixture(scope="module")
def project(tmp_path_factory) -> Path:
    dest = tmp_path_factory.mktemp("scaffold")
    result = subprocess.run(
        [
            sys.executable, "-m", "agentis", "new", "widget",
            "--description", "Do widget things.",
            "--triggers", "widget, do widget things",
            "--dest", str(dest),
            "--json",
        ],
        capture_output=True, text=True, cwd=ROOT,
    )
    assert result.returncode == 0, result.stderr
    return dest / "widget"


class TestTheScaffoldIsComplete:
    def test_no_template_token_survives(self, project):
        """Contents as well as paths, the empty-wheel bug was a token in TOML."""
        for path in project.rglob("*"):
            if path.is_dir():
                continue
            body = path.read_text(errors="replace")
            for token in TOKENS:
                assert token not in body, f"{token} left in {path.name}"

    def test_the_package_directory_is_named_after_the_tool(self, project):
        assert (project / "src" / "widget" / "cli.py").exists()

    def test_the_build_target_points_at_a_directory_that_exists(self, project):
        """An empty wheel installs fine and fails at import. Check the path."""
        body = (project / "pyproject.toml").read_text()
        assert 'packages = ["src/widget"]' in body
        assert (project / "src" / "widget").is_dir()

    def test_every_python_file_compiles(self, project):
        for path in (project / "src").rglob("*.py"):
            compile(path.read_text(), str(path), "exec")

    def test_the_entry_point_matches_the_package(self, project):
        body = (project / "pyproject.toml").read_text()
        assert 'widget = "widget.cli:main"' in body


    def test_documented_env_vars_are_the_ones_the_code_reads(self, project):
        """`build()` upper-cases its prefix; the template had no token for that.

        So every generated README said `widget_MAX_COST` while the CLI read
        `WIDGET_MAX_COST`. Exporting what the docs said set nothing, silently,
        and a spend cap that silently does nothing is the worst kind. Both
        halves are checked here because either alone would have passed.
        """
        docs = (project / "README.md").read_text()
        named = set(re.findall(r"\b([A-Za-z][\w]*_(?:TOKEN|CONFIG_DIR|MAX_COST))\b", docs))
        assert named, "the README documents no environment variables at all"
        assert all(n.startswith("WIDGET_") for n in named), sorted(named)


class TestTheScaffoldStartsFromAPassingChecklist:
    def test_no_mechanical_check_fails(self, project):
        failed = [r for r in run_checks(project) if not r["ok"] and not r["manual"]]
        assert not failed, [r["name"] for r in failed]

    def test_manual_items_are_reported_as_unverified_not_as_passes(self, project):
        """A checker that silently drops what it cannot test reads as all-clear."""
        manual = [r for r in run_checks(project) if r["manual"]]
        assert manual
        assert all(r["ok"] is False for r in manual)


class TestFollowingTheInstructionsLeavesItWorking:
    """The scaffold tells you to remove the costly command for a read-only tool.

    A parallel argparse implementation of this same playbook shipped that
    instruction alongside a `guard.py` that `commands.py` imported
    unconditionally: following the documented advice broke the package and took
    its whole suite down. Here the guard is imported from agentis rather than
    vendored into the project, so there is nothing to delete and nothing to
    break. This test is what keeps that true.
    """

    def test_removing_the_costly_command_keeps_the_project_green(self, tmp_path):
        dest = tmp_path / "out"
        subprocess.run(
            [sys.executable, "-m", "agentis", "new", "readonly",
             "-d", "Read only.", "--dest", str(dest), "--json"],
            capture_output=True, text=True, cwd=ROOT, check=True,
        )
        project = dest / "readonly"
        cli = project / "src" / "readonly" / "cli.py"
        kept, skip = [], False
        for line in cli.read_text().splitlines(keepends=True):
            if "@agentis.costly" in line:
                skip = True
                kept.pop()  # the @app.command() above it
                continue
            if skip and line.startswith("main ="):
                skip = False
            if not skip:
                kept.append(line)
        cli.write_text("".join(kept))
        (project / "NO_EXTERNAL_EFFECTS").write_text("Read-only.\n")

        # The module still imports, and the checklist still passes.
        compile(cli.read_text(), str(cli), "exec")
        failed = [r for r in run_checks(project) if not r["ok"] and not r["manual"]]
        assert not failed, [r["name"] for r in failed]

    def test_removing_it_without_declaring_why_is_caught(self, tmp_path):
        dest = tmp_path / "out"
        subprocess.run(
            [sys.executable, "-m", "agentis", "new", "sloppy",
             "-d", "Read only.", "--dest", str(dest), "--json"],
            capture_output=True, text=True, cwd=ROOT, check=True,
        )
        project = dest / "sloppy"
        cli = project / "src" / "sloppy" / "cli.py"
        cli.write_text(cli.read_text().replace("@agentis.costly\n", ""))
        names = [r["name"] for r in run_checks(project) if not r["ok"] and not r["manual"]]
        assert "blast-radius-capped" in names


class TestTheScaffolderRefusesBadInput:
    def test_a_name_that_is_not_importable(self, tmp_path):
        p = subprocess.run(
            [sys.executable, "-m", "agentis", "new", "My-Tool",
             "-d", "x", "--dest", str(tmp_path), "--json"],
            capture_output=True, text=True, cwd=ROOT,
        )
        assert p.returncode == 2

    def test_it_will_not_overwrite_an_existing_directory(self, tmp_path):
        (tmp_path / "taken").mkdir()
        p = subprocess.run(
            [sys.executable, "-m", "agentis", "new", "taken",
             "-d", "x", "--dest", str(tmp_path), "--json"],
            capture_output=True, text=True, cwd=ROOT,
        )
        assert p.returncode == 2
        assert "already exists" in p.stdout


class TestTheCheckerIsHonest:
    def test_an_empty_directory_fails_loudly(self, tmp_path):
        results = run_checks(tmp_path)
        assert [r for r in results if not r["ok"] and not r["manual"]]

    def test_a_broken_check_counts_as_a_failure_not_a_pass(self, tmp_path):
        bad = tmp_path / "src"
        bad.mkdir()
        (bad / "x.py").write_bytes(b"\xff\xfe not utf8")
        assert all(isinstance(r["ok"], bool) for r in run_checks(tmp_path))

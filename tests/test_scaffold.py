"""The scaffolder, and the checklist it has to satisfy.

A generated project that does not build is worse than no scaffolder: it looks
like a working start. The first real run of `agtcli new` produced exactly that, a stray `src/__pkg__` in pyproject.toml built an empty wheel, installed
cleanly, and only failed at import. These tests are that bug, pinned.
"""

from __future__ import annotations

import re
import subprocess
import sys
import zipfile
from pathlib import Path

import pytest

import agtcli.__main__ as scaffolder
from agtcli.checks import run_checks

ROOT = Path(__file__).resolve().parents[1]
TOKENS = (
    "__PKG__",
    "__pkg__",
    # Not caught by the `__PKG__` entry: `__PKG__` is not a substring of this.
    "__PKG_UPPER__",
    "__DESC__",
    "__TRIGGERS__",
    "__AGTCLI_PATH__",
)


@pytest.fixture(scope="module")
def project(tmp_path_factory) -> Path:
    dest = tmp_path_factory.mktemp("scaffold")
    result = subprocess.run(
        [
            sys.executable, "-m", "agtcli", "new", "widget",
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
    its whole suite down. Here the guard is imported from agtcli rather than
    vendored into the project, so there is nothing to delete and nothing to
    break. This test is what keeps that true.
    """

    def test_removing_the_costly_command_keeps_the_project_green(self, tmp_path):
        dest = tmp_path / "out"
        subprocess.run(
            [sys.executable, "-m", "agtcli", "new", "readonly",
             "-d", "Read only.", "--dest", str(dest), "--json"],
            capture_output=True, text=True, cwd=ROOT, check=True,
        )
        project = dest / "readonly"
        cli = project / "src" / "readonly" / "cli.py"
        kept, skip = [], False
        for line in cli.read_text().splitlines(keepends=True):
            if "@agtcli.costly" in line:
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
            [sys.executable, "-m", "agtcli", "new", "sloppy",
             "-d", "Read only.", "--dest", str(dest), "--json"],
            capture_output=True, text=True, cwd=ROOT, check=True,
        )
        project = dest / "sloppy"
        cli = project / "src" / "sloppy" / "cli.py"
        cli.write_text(cli.read_text().replace("@agtcli.costly\n", ""))
        names = [r["name"] for r in run_checks(project) if not r["ok"] and not r["manual"]]
        assert "blast-radius-capped" in names


class TestItWorksForSomeoneWhoDidNotCloneIt:
    """Every check above runs from the checkout, where template/ is a sibling.

    Nobody installing this will have that. The wheel packaged `src/agtcli` and
    nothing else, so `agtcli --help` worked, `agtcli check` worked, and the
    one verb the tool exists for failed with "template missing".
    """

    def test_the_template_ships_inside_the_wheel(self, tmp_path):
        subprocess.run(
            ["uv", "build", "--wheel", "--out-dir", str(tmp_path)],
            cwd=ROOT, check=True, capture_output=True,
        )
        names = zipfile.ZipFile(next(tmp_path.glob("*.whl"))).namelist()
        assert "agtcli/template/pyproject.toml" in names
        assert any(n.startswith("agtcli/template/src/__pkg__/") for n in names)

    def test_the_new_project_is_pinned_at_the_commit_a_git_install_came_from(self, monkeypatch):
        """A generated project depends on `agtcli`, which is on no index.

        From a clone that resolves through a path pin. From `uv tool install
        git+...` there is no clone to point at, and an unpinned dependency
        makes the scaffold's own first instruction, `uv sync`, fail.
        """
        monkeypatch.setattr(scaffolder, "REPO_ROOT", Path("/nonexistent"))
        monkeypatch.setattr(
            scaffolder, "_direct_url",
            lambda: {
                "url": "https://github.com/ivorpad/agent-cli-scaffold",
                "vcs_info": {"vcs": "git", "commit_id": "abc123"},
            },
        )
        assert scaffolder._agtcli_source() == (
            'agent-cli-scaffold = '
            '{ git = "https://github.com/ivorpad/agent-cli-scaffold", rev = "abc123" }'
        )

    def test_an_index_install_needs_no_pin_at_all(self, monkeypatch):
        monkeypatch.setattr(scaffolder, "REPO_ROOT", Path("/nonexistent"))
        monkeypatch.setattr(scaffolder, "_direct_url", dict)
        assert scaffolder._agtcli_source() is None

    def test_the_sources_block_is_dropped_rather_than_left_dangling(self, tmp_path, monkeypatch):
        monkeypatch.setattr(scaffolder, "REPO_ROOT", Path("/nonexistent"))
        monkeypatch.setattr(scaffolder, "_direct_url", dict)
        scaffolder._render(scaffolder.TEMPLATE, tmp_path / "p", "p", "One line.", "p")
        body = (tmp_path / "p" / "pyproject.toml").read_text()
        assert "[tool.uv.sources]" not in body
        assert "__AGTCLI_PATH__" not in body
        import tomllib

        tomllib.loads(body)  # still valid TOML with the block cut out


class TestTheScaffolderRefusesBadInput:
    def test_a_name_that_is_not_importable(self, tmp_path):
        p = subprocess.run(
            [sys.executable, "-m", "agtcli", "new", "My-Tool",
             "-d", "x", "--dest", str(tmp_path), "--json"],
            capture_output=True, text=True, cwd=ROOT,
        )
        assert p.returncode == 2

    def test_it_will_not_overwrite_an_existing_directory(self, tmp_path):
        (tmp_path / "taken").mkdir()
        p = subprocess.run(
            [sys.executable, "-m", "agtcli", "new", "taken",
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

    def _truncation(self, tmp_path, body: str) -> dict:
        src = tmp_path / "src"
        src.mkdir(exist_ok=True)
        (src / "commands.py").write_text(body)
        return next(r for r in run_checks(tmp_path) if r["name"] == "truncation-marked")

    def test_it_catches_the_composition_that_marks_uncut_values(self, tmp_path):
        result = self._truncation(
            tmp_path,
            "from agtcli import elide, mark_truncation\n"
            "def compact(r):\n"
            "    return mark_truncation(elide(r['x'], 600))\n",
        )
        assert result["ok"] is False
        assert "trim()" in result["detail"]

    def test_it_does_not_flag_a_docstring_that_warns_against_it(self, tmp_path):
        """The false positive this check shipped with for one commit.

        agtcli' own source discusses `mark_truncation(elide(...))` in order to
        tell people not to write it, and a substring match read the warning as
        the offence, failing the very files that document the rule.
        """
        result = self._truncation(
            tmp_path,
            "from agtcli import trim\n"
            "def compact(r):\n"
            '    """Use trim, never mark_truncation(elide(v, n)), see its docs."""\n'
            "    return trim(r['x'], 600)\n",
        )
        assert result["ok"] is True

    def test_trim_alone_counts_as_marking_cuts(self, tmp_path):
        result = self._truncation(
            tmp_path,
            "from agtcli import trim\ndef compact(r):\n    return trim(r['x'], 600)\n",
        )
        assert result["ok"] is True

    def test_the_warning_docstring_is_not_itself_a_pass(self, tmp_path):
        """The same substring flaw, pointing the other way and costing more.

        The scaffold's compact() names `mark_truncation(elide(...))` in prose to
        say not to write it. A grep for the pass counted that sentence, so a
        project that deleted every cut and kept the docstring was reported as
        marking cuts, and the generated suite that runs this checker stayed
        green while the property was gone.
        """
        result = self._truncation(
            tmp_path,
            "def compact(r):\n"
            '    """Use trim, never mark_truncation(elide(v, n)), see its docs."""\n'
            "    return {'x': str(r['x'])}\n",
        )
        assert result["ok"] is False
        assert "nothing marks a cut" in result["detail"]

    def test_it_catches_the_composition_written_over_two_lines(self, tmp_path):
        result = self._truncation(
            tmp_path,
            "from agtcli import elide, mark_truncation\n"
            "def compact(r):\n"
            "    v = elide(r['x'], 600)\n"
            "    return mark_truncation(v)\n",
        )
        assert result["ok"] is False
        assert "trim()" in result["detail"]

    def test_it_catches_the_composition_behind_a_method_call(self, tmp_path):
        result = self._truncation(
            tmp_path,
            "from agtcli import elide, mark_truncation\n"
            "def compact(r):\n"
            "    return mark_truncation(elide(r['x'], 600).strip())\n",
        )
        assert result["ok"] is False

    def test_a_file_it_cannot_parse_is_not_a_pass(self, tmp_path):
        """Skipping the unreadable file left the grep to match its text.

        The composition was present, unparseable, and reported as marking cuts,
        which is the "I did not look" failure the manual items exist to avoid.
        """
        result = self._truncation(
            tmp_path,
            "from agtcli import elide, mark_truncation\n"
            "def compact(r): return mark_truncation(elide(r['x'], 600)) if(\n",
        )
        assert result["ok"] is False
        assert "cannot parse" in result["detail"]

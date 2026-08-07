"""Contract tests for __PKG__.

agentis' own suite proves the shared machinery, exit codes, atomic writes, the
guard, stdout discipline. These are the parts only this tool can prove: that its
help still carries the contract, that its compact view stays small, and that
nothing it emits is cut without saying so.

Every test here should correspond to a bug that actually happened. When you fix
one, add the test that would have caught it.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from agentis import ExitCode, estimate_tokens, is_marked

from __PKG__ import cli
from __PKG__.commands import compact

ROOT = Path(__file__).resolve().parents[1]


def run(*args: str, **kw) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "__PKG__", *args],
        capture_output=True,
        text=True,
        cwd=ROOT,
        **kw,
    )


class TestHelpCarriesTheContract:
    def test_help_lists_every_exit_code(self):
        out = run("--help", env={"COLUMNS": "100", "PATH": "/usr/bin:/bin"}).stdout
        for code in ExitCode:
            assert code.kind in out

    def test_help_does_not_hand_write_the_exit_table(self):
        """It comes from agentis. A second copy here would drift from the first."""
        assert "exit code" not in cli.AGENT_NOTES.lower()

    def test_notes_fit_a_narrow_terminal(self):
        # rich re-wraps past the terminal width and the layout stops being one.
        assert max(len(x) for x in cli.AGENT_NOTES.splitlines()) <= 76

    def test_no_arguments_prints_help(self):
        assert "Usage" in run().stdout


class TestCompactStaysSmall:
    def test_it_drops_what_nobody_reads(self):
        record = {"id": "1", "title": "t", "payload": "<html>" * 5_000}
        assert "payload" not in compact(record)

    def test_it_keeps_what_a_caller_needs(self):
        record = {"id": "1", "title": "t", "url": "https://x", "payload": "junk"}
        assert compact(record)["id"] == "1"
        assert compact(record)["url"] == "https://x"

    def test_it_stays_inside_the_context_budget(self):
        record = {"id": "1", "title": "t" * 200, "excerpt": "e" * 40_000}
        assert estimate_tokens(json.dumps(compact(record))) < 5_000

    def test_a_cut_excerpt_admits_it(self):
        out = compact({"id": "1", "excerpt": "word " * 5_000})
        assert is_marked(out["excerpt"])

    def test_a_short_excerpt_is_left_alone(self):
        out = compact({"id": "1", "excerpt": "A complete sentence."})
        assert out["excerpt"] == "A complete sentence."

    def test_a_whole_value_is_not_marked_just_for_lacking_a_full_stop(self):
        """The regression. Labels, names and titles rarely end in punctuation.

        The version of this test above passes under the bug, because its
        fixture ends in a period and the truncation heuristic keys on exactly
        that. `mark_truncation(elide(...))` shipped in this scaffold and
        reached a real tool, where "Horario General" was handed to the caller
        marked as truncated mid-sentence.
        """
        out = compact({"id": "1", "excerpt": "Horario General"})
        assert out["excerpt"] == "Horario General"
        assert not is_marked(out["excerpt"])

    def test_it_survives_an_empty_record(self):
        assert compact({}) == {}


class TestTheChecklistStillPasses:
    """The safety properties, asserted without naming any function.

    Adapting a scaffold means renaming things, and a test that imports
    `compact` by name breaks the moment you split it in two. The tempting fix
    is to delete the test. Measured: a weak model handed this template renamed
    `compact`, deleted the two truncation tests that no longer imported, and
    shipped a tool that silently truncated. `pytest` was green.

    This one reads the source instead, so it survives your renames and fails on
    your deletions.
    """

    def test_no_mechanical_check_fails(self):
        from agentis.checks import run_checks

        failed = [r for r in run_checks(ROOT) if not r["ok"] and not r["manual"]]
        assert not failed, (
            "agentis check would fail on: "
            + ", ".join(f"{r['name']} ({r['detail']})" for r in failed)
        )


class TestTheSkillStaysThin:
    def test_it_exists_and_ships_with_the_tool(self):
        assert (ROOT / "skill" / "SKILL.md").exists()

    def test_its_body_only_gets_the_agent_to_exec_once(self):
        """Rules belong in --help, where they cannot drift from the code.

        orly's SKILL.md went from 110 lines to 25 and got better.
        """
        body = (ROOT / "skill" / "SKILL.md").read_text()
        assert len(body.splitlines()) < 45

"""The agent-facing contract, asserted.

Every test here corresponds to a rule in PLAYBOOK.md that something real got
wrong first. A CLI built on agtcli inherits these guarantees; this suite is
what makes "inherits" mean something.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import threading
from pathlib import Path

import pytest

from agtcli import (
    ExitCode,
    Guard,
    Output,
    RefusedError,
    elide,
    estimate_tokens,
    is_marked,
    mark_truncation,
    trim,
    read_json,
    state_dir,
    write_atomic,
)
from agtcli.app import hoist_globals
from agtcli.exits import SOFTWARE_BUG, help_table

FIXTURE = Path(__file__).parent / "fixture_cli.py"


def run(*args: str, env: dict | None = None) -> subprocess.CompletedProcess:
    """Invoke the fixture CLI as a real process, streams kept apart."""
    environ = {**os.environ, **(env or {})}
    # A developer with FORCE_COLOR set would otherwise get different output
    # from every other machine. GITHUB_ACTIONS is deliberately left alone: it
    # is set on the runners, and one of the tests below is about what typer
    # does with it.
    for forced in ("FORCE_COLOR", "PY_COLORS"):
        environ.pop(forced, None)
    return subprocess.run(
        [sys.executable, str(FIXTURE), *args],
        capture_output=True,
        text=True,
        env=environ,
    )


class TestExitCodes:
    def test_are_distinct(self):
        values = [int(c) for c in ExitCode]
        assert len(values) == len(set(values))

    def test_fit_in_a_shell_exit_status(self):
        assert all(0 <= int(c) <= 255 for c in ExitCode)

    def test_only_transient_failure_is_retryable(self):
        retryable = {c.kind for c in ExitCode if c.retryable}
        assert retryable == {"error"}

    def test_the_help_table_is_generated_not_transcribed(self):
        """Add a code to the enum and --help gains a row, with no second edit."""
        table = help_table()
        for code in ExitCode:
            assert f" {int(code)}  {code.kind}" in table
            assert code.blurb.split(";")[0][:30] in table

    def test_the_help_table_fits_an_eighty_column_terminal(self):
        # rich re-wraps anything wider, and a re-wrapped table stops being one.
        assert max(len(line) for line in help_table().splitlines()) <= 78

    def test_a_software_bug_is_not_mistaken_for_retryable(self):
        assert SOFTWARE_BUG not in {int(c) for c in ExitCode}
        assert SOFTWARE_BUG != int(ExitCode.ERROR)


class TestErrorsReachBothChannels:
    def test_not_found_exits_three_with_a_json_object_on_stdout(self):
        p = run("get", "missing", "--json")
        assert p.returncode == int(ExitCode.NOT_FOUND) == 3
        body = json.loads(p.stdout)
        assert body["error"] == "not_found"
        assert body["exit_code"] == 3
        assert body["retryable"] is False
        assert body["remedy"]

    def test_a_retryable_failure_says_so(self):
        body = json.loads(run("get", "flaky", "--json").stdout)
        assert body["retryable"] is True

    def test_auth_and_timeout_get_their_own_codes(self):
        assert run("get", "locked").returncode == int(ExitCode.AUTH)
        assert run("get", "slow").returncode == int(ExitCode.TIMEOUT)

    def test_a_usage_error_is_json_too(self):
        """The failure an agent is most likely to cause must still be parseable."""
        p = run("nosuchcommand", "--json")
        assert p.returncode == int(ExitCode.USAGE) == 2
        assert json.loads(p.stdout)["error"] == "usage"

    def test_the_human_message_goes_to_stderr(self):
        p = run("get", "missing", "--json")
        assert "not found" in p.stderr


class TestStdoutDiscipline:
    def test_under_json_stdout_parses_whole(self):
        """No progress line, no warning, no 'done.', the fixture emits one."""
        p = run("get", "abc", "--json")
        assert p.returncode == 0
        json.loads(p.stdout)  # raises if anything else leaked in

    def test_notes_go_to_stderr_not_stdout(self):
        p = run("get", "abc", "--json")
        assert "looking it up" in p.stderr
        assert "looking it up" not in p.stdout

    def test_compact_is_the_default(self):
        compact = run("get", "abc", "--json").stdout
        assert "junk" not in compact

    def test_raw_is_the_escape_hatch(self):
        raw = run("get", "abc", "--json", "--raw").stdout
        assert "junk" in raw
        assert len(raw) > len(run("get", "abc", "--json").stdout)

    def test_default_output_stays_inside_the_context_budget(self):
        assert estimate_tokens(run("get", "abc", "--json").stdout) < 5_000

    def test_a_command_that_emits_then_fails_still_writes_one_document(self):
        """Found by piping `agtcli check --json` into jq, which choked.

        Two concatenated JSON documents are each valid and the stream is not.
        The failure still arrives, by exit code and by stderr.
        """
        p = run("report", "--json")
        assert p.returncode == int(ExitCode.ERROR)
        body = json.loads(p.stdout)  # raises on trailing data
        assert body["failed"] == 1
        assert "1 check failed" in p.stderr


class TestGlobalFlagsWorkAnywhere:
    def test_after_the_subcommand(self):
        # An agent writes `tool get x --json`, not `tool --json get x`.
        assert json.loads(run("get", "abc", "--json").stdout)["id"] == "abc"

    def test_hoisting_preserves_argument_order(self):
        assert hoist_globals(["get", "a", "--json", "b"]) == ["--json", "get", "a", "b"]

    def test_hoisting_takes_the_value_with_a_value_flag(self):
        assert hoist_globals(["spend", "5", "--max-cost", "9"]) == ["--max-cost", "9", "spend", "5"]

    def test_hoisting_leaves_everything_after_a_double_dash_alone(self):
        assert hoist_globals(["get", "--", "--json"]) == ["get", "--", "--json"]

    def test_a_flag_after_a_double_dash_is_data_not_a_flag(self):
        """`tool get -- --json` asks for a record called --json, not for JSON."""
        p = run("get", "--", "--json")
        assert "error" not in p.stdout or not p.stdout.strip().startswith("{")


class TestItLeavesNoLitter:
    def test_running_a_command_does_not_create_a_state_directory(self, tmp_path):
        """Nothing should appear in someone's home until there is state to keep."""
        home = tmp_path / "cfg"
        p = run("get", "abc", "--json", env={"FIXTURE_CONFIG_DIR": str(home)})
        assert p.returncode == 0
        assert not home.exists()


class TestTruncationIsNeverSilent:
    def test_a_cut_passage_is_marked(self):
        # The real incident: `...backup jobs at specifi` was completed to
        # `at specifi[c intervals]` and presented as a verbatim quote.
        assert "do not complete it" in mark_truncation("backup jobs at specifi")

    def test_a_complete_passage_is_left_alone(self):
        assert mark_truncation("A whole sentence.") == "A whole sentence."

    def test_a_closing_quote_counts_as_complete(self):
        assert mark_truncation('he said "no"') == 'he said "no"'

    def test_empty_is_safe(self):
        assert mark_truncation("") == ""

    def test_marking_is_idempotent(self):
        once = mark_truncation("cut here")
        assert mark_truncation(once) == once

    def test_elide_states_how_much_is_missing(self):
        out = elide("word " * 100, 40)
        assert "chars]" in out and len(out) < 100

    def test_elide_leaves_short_text_untouched(self):
        assert elide("short", 40) == "short"

    def test_trim_marks_what_it_cuts(self):
        assert is_marked(trim("word " * 100, 40))

    def test_trim_leaves_a_whole_value_alone_without_punctuation(self):
        """The regression, and the reason `trim` exists at all.

        Both helpers were tested in isolation and both were correct. The bug
        was in the composition the scaffold shipped, which no test exercised:
        `mark_truncation(elide(v, n))` told the caller that the complete label
        "Horario General" had been truncated mid-sentence.
        """
        assert trim("Horario General", 120) == "Horario General"
        assert not is_marked(trim("Horario General", 120))

    def test_the_old_composition_is_why_trim_exists(self):
        """Pinned so the two failure modes stay visible if anyone re-adds it."""
        whole, cut = "Horario General", "word " * 100
        # adds a marker to a value that was never cut
        assert mark_truncation(elide(whole, 120)) != whole
        # and adds nothing at all to one that was
        assert mark_truncation(elide(cut, 40)) == elide(cut, 40)

    def test_the_cli_marks_truncation_in_json_too(self):
        quote = json.loads(run("get", "abc", "--json").stdout)["quote"]
        assert "do not complete it" in quote


class TestGuard:
    def test_uncapped_by_default(self):
        g = Guard.resolve()
        g.check(1_000_000, "anything")  # no raise

    def test_refuses_over_the_cap(self):
        with pytest.raises(RefusedError):
            Guard.resolve(flag=5, unit="EUR").check(10, "purchase")

    def test_allows_under_the_cap(self):
        Guard.resolve(flag=5, unit="EUR").check(3, "purchase")

    def test_fails_closed_when_the_total_is_unknown(self):
        """An unknown amount is not a small amount."""
        with pytest.raises(RefusedError):
            Guard.resolve(flag=5).check(None, "purchase")

    def test_an_unknown_total_is_fine_with_no_cap(self):
        Guard.resolve().check(None, "purchase")

    def test_precedence_is_flag_over_env_over_config(self, monkeypatch):
        monkeypatch.setenv("T_MAX", "20")
        assert Guard.resolve(flag=5, env_var="T_MAX", config=50).limit == 5
        assert Guard.resolve(env_var="T_MAX", config=50).limit == 20
        assert Guard.resolve(env_var="T_MAX", config=50).source == "T_MAX"
        monkeypatch.delenv("T_MAX")
        assert Guard.resolve(env_var="T_MAX", config=50).limit == 50

    def test_a_junk_limit_refuses_rather_than_running_uncapped(self, monkeypatch):
        monkeypatch.setenv("T_MAX", "not-a-number")
        with pytest.raises(RefusedError):
            Guard.resolve(env_var="T_MAX")

    def test_the_refusal_says_what_to_do(self):
        with pytest.raises(RefusedError) as e:
            Guard.resolve(flag=5, unit="EUR").check(10, "purchase")
        assert e.value.remedy
        assert e.value.code.retryable is False

    def test_the_cli_refuses_with_its_own_exit_code(self):
        p = run("spend", "10", "--max-cost", "5", "--json")
        assert p.returncode == int(ExitCode.REFUSED) == 6
        assert json.loads(p.stdout)["error"] == "refused"

    def test_the_cli_allows_under_the_cap(self):
        assert run("spend", "3", "--max-cost", "5").returncode == 0

    def test_the_cli_fails_closed_on_an_unknown_total(self):
        assert run("blind", "--max-cost", "5").returncode == int(ExitCode.REFUSED)
        assert run("blind").returncode == 0  # no cap, nothing to fail closed about

    def test_waiving_needs_a_stated_reason(self):
        """The escape hatch exists, but it has to leave a trace in the source."""
        g = Guard.resolve(flag=5)
        with pytest.raises(ValueError):
            g.waive("")
        assert not g.consulted
        g.waive("dry run, nothing is written")
        assert g.consulted

    def test_the_env_var_caps_the_cli_too(self):
        p = run("spend", "10", env={"FIXTURE_MAX_COST": "5"})
        assert p.returncode == int(ExitCode.REFUSED)


class TestTheOldSpendCapNameRefusesInsteadOfAliasing:
    """`--max` read as a page size, so it cannot quietly keep working.

    Three weak agents hunting for the rest of a truncated field ran
    `--max 999999` and `--max 10000` to ask for more data. That flag is the
    spend cap, so an alias would leave an agent able to raise the blast radius
    while believing it asked for another page.
    """

    def test_the_old_flag_is_a_usage_error_naming_the_new_one(self):
        p = run("spend", "3", "--max", "5", "--json")
        assert p.returncode == int(ExitCode.USAGE)
        envelope = json.loads(p.stdout)
        assert "--max-cost" in envelope["remedy"]

    def test_the_old_env_var_refuses_rather_than_running_uncapped(self):
        """Silently ignoring it would uncap a caller who thought they were capped."""
        p = run("spend", "10", env={"FIXTURE_MAX": "5"})
        assert p.returncode == int(ExitCode.USAGE)
        assert "MAX_COST" in p.stderr

    def test_the_new_env_var_wins_and_the_old_one_is_then_ignored(self):
        p = run("spend", "10", env={"FIXTURE_MAX": "999", "FIXTURE_MAX_COST": "5"})
        assert p.returncode == int(ExitCode.REFUSED)

    def test_no_shipped_document_still_names_a_flag_that_now_refuses(self):
        """Every "delete this if you don't need it" is a code path. So is every
        example in a README.

        Renaming the flag left `export __PKG___MAX=50` in the template README,
        so a project scaffolded from it told its owner to do something that now
        exits 2. The rename was tested; the sentence describing it was not.
        """
        root = Path(__file__).resolve().parents[1]
        docs = [root / "README.md", root / "CLAUDE.md", root / "PLAYBOOK.md"]
        docs += sorted((root / "template").rglob("*.md"))
        docs += sorted((root / "skill").rglob("*.md"))
        stale = []
        for doc in docs:
            # Fenced blocks only. Prose has to be free to name the old flag to
            # explain why it went; what must not survive is a line somebody or
            # something can run.
            fenced = False
            for number, line in enumerate(doc.read_text().splitlines(), 1):
                if line.lstrip().startswith("```"):
                    fenced = not fenced
                    continue
                if not fenced:
                    continue
                bare = re.sub(r"--max-cost|_MAX_COST", "", line)
                if re.search(r"--max\b|\b\w*_MAX\b", bare):
                    stale.append(f"{doc.relative_to(root)}:{number}: {line.strip()}")
        assert not stale, "runnable examples naming a flag that now refuses:\n" + "\n".join(stale)


class TestAGuardCannotBeForgotten:
    def test_a_costly_command_that_skips_the_check_is_a_reported_bug(self):
        """The point: this is caught by the CLI's own tests, not by review."""
        p = run("sloppy")
        assert p.returncode == SOFTWARE_BUG
        assert "BUG" in p.stderr
        assert "guard.check" in p.stderr

    def test_it_is_not_reported_as_retryable(self):
        assert run("sloppy").returncode != int(ExitCode.ERROR)


class TestStateSurvivesParallelAgents:
    def test_writes_land_whole_under_concurrency(self, tmp_path):
        """Agents run in parallel; a torn read surfaces as a bogus auth failure."""
        target = tmp_path / "token.json"
        payloads = [{"tok": str(i) * 500} for i in range(12)]
        errors: list[Exception] = []

        def writer(p):
            try:
                for _ in range(25):
                    write_atomic(target, json.dumps(p))
                    assert read_json(target) is not None  # never half a file
            except Exception as exc:  # pragma: no cover - only on failure
                errors.append(exc)

        threads = [threading.Thread(target=writer, args=(p,)) for p in payloads]
        [t.start() for t in threads]
        [t.join() for t in threads]
        assert not errors
        assert read_json(target) in payloads

    def test_permissions_are_owner_only(self, tmp_path):
        target = tmp_path / "secret"
        write_atomic(target, "shh")
        assert target.stat().st_mode & 0o777 == 0o600

    def test_a_corrupt_cache_reads_as_absent_rather_than_raising(self, tmp_path):
        bad = tmp_path / "cache.json"
        bad.write_text("{not json")
        assert read_json(bad, default={"fallback": True}) == {"fallback": True}

    def test_no_temp_files_are_left_behind(self, tmp_path):
        write_atomic(tmp_path / "x", "data")
        assert [p.name for p in tmp_path.iterdir()] == ["x"]

    def test_the_state_directory_is_relocatable(self, tmp_path, monkeypatch):
        """Without this, a test run writes to the developer's real config."""
        monkeypatch.setenv("DEMO_CONFIG_DIR", str(tmp_path / "elsewhere"))
        assert state_dir("demo", "DEMO_CONFIG_DIR") == tmp_path / "elsewhere"


class TestHelpIsTheContract:
    def test_help_carries_the_exit_codes(self):
        out = run("--help", env={"COLUMNS": "100"}).stdout
        assert "exit codes" in out
        for code in ExitCode:
            assert f"{int(code)}  {code.kind}" in out

    def test_help_survives_square_brackets_in_the_notes(self):
        """An unescaped `[/]` raises MarkupError and takes --help down with it."""
        p = run("--help", env={"COLUMNS": "100"})
        assert p.returncode == 0
        assert "[... truncated]" in p.stdout

    def test_no_arguments_prints_help_rather_than_nothing(self):
        assert "Usage" in run().stdout


class TestProgressiveDisclosure:
    """The agent is handed the command. Everything after that it learns here.

    Nobody discovers a CLI; it gets invoked. What has to be discoverable is what
    the tool can do, one level at a time: the top-level help, then the
    subcommand's, then hints in the output itself.
    """

    def test_the_top_level_lists_the_verbs(self):
        out = run("--help", env={"COLUMNS": "100"}).stdout
        for verb in ("get", "spend", "report"):
            assert verb in out

    def test_a_subcommand_repeats_the_global_flags(self):
        """Typer omits group options from subcommand help, so agtcli re-adds them.

        An agent that drills into the costly command must not lose --max-cost on the
        way down; it is the one command where the cap matters most.
        """
        out = run("spend", "--help", env={"COLUMNS": "100"}).stdout
        assert "--max-cost" in out
        assert "--json" in out
        assert "--raw" in out

    def test_a_subcommand_says_where_the_rest_of_the_rules_are(self):
        out = run("spend", "--help", env={"COLUMNS": "100"}).stdout
        assert "fixture --help" in out

    def test_the_env_var_for_the_cap_is_named_not_implied(self):
        out = run("spend", "--help", env={"COLUMNS": "100"}).stdout
        assert "FIXTURE_MAX" in out

    def test_a_flag_survives_as_one_string_where_ci_forces_colour(self):
        """The help is the documentation, and an agent in CI greps it.

        typer.rich_utils sets FORCE_TERMINAL=True when GITHUB_ACTIONS is set,
        and rich's highlighter styles each part of a flag separately, so
        `--max-cost` left the process as `-`, `-max`, `-cost` with escape
        sequences in between. Greppable on a laptop, not on any runner, and
        the CLI could not say which of the two a caller would get.
        """
        out = run("spend", "--help", env={"COLUMNS": "100", "GITHUB_ACTIONS": "true"}).stdout
        assert "--max-cost" in out
        assert "\x1b[" not in out

    def test_forcing_colour_explicitly_still_works(self):
        """The fix defers to rich's own detection; it does not gag it.

        Pinned because the obvious over-correction, stripping colour outright,
        also takes it away from someone who asked for it.
        """
        env = {**os.environ, "COLUMNS": "100", "FORCE_COLOR": "1"}
        out = subprocess.run(
            [sys.executable, str(FIXTURE), "spend", "--help"],
            capture_output=True, text=True, env=env,
        ).stdout
        assert "\x1b[" in out


class TestOutputHelpers:
    def test_estimate_tokens_is_roughly_four_chars_each(self):
        assert estimate_tokens("x" * 400) == 100

    def test_output_defaults_to_human_mode(self):
        assert Output().as_json is False

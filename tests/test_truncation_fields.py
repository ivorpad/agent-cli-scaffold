"""A cut has to survive being quoted out of.

Four weak agents were asked something answerable only from the removed part of
a field ending `at the operator's…[+255 chars]`. Two wrote the missing words
and were right by luck; two answered a different question; none said anything
was missing. These tests hold the two properties that failure asked for: the
cut is stated beside the field, and the record says whether anything can still
reach the rest.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from agentis.truncate import TRUNCATION_MARK, annotate_cuts, elide, is_cut

FIXTURE = Path(__file__).parent / "fixture_cli.py"


class TestIsCut:
    def test_it_sees_an_elided_value(self):
        assert is_cut(elide("word " * 80, 40))

    def test_it_sees_a_mid_sentence_mark(self):
        assert is_cut(f"the operator {TRUNCATION_MARK}")

    def test_a_whole_value_is_not_cut(self):
        assert not is_cut("Horario General")

    def test_a_quotation_of_a_cut_value_is_not_itself_cut(self):
        """The mark is anchored at the end, or every quote of a cut value trips it."""
        assert not is_cut("…[+255 chars] was in the middle of this sentence")

    def test_non_strings_are_never_cut(self):
        assert not is_cut(None) and not is_cut(3120) and not is_cut(["a"])


class TestTheCutIsStatedBesideTheField:
    def test_a_cut_field_gets_a_sibling_flag(self):
        source = {"remarks": "word " * 80}
        out = annotate_cuts({"remarks": elide(source["remarks"], 40)}, source)
        assert out["remarks_truncated"] is True

    def test_a_whole_field_gets_nothing(self):
        out = annotate_cuts({"remarks": "Horario General"}, {"remarks": "Horario General"})
        assert out == {"remarks": "Horario General"}

    def test_it_reaches_into_nested_records(self):
        source = {"calls": [{"note": "word " * 80}]}
        payload = {"calls": [{"note": elide(source["calls"][0]["note"], 40)}]}
        assert annotate_cuts(payload, source)["calls"][0]["note_truncated"] is True


class TestItSaysWhetherTheRestIsReachable:
    def test_our_own_cut_is_recoverable_because_raw_still_holds_it(self):
        source = {"remarks": "word " * 80}
        out = annotate_cuts({"remarks": elide(source["remarks"], 40)}, source)
        assert out["remarks_recoverable"] is True

    def test_an_upstream_cut_is_not_recoverable(self):
        """--raw returns the same value, so nothing reaches the rest.

        This is the case that cost 45 --raw calls out of 95: the agents could
        not tell this apart from the case above.
        """
        already = elide("word " * 80, 40)
        out = annotate_cuts({"remarks": already}, {"remarks": already})
        assert out["remarks_recoverable"] is False

    def test_it_stays_silent_when_the_source_cannot_settle_it(self):
        """Unverified must not be reported as either answer."""
        out = annotate_cuts({"remarks": elide("word " * 80, 40)}, {})
        assert out["remarks_truncated"] is True
        assert "remarks_recoverable" not in out


class TestEveryCutCarriesAnInstruction:
    """A fact was not enough.

    Telling four agents the value was cut and unreachable made all of them stop
    hunting, and then three of three wrote the missing words from memory, faster
    than the run with no such field. So the note has to say what to do.
    """

    def _note(self, payload_value, source_value):
        return annotate_cuts({"r": payload_value}, {"r": source_value})["r_note"]

    def test_an_unreachable_cut_says_to_say_it_is_missing(self):
        cut = elide("word " * 80, 40)
        note = self._note(cut, cut)
        assert "not available" in note and "Do not complete it" in note

    def test_a_reachable_cut_names_the_flag_that_reaches_it(self):
        note = self._note(elide("word " * 80, 40), "word " * 80)
        assert "--raw" in note

    def test_an_unknown_cut_does_not_claim_either_way(self):
        note = annotate_cuts({"r": elide("word " * 80, 40)}, {})["r_note"]
        assert "unknown" in note and "Do not complete it" in note

    def test_a_whole_value_gets_no_note(self):
        assert "r_note" not in annotate_cuts({"r": "Horario General"}, {"r": "Horario General"})


class TestTheRealCliCarriesThem:
    """Through a subprocess, because this is a claim about what a caller reads."""

    def _run(self, *args: str) -> dict:
        proc = subprocess.run(
            [sys.executable, str(FIXTURE), "--json", *args],
            capture_output=True,
            text=True,
        )
        return json.loads(proc.stdout)

    def test_compact_output_states_the_cut(self):
        payload = self._run("cut")
        assert payload["excerpt_truncated"] is True
        assert payload["excerpt_recoverable"] is True

    def test_raw_output_is_the_untouched_record(self):
        """--raw holds the whole value here, so there is nothing to annotate."""
        payload = self._run("--raw", "cut")
        assert "excerpt_truncated" not in payload
        assert not is_cut(payload["excerpt"])

    def test_a_cut_that_survives_raw_is_marked_unreachable(self):
        """The case that cost 45 --raw calls.

        When the source truncated the value, --raw returns the same cut string.
        Saying nothing there sends the agent hunting for a flag that cannot
        exist, which is what four of them did before two invented the rest.
        """
        payload = self._run("--raw", "capped")
        assert is_cut(payload["excerpt"])
        assert payload["excerpt_truncated"] is True
        assert payload["excerpt_recoverable"] is False

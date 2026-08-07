"""The version is stated once, in pyproject.toml.

It used to be stated twice, there and as a literal in `agtcli/__init__.py`, and
a release that bumps one and forgets the other ships a package whose own
`--version` disagrees with the index it came from. Same failure as the
exit-code table maintained in prose beside the enum, which is why that one is
generated too.
"""

from __future__ import annotations

import importlib.metadata
import re
from pathlib import Path

import agtcli

PACKAGE = Path(__file__).parents[1] / "src" / "agtcli" / "__init__.py"

#: A release number written out, `"0.1.1"`. Deliberately not any digit: the
#: not-installed fallback is `"0+unknown"`, which is the opposite of the bug.
_LITERAL = re.compile(r'__version__\s*=\s*["\']\d+\.\d')


class TestTheVersionIsStatedOnce:
    def test_it_matches_the_installed_distribution(self):
        assert agtcli.__version__ == importlib.metadata.version("agent-cli-scaffold")

    def test_it_is_not_a_literal_in_the_package(self):
        """Read the source; importing the symbol cannot tell you this.

        A hardcoded `__version__` passes the test above on the day it is
        written and lies from the next bump that touches pyproject.toml alone.
        """
        assert not _LITERAL.search(PACKAGE.read_text())

    def test_the_template_does_not_hand_one_to_every_new_project(self):
        template = Path(__file__).parents[1] / "template" / "src" / "__pkg__" / "__init__.py"
        assert not _LITERAL.search(template.read_text())

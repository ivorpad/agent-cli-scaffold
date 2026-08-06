"""Cut text without lying about it.

A model handed `...backup jobs at specifi` will finish the word, then the
sentence, and present the result as a verbatim quote. That has happened. So a
cut is never silent here: either it is marked with how much is missing, or the
text carries an instruction not to complete it.
"""

from __future__ import annotations

import re
from typing import Any

#: Closers that make a passage look deliberately ended rather than sliced.
_ENDINGS = ".!?…"
_CLOSERS = "\"')]»”"

TRUNCATION_MARK = "[... truncated mid-sentence; do not complete it]"


#: What `elide` leaves behind. Anchored: a value is cut at its end, not in the
#: middle, and matching mid-string would flag a quotation of a cut value.
_ELIDED = re.compile(r"…\[\+\d+ chars\]$")


def is_cut(value: Any) -> bool:
    """Whether this value carries either of our cut markers."""
    return isinstance(value, str) and bool(
        _ELIDED.search(value.rstrip()) or value.rstrip().endswith(TRUNCATION_MARK)
    )


def annotate_cuts(payload: Any, source: Any) -> Any:
    """Restate every cut as sibling fields, next to the field that was cut.

    Four agents were asked something answerable only from the removed part of
    a field ending `at the operator's…[+255 chars]`. Two of them wrote the
    missing words anyway and happened to be right, so no reading of their
    answers could show the words were invented. The other two answered a
    different question and said nothing about the cut. None of the four told
    their caller that anything was missing.

    They failed for two reasons this function removes:

      * The mark lives *inside* the string, so it is left behind the moment an
        agent quotes a phrase out of the middle of that string. A sibling key
        travels with the record.
      * `…[+255 chars]` says the rest exists but not whether anything can reach
        it. `--raw` is documented as the untrimmed upstream record, so agents
        conclude `--raw` will fetch it. When the cut arrived from upstream,
        `--raw` returns the same value; those four spent 19, 22, 22 and 32
        calls against a 2-3 call baseline, 45 of the 95 being `--raw`.

    `<field>_recoverable` is written only when the source record settles it:
    claiming either way without evidence is the failure this file exists for.
    """
    if isinstance(payload, list):
        src = source if isinstance(source, list) else []
        return [
            annotate_cuts(item, src[i] if i < len(src) else None)
            for i, item in enumerate(payload)
        ]
    if not isinstance(payload, dict):
        return payload

    src = source if isinstance(source, dict) else {}
    out: dict[str, Any] = {}
    for key, value in payload.items():
        if isinstance(value, (dict, list)):
            out[key] = annotate_cuts(value, src.get(key))
            continue
        out[key] = value
        if not is_cut(value):
            continue
        out[f"{key}_truncated"] = True
        original = src.get(key)
        if isinstance(original, str):
            # Whole upstream, so --raw reaches it. Cut upstream too, so nothing does.
            out[f"{key}_recoverable"] = not is_cut(original)
    return out


def mark_truncation(quote: str) -> str:
    """Flag a passage that stops mid-sentence, so it cannot be passed off as whole.

    Leaves already-complete passages untouched, a marker on every quote would
    be noise, and noise gets ignored.
    """
    q = quote.rstrip()
    if not q:
        return q
    if q.endswith("...") or q.endswith(TRUNCATION_MARK):
        return q
    if q[-1] in _ENDINGS or q[-1] in _CLOSERS:
        return q
    return f"{q} {TRUNCATION_MARK}"


def elide(text: str, limit: int) -> str:
    """Shorten for display, stating the size of the cut.

    `…[+412 chars]` tells the caller two things a bare ellipsis does not: that
    the remainder still exists somewhere, and how much of it there is. Cutting
    on a word boundary keeps the tail from reading like a real word.
    """
    if limit <= 0 or len(text) <= limit:
        return text
    head = text[:limit]
    space = head.rfind(" ")
    if space > limit // 2:  # only if it doesn't gut the excerpt
        head = head[:space]
    return f"{head}…[+{len(text) - len(head)} chars]"


def is_marked(text: str) -> bool:
    """Whether this string already admits to being cut."""
    return TRUNCATION_MARK in text or "chars]" in text

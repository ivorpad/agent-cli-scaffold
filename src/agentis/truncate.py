"""Cut text without lying about it.

A model handed `...backup jobs at specifi` will finish the word, then the
sentence, and present the result as a verbatim quote. That has happened. So a
cut is never silent here: either it is marked with how much is missing, or the
text carries an instruction not to complete it.
"""

from __future__ import annotations

#: Closers that make a passage look deliberately ended rather than sliced.
_ENDINGS = ".!?…"
_CLOSERS = "\"')]»”"

TRUNCATION_MARK = "[... truncated mid-sentence; do not complete it]"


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

"""Tidies a transcript before it is shown or typed: drops hesitation sounds like "um" and "uh".

Port of the Android app's Cleanup.kt (as of its commit 47e85ab); tests/test_android.py holds
its tests.
"""
import re

from . import numbers

# um, umm, uhm, uh, uhh, ah, ahh, aah, er, erm, hm, hmm, mm, with a comma on either side.
# "er" and "ah" are only filler on their own: the lookarounds keep "err", "ahead" and similar
# words, and hyphenated "uh-huh", "uh-oh" and "mm-hmm", which mean something.
_filler = re.compile(r",?\s*(?<![\w'-])(?:u+h*m+|u+h+|a+h+|e+rm*|h+m+|m{2,})(?![\w'-]),?", re.IGNORECASE)
_LEADING_PUNCT = ",.?!;: "
_CLOSERS = ",.;:?!)]…"


def tidy(text: str) -> str:
    """Everything applied to a transcript: fillers out, numbers as digits."""
    return numbers.tidy_digits(numbers.format(remove_fillers(text)))


def remove_fillers(text: str) -> str:
    if not _filler.search(text):
        return text
    out = ""
    # A filler was just dropped: the next text decides the spacing and capitalization.
    pending = False
    filler_capitalized = False

    def append(segment: str):
        nonlocal out, pending
        if not pending:
            out += segment
            return
        before = out[-1:]
        inside_quote = before == '"' and out.count('"') % 2 == 1
        opens_clause = not before or before in "(“" or inside_quote
        starts_sentence = not before or before in ".?!"
        # "Um." at the start of a sentence leaves only its punctuation behind: drop it too.
        s = segment.lstrip(_LEADING_PUNCT) if opens_clause or starts_sentence else segment.lstrip()
        if not s:
            return
        pending = False
        if starts_sentence or (opens_clause and filler_capitalized):
            s = s[0].upper() + s[1:]
        closes_quote = s[0] == '"' and out.count('"') % 2 == 1
        if not opens_clause and s[0] not in _CLOSERS and s[0] != "”" and not closes_quote:
            out += " "
        out += s

    pos = 0
    for m in _filler.finditer(text):
        append(text[pos:m.start()])
        if not pending:
            out = out.rstrip()
            pending = True
            filler_capitalized = next((c.isupper() for c in m.group() if c.isalpha()), False)
        pos = m.end()
    append(text[pos:])
    return out

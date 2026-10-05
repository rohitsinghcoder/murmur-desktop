"""Seeded random inputs through the pure text code: whatever settings.valid() accepts must never
make a dictation fail, and unchanged pasted text must always be found again. Runs in about a
second."""
import random

import pytest

from murmur import learn, pipeline, settings, vocabulary

PIECES = ("the a to of and I it is we you um uh like like new line paragraph Rohid Rohit sherpa onnx "
          "Sherpa-Onyx GitHub get hub 3.30pm twenty five 500 rupees don't e-mail C++ Node.js , . ? ! "
          "- -- — ( ) \" ' : ; pre- -ish I think").split()


def phrase(rng, lo, hi):
    return " ".join(rng.choice(PIECES) for _ in range(rng.randint(lo, hi)))


@pytest.mark.parametrize("seed", range(5))
def test_pipeline_never_raises_on_valid_settings(seed):
    rng = random.Random(seed)
    for _ in range(400):
        s = {**settings.DEFAULTS,
             "remove_fillers": rng.random() < 0.8, "digits": rng.random() < 0.8, "voice_commands": rng.random() < 0.8,
             "dictionary": [[phrase(rng, 1, 2), phrase(rng, 1, 1)] for _ in range(rng.randint(0, 3))],
             "snippets": [[phrase(rng, 1, 2), phrase(rng, 1, 3)] for _ in range(rng.randint(0, 2))],
             "vocabulary": [phrase(rng, 1, 1) for _ in range(rng.randint(0, 3))]}
        s = {k: v for k, v in s.items() if k not in settings.OPTIONS or settings.valid(k, v)}
        text = phrase(rng, 0, 14)
        assert isinstance(pipeline.process(text, {**settings.DEFAULTS, **s}), str), (text, s)


@pytest.mark.parametrize("seed", range(5))
def test_unchanged_pasted_text_is_found_and_has_no_fixes(seed):
    rng = random.Random(seed)
    is_word = lambda w: w.isalpha()  # noqa: E731
    for _ in range(400):
        ins, before, after = phrase(rng, 1, 8), phrase(rng, 0, 5), phrase(rng, 0, 5)
        now = " ".join(p for p in (before, ins, after) if p)
        span = learn.find_span(ins, before, after, now)
        cores = [t[0] for t in learn._tokens(ins)]
        if cores:
            assert span is not None and [t[0] for t in learn._tokens(span)] == cores, (ins, before, after)
        assert learn.corrections(ins, ins, is_word) == []
        learn.corrections(ins, phrase(rng, 0, 9), is_word)  # never raises


@pytest.mark.parametrize("seed", range(5))
def test_merging_a_decode_with_itself_changes_nothing(seed):
    rng = random.Random(seed)
    for _ in range(200):
        words = phrase(rng, 1, 12).split()
        tokens = [((" " if i == 0 or rng.random() < 0.8 else "") + w, i * 0.1) for i, w in enumerate(words)]
        v = vocabulary.Vocabulary(vocabulary.terms({"vocabulary": [phrase(rng, 1, 1) for _ in range(3)]}))
        assert v.merge(tokens, tokens) == tokens

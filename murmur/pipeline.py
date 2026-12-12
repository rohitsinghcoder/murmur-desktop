"""Everything done to a transcript before it's typed, following the user's settings.

First cleanup.tidy's steps (the Android app's cleanup; cleanup.py and numbers.py stay
line-for-line ports, and the switches only pick which of their steps run), with stutters going
along with the fillers (repeats.py) and a lowercase "i" made "I" (casing.py). Then the user's
dictionary (vocabulary terms first, written exactly as given), "new line" and "new paragraph",
and snippets.
"""
import re

from . import casing, cleanup, commands, indic, numbers, repeats, replace, vocabulary

# A single capitalised word: written as given by the model when it's the name, and very likely an
# ordinary word too ("react", "linear", "notion"), which must stay as said.
_PLAIN_NAME = re.compile(r"[A-Z][a-z]+")
_MULTI_SPACE = re.compile(r"[ \t]{2,}")


def apply_user_rules(text: str, settings: dict) -> str:
    """Applies only the user's vocabulary casing, dictionary replacements, and snippets.
    Used after Groq Smart AI cleanup so personal spellings and snippets always win."""
    terms = [t for t in vocabulary.terms(settings) if not _PLAIN_NAME.fullmatch(t)]
    pairs = [[t, t] for t in terms] + list(settings.get("dictionary", ()))
    text = replace.dictionary(text, pairs)
    return replace.snippets(text, settings.get("snippets", ()))


def format_smart(text, settings, language):
    if language == "hinglish":
        text = indic.hinglish(text)
    if settings.get("digits", True):
        text = indic.format_indian(text)
    return apply_user_rules(text, settings)


def process(text: str, settings: dict, language: str = "en") -> str:
    if settings.get("cleanup_style") == "exact":
        return text
    if language == "hinglish":
        text = indic.hinglish(text)
    english = language == "en" or (language == "auto" and text.isascii())
    if not english:
        text = _MULTI_SPACE.sub(" ", text).strip()
        text = numbers.tidy_digits(text)
        return apply_user_rules(text, settings)
    if settings.get("remove_fillers", True):
        # Fillers first: "we, uh, we should" is a stutter once the "uh" is out.
        text = repeats.remove(cleanup.remove_fillers(text))
    if settings.get("digits", True):
        text = indic.format_indian(numbers.format(text))
    # Numbers the model already wrote as digits (3.30pm, 500 rupees) are tidied either way:
    # that's formatting, not turning words into digits.
    text = numbers.tidy_digits(text)
    text = casing.capital_i(text)
    # Vocabulary terms are written as given (sherpa-onnx, iPhone, Wispr Flow), except a plain
    # capitalised word, which would otherwise be capitalised everywhere. The user's own dictionary
    # comes after, so it wins where both have a phrase.
    terms = [t for t in vocabulary.terms(settings) if not _PLAIN_NAME.fullmatch(t)]
    pairs = [[t, t] for t in terms] + list(settings.get("dictionary", ()))
    text = replace.dictionary(text, pairs)
    if settings.get("voice_commands", True):
        text = commands.apply(text)
    # Snippets last, so what they type is exactly what the user wrote.
    return replace.snippets(text, settings.get("snippets", ()))

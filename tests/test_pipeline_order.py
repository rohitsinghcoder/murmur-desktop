"""pipeline.process: the order of its steps is what makes these come out right."""
from murmur import pipeline, settings

D = settings.DEFAULTS


def s(**k):
    return {**D, **k}


def test_capital_i_before_the_dictionary_so_its_pairs_still_match():
    assert pipeline.process("i think i phone is great.", s(dictionary=[["i phone", "iPhone"]])) == \
        "I think iPhone is great."


def test_a_snippet_is_never_touched_by_the_steps_before_it():
    out = "Rohit, um, new line Singh 3.30pm"
    assert pipeline.process("My sig.", s(snippets=[["my sig", out]])) == out


def test_a_snippet_after_a_voice_command():
    assert pipeline.process("Hello new line my sig", s(snippets=[["my sig", "Rohit"]])) == "Hello\nRohit"


def test_a_two_word_snippet_wins_over_a_one_word_one_mid_sentence():
    snippets = [["my email", "a@b.c"], ["email", "x@y.z"]]
    assert pipeline.process("Send it to my email.", s(snippets=snippets)) == "Send it to a@b.c."
    assert pipeline.process("Email.", s(snippets=snippets)) == "x@y.z"
    assert pipeline.process("Can you email me?", s(snippets=snippets)) == "Can you email me?"


def test_stutters_go_with_the_fillers_switch():
    assert pipeline.process("The the build is fixed.", D) == "The build is fixed."
    assert pipeline.process("The the build is fixed.", s(remove_fillers=False)) == "The the build is fixed."


def test_it_um_it_stays_doubled():
    # pipeline.py's comment says "it, um, it was" becomes a stutter once the "um" is out, but
    # "it" is deliberately not in repeats.DOUBLED ("I was on it it just broke"): it stays.
    assert pipeline.process("It, um, it was fine.", D) == "It it was fine."


def test_vocabulary_spelling_is_applied_without_the_dictionary():
    assert pipeline.process("Deploy with sherpa onnx.", s(vocabulary=["sherpa-onnx"])) == "Deploy with sherpa-onnx."


def test_nothing_in_nothing_out():
    assert pipeline.process("", D) == ""
    assert pipeline.process("Um.", D) == ""

"""The Android app's own tests of Cleanup.kt and Numbers.kt (app/src/test/java/com/murmur/app,
at its commit 47e85ab), run against the ports: cleanup.py and numbers.py must stay in step.
Written by hand from the Kotlin; tidy here also runs tidy_digits, which the phone doesn't have.
"""
import time

import pytest

from murmur import casing, cleanup, numbers


@pytest.mark.parametrize("spoken, typed", [
    ('She is twenty one.', 'She is 21.'),
    ('Twenty one pilots.', '21 pilots.'),
    ('Ninety nine problems.', '99 problems.'),
    ('I scored a ten out of ten.', 'I scored a 10 out of 10.'),
    ('Ten to five.', '10 to five.'),
    ('twenty parties', '20 parties'),
    ('Twenty-five years', '25 years'),
    ('a ten-year-old', 'a 10-year-old'),
    ('I have one hundred and twenty three apples.', 'I have 123 apples.'),
    ('One hundred.', '100.'),
    ('One thousand.', '1000.'),
    ('Two hundred thousand.', '200,000.'),
    ('ten thousand', '10,000'),
    ('one million two hundred thousand', '1,200,000'),
    ('Five million people.', '5 million people.'),
    ('two thousand and five', '2005'),
    ('nineteen hundred', '1900'),
    ('It was in nineteen ninety nine.', 'It was in 1999.'),
    ('twenty twenty four', '2024'),
    ('twenty twenty', '2020'),
    ('twenty ten', '2010'),
    ('Twenty oh five.', '2005.'),
    ('nineteen oh five', '1905'),
    ('It is three point one four.', 'It is 3.14.'),
    ('Zero point five.', '0.5.'),
    ('three point oh five', '3.05'),
    ('two point five million', '2.5 million'),
    ('We got fifty percent.', 'We got 50%.'),
    ("I'm at four percent.", "I'm at 4%."),
    ('thirty two point five percent', '32.5%'),
    ('one hundred per cent', '100%'),
    ('It costs twenty five dollars.', 'It costs $25.'),
    ('Twenty-five dollars.', '$25.'),
    ('five dollars', '$5'),
    ('Twenty five thousand dollars.', '$25,000.'),
    ('two million dollars', '$2 million'),
    ('fifty rupees', '₹50'),
    ('ten euros', '€10'),
    ('Meet at three thirty.', 'Meet at 3:30.'),
    ('Meet me at three thirty pm.', 'Meet me at 3:30 PM.'),
    ('I wake up at seven am.', 'I wake up at 7 AM.'),
    ('at twelve oh five', 'at 12:05'),
    ('at eleven thirty', 'at 11:30'),
    ('around ten fifteen', 'around 10:15'),
    ('It ends at nine p.m. Then we go.', 'It ends at 9 PM. Then we go.'),
    ("five o'clock", "5 o'clock"),
    ('Call me at nine eight seven six five four three two one zero.', 'Call me at 9876543210.'),
    ('nine one one', '911'),
    ('two oh two', '202'),
    ('zero zero seven', '007'),
    ('Twenty-first century.', '21st century.'),
    ('the twenty first of May', 'the 21st of May'),
    ('twenty-third', '23rd'),
    ('the thirty fourth time', 'the 34th time'),
    ('Two seconds.', 'Two seconds.'),
    ('twenty seconds', '20 seconds'),
    ("It's twenty four seven.", "It's 24/7."),
    ('Twenty people came, then thirty.', '20 people came, then 30.'),
    ('(twenty five)', '(25)'),
    ('"Ninety nine" she said', '"99" she said'),
    ('I have one thing and two of them.', 'I have one thing and two of them.'),
    ('I met no one there. Someone called. The one I want. One of them.', 'I met no one there. Someone called. The one I want. One of them.'),
    ("I'll be there at five.", "I'll be there at five."),
    ('Around five.', 'Around five.'),
    ('From nine to five.', 'From nine to five.'),
    ('Seven eleven.', 'Seven eleven.'),
    ('Five ten.', 'Five ten.'),
    ('One, two, three.', 'One, two, three.'),
    ('I want a hundred dollars.', 'I want a hundred dollars.'),
    ('A hundred people came.', 'A hundred people came.'),
    ('a million', 'a million'),
    ('a hundred and fifty', 'a hundred and fifty'),
    ('a thousand five hundred', 'a thousand five hundred'),
    ('a thousand and one nights', 'a thousand and one nights'),
    ('The nineteen sixties were fun.', 'The nineteen sixties were fun.'),
    ('the twenty twenties', 'the twenty twenties'),
    ('eighteen hundreds', 'eighteen hundreds'),
    ('point five', 'point five'),
    ('Point being, we need', 'Point being, we need'),
    ('The one point I want to make.', 'The one point I want to make.'),
    ('three point', 'three point'),
    ('a five-dollar bill', 'a five-dollar bill'),
    ('Eleven thirty.', 'Eleven thirty.'),
    ('three thirty', 'three thirty'),
    ('Which one am I?', 'Which one am I?'),
    ('So two am I.', 'So two am I.'),
    ("it's about three fifty dollars", "it's about three fifty dollars"),
    ('at five fifty percent', 'at five fifty percent'),
    ('Wait a second. The second one.', 'Wait a second. The second one.'),
    ('a twenty second clip', 'a twenty second clip'),
    ('twenty-second', 'twenty-second'),
    ('one hundred and first', 'one hundred and first'),
    ('the twentieth time', 'the twentieth time'),
    ('one hundredth', 'one hundredth'),
    ('the first one', 'the first one'),
    ('Fifty-fifty.', 'Fifty-fifty.'),
    ('The oh no moment.', 'The oh no moment.'),
    ('Oh, one more thing.', 'Oh, one more thing.'),
    ('', ''),
    ('Hello there.', 'Hello there.'),
    ('Wait a second.', 'Wait a second.'),
    ('No digits 123 here or 4.5 either.', 'No digits 123 here or 4.5 either.'),
])
def test_numbers(spoken, typed):
    assert numbers.format(spoken) == typed


@pytest.mark.parametrize("spoken, typed", [
    ('', ''),
    ('Um, I think so.', 'I think so.'),
    ('Uh, uh, okay.', 'Okay.'),
    ('Hmm, well.', 'Well.'),
    ('Um so what now', 'So what now'),
    ('Um. Uh. Okay.', 'Okay.'),
    ('I think, um, we should go.', 'I think we should go.'),
    ("So, uh, what's up?", "So what's up?"),
    ('I was like, um, really tired.', 'I was like really tired.'),
    ('I think um we should', 'I think we should'),
    ('I had an erm moment.', 'I had an moment.'),
    ('Well, um. Next sentence.', 'Well. Next sentence.'),
    ('Yes, um. Uh, okay.', 'Yes. Okay.'),
    ('Yes, um.', 'Yes.'),
    ('What? Um, yes.', 'What? Yes.'),
    ('Hello. um, so', 'Hello. So'),
    ('I use e.g. vim, um, daily.', 'I use e.g. vim daily.'),
    ('iPhone, um, is good.', 'iPhone is good.'),
    ('I said, um, no.', 'I said no.'),
    ('Hmm.', ''),
    ('Um', ''),
    ('um um uh', ''),
    ('Mm, Hmm? What?', 'What?'),
    ('I think, um', 'I think'),
    ('I think um', 'I think'),
    ('He said, "Um, no."', 'He said, "No."'),
    ('(um, maybe)', '(maybe)'),
    ('He said "hi" um, what', 'He said "hi" what'),
    ('He said "hi, um" twice', 'He said "hi" twice'),
    ('Ahead of the curve. Aha. Err on the side.', 'Ahead of the curve. Aha. Err on the side.'),
    ("The ohm is a unit. Umbrella. Uhuru. Hummus. Emma. Mmmbop's.", "The ohm is a unit. Umbrella. Uhuru. Hummus. Emma. Mmmbop's."),
    ("Mm-hmm, that's right.", "Mm-hmm, that's right."),
    ('Uh-huh, sure. Uh-oh. Um-hum.', 'Uh-huh, sure. Uh-oh. Um-hum.'),
    ('Like, so, well, you know, I mean it.', 'Like, so, well, you know, I mean it.'),
    ('Her name is Erma.', 'Her name is Erma.'),
])
def test_fillers(spoken, typed):
    assert cleanup.remove_fillers(spoken) == typed


@pytest.mark.parametrize("spoken, typed", [
    ('Um, i paid twenty five dollars.', 'I paid $25.'),
    ('So, uh, meet at three thirty pm.', 'So meet at 3:30 PM.'),
    ('Uh, one thing.', 'One thing.'),
    ('Um, so I think, uh, we', 'So I think we'),
])
def test_tidy(spoken, typed):
    assert cleanup.tidy(spoken) == typed


def test_lone_i():
    # casing.capital_i does the phone's capitalizeI.
    assert casing.capital_i("i think i'm right, i.e. i know. So do i. And i'll go, i've i'd") == "I think I'm right, i.e. I know. So do I. And I'll go, I've I'd"
    assert casing.capital_i('iPhone, iOS, pi, Wi-Fi, i.e. this, Hawaii, e-i') == 'iPhone, iOS, pi, Wi-Fi, i.e. this, Hawaii, e-i'


@pytest.mark.parametrize("text", [
    'Um, I think so.',
    'He said, "Um, no."',
    'Yes, um. Uh, okay.',
    "i think, um, i'm right",
    'Meet me at three thirty pm.',
    'It costs twenty five dollars.',
    'Call nine eight seven six.',
    'Twenty-first century.',
    'The nineteen sixties.',
    'fifty percent',
    'two million dollars',
    'a hundred and fifty',
    'Which one am I?',
    'at twelve oh five',
    'three point one four',
])
def test_tidy_is_idempotent(text):
    once = cleanup.tidy(text)
    assert cleanup.tidy(once) == once


def test_growing_partials_agree_with_final():
    final = 'Um, so I think, uh, we should meet at three thirty pm.'
    words = final.split(" ")
    for n in range(1, len(words) + 1):
        tidied = cleanup.tidy(" ".join(words[:n]))
        assert cleanup.tidy(tidied) == tidied
    assert cleanup.tidy(final) == "So I think we should meet at 3:30 PM."


def test_long_text_quickly():
    text = " ".join(["Um, I think, uh, we need twenty five dollars at three thirty pm."] * 500)
    start = time.perf_counter()
    out = cleanup.tidy(text)
    assert out == " ".join(["I think we need $25 at 3:30 PM."] * 500)
    assert time.perf_counter() - start < 2  # quadratic work would blow it

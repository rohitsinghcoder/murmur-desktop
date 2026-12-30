"""Local script and formatting preferences. Leave unrecognised Latin words and codes alone."""
import re

# Phonetic rendering is ambiguous. Prefer conversational spellings for common words and
# preserve known technical English terms. Users can override these in Dictionary.
_WORDS = {
    "मैं": "main", "में": "mein", "हैं": "hain", "है": "hai", "हूँ": "hoon", "हूं": "hoon",
    "और": "aur", "या": "ya", "नहीं": "nahi", "नही": "nahi", "क्या": "kya", "ये": "ye",
    "यह": "yeh", "तो": "toh", "करते": "karte", "करना": "karna", "करो": "karo",
    "चलो": "chalo", "मुझे": "mujhe", "बहुत": "bahut", "अच्छा": "achha", "ठीक": "theek",
    "चाहिए": "chahiye", "एक": "ek", "आज": "aaj", "आप": "aap", "बाद": "baad",
    "पे": "pe", "वो": "woh", "वह": "woh", "क्यों": "kyun", "साथ": "saath", "भाई": "bhai",
    "रिव्यू": "review", "मीटिंग": "meeting", "प्रोजेक्ट": "project", "कोड": "code",
    "रिपोर्ट": "report", "वेबसाइट": "website", "ईमेल": "email", "पीआर": "PR", "फाइल": "file",
    "टाइम": "time", "एपीआई": "API", "रोहित": "Rohit", "सिंह": "Singh", "भेज": "bhej",
    "शाम": "shaam", "काम": "kaam", "बात": "baat", "सकते": "sakte", "रहा": "raha",
    "बजे": "baje", "जाता": "jaata", "अभी": "abhi", "यहाँ": "yahan", "आपको": "aapko",
}
_CONSONANTS = dict(zip("कखगघङचछजझञटठडढणतथदधनपफबभमयरलवशषसहक़ख़ग़ज़ड़ढ़फ़",
                       "k kh g gh n ch chh j jh n t th d dh n t th d dh n p ph b bh m y r l v sh sh s h q kh g z d dh f".split()))
_VOWELS = dict(zip("अआइईउऊऋएऐओऔािीुूृेैोौ", "a aa i ee u oo ri e ai o au a i i u oo ri e ai o au".split()))


def _roman(match):
    word = match.group()
    if word in _WORDS:
        return _WORDS[word]
    out = []
    for i, char in enumerate(word):
        if char in _CONSONANTS:
            out.append(_CONSONANTS[char])
            if i + 1 < len(word) and word[i+1] in _CONSONANTS:
                out.append("a")
        elif char in _VOWELS:
            out.append(_VOWELS[char])
        elif char in "ंँ":
            out.append("n")
        elif char == "़" and out:
            out[-1] = {"ph": "f", "j": "z", "k": "q"}.get(out[-1], out[-1])
    return "".join(out) or word


_DIGITS_TRANS = str.maketrans("०१२३४५६७८९।", "0123456789.")
_DEVANAGARI = re.compile(r"[ँ-ःअ-ह़ा-्क़-य़]+")


def hinglish(text):
    text = text.translate(_DIGITS_TRANS)
    result = _DEVANAGARI.sub(_roman, text)
    if text and "\u0900" <= text[0] <= "\u097f":
        result = result[:1].upper() + result[1:]
    return result


_MONEY = re.compile(
    r"(?<![\w.])(?P<prefix>₹\s*)?(?=[\d,.]+\s+(?:crores?|lakhs?)\b)"
    r"(?:(?P<crore>[\d,]+)\s+crores?\b\s*)?(?:(?P<lakh>[\d,]+)\s+lakhs?\b\s*)?"
    r"(?:(?P<sign>₹)?(?P<tail>[\d,]*\d)\b)?(?P<unit>\s*rupees?\b)?", re.I)
_MONTHS = r"January|February|March|April|May|June|July|August|September|October|November|December"
_ORDINALS = ("first second third fourth fifth sixth seventh eighth ninth tenth eleventh twelfth thirteenth "
             "fourteenth fifteenth sixteenth seventeenth eighteenth nineteenth twentieth").split()
_ORDINALS += ["twenty " + x for x in _ORDINALS[:9]] + ["thirtieth", "thirty first"]
_ORDINAL_NUM = {name: i + 1 for i, name in enumerate(_ORDINALS)}
_DATE = re.compile(r"\b(" + "|".join(_ORDINALS) + r") (?:of )?(" + _MONTHS + r")\b", re.I)


def format_indian(text):
    def money(match):
        if not (match["prefix"] or match["sign"] or match["unit"]):
            return match[0]
        def amount(name):
            digits = (match[name] or "0").replace(",", "")
            return int(digits) if digits and len(digits) <= 12 else 0
        if any(len((match[k] or "").replace(",", "")) > 12 for k in ("crore", "lakh", "tail")):
            return match[0]
        if not (amount("crore") or amount("lakh")):
            return match[0]
        value = str(amount("crore") * 10000000 + amount("lakh") * 100000 + amount("tail"))
        groups = [value[-3:]]
        head = value[:-3]
        while head:
            groups.insert(0, head[-2:])
            head = head[:-2]
        return "₹" + ",".join(groups) + (" " if match[0].endswith(" ") else "")

    low = text.lower()
    if "lakh" in low or "crore" in low:
        text = _MONEY.sub(money, text)
    return _DATE.sub(lambda m: f"{_ORDINAL_NUM[m[1].lower()]} {m[2].title()}", text)

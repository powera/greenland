"""Turkish spelling to broad IPA.

Every letter has one sound, apart from ğ, which lengthens the vowel before it
and is silent between vowels.  Stress is on the last syllable except in the
patterns listed here.  Many place names and loanwords (banka, lokanta) also
break the rule, and nothing in the spelling shows it; a word whose shape looks
borrowed is flagged ``STRESS``.

The front and back variants of k, g and l are automatic and not written, and
neither are long vowels in Arabic loans without a circumflex.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional

from langtools.word_to_ipa import IpaResult, join_words

STRESS = "stress may not be final"
LOANWORD = "loanword spelling"

_READABLE = re.compile(r"[abcçdefgğhıijklmnoöprsştuüvyzâîû]+")
_VOWELS = "aeıioöuüâîû"
_FRONT, _BACK = "eiöü", "aıou"
_SOUNDS: Dict[str, str] = {
    "a": "a",
    "â": "aː",
    "b": "b",
    "c": "dʒ",
    "ç": "tʃ",
    "d": "d",
    "e": "e",
    "f": "f",
    "g": "ɡ",
    "h": "h",
    "ı": "ɯ",
    "i": "i",
    "î": "iː",
    "j": "ʒ",
    "k": "k",
    "l": "l",
    "m": "m",
    "n": "n",
    "o": "o",
    "ö": "ø",
    "p": "p",
    "r": "ɾ",
    "s": "s",
    "ş": "ʃ",
    "t": "t",
    "u": "u",
    "û": "uː",
    "ü": "y",
    "v": "v",
    "y": "j",
    "z": "z",
}

# Words stressed on the first syllable, and those stressed on the second.
_FIRST = frozenset(
    """
    ankara londra paris moskova belki nasıl hangi niçin yalnız sonra şimdi önce ayrıca anne abla
    teyze hala türkiye afrika asya kanada banka radyo taksi posta
    """.split()
)
_SECOND = frozenset(
    """
    istanbul lokanta amerika avrupa antalya brezilya
    piyango fabrika sandalye
    """.split()
)
# Country names in -ya, language names and adverbs in -ca, and the endings -yla,
# -yken and -yse: the syllable before the ending.
_BEFORE_ENDING = re.compile(
    r"(?:[nrslv]ya|yl[ae]|yken|ys[ae]|(?:iz|an|en|iş|lı|li|sız|siz|rek)c[ae])$"
)


def _breaks_harmony(vowels: List[str]) -> bool:
    """Native words keep their vowels all front or all back."""
    plain = [vowel for vowel in vowels if vowel in _FRONT + _BACK]
    return any(v in _FRONT for v in plain) and any(v in _BACK for v in plain)


def _word_to_ipa(word: str) -> Optional[IpaResult]:
    if not _READABLE.fullmatch(word):
        return None
    vowels = [index for index, letter in enumerate(word) if letter in _VOWELS]
    if not vowels:
        return None

    stressed = vowels[-1]
    known = False
    if word in _FIRST:
        stressed, known = vowels[0], True
    elif word in _SECOND:
        stressed, known = vowels[1], True
    elif len(vowels) > 2 and _BEFORE_ENDING.search(word):
        stressed, known = vowels[-2], True

    symbols: List[str] = []
    for index, letter in enumerate(word):
        if index == stressed and len(vowels) > 1:
            # One consonant opens the syllable, or the whole start of the word.
            start = index - 1 if index and word[index - 1] not in _VOWELS + "ğ" else index
            if not any(position < index for position in vowels):
                start = 0
            offset = index - start
            symbols.insert(len(symbols) - offset, "ˈ")
        if letter == "ğ":
            following = word[index + 1 : index + 2]
            symbols.append("" if following and following in _VOWELS else "ː")
        else:
            symbols.append(_SOUNDS[letter])
    ipa = re.sub(r"ː+", "ː", "".join(symbols))

    uncertain: List[str] = []
    borrowed = _breaks_harmony([word[index] for index in vowels])
    cluster_start = re.match(rf"[^{_VOWELS}]{{2}}", word) is not None
    open_loan = re.search(r"o$|[^aeıioöuü]{3}|j", word) is not None
    if len(vowels) > 1 and not known and not re.search(r"m[ae]k$", word):
        if borrowed or cluster_start or open_loan:
            uncertain.append(STRESS)
    return IpaResult(ipa, tuple(uncertain))


def text_to_ipa(text: str, language: str = "tr") -> Optional[IpaResult]:
    """Transcribe lowercase Turkish *text*."""
    return join_words([word for word in re.split(r"[\s\-,'!?]+", text) if word], _word_to_ipa)

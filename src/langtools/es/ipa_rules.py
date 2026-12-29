"""Spanish spelling to broad IPA.

Conventions:

* ``es`` keeps /θ/ for z and soft c; ``es-419`` and its readers use /s/.
* ll and y are both /ʝ/, as most speakers of either variety say them.
* b/v, d and g are written /b d ɡ/ everywhere; their softening between vowels
  is automatic and belongs to a narrower transcription.
* Glides are /j w/.  Stress is marked on words of two or more syllables.

Stress comes from ``langtools.es.orthography``, the same rules the inflectors
use to place written accents.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, List, Optional

from langtools.dialect_overrides import get_translation_language
from langtools.es.orthography import (
    ACCENTED_VOWELS,
    is_vowel,
    strip_accents,
    stressed_nucleus,
    syllable_nuclei,
)
from langtools.word_to_ipa import IpaResult, join_words

LOANWORD = "loanword spelling"

_READABLE = re.compile(r"[a-záéíóúüñ]+")

# Common words whose spelling misleads.  Each is respelled in ordinary Spanish
# spelling and then read by the rules, so it follows the variety's sounds.
_RESPELLINGS: Dict[str, str] = {
    "méxico": "méjico",
    "mexicano": "mejicano",
    "mexicana": "mejicana",
    "texas": "tejas",
    "texano": "tejano",
    "oaxaca": "oajaca",
    "pizza": "pitsa",
    "pizzas": "pitsas",
    "pizzería": "pitsería",
    "whisky": "huisqui",
    "kiwi": "kihui",
    "hawái": "jahuái",
    "sándwich": "sánduich",
    "software": "sófhuer",
    "hardware": "járhuer",
    "web": "hueb",
    "hámster": "jámster",
    "hockey": "jóquei",
    "jazz": "yas",
    "ballet": "balé",
    "hobby": "jobi",
    "hobbies": "jobis",
    "taiwán": "taihuán",
    "kuwait": "kuhuáit",
}

# Spellings Spanish does not use.  The rules still produce a reading, but it is
# a guess at how far the word has been adapted.
_LOAN_SPELLING = re.compile(
    r"sh|th|ph|w|zz|tz|ck|oo"
    r"|([bdfgkmpst])\1"  # Tagrisso, reggae
    r"|(?<![aeiouáéíóú])y(?![aeiouáéíóú])."  # Cymbalta
    r"|^[^aeiouáéíóú]y[aeiou]"  # Lyon, Myanmar
    r"|^[sx][bcdfgklmnpqrtv]"
    r"|[^aeiouáéíóúnslrdzyjx]$"
)
# Spanish prefixes that produce the same letters: co-operar, des-hielo.
_PREFIX_SEAM = re.compile(r"^(?:co(?=o[a-záéíóú]{3})|des(?=h))")

_ONSET_FIRST = frozenset("pbtdkɡf")
_ONSET_SECOND = frozenset("lɾ")


@dataclass(frozen=True)
class _Unit:
    """One sound: a vowel letter still to be read, or a finished consonant."""

    symbol: str
    vowel: bool = False
    #: Stands in for the sound when stress is worked out from the spelling:
    #: a vowel, a final-position n or s, or t for any other consonant.
    skeleton: str = "t"


def _consonant(symbol: str, letter: str = "t") -> _Unit:
    return _Unit(symbol, skeleton=letter if letter in "ns" else "t")


def _read_units(word: str, seseo: bool) -> List[_Unit]:
    """Split *word* into sounds, leaving vowel letters for the stress step."""
    soft_c = "s" if seseo else "θ"
    units: List[_Unit] = []
    position = 0
    while position < len(word):
        rest = word[position:]
        letter = rest[0]
        after = rest[1:2]
        soft = after != "" and after in "eiéí"
        previous = word[position - 1] if position else ""

        if rest.startswith("ch"):
            units.append(_consonant("tʃ"))
            position += 2
        elif rest.startswith("sh") and not (position == 2 and word.startswith("de")):
            units.append(_consonant("ʃ"))
            position += 2
        elif rest.startswith("ll"):
            units.append(_consonant("ʝ" if len(rest) > 2 else "l"))
            position += 2
        elif rest.startswith("rr"):
            units.append(_consonant("r"))
            position += 2
        elif rest.startswith("qu") and rest[2:3] and rest[2] in "eiéí":
            units.append(_consonant("k"))
            position += 2
        elif rest.startswith("gu") and rest[2:3] and rest[2] in "eiéí":
            units.append(_consonant("ɡ"))
            position += 2
        elif re.match(r"h?[u][aeiáéí]", rest) and (letter == "h" or position == 0):
            # hueso, cacahuete: the glide opens the syllable by itself.
            units.append(_consonant("w"))
            position += 2 if letter == "h" else 1
        elif re.match(r"hi[eé]", rest):
            units.append(_consonant("ʝ"))
            position += 2
        elif letter == "h":
            position += 1
        elif is_vowel(letter):
            units.append(_Unit(letter, vowel=True, skeleton=letter))
            position += 1
        elif letter == "y":
            if after and is_vowel(after):
                foreign = position == 1 and not is_vowel(previous)
                units.append(_consonant("j" if foreign else "ʝ"))
            elif previous and is_vowel(previous):
                units.append(_consonant("j"))
            else:
                units.append(_Unit("i", vowel=True, skeleton="i"))
            position += 1
        elif letter == "x":
            if position == 0:
                units.append(_consonant("s", "s"))
            else:
                units.extend([_consonant("k"), _consonant("s")])
            position += 1
        elif letter == "r":
            strong = position == 0 or previous in "nls"
            units.append(_consonant("r" if strong else "ɾ"))
            position += 1
        elif letter == "c" or letter == "z":
            units.append(_consonant(soft_c if letter == "z" or soft else "k"))
            position += 1
        elif letter == "g":
            units.append(_consonant("x" if soft else "ɡ"))
            position += 1
        elif letter == "n":
            following = word[position + 1 : position + 2]
            units.append(_consonant("m" if following and following in "pbv" else "n", "n"))
            position += 1
        else:
            simple = {"v": "b", "j": "x", "q": "k", "ñ": "ɲ", "w": "w"}
            units.append(_consonant(simple.get(letter, letter), letter))
            position += 1

    return _collapse_doubles(units)


def _collapse_doubles(units: List[_Unit]) -> List[_Unit]:
    """Spanish has no long consonants, except across a prefix: innovar, obvio."""
    kept: List[_Unit] = []
    for unit in units:
        same = bool(kept) and not unit.vowel and kept[-1].symbol == unit.symbol
        if same and unit.symbol not in "nb":
            continue
        kept.append(unit)
    return kept


def _onset_length(consonants: List[_Unit]) -> int:
    """How many of the *consonants* between two vowels open the second syllable."""
    if len(consonants) < 2:
        return len(consonants)
    first, second = consonants[-2].symbol, consonants[-1].symbol
    if first in _ONSET_FIRST and second in _ONSET_SECOND and first + second not in ("tl", "dl"):
        return 2
    if second in "jw" and first != "j":
        return 2
    return 1


def _splits_ui(units: List[_Unit], index: int) -> bool:
    """Whether the u at *index* keeps its own syllable: in-flu-ir, cons-tru-ir.

    A glide does not fit after a consonant cluster, so ui stays two vowels there.
    """
    return (
        index >= 2
        and index + 1 < len(units)
        and units[index].symbol == "u"
        and units[index + 1].symbol in ("i", "í")
        and units[index - 2].symbol in _ONSET_FIRST
        and units[index - 1].symbol in _ONSET_SECOND
    )


def _word_to_ipa(word: str, seseo: bool) -> Optional[IpaResult]:
    if not _READABLE.fullmatch(word):
        return None
    loan = word not in _RESPELLINGS and bool(_LOAN_SPELLING.search(_PREFIX_SEAM.sub("", word)))
    spelling = _RESPELLINGS.get(word, word)
    # Silent first letters: psicología, gnomo, mnemotecnia.
    spelling = re.sub(r"^(?:p(?=[st])|[gm](?=n))", "", spelling)
    units = _read_units(spelling, seseo)
    skeleton = "".join(unit.skeleton for unit in units)
    split_u = {index for index in range(len(units)) if _splits_ui(units, index)}
    nuclei = sorted({*syllable_nuclei(skeleton), *split_u})
    if not nuclei:
        return None

    # The accent in rápidamente belongs to the adjective; the main stress is on
    # -men-, where the default rule puts it once that accent is gone.
    if word.endswith("mente") and any(letter in ACCENTED_VOWELS for letter in word):
        stressed = stressed_nucleus(strip_accents(skeleton))
    else:
        stressed = stressed_nucleus(skeleton)

    symbols: List[str] = []
    for index, unit in enumerate(units):
        if not unit.vowel:
            symbols.append(unit.symbol)
            continue
        plain = strip_accents(unit.symbol).replace("ü", "u")
        if index not in nuclei:
            plain = {"i": "j", "u": "w"}.get(plain, plain)
        symbols.append(plain)

    if len(nuclei) > 1 and stressed is not None:
        start = stressed
        if start > 0 and units[start - 1].vowel and start - 1 not in nuclei:
            if nuclei.index(stressed) == 0 or nuclei[nuclei.index(stressed) - 1] < start - 1:
                start -= 1
        consonants: List[_Unit] = []
        cursor = start
        while cursor > 0 and not units[cursor - 1].vowel:
            cursor -= 1
            consonants.insert(0, units[cursor])
        word_initial = cursor == 0
        start -= len(consonants) if word_initial else _onset_length(consonants)
        symbols.insert(start, "ˈ")

    return IpaResult("".join(symbols), (LOANWORD,) if loan else ())


def text_to_ipa(text: str, language: str = "es") -> Optional[IpaResult]:
    """Transcribe lowercase Spanish *text* in the variety *language* names."""
    seseo = get_translation_language(language) != "es"
    words = [word for word in re.split(r"[\s\-,!¡?¿]+", text) if word]
    return join_words(words, lambda word: _word_to_ipa(word, seseo))

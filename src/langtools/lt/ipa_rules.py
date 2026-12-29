"""Lithuanian spelling to broad IPA.

Ordinary spelling settles every sound except two things that go together: which
syllable is stressed, and whether a stressed plain a or e is long.  Dictionaries
show both with accent marks, so this module reads them when they are there::

    obuolỹs -> oːbuəˈlʲiːs      vãkaras -> ˈvaːkaras      kàsti -> ˈkasʲtʲɪ

and reports ``STRESS`` as uncertain for a longer word without them.  The pitch
accent (acute against tilde) is not written in the output.

Conventions: ʲ marks a soft consonant, except on j; ie and uo are /iə uə/; o is
/oː/, or /ɔ/ after i in the listed loanword stems (stadionas).  Other loanwords
with a short o (biologija's second one) are read as /oː/ and are not flagged.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, replace
from typing import Dict, List, Optional, Set, Tuple

from langtools.word_to_ipa import IpaResult, join_words

STRESS = "stress is not written"
SHORT_O = "o may be short in a loanword"

_READABLE = re.compile(r"[aąbcčdeęėfghiįyjklmnoprsštuųūvzž]+")
_ACCENTS = {"̀": "short", "́": "long", "̃": "long"}

_VOWELS = "aąeęėiįyouųū"
_FRONT = "eęėiįy"
_VOWEL_SOUNDS: Dict[str, str] = {
    "a": "a",
    "ą": "aː",
    "e": "ɛ",
    "ę": "æː",
    "ė": "eː",
    "i": "ɪ",
    "į": "iː",
    "y": "iː",
    "o": "oː",
    "u": "ʊ",
    "ų": "uː",
    "ū": "uː",
}
_DIPHTHONGS: Dict[str, str] = {
    "ai": "ai",
    "au": "au",
    "ei": "ɛi",
    "eu": "ɛu",
    "ui": "ui",
    "ie": "iə",
    "uo": "uə",
}
_CONSONANTS: Dict[str, str] = {
    "dž": "dʒ",
    "dz": "dz",
    "ch": "x",
    "b": "b",
    "c": "ts",
    "č": "tʃ",
    "d": "d",
    "f": "f",
    "g": "ɡ",
    "h": "ɣ",
    "j": "j",
    "k": "k",
    "l": "l",
    "m": "m",
    "n": "n",
    "p": "p",
    "r": "r",
    "s": "s",
    "š": "ʃ",
    "t": "t",
    "v": "v",
    "z": "z",
    "ž": "ʒ",
}
_DEVOICED = {"b": "p", "d": "t", "ɡ": "k", "z": "s", "ʒ": "ʃ", "dz": "ts", "dʒ": "tʃ", "ɣ": "x"}
_VOICED = {voiceless: voiced for voiced, voiceless in _DEVOICED.items()}
_VELARS = frozenset({"k", "ɡ", "x", "ɣ"})

# Loanword stems where i and o are separate vowels, not a soft consonant + o.
_LOAN_IO = re.compile(
    r"(?<=b)io(?!n[eė])|(?<=c)io|(?<=rad)io|(?<=aud)io|(?<=stad)io|(?<=reg)io|(?<=aks)io"
    r"|(?<=mel)io(?=n)|(?<=et)io|(?<=^d)io|(?<=^tr)io|(?<=mar)io(?=n)|(?<=^v)io|(?<=kard)io"
    r"|(?<=per)io(?=d)|(?<=čemp)io|(?<=embr)io"
)
# A prefix ending in a vowel does not merge with the i that follows it: pa-imti.
_PREFIX_SEAM = re.compile(r"^(?:ne|pa|be|nu|su|pri)(?=i(?:m|š|eš|lg|r[ts]))")


@dataclass(frozen=True)
class _Sound:
    symbol: str
    vowel: bool = False
    soft: bool = False
    stressed: bool = False


def _split_accents(word: str) -> Tuple[str, Dict[int, str]]:
    """Separate accent marks from letters: (plain word, {letter index: length})."""
    letters: List[str] = []
    accents: Dict[int, str] = {}
    for character in unicodedata.normalize("NFD", word):
        if character in _ACCENTS and letters:
            accents[len(letters) - 1] = _ACCENTS[character]
        elif unicodedata.combining(character) and letters:
            letters[-1] = unicodedata.normalize("NFC", letters[-1] + character)
        else:
            letters.append(character)
    return "".join(letters), accents


def _read_vowel(
    word: str, position: int, accents: Dict[int, str], seams: Set[int], after_soft: bool
) -> Tuple[_Sound, int]:
    """The vowel or diphthong at *position*, and how many letters it takes."""
    pair = word[position : position + 2]
    if pair in _DIPHTHONGS and position + 1 not in seams:
        symbol = _DIPHTHONGS[pair]
        if after_soft and symbol[0] == "a":
            symbol = "ɛ" + symbol[1:]
        stressed = position in accents or position + 1 in accents
        return _Sound(symbol, vowel=True, stressed=stressed), 2

    letter = word[position]
    if after_soft and letter in "aą":
        letter = {"a": "e", "ą": "ę"}[letter]
    symbol = _VOWEL_SOUNDS[letter]
    length = accents.get(position)
    # var̃das: in a vowel + l m n r sequence the mark can sit on the consonant.
    following = position + 1
    on_sonorant = following in accents and word[following] in "lmnr"
    if length == "long" and letter in "ae" and not _closed_by_sonorant(word, position):
        symbol = {"a": "aː", "e": "æː"}[letter]
    return _Sound(symbol, vowel=True, stressed=length is not None or on_sonorant), 1


def _closed_by_sonorant(word: str, position: int) -> bool:
    """Whether the vowel shares its syllable with a following l, m, n or r."""
    after = word[position + 1 : position + 3]
    return bool(after) and after[0] in "lmnr" and (len(after) == 1 or after[1] not in _VOWELS)


def _read_sounds(word: str, accents: Dict[int, str]) -> Tuple[List[_Sound], bool]:
    """Split *word* into sounds; also whether an io could be the loanword kind."""
    seam = _PREFIX_SEAM.match(word)
    seams = {seam.end()} if seam else set()
    loan_io = {match.start() for match in _LOAN_IO.finditer(word)}
    sounds: List[_Sound] = []
    doubtful_o = False
    position = 0
    while position < len(word):
        letter = word[position]
        if letter in _VOWELS:
            after_soft = bool(sounds) and sounds[-1].symbol == "j"
            if letter == "i" and position in loan_io:
                sounds.extend([_Sound("ɪ", vowel=True), _Sound("j")])
                sounds.append(_Sound("ɔ", vowel=True, stressed=position + 1 in accents))
                position += 2
                continue
            opens = not sounds or position in seams
            if word.startswith("ie", position) and opens:
                sounds.append(_Sound("j"))
            sound, length = _read_vowel(word, position, accents, seams, after_soft)
            sounds.append(sound)
            position += length
            continue

        size = 2 if word[position : position + 2] in _CONSONANTS else 1
        symbol = _CONSONANTS[word[position : position + size]]
        position += size
        rest = word[position:]
        soft = bool(rest) and rest[0] in _FRONT
        sounds.append(_Sound(symbol, soft=soft))
        # i before a back vowel only marks the consonant soft: žalias, kelionė.
        if len(rest) > 1 and rest[0] == "i" and rest[1] in "aąouųū" and position not in loan_io:
            position += 1
            if rest[1] == "o" and letter not in "čšžj":
                doubtful_o = doubtful_o or bool(re.match(r"io[^nj]", rest))
            sound, length = _read_vowel(word, position, accents, seams, after_soft=True)
            sounds.append(sound)
            position += length
    return sounds, doubtful_o


def _assimilate(sounds: List[_Sound]) -> List[_Sound]:
    """Let each consonant take softness, voicing and place from the next one."""
    result = list(sounds)
    for index in range(len(result) - 1, -1, -1):
        sound = result[index]
        if sound.vowel:
            continue
        following = result[index + 1] if index + 1 < len(result) else None
        symbol, soft = sound.symbol, sound.soft
        if following is None:
            symbol = _DEVOICED.get(symbol, symbol)
        elif not following.vowel:
            if following.symbol in _DEVOICED:
                symbol = _VOICED.get(symbol, symbol)
            elif following.symbol in _VOICED or following.symbol == "f":
                symbol = _DEVOICED.get(symbol, symbol)
            if symbol in ("s", "z") and following.symbol[-1] in "ʃʒ":
                symbol = {"s": "ʃ", "z": "ʒ"}[symbol]
            if symbol == "n" and following.symbol in _VELARS:
                symbol = "ŋ"
            if (following.soft or following.symbol == "j") and symbol not in _VELARS:
                soft = True
        result[index] = replace(sound, symbol=symbol, soft=soft and symbol != "j")

    # Doubled consonants are said once: iššokti, pusseserė.
    kept: List[_Sound] = []
    for sound in result:
        if kept and not sound.vowel and kept[-1].symbol == sound.symbol:
            kept[-1] = sound
        else:
            kept.append(sound)
    return kept


def _onset_length(consonants: List[_Sound]) -> int:
    """How many of the *consonants* between two vowels open the second syllable.

    A Lithuanian syllable opens with at most a hiss, a stop and a sonorant, in
    that order: au-kštas, but var-das.
    """
    groups = (("v", "j", "l", "r", "m", "n"), ("p", "t", "k", "b", "d", "ɡ", "ts", "tʃ"))
    hisses = ("s", "z", "ʃ", "ʒ")
    remaining = [sound.symbol for sound in consonants]
    count = 0
    for group in (*groups, hisses):
        if remaining and remaining[-1] in group:
            remaining.pop()
            count += 1
    return max(count, 1) if consonants else 0


def _word_to_ipa(word: str) -> Optional[IpaResult]:
    plain, accents = _split_accents(word)
    if not _READABLE.fullmatch(plain):
        return None
    sounds, doubtful_o = _read_sounds(plain, accents)
    sounds = _assimilate(sounds)
    vowels = [index for index, sound in enumerate(sounds) if sound.vowel]
    if not vowels and plain not in ("į", "š"):
        return None

    symbols = [sound.symbol + ("ʲ" if sound.soft else "") for sound in sounds]
    stressed = next((index for index in vowels if sounds[index].stressed), None)
    uncertain: List[str] = []
    if len(vowels) > 1:
        if stressed is None:
            uncertain.append(STRESS)
        else:
            previous = max((index for index in vowels if index < stressed), default=None)
            if previous is None:
                start = 0
            else:
                start = stressed - _onset_length(sounds[previous + 1 : stressed])
            symbols.insert(start, "ˈ")
    if doubtful_o:
        uncertain.append(SHORT_O)
    return IpaResult("".join(symbols), tuple(uncertain))


def text_to_ipa(text: str, language: str = "lt") -> Optional[IpaResult]:
    """Transcribe lowercase Lithuanian *text*, with or without accent marks."""
    return join_words([word for word in re.split(r"[\s\-–,!?]+", text) if word], _word_to_ipa)

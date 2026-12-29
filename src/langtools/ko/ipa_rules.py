"""Hangul to broad IPA, following the Standard Pronunciation rules.

Hangul writes the underlying sounds, and the spoken ones follow by rule: final
consonants carry over to a following vowel (한국어), stops become nasal before a
nasal (한국말), h merges with a neighbouring stop (좋다), and so on.

Conventions: tense consonants are /k͈ t͈ p͈ s͈ t͈ɕ/, aspirated ones take ʰ, and plain
stops are written voiced between voiced sounds, as they are said.  Korean has no
word stress.

``TENSING`` marks the main thing Hangul hides: a plain consonant after final ㄹ,
or one starting the second half of a compound, may be tense (갈등 is said 갈뜽).
Only the ㄹ case can be seen in the spelling, so only that one is flagged.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

from langtools.word_to_ipa import IpaResult, join_words

TENSING = "consonant after ㄹ may be tense"

_INITIALS = "ㄱㄲㄴㄷㄸㄹㅁㅂㅃㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
_VOWELS = "ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ"
_FINALS = ["", *"ㄱㄲㄳㄴㄵㄶㄷㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅄㅅㅆㅇㅈㅊㅋㅌㅍㅎ"]
_VOWEL_SOUNDS: Dict[str, str] = dict(
    zip(
        _VOWELS,
        "a ɛ ja jɛ ʌ e jʌ je o wa wɛ we jo u wʌ we wi ju ɯ ɰi i".split(),
    )
)
#: Final clusters as (what stays, what moves to a following vowel).
_CLUSTERS: Dict[str, Tuple[str, str]] = {
    "ㄳ": ("ㄱ", "ㅅ"),
    "ㄵ": ("ㄴ", "ㅈ"),
    "ㄶ": ("ㄴ", "ㅎ"),
    "ㄺ": ("ㄹ", "ㄱ"),
    "ㄻ": ("ㄹ", "ㅁ"),
    "ㄼ": ("ㄹ", "ㅂ"),
    "ㄽ": ("ㄹ", "ㅅ"),
    "ㄾ": ("ㄹ", "ㅌ"),
    "ㄿ": ("ㄹ", "ㅍ"),
    "ㅀ": ("ㄹ", "ㅎ"),
    "ㅄ": ("ㅂ", "ㅅ"),
}
#: The one consonant a cluster keeps before another consonant.
_KEPT = {"ㄺ": "ㄱ", "ㄻ": "ㅁ", "ㄿ": "ㅂ"}
#: Every final consonant is said as one of seven.
_NEUTRAL = {
    **dict.fromkeys("ㄱㄲㅋ", "ㄱ"),
    **dict.fromkeys("ㄷㅅㅆㅈㅊㅌㅎ", "ㄷ"),
    **dict.fromkeys("ㅂㅍ", "ㅂ"),
}
_ASPIRATED = {"ㄱ": "ㅋ", "ㄷ": "ㅌ", "ㅂ": "ㅍ", "ㅈ": "ㅊ"}
_TENSE = {"ㄱ": "ㄲ", "ㄷ": "ㄸ", "ㅂ": "ㅃ", "ㅅ": "ㅆ", "ㅈ": "ㅉ"}
_NASAL = {"ㄱ": "ㅇ", "ㄷ": "ㄴ", "ㅂ": "ㅁ"}

_INITIAL_SOUNDS = dict(
    zip(_INITIALS, "k k͈ n t t͈ ɾ m p p͈ s s͈ _ tɕ t͈ɕ tɕʰ kʰ tʰ pʰ h".replace("_", "-").split())
)
_VOICED = {"k": "ɡ", "t": "d", "p": "b", "tɕ": "dʑ"}
_FINAL_SOUNDS = {
    "ㄱ": "k",
    "ㄴ": "n",
    "ㄷ": "t",
    "ㄹ": "l",
    "ㅁ": "m",
    "ㅂ": "p",
    "ㅇ": "ŋ",
    "": "",
}

_Syllable = List[str]  # [initial, vowel, final]


def _decompose(word: str) -> Optional[List[_Syllable]]:
    syllables: List[_Syllable] = []
    for character in word:
        code = ord(character) - 0xAC00
        if not 0 <= code < 11172:
            return None
        syllables.append([_INITIALS[code // 588], _VOWELS[code % 588 // 28], _FINALS[code % 28]])
    return syllables


def _join_syllables(left: _Syllable, right: _Syllable) -> bool:
    """Apply the sound changes where two syllables meet; True if tensing is open."""
    final, initial = left[2], right[0]
    if not final:
        return False

    if initial == "ㅇ":
        if final == "ㅇ":
            return False
        stays, moves = _CLUSTERS.get(final, ("", final))
        if final in ("ㄲ", "ㅆ"):
            stays, moves = "", final
        if right[1] == "ㅣ" and moves in ("ㄷ", "ㅌ"):
            moves = {"ㄷ": "ㅈ", "ㅌ": "ㅊ"}[moves]  # 같이 → 가치
        if moves == "ㅎ":
            # ㅎ drops: 좋아 → 조아, 많이 → 마니.
            stays, moves = "", stays or "ㅇ"
        elif moves == "ㅅ" and stays:
            moves = "ㅆ"  # 없어 → 업써
        left[2], right[0] = stays, moves
        return False

    if final in ("ㅎ", "ㄶ", "ㅀ"):
        rest = {"ㅎ": "", "ㄶ": "ㄴ", "ㅀ": "ㄹ"}[final]
        if initial in _ASPIRATED:
            left[2], right[0] = rest, _ASPIRATED[initial]
            return False
        if initial == "ㅅ":
            left[2], right[0] = rest, "ㅆ"
            return False
        final = rest or "ㄷ"
        if final == "ㄷ" and initial == "ㅎ":
            final = ""

    if initial == "ㅎ":
        stays, moves = _CLUSTERS.get(final, ("", final))
        if final == "ㅈ" or moves == "ㅈ":
            left[2], right[0] = stays, "ㅊ"
            return False
        base = _NEUTRAL.get(moves, moves)
        if base in _ASPIRATED:
            merged = _ASPIRATED[base]
            suffix = right[1] == "ㅣ" or (right[1] == "ㅕ" and right[2] in ("", "ㅆ"))
            if moves == "ㄷ" and suffix:
                merged = "ㅊ"  # 닫히다 → 다치다, but 맏형 → 마텽
            left[2], right[0] = stays, merged
            return False

    obstruent_cluster = final in ("ㄳ", "ㄵ", "ㄺ", "ㄼ", "ㄽ", "ㄾ", "ㄿ", "ㅄ")
    if final == "ㄺ" and initial == "ㄱ":
        final = "ㄹ"  # 읽고 → 일꼬
    elif final in _KEPT:
        final = _KEPT[final]
    elif final in _CLUSTERS:
        final = _CLUSTERS[final][0]
    final = _NEUTRAL.get(final, final)

    if (final in _NASAL or obstruent_cluster) and initial in _TENSE:
        initial = _TENSE[initial]
    elif final in _NASAL and initial in "ㄴㅁㄹ":
        final = _NASAL[final]
        initial = "ㄴ" if initial == "ㄹ" else initial
    elif final in ("ㅁ", "ㅇ") and initial == "ㄹ":
        initial = "ㄴ"
    elif (final, initial) in (("ㄴ", "ㄹ"), ("ㄹ", "ㄴ")):
        final = initial = "ㄹ"
    left[2], right[0] = final, initial
    return final == "ㄹ" and initial in ("ㄷ", "ㅅ", "ㅈ")


def _word_to_ipa(word: str) -> Optional[IpaResult]:
    syllables = _decompose(word)
    if not syllables:
        return None
    tensing_open = False
    for left, right in zip(syllables, syllables[1:]):
        tensing_open = _join_syllables(left, right) or tensing_open
    last = syllables[-1]
    kept = _KEPT.get(last[2]) or _CLUSTERS.get(last[2], (last[2], ""))[0]
    last[2] = _NEUTRAL.get(kept, kept)

    sounds: List[str] = []
    previous_final: Optional[str] = None  # None at the start of the word
    for initial, vowel, final in syllables:
        onset = "" if initial == "ㅇ" else _INITIAL_SOUNDS[initial]
        voiced_before = previous_final is not None and previous_final in (
            "",
            "ㄴ",
            "ㄹ",
            "ㅁ",
            "ㅇ",
        )
        if voiced_before:
            onset = _VOICED.get(onset, onset)
        if initial == "ㄹ" and previous_final == "ㄹ":
            onset = "l"
        nucleus = _VOWEL_SOUNDS[vowel]
        if vowel == "ㅢ" and (initial != "ㅇ" or previous_final is not None):
            nucleus = "i"  # 희망 → 히망, 주의 → 주이
        if initial in "ㅈㅉㅊ" and nucleus.startswith("j"):
            nucleus = nucleus[1:]
        if vowel == "ㅖ" and initial not in "ㅇㄹ":
            nucleus = "e"
        if initial in "ㅅㅆ" and nucleus[0] in "ij":
            onset = onset.replace("s", "ɕ")
        elif initial in "ㅅㅆ" and nucleus == "wi":
            onset = onset.replace("s", "ɕ")
        sounds.append(onset + nucleus + _FINAL_SOUNDS[final])
        previous_final = final
    return IpaResult("".join(sounds), (TENSING,) if tensing_open else ())


def text_to_ipa(text: str, language: str = "ko") -> Optional[IpaResult]:
    """Transcribe Korean *text* written in Hangul."""
    return join_words([word for word in re.split(r"[\s\-,.!?~]+", text) if word], _word_to_ipa)

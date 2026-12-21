"""IPA symbol classes shared by the segmenter and the IPA evaluation.

The segmenter measures manner, voicing and place.  Several phonemes share
those measurements: a trill /r/, a tap /ɾ/, a uvular /ʁ/ and English /ɹ/
are all "rhotic" to it.  Rather than print English /ɹ/ for a German or
Italian word, the segmenter writes the language's own member of the class
and records the whole class on the segment, so a report can say "any
rhotic" instead of claiming a trill was heard.

Only English-like /ɹ/ has a measured cue (F3 below 1900 Hz).  An
approximant with that cue keeps /ɹ/ in every language, because hearing it
in a German word is worth flagging.
"""

from __future__ import annotations

import unicodedata
from functools import lru_cache

SOUND_CLASSES: dict[str, tuple[str, ...]] = {
    "voiced_stop": ("b", "d", "g"),
    "rhotic": ("r", "ɾ", "ʁ", "ɹ", "ʀ", "ɻ", "χ"),
    "labiodental": ("v", "ʋ"),
    "lateral": ("l", "ɭ", "ɫ", "ʎ"),
    "postalveolar": ("ʃ", "ʂ", "ɕ"),
    "postalveolar_voiced": ("ʒ", "ʐ", "ʑ"),
    "velar_fricative": ("x", "ç"),
}

# Classes whose members are distinct phonemes get a placeholder symbol
# rather than a guessed member.  Capitals are never IPA segment symbols here.
PLACEHOLDERS: dict[str, tuple[str, ...]] = {
    "D": ("b", "d", "g"),
}
VOICED_STOP_SYMBOL = "D"

CLASS_DESCRIPTIONS: dict[str, str] = {
    "voiced_stop": "voiced stop, place not measured: b, d or g",
    "rhotic": "any rhotic: trill r, tap ɾ, uvular ʁ or English ɹ were not distinguished",
    "labiodental": "v or ʋ",
    "lateral": "any lateral",
    "postalveolar": "ʃ, ʂ or ɕ",
    "postalveolar_voiced": "ʒ, ʐ or ʑ",
    "velar_fricative": "x or ç",
}

# The rhotic each language writes for an approximant without the /ɹ/ cue.
LANGUAGE_RHOTIC: dict[str, str] = {
    "de": "ʁ",
    "fr": "ʁ",
    "it": "r",
    "es": "r",
    "lt": "r",
    "nl": "r",
    "pt": "ɾ",
    "sv": "r",
}

# Fricatives the segmenter can report that are not phonemes of the
# language, mapped to the uvular rhotic they most likely are.  /ʁ/ is often
# realized as back frication, voiceless after a voiceless consonant or at
# the end of a word.  Neither French nor Portuguese has /h/; Portuguese
# keeps /ɾ/ as its default rhotic, so the target is given explicitly.
NON_PHONEMIC_FRICATIVES: dict[str, dict[str, str]] = {
    "de": {"ɣ": "ʁ"},
    "fr": {"ɣ": "ʁ", "x": "ʁ", "h": "ʁ"},
    "pt": {"ɣ": "ʁ", "x": "ʁ", "h": "ʁ"},
}

# English /ɹ/ has a depressed F3; see place_detection.place_for_approximant.
RHOTIC_F3_MAX_HZ = 1900.0


def has_low_f3(f2: float, f3: float) -> bool:
    """Require ordered formants before treating a low F3 as rhotic evidence."""
    return 0 < f2 < f3 < RHOTIC_F3_MAX_HZ


_DROP = set("ˈˌːˑ.‿͡ʲʰˠˤ-")
_REPLACE = {"ɡ": "g", "ɚ": "ər", "ɝ": "ɜr", "ɐ̃": "ɐ", "ʦ": "ts", "ʧ": "tʃ", "ʤ": "dʒ"}

VOWELS = set("aeiouyɑɐʊʌɛæɪɨəɤʉʏøœɔɒɜɵɯɶɞɘ")

# Blurry vowel classes: neighbours counted as near misses.
_VOWEL_CLASSES: dict[str, str] = {}
for _name, _members in {
    "I": "iɪɨ",
    "E": "eɛæ",
    "A": "aɑɐɒʌɶ",
    "O": "oɔ",
    "U": "uʊɯʉ",
    "Ə": "əɜɘɵɞɤ",
    "Y": "yʏøœ",
}.items():
    for _symbol in _members:
        _VOWEL_CLASSES[_symbol] = _name

_CONSONANT_CLASSES = {symbol: name for name, members in SOUND_CLASSES.items() for symbol in members}


def class_of(symbol: str) -> str:
    """The sound class containing symbol, or "" when it stands alone."""
    return _CONSONANT_CLASSES.get(symbol, "")


# NFD splits the letter ç into c + cedilla, but the cedilla is part of the
# symbol: dropping it with the diacritics turned /ç/ into the stop /c/.
_CEDILLA = "̧"


@lru_cache(maxsize=4096)
def normalize(ipa: str) -> str:
    """Strip stress, length, syllable and secondary marks; unify spellings.

    Combining diacritics (nasalization, devoicing rings) are dropped too:
    the segmenter does not measure them.
    """
    for old, new in _REPLACE.items():
        ipa = ipa.replace(old, new)
    decomposed = unicodedata.normalize("NFD", ipa)
    kept = [
        c
        for c in decomposed
        if (c == _CEDILLA or not unicodedata.combining(c)) and c not in _DROP and not c.isspace()
    ]
    return unicodedata.normalize("NFC", "".join(kept))


# Classes whose members are separate phonemes: blurry matching must not let
# b match g just because both are voiced stops.  Only a placeholder matches.
_DISTINCT_CLASSES = {"voiced_stop"}


def blurry_class(symbol: str) -> str:
    """Class label used for blurry matching: rhotics match each other, etc."""
    if symbol in _VOWEL_CLASSES:
        return _VOWEL_CLASSES[symbol]
    name = _CONSONANT_CLASSES.get(symbol)
    if not name or name in _DISTINCT_CLASSES:
        return symbol
    return name.upper()


def exact_match(reference: str, detected: str) -> bool:
    """True when both are the same sounds, ignoring marks normalize() drops.

    ç and x differ here, as do r and ʁ.
    """
    return normalize(reference) == normalize(detected)


def blurry_match(reference: str, detected: str) -> bool:
    """True when every sound matches or is a near miss of the same class.

    ç matches x, any rhotic matches any other, and neighbouring vowels such
    as e/ɛ match.  A placeholder in detected (D) matches its members.  Takes
    single sounds or whole transcriptions; sounds are compared in order, so
    transcriptions of different lengths never match.
    """
    expected, heard = normalize(reference), normalize(detected)
    return len(expected) == len(heard) and all(
        blurry_class(a) == blurry_class(b) or a in PLACEHOLDERS.get(b, ())
        for a, b in zip(expected, heard)
    )

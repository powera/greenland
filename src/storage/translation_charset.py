"""Which characters a translation may contain, by language.

Two jobs, kept apart on purpose:

* :func:`clean_translation_text` repairs what has only one right answer --
  invisible characters, non-breaking spaces, decomposed accents.  Every write of
  a ``LemmaTranslation`` goes through it (a validator on the model).
* :func:`find_character_problems` reports what needs a person: a letter from
  another script, brackets, a model's notes saved as the word.  Nothing here is
  rejected on write, because each rule has legitimate exceptions (T恤, São Paulo)
  and an import must not fail on one row.

The full list is ``bebras.py --check-integrity --check translation-characters``.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Dict, FrozenSet, List, Optional

#: Characters that are never visible and never meaningful in a translation:
#: soft hyphen, zero-width space, word joiner, byte-order mark, bidi marks.
_INVISIBLE = re.compile("[­​⁠﻿‎‏‪-‮⁦-⁩]")

#: Zero-width (non-)joiners shape Indic and Arabic-script words, so they are
#: only noise when neither neighbour is a letter of such a script.
_JOINERS = "‌‍"
_JOINER_SCRIPTS = frozenset(
    {
        "ARABIC",
        "BENGALI",
        "DEVANAGARI",
        "GURMUKHI",
        "KANNADA",
        "MALAYALAM",
        "SINHALA",
        "TAMIL",
        "TELUGU",
    }
)

_ODD_SPACES = re.compile("[   \t\r\n]")

#: Scripts by language, as the first word of the Unicode character name.
#: A language missing here is written in Latin script.
LANGUAGE_SCRIPTS: Dict[str, FrozenSet[str]] = {
    "am": frozenset({"ETHIOPIC"}),
    "ar-classical": frozenset({"ARABIC"}),
    "bg": frozenset({"CYRILLIC"}),
    "bn": frozenset({"BENGALI"}),
    "el": frozenset({"GREEK"}),
    "fa": frozenset({"ARABIC"}),
    "grc": frozenset({"GREEK"}),
    "hi": frozenset({"DEVANAGARI"}),
    "hy": frozenset({"ARMENIAN"}),
    "ja": frozenset({"CJK", "HIRAGANA", "KATAKANA", "KATAKANA-HIRAGANA", "IDEOGRAPHIC"}),
    "ka": frozenset({"GEORGIAN"}),
    "km": frozenset({"KHMER"}),
    "kn": frozenset({"KANNADA"}),
    "ko": frozenset({"HANGUL"}),
    "lo": frozenset({"LAO"}),
    "mk": frozenset({"CYRILLIC"}),
    "ml": frozenset({"MALAYALAM"}),
    "my": frozenset({"MYANMAR"}),
    "pa": frozenset({"GURMUKHI"}),
    "ps": frozenset({"ARABIC"}),
    "sa": frozenset({"DEVANAGARI"}),
    "si": frozenset({"SINHALA"}),
    "sr": frozenset({"CYRILLIC"}),
    "ta": frozenset({"TAMIL"}),
    "te": frozenset({"TELUGU"}),
    "th": frozenset({"THAI"}),
    "uk": frozenset({"CYRILLIC"}),
    "zh": frozenset({"CJK", "IDEOGRAPHIC"}),
    "zh-tw": frozenset({"CJK", "IDEOGRAPHIC"}),
}
_LATIN = frozenset({"LATIN"})

#: Languages that write Latin letters inside ordinary words (T恤, U盘).
_MIXES_LATIN = frozenset({"ja", "ko", "zh", "zh-tw"})

#: Accented letters each Latin-script language uses in ordinary words, beyond
#: a-z.  A language missing here gets the script check only.
_ACCENTED_LETTERS: Dict[str, str] = {
    "bs": "čćđšž",
    "de": "äöüßé",
    "es": "áéíñóúü",
    "es-419": "áéíñóúü",
    "fr": "àâäæçéèêëîïôöœùûüÿ",
    "it": "àèéìíîòóùú",
    "lt": "ąčęėįšųūž",
    "ms": "é",
    "nl": "áàâäéèêëíïóôöúûü",
    "pl": "ąćęłńóśźż",
    "pt": "áâãàçéêíóôõúü",
    "pt-br": "áâãàçéêíóôõú",
    "ro": "ăâîșț",
    "sv": "åäöéàü",
    "sw": "",
    "tr": "çğıöşüâîû",
}

_MARKUP = re.compile(r"[()\[\]{}<>（）〔〕【】/／|_*=\;；]")
#: English asides a model left in its answer.  "note" alone is a French word, so
#: only the forms that introduce a remark count.
_MODEL_NOTE = re.compile(
    r"\bnote:|\(incorrect|\bwait\b|\b(placeholder|unclear|alternatively|lemma|should be"
    r"|less common|not appropriate|is infinitive)\b",
    re.IGNORECASE,
)
_QUESTION = re.compile("[?？]")


def _script(char: str) -> str:
    return unicodedata.name(char, "UNKNOWN").split(" ", 1)[0]


def _compose(text: str) -> str:
    """Apply NFC, leaving alone single letters that NFC would split.

    Unicode excludes some Indic letters from composition, so NFC turns the
    ordinary Bengali U+09DF into two characters.  Both spellings are correct;
    changing one would only make the text differ from every other copy of it.
    """
    parts: List[str] = []
    start = 0
    for index, char in enumerate(text):
        if len(unicodedata.normalize("NFC", char)) > 1:
            parts.append(unicodedata.normalize("NFC", text[start:index]))
            parts.append(char)
            start = index + 1
    parts.append(unicodedata.normalize("NFC", text[start:]))
    return "".join(parts)


def clean_translation_text(text: str) -> str:
    """Return *text* without invisible characters, odd spaces or split accents.

    Control characters other than whitespace are left in place: in practice they
    stand where a letter was lost, so removing one would hide a damaged word.
    """
    cleaned = _ODD_SPACES.sub(" ", _INVISIBLE.sub("", text))
    if any(joiner in cleaned for joiner in _JOINERS):
        kept: List[str] = []
        for index, char in enumerate(cleaned):
            if char in _JOINERS:
                neighbours = cleaned[max(index - 1, 0) : index] + cleaned[index + 1 : index + 2]
                if not any(_script(near) in _JOINER_SCRIPTS for near in neighbours):
                    continue
            kept.append(char)
        cleaned = "".join(kept)
    return _compose(re.sub(" {2,}", " ", cleaned).strip())


def find_character_problems(
    language_code: str, text: str, english: Optional[str] = None
) -> List[str]:
    """Return problem codes for *text*, most serious first; empty when clean.

    Punctuation that the *english* text also uses ("Where is the toilet?",
    "and/or") is not a problem.

    Codes:
        control_character: a non-printing control code; a letter was probably lost
        wrong_script: a letter from a script the language does not use, or a
            Latin word left in a translation that should not have one
        model_note: a note to the reader rather than a translation
        markup: brackets, slashes and similar
        unusual_letter: an accented letter the language does not normally use,
            outside a capitalized name
        needs_cleaning: :func:`clean_translation_text` would change it
    """
    problems: List[str] = []
    source = english or ""

    if any(unicodedata.category(char) == "Cc" and char not in "\t\r\n" for char in text):
        problems.append("control_character")

    if _has_wrong_script(language_code, text):
        problems.append("wrong_script")

    if (_MODEL_NOTE.search(text) and not _MODEL_NOTE.search(source)) or (
        _QUESTION.search(text) and "¿" not in text and not _QUESTION.search(source)
    ):
        problems.append("model_note")

    if any(match not in source for match in _MARKUP.findall(text)):
        problems.append("markup")

    if _has_unusual_letter(language_code, text, source):
        problems.append("unusual_letter")

    if clean_translation_text(text) != text:
        problems.append("needs_cleaning")
    return problems


def _has_wrong_script(language_code: str, text: str) -> bool:
    native = LANGUAGE_SCRIPTS.get(language_code, _LATIN)
    if language_code in _MIXES_LATIN:
        native = native | {"GREEK"}  # β射线
    if any(char.isalpha() and _script(char) not in native | _LATIN | {"MODIFIER"} for char in text):
        return True
    if native is _LATIN:
        return False
    for word in re.findall(r"[^\W\d_]+", text):
        latin = "".join(char for char in word if _script(char) == "LATIN")
        if not latin:
            continue
        # Capitals are abbreviations and product names (DVD, U盘, LaTeX).
        if language_code in _MIXES_LATIN:
            if len(latin) > 1 and latin.islower():
                return True
        elif latin != latin.upper():
            return True
    return False


def _has_unusual_letter(language_code: str, text: str, english: str) -> bool:
    accented = _ACCENTED_LETTERS.get(language_code)
    if accented is None:
        return False
    for word in re.findall(r"[^\W\d_]+", text):
        # Names keep their own spelling: São Paulo, Bogotá.  German capitalizes
        # every noun, so there a capital says nothing.
        if word in english or (word[0].isupper() and language_code != "de"):
            continue
        if any(
            ord(char) > 127 and _script(char) == "LATIN" and char not in accented
            for char in word.lower()
        ):
            return True
    return False

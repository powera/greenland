"""What a translation must not look like, checked whenever one is saved.

:func:`validate_translation` is called by
:func:`storage.translation_helpers.set_translation` and raises
:class:`TranslationRejectedError` for a text that is probably not a usable
dictionary form: a noun with its article, a placeholder object, brackets, a
model's note, a letter from another script.

Every rule has legitimate exceptions, so a person who has looked at the text
can save it anyway (``allow_problems=True``).  Release imports and syncs write
rows directly and are not checked: they must reproduce the file they read.

``src/quality/rule_checks.py`` applies the same rules to what is already stored.
"""

import re
from typing import Dict, List, Optional

from storage.translation_charset import find_character_problems

_ARTICLES: Dict[str, str] = {
    "de": r"(der|die|das|ein|eine) ",
    "es": r"(el|la|los|las|un|una) ",
    "fr": r"((le|la|les|un|une) |l['’])",
    "it": r"((il|lo|la|i|gli|le|un|uno|una) |(l|un)['’])",
    "nl": r"(de|het|een) ",
    "pt": r"(o|a|os|as|um|uma) ",
    "sv": r"(en|ett) ",
}
_PLACEHOLDERS: Dict[str, str] = {
    "de": r"\b(jemand\w*|etwas|jdn|jdm|etw)\b",
    "es": r"\b(alguien|algo)\b",
    "fr": r"\b(quelqu['’]une?|quelque chose|qqn|qqch)\b",
    "it": r"\b(qualcun\w*|qualcosa)\b",
    "lt": r"\b(kažk\w+|(ką|kam|kuo|ko|kas) nors)\b",
    "nl": r"\b(iemand|iets)\b",
    "pt": r"\b(alguém|algo)\b",
    "sv": r"\b(någon|något|nån|nåt)\b",
    "zh": r"某人|某事|某物",
}
#: Storage dialects that follow another variety's rules above.
_SAME_RULES = {"es-419": "es", "pt-br": "pt"}

#: English words whose translation is properly an indefinite word.
_INDEFINITE_ENGLISH = re.compile(
    r"\b(some|any)(body|one|thing|what|where|time|times|how|way)?\b|\b(aught|slightly)\b"
)

#: "pardon" is "Wie bitte?" even though the English has no question mark.
_MAY_BE_QUESTIONS = ("interjection", "phrase")

#: The character problems worth refusing.  "unusual_letter" is not one: it is
#: mostly names (Kyōto), and "needs_cleaning" is repaired on write.
_REFUSED_CHARACTER_PROBLEMS: Dict[str, str] = {
    "control_character": "contains a control character, so a letter was probably lost",
    "wrong_script": "contains letters from another script or language",
    "model_note": "contains a note rather than a translation",
    "markup": "contains brackets, a slash or similar",
}


class TranslationRejectedError(ValueError):
    """A translation that fails :func:`find_translation_problems`."""


def _rule(rules: Dict[str, str], language_code: str) -> Optional[str]:
    return rules.get(_SAME_RULES.get(language_code, language_code))


def leading_article(
    language_code: str, text: str, english: str, pos_type: Optional[str]
) -> Optional[str]:
    """The article a noun was stored with ("der Flur"), or None.

    A name's own article does not count (Cairo is "El Cairo").  It is told
    apart by its capital: "der Montag" is reported although Monday has one.
    """
    pattern = _rule(_ARTICLES, language_code)
    if pattern is None or pos_type != "noun":
        return None
    match = re.match(pattern, text, re.IGNORECASE)
    if match is None or (english[:1].isupper() and text[0].isupper()):
        return None
    return match.group().strip()


def placeholder(language_code: str, text: str, english: str) -> Optional[str]:
    """The "someone" or "something" standing in for an object, or None.

    None too when the English word is itself indefinite ("anything").
    """
    pattern = _rule(_PLACEHOLDERS, language_code)
    if pattern is None or _INDEFINITE_ENGLISH.search(english.lower()):
        return None
    match = re.search(pattern, text, re.IGNORECASE)
    return match.group() if match else None


def character_problems(
    language_code: str, text: str, english: str, pos_type: Optional[str]
) -> List[str]:
    """:func:`find_character_problems`, allowing for words that are questions."""
    source = english + ("?" if pos_type in _MAY_BE_QUESTIONS else "")
    return find_character_problems(language_code, text, source)


def find_translation_problems(
    language_code: str, text: str, english: str, pos_type: Optional[str]
) -> List[str]:
    """Why *text* should not be stored, in words; empty when it may be."""
    if language_code == "en" or not text:
        return []
    problems = [
        _REFUSED_CHARACTER_PROBLEMS[code]
        for code in character_problems(language_code, text, english, pos_type)
        if code in _REFUSED_CHARACTER_PROBLEMS
    ]
    article = leading_article(language_code, text, english, pos_type)
    if article:
        problems.append(f"starts with the article {article!r}")
    stand_in = placeholder(language_code, text, english)
    if stand_in:
        problems.append(f"contains the placeholder {stand_in!r}")
    return problems


def validate_translation(
    language_code: str, text: str, english: str, pos_type: Optional[str]
) -> None:
    """Raise :class:`TranslationRejectedError` if *text* has a problem."""
    problems = find_translation_problems(language_code, text, english, pos_type)
    if problems:
        raise TranslationRejectedError(
            f"{language_code} translation {text!r} of {english!r} {'; '.join(problems)}"
        )

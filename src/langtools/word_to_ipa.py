"""Rule-based spelling-to-IPA conversion.

``word_to_ipa(language, text)`` dispatches to ``langtools.<lang>.ipa_rules``.
It is for languages whose spelling mostly determines the pronunciation, and it
makes no LLM calls.  English is absent on purpose: its spelling does not.  So
are German and Dutch, where vowel length, stress and final devoicing depend on
splitting compounds first, and Swedish, whose pitch accent is not written.

The transcriptions are broad (phonemic) and carry no slashes.  A rule set
returns ``None`` for text it cannot read, such as an acronym or a digit, and
names what the spelling leaves open in ``IpaResult.uncertain`` so that a caller
can send just those words to a better source.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from importlib import import_module
from typing import Callable, List, Optional, Tuple

from langtools.dialect_overrides import get_base_language

#: Languages with an ``ipa_rules`` module.  Dialects use their parent's module,
#: which receives the full code.
IPA_RULE_LANGUAGES = frozenset({"es", "fr", "it", "ko", "lt", "pt", "tr"})

# Two capitals together mean an acronym (USB) or a Roman numeral (XIX).
_ACRONYM = re.compile(r"[^\W\d_]*[A-ZÀ-ÖØ-Þ]{2}")


@dataclass(frozen=True)
class IpaResult:
    """A transcription, and what the spelling did not settle about it."""

    ipa: str
    uncertain: Tuple[str, ...] = ()


def ipa_rules_available(language: str) -> bool:
    """Whether *language* (or its parent, for a dialect) has spelling rules."""
    return get_base_language(language) in IPA_RULE_LANGUAGES


def word_to_ipa(language: str, text: str) -> Optional[IpaResult]:
    """Transcribe *text*, a word or short phrase, from its spelling.

    Returns ``None`` when the rules cannot read the text.

    Raises:
        NotImplementedError: *language* has no spelling rules.
    """
    base_language = get_base_language(language)
    if base_language not in IPA_RULE_LANGUAGES:
        raise NotImplementedError(f"No spelling-to-IPA rules for {language!r}")
    normalized = unicodedata.normalize("NFC", text).strip().replace("’", "'")
    if not normalized or _ACRONYM.search(normalized):
        return None
    if base_language == "tr":
        # Turkish pairs İ with i and I with ı, which str.lower() does not know.
        normalized = normalized.replace("İ", "i").replace("I", "ı")
    rules = import_module(f"langtools.{base_language}.ipa_rules")
    result: Optional[IpaResult] = rules.text_to_ipa(normalized.lower(), language)
    return result


def join_words(
    words: List[str], convert: Callable[[str], Optional[IpaResult]]
) -> Optional[IpaResult]:
    """Transcribe each of *words* and join them with spaces; ``None`` if any fails."""
    parts: List[str] = []
    uncertain: List[str] = []
    for word in words:
        result = convert(word)
        if result is None:
            return None
        parts.append(result.ipa)
        uncertain.extend(reason for reason in result.uncertain if reason not in uncertain)
    if not parts:
        return None
    return IpaResult(" ".join(parts), tuple(uncertain))

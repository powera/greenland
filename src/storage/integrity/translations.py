"""Integrity check for the characters in lemma translations.

Repairs are staged in the caller-owned session; this module never commits.
"""

import logging
from collections import Counter
from typing import Any, Dict, List

from sqlalchemy.orm import Session

from storage.models.schema import Lemma, LemmaTranslation
from storage.translation_charset import clean_translation_text, find_character_problems

logger = logging.getLogger(__name__)

#: "pardon" is "Wie bitte?" even though the English has no question mark.
_MAY_BE_QUESTIONS = ("interjection", "phrase")


def check_translation_characters(session: Session, *, fix: bool = False) -> Dict[str, Any]:
    """Find translations with letters or symbols their language does not use.

    ``fix`` applies :func:`clean_translation_text` only.  Every other problem
    needs the word itself to be corrected.
    """
    try:
        issues: List[Dict[str, Any]] = []
        fixed_count = 0
        rows = (
            session.query(LemmaTranslation, Lemma)
            .join(Lemma, Lemma.id == LemmaTranslation.lemma_id)
            .filter(LemmaTranslation.translation.isnot(None))
            .order_by(LemmaTranslation.language_code, Lemma.guid)
        )
        for translation, lemma in rows:
            text = translation.translation
            english = lemma.lemma_text
            if lemma.pos_type in _MAY_BE_QUESTIONS:
                english += "?"
            problems = find_character_problems(translation.language_code, text, english)
            if not problems:
                continue
            issues.append(
                {
                    "guid": lemma.guid,
                    "lemma_id": lemma.id,
                    "lemma_text": lemma.lemma_text,
                    "difficulty_level": lemma.difficulty_level,
                    "language_code": translation.language_code,
                    "translation": text,
                    "problems": problems,
                }
            )
            if fix and "needs_cleaning" in problems:
                translation.translation = clean_translation_text(text)
                fixed_count += 1
        return {
            "issue_count": len(issues),
            "fixed_count": fixed_count,
            "by_problem": dict(Counter(code for issue in issues for code in issue["problems"])),
            "by_language": dict(Counter(issue["language_code"] for issue in issues)),
            "issues": issues,
        }
    except Exception as error:
        logger.error("Error checking translation characters: %s", error)
        return {
            "error": str(error),
            "issue_count": 0,
            "fixed_count": 0,
            "by_problem": {},
            "by_language": {},
            "issues": [],
        }

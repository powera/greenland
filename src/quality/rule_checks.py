#!/usr/bin/env python3
"""Rule checks over the word data: likely errors that need no reviewer to find.

Run these before a sharded review (``release_review.py``), so that reviewers do
not spend their time on what a pattern can catch.  No LLM is called and nothing
is written to the database.  Each hit is a place to look, not a proven error:
every rule has legitimate exceptions.

    GREENLAND_TEST_MODE=1 PYTHONPATH=src python src/quality/rule_checks.py
    GREENLAND_TEST_MODE=1 PYTHONPATH=src python src/quality/rule_checks.py \\
        --check leading_article --language de --max-level 499 --output /tmp/articles.tsv

Translations:

* ``leading_article`` -- a noun stored with its article ("der Flur").  Names
  that include one ("El Cairo") are not reported.
* ``placeholder`` -- "someone" or "something" standing in for an object
  ("jemanden mögen"), unless the English word is itself indefinite.
* ``translation_characters`` -- wrong script, brackets, model notes, unusual
  letters; the rules are in ``storage.translation_charset``.
* ``traditional_character`` -- a traditional character in a zh translation or fact.

Definitions:

* ``definition_pos`` -- worded for another part of speech: "score" the verb
  defined as "The total number of points".
* ``definition_model_text`` -- the model's remarks stored as the definition.

Grammar facts and forms:

* ``fact_characters`` -- the character rules, on facts that hold a word form.
* ``fact_conflict`` -- facts that contradict each other, such as an uncountable
  noun with a regular plural.
* ``form_mismatch`` -- a stored form that differs from what the rules build now,
  often left over from an earlier translation.
"""

import argparse
import csv
import logging
import re
import sys
from collections import Counter, defaultdict
from functools import lru_cache
from pathlib import Path
from typing import Callable, Dict, Iterator, List, NamedTuple, Optional, Sequence, Tuple

if str(Path(__file__).parent.parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).parent.parent))

from opencc import OpenCC
from sqlalchemy.orm import Session, selectinload

from quality.release_review import generated_and_mismatched
from storage.backend import DataSourceConfig, create_session
from storage.models.schema import Lemma
from storage.translation_charset import find_character_problems
from words.mechanical_forms import SUPPORTED

ENGLISH = "en"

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
_INDEFINITE_ENGLISH = re.compile(r"\b(some|any)(body|one|thing|what|where|time|times|how|way)?\b")

_DEFINITION_OPENINGS: Dict[str, str] = {
    "verb": r"(A|An|The) ",
    "adjective": r"(A|An|To) ",
    "noun": r"To [a-z]+ ",
}
_MODEL_TEXT = re.compile(
    r"specified field|^not a (valid |standard )?(term|word)\b|\bas an ai\b|language model"
    r"|(this|the given) (sub)?(category|type)\b.*\b(term|word)\b|\bnot applicable\b",
    re.IGNORECASE,
)

#: Facts whose value is a form of the word, so the character rules apply.
WORD_FACTS = frozenset(
    {
        "1s_future",
        "1s_past",
        "1s_present",
        "3s_past",
        "3s_present",
        "comparative",
        "feminine_form",
        "infinitive",
        "past",
        "past_participle",
        "plural",
        "superlative",
    }
)
#: Facts with a ``<fact>_status`` saying whether a form is stored.
STATUS_FACTS = ("plural", "comparative", "superlative", "feminine_form")

COLUMNS = ("check", "language", "guid", "level", "english", "pos", "field", "value", "detail")


class Hit(NamedTuple):
    """One place to look."""

    language: str
    field: str
    value: str
    detail: str


Check = Callable[[Session, Lemma], Iterator[Hit]]


def _translations(lemma: Lemma) -> Iterator[Tuple[str, str]]:
    for row in lemma.translations:
        if row.translation:
            yield row.language_code, row.translation


def _facts(lemma: Lemma) -> Dict[str, Dict[str, str]]:
    by_language: Dict[str, Dict[str, str]] = defaultdict(dict)
    for fact in lemma.grammar_facts:
        by_language[fact.language_code][fact.fact_type] = fact.fact_value or ""
    return by_language


def _rule(rules: Dict[str, str], language: str) -> Optional[str]:
    return rules.get(_SAME_RULES.get(language, language))


def check_leading_article(session: Session, lemma: Lemma) -> Iterator[Hit]:
    if lemma.pos_type != "noun":
        return
    named = lemma.lemma_text[:1].isupper()
    for language, text in _translations(lemma):
        pattern = _rule(_ARTICLES, language)
        match = re.match(pattern, text, re.IGNORECASE) if pattern else None
        # A name's own article is capitalized (El Cairo); "der Montag" is not a name's.
        if match and not (named and text[0].isupper()):
            yield Hit(language, "translation", text, f"starts with {match.group().strip()!r}")


def check_placeholder(session: Session, lemma: Lemma) -> Iterator[Hit]:
    if _INDEFINITE_ENGLISH.search(lemma.lemma_text.lower()):
        return
    for language, text in _translations(lemma):
        pattern = _rule(_PLACEHOLDERS, language)
        match = re.search(pattern, text, re.IGNORECASE) if pattern else None
        if match:
            yield Hit(language, "translation", text, f"contains {match.group()!r}")


def check_translation_characters(session: Session, lemma: Lemma) -> Iterator[Hit]:
    # "pardon" is "Wie bitte?" even though the English has no question mark.
    english = lemma.lemma_text + ("?" if lemma.pos_type == "interjection" else "")
    for language, text in _translations(lemma):
        problems = find_character_problems(language, text, english)
        if problems:
            yield Hit(language, "translation", text, ", ".join(problems))


@lru_cache(maxsize=1)
def _to_simplified() -> OpenCC:
    return OpenCC("t2s")


def check_traditional_character(session: Session, lemma: Lemma) -> Iterator[Hit]:
    stored = [("translation", text) for code, text in _translations(lemma) if code == "zh"]
    stored.extend(_facts(lemma).get("zh", {}).items())
    for field, text in stored:
        simplified = _to_simplified().convert(text)
        if simplified != text:
            yield Hit("zh", field, text, f"simplified: {simplified}")


def check_definition_pos(session: Session, lemma: Lemma) -> Iterator[Hit]:
    pattern = _DEFINITION_OPENINGS.get(lemma.pos_type)
    definition = lemma.definition_text or ""
    if pattern and re.match(pattern, definition):
        yield Hit(
            ENGLISH, "definition", definition, f"not worded as a definition of a {lemma.pos_type}"
        )


def check_definition_model_text(session: Session, lemma: Lemma) -> Iterator[Hit]:
    definition = lemma.definition_text or ""
    match = _MODEL_TEXT.search(definition)
    if match:
        yield Hit(ENGLISH, "definition", definition, f"contains {match.group()!r}")


def check_fact_characters(session: Session, lemma: Lemma) -> Iterator[Hit]:
    for language, facts in _facts(lemma).items():
        for fact_type in sorted(WORD_FACTS & facts.keys()):
            problems = find_character_problems(language, facts[fact_type], lemma.lemma_text)
            if problems:
                yield Hit(language, fact_type, facts[fact_type], ", ".join(problems))


def check_fact_conflict(session: Session, lemma: Lemma) -> Iterator[Hit]:
    for language, facts in _facts(lemma).items():
        for field in STATUS_FACTS:
            status, value = facts.get(f"{field}_status"), facts.get(field, "")
            if status == "override" and not value:
                yield Hit(language, field, "", "marked override, but no form is stored")
            elif status in ("regular", "not_applicable") and value:
                yield Hit(language, field, value, f"marked {status}, but a form is stored")
        number_type = facts.get("number_type")
        if number_type == "singulare_tantum" and facts.get("plural"):
            yield Hit(language, "plural", facts["plural"], "number_type is singulare_tantum")
        if number_type == "regular" and facts.get("countability") == "uncountable":
            yield Hit(language, "number_type", number_type, "countability is uncountable")


def check_form_mismatch(session: Session, lemma: Lemma) -> Iterator[Hit]:
    for language in SUPPORTED:
        _, mismatches = generated_and_mismatched(session, lemma, language)
        for row in mismatches:
            yield Hit(language, row["form"], row["stored"], f"rules build {row['rules']!r}")


CHECKS: Dict[str, Check] = {
    "leading_article": check_leading_article,
    "placeholder": check_placeholder,
    "translation_characters": check_translation_characters,
    "traditional_character": check_traditional_character,
    "definition_pos": check_definition_pos,
    "definition_model_text": check_definition_model_text,
    "fact_characters": check_fact_characters,
    "fact_conflict": check_fact_conflict,
    "form_mismatch": check_form_mismatch,
}


def run_checks(
    session: Session,
    checks: Sequence[str],
    *,
    languages: Sequence[str] = (),
    min_level: Optional[int] = None,
    max_level: Optional[int] = None,
) -> List[Dict[str, object]]:
    """Every hit, grouped by check and language, as rows of :data:`COLUMNS`."""
    query = session.query(Lemma).filter(Lemma.guid.isnot(None))
    if min_level is not None:
        query = query.filter(Lemma.difficulty_level >= min_level)
    if max_level is not None:
        query = query.filter(Lemma.difficulty_level <= max_level)
    lemmas = query.options(
        selectinload(Lemma.translations), selectinload(Lemma.grammar_facts)
    ).order_by(Lemma.guid)
    rows: List[Dict[str, object]] = []
    for lemma in lemmas:
        for name in checks:
            for hit in CHECKS[name](session, lemma):
                if languages and hit.language not in languages:
                    continue
                rows.append(
                    {
                        "check": name,
                        "language": hit.language,
                        "guid": lemma.guid,
                        "level": lemma.difficulty_level,
                        "english": lemma.lemma_text,
                        "pos": lemma.pos_type,
                        "field": hit.field,
                        "value": re.sub(r"\s+", " ", hit.value),
                        "detail": hit.detail,
                    }
                )
    rows.sort(key=lambda row: (checks.index(str(row["check"])), str(row["language"])))
    return rows


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument(
        "--check", action="append", choices=list(CHECKS), help="Repeatable (default: all)"
    )
    parser.add_argument("--language", action="append", default=[], help="Repeatable (default: all)")
    parser.add_argument("--min-level", type=int)
    parser.add_argument("--max-level", type=int)
    parser.add_argument("--output", type=Path, help="Write every hit to this TSV")
    args = parser.parse_args(argv)
    logging.getLogger().setLevel(logging.WARNING)

    checks = [name for name in CHECKS if not args.check or name in args.check]
    session = create_session(DataSourceConfig())
    try:
        rows = run_checks(
            session,
            checks,
            languages=args.language,
            min_level=args.min_level,
            max_level=args.max_level,
        )
    finally:
        session.rollback()
        session.close()

    for name in checks:
        counts = Counter(str(row["language"]) for row in rows if row["check"] == name)
        shown = ", ".join(f"{language} {count}" for language, count in counts.most_common())
        print(f"{counts.total():6d}  {name}" + (f"  ({shown})" if shown else ""))
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, COLUMNS, delimiter="\t")
            writer.writeheader()
            writer.writerows(rows)
        print(f"{len(rows)} hits written to {args.output}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

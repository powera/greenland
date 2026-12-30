#!/usr/bin/env python3
"""Apply reviewed data fixes from a TSV to the database.

Each row names one change and the value it expects to replace, so a row whose
data has moved on since the review is skipped rather than forced, and running a
file twice is harmless.  Only rows with ``apply`` = ``yes`` are used.

    # Show every change, then roll back (the default)
    GREENLAND_DISABLE_LLM=1 PYTHONPATH=src python src/scripts/apply_review_fixes.py FIXES.tsv

    # Back up the database once, apply every file given, and commit together
    GREENLAND_DISABLE_LLM=1 PYTHONPATH=src python src/scripts/apply_review_fixes.py FIXES.tsv --execute

Columns: apply, action, guid, language, field, old_value, new_value, and
english / note for the reader.  Actions:

* ``set_definition`` -- the English definition.
* ``set_level`` -- the difficulty level, as a number.
* ``set_translation`` -- also clears that language's grammar facts, forms and
  variants for the lemma, which described the old word.  Refill them with lape2
  and vilkas.
* ``respell_translation`` -- for the same word written properly ("der Flur" ->
  "Flur"): like ``set_translation``, but the facts and variants stay, and the
  forms are corrected.
* ``delete_translation`` -- for a wrong word with no agreed replacement: removes
  the translation with its facts, forms and variants, and records ``note`` so
  the next populate leaves it for another model or a person.
* ``set_fact`` -- ``field`` is the fact type; an empty ``old_value`` means there
  was no fact, an empty ``new_value`` deletes it.
* ``not_comparable`` -- drops the comparative and superlative and marks both
  ``not_applicable``.
* ``set_concept_fact`` -- a language-independent lemma fact (individuation, ...);
  empty values mean the same as for ``set_fact``.
* ``delete_variant`` -- ``field`` is the variant kind, ``old_value`` its key.
* ``delete_form`` -- ``field`` is the grammatical form, ``old_value`` its text.
* ``sync_forms`` -- make the stored forms match what the rules build now.

After a change that affects inflection the stored forms of that lemma and
language are corrected too, but only where it already had forms.
"""

import argparse
import csv
import logging
import sys
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set, Tuple

if str(Path(__file__).parent.parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy.orm import Session

from constants import MAX_DIFFICULTY_LEVEL, MIN_DIFFICULTY_LEVEL
from storage.backend import BackendType, DataSourceConfig, create_session
from storage.backup import create_backup
from storage.crud.derivative_form import delete_derivative_form
from storage.crud.grammar_fact import (
    add_grammar_fact,
    delete_grammar_fact,
    get_grammar_fact_value,
)
from storage.crud.lemma import get_lemma_by_guid, update_lemma
from storage.crud.lemma_fact import add_lemma_fact, delete_lemma_fact, get_lemma_fact_value
from storage.crud.operation_log import log_entity_operation, log_translation_change
from storage.crud.variant_form import delete_variant
from storage.models.grammar_fact import GrammarFact
from storage.models.schema import DerivativeForm, Lemma
from storage.models.variant_form import VariantForm
from storage.translation_helpers import get_translation, remove_translation, set_translation
from storage.translation_rules import TranslationRejectedError
from words.mechanical_forms import (
    build_for_lemma,
    generate_lemma_forms,
    resolve_grammatical_form,
)

SOURCE = "review_fixes"
NOT_APPLICABLE = "not_applicable"
REQUIRED_COLUMNS = {"apply", "action", "guid", "language", "field", "old_value", "new_value"}

APPLIED = "applied"
ALREADY = "already applied"
CHANGED = "skipped: data changed since the review"
MISSING = "skipped: lemma not found"
REJECTED = "skipped: value rejected"

# Translations go first: they clear the facts and forms later rows may set.
ACTION_ORDER = (
    "set_definition",
    "set_level",
    "set_translation",
    "respell_translation",
    "delete_translation",
    "set_fact",
    "not_comparable",
    "set_concept_fact",
    "delete_variant",
    "delete_form",
    "sync_forms",
)


def _log_fact(
    session: Session, lemma: Lemma, language: str, field: str, old: Optional[str], new: str
) -> None:
    log_entity_operation(
        session,
        source=SOURCE,
        operation_type="grammar_fact_update",
        entity_guid=lemma.guid,
        fact={"language_code": language, "fact_type": field, "old": old, "new": new or None},
        lemma_id=lemma.id,
    )


def _write_fact(session: Session, lemma: Lemma, language: str, field: str, new: str) -> None:
    old = get_grammar_fact_value(session, lemma.id, language, field)
    delete_grammar_fact(session, lemma.id, language, field)
    if new:
        add_grammar_fact(session, lemma.id, language, field, new, notes="review fix")
    _log_fact(session, lemma, language, field, old, new)


def _forms(session: Session, lemma: Lemma, language: str) -> List[DerivativeForm]:
    forms: List[DerivativeForm] = (
        session.query(DerivativeForm).filter_by(lemma_id=lemma.id, language_code=language).all()
    )
    return forms


def _clear_word_data(session: Session, lemma: Lemma, language: str) -> None:
    """Remove the facts, forms and variants of a word being replaced."""
    fact_types = [
        fact.fact_type
        for fact in session.query(GrammarFact).filter_by(lemma_id=lemma.id, language_code=language)
    ]
    for fact_type in fact_types:
        _write_fact(session, lemma, language, fact_type, "")
    for form in _forms(session, lemma, language):
        delete_derivative_form(session, form.id, source=SOURCE)
    variants = {
        (variant.variant_kind, variant.variant_key)
        for variant in session.query(VariantForm).filter_by(
            lemma_id=lemma.id, language_code=language
        )
    }
    for kind, key in variants:
        delete_variant(session, lemma, key, language, kind, source=SOURCE)


def _delete_translation(session: Session, lemma: Lemma, row: Dict[str, str]) -> str:
    language = row["language"]
    current = get_translation(session, lemma, language) or ""
    if not current:
        return ALREADY
    if current != row["old_value"]:
        return CHANGED
    remove_translation(
        session, lemma, language, f"review removed {current!r}: {row.get('note') or 'wrong'}"
    )
    log_translation_change(
        session=session,
        source=SOURCE,
        operation_type="translation",
        lemma_id=lemma.id,
        language_code=language,
        old_translation=current,
        new_translation=None,
    )
    _clear_word_data(session, lemma, language)
    return APPLIED


def _set_translation(session: Session, lemma: Lemma, row: Dict[str, str]) -> str:
    language, new = row["language"], row["new_value"]
    current = get_translation(session, lemma, language) or ""
    if current == new:
        return ALREADY
    if current != row["old_value"]:
        return CHANGED
    try:
        old, stored = set_translation(session, lemma, language, new)
    except TranslationRejectedError as error:
        print(f"  {error}")
        return REJECTED
    log_translation_change(
        session=session,
        source=SOURCE,
        operation_type="translation",
        lemma_id=lemma.id,
        language_code=language,
        old_translation=old,
        new_translation=stored,
    )
    if row["action"] == "respell_translation":
        return APPLIED
    _clear_word_data(session, lemma, language)
    return APPLIED


def _apply_row(session: Session, lemma: Lemma, row: Dict[str, str]) -> str:
    """Apply one row and return its outcome."""
    action, language, field = row["action"], row["language"], row["field"]
    old, new = row["old_value"], row["new_value"]

    if action in ("set_translation", "respell_translation"):
        return _set_translation(session, lemma, row)

    if action == "delete_translation":
        return _delete_translation(session, lemma, row)

    if action == "not_comparable":
        if all(
            get_grammar_fact_value(session, lemma.id, language, f"{degree}_status")
            == NOT_APPLICABLE
            and get_grammar_fact_value(session, lemma.id, language, degree) is None
            for degree in ("comparative", "superlative")
        ):
            return ALREADY
        for degree in ("comparative", "superlative"):
            _write_fact(session, lemma, language, degree, "")
            _write_fact(session, lemma, language, f"{degree}_status", NOT_APPLICABLE)
        return APPLIED

    if action == "delete_variant":
        deleted = delete_variant(session, lemma, old, language, field, source=SOURCE)
        return APPLIED if deleted else ALREADY

    if action == "delete_form":
        matches = [f for f in _forms(session, lemma, language) if f.grammatical_form == field]
        if not matches:
            return ALREADY
        if any(form.derivative_form_text != old for form in matches):
            return CHANGED
        for form in matches:
            delete_derivative_form(session, form.id, source=SOURCE)
        return APPLIED

    current: Optional[str]
    if action == "set_definition":
        current = lemma.definition_text
    elif action == "set_level":
        current = None if lemma.difficulty_level is None else str(lemma.difficulty_level)
    elif action == "set_concept_fact":
        current = get_lemma_fact_value(session, lemma.id, field)
    else:
        current = get_grammar_fact_value(session, lemma.id, language, field)
    if (current or "") == new:
        return ALREADY
    if (current or "") != old:
        return CHANGED

    if action == "set_definition":
        update_lemma(session, lemma.id, definition_text=new, source=SOURCE)
    elif action == "set_level":
        level = int(new)
        if not MIN_DIFFICULTY_LEVEL <= level <= MAX_DIFFICULTY_LEVEL:
            return REJECTED
        update_lemma(session, lemma.id, difficulty_level=level, source=SOURCE)
    elif action == "set_concept_fact":
        if not new:
            delete_lemma_fact(session, lemma.id, field)
        elif add_lemma_fact(session, lemma.id, field, new, notes="review fix") is None:
            return REJECTED
        _log_fact(session, lemma, "", field, current, new)
    else:
        _write_fact(session, lemma, language, field, new)
    return APPLIED


def sync_forms(session: Session, lemma: Lemma, language: str, *, strict: bool) -> List[str]:
    """Make stored forms agree with the rules; return what changed.

    ``strict`` also removes slots the rules do not build, and all but the base
    form when the rules decline the word.  Without it those are left alone.
    Rows that are not inflections (a stored synonym) are never touched.
    """
    stored = [form for form in _forms(session, lemma, language) if "/" in form.grammatical_form]
    if not stored:
        return []
    paradigm = build_for_lemma(session, lemma, language)
    changes: List[str] = []
    if not paradigm:
        if strict:
            for form in stored:
                if not form.is_base_form:
                    changes.append(f"-{form.grammatical_form}={form.derivative_form_text}")
                    delete_derivative_form(session, form.id, source=SOURCE)
        return changes

    expected: Dict[str, str] = {}
    for key, text in paradigm.items():
        slot = resolve_grammatical_form(language, lemma.pos_type.lower(), key)
        if slot and text and text.strip():
            expected[slot] = text.strip()
    for form in stored:
        slot, stored_text = form.grammatical_form, form.derivative_form_text.strip()
        if slot in expected and expected[slot] != stored_text:
            changes.append(f"{slot}: {stored_text} -> {expected[slot]}")
        elif slot not in expected and strict:
            changes.append(f"-{slot}={stored_text}")
        else:
            continue
        # Deleted and regenerated rather than edited, so the token link is right.
        delete_derivative_form(session, form.id, source=SOURCE)
    if changes:
        generate_lemma_forms(session, lemma, language)
    return changes


def read_rows(path: Path) -> List[Dict[str, str]]:
    """Read the approved rows, in the order they must be applied."""
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        missing = REQUIRED_COLUMNS - set(reader.fieldnames or ())
        if missing:
            raise ValueError(f"{path} lacks columns: {', '.join(sorted(missing))}")
        rows = [
            {key: value or "" for key, value in row.items() if key}
            for row in reader
            if (row["apply"] or "").strip().lower() == "yes"
        ]
    unknown = {row["action"] for row in rows} - set(ACTION_ORDER)
    if unknown:
        raise ValueError(f"Unknown actions: {', '.join(sorted(unknown))}")
    rows.sort(key=lambda row: ACTION_ORDER.index(row["action"]))
    return rows


def apply_rows(session: Session, rows: Sequence[Dict[str, str]]) -> Counter[str]:
    """Apply *rows* without committing.  Prints each change; returns outcomes."""
    outcomes: Counter[str] = Counter()
    to_sync: Dict[Tuple[str, str], bool] = {}
    translated: Set[Tuple[str, str]] = set()
    for row in rows:
        lemma = get_lemma_by_guid(session, row["guid"])
        if lemma is None:
            outcome = MISSING
        elif row["action"] == "sync_forms":
            to_sync[(row["guid"], row["language"])] = True
            continue
        else:
            outcome = _apply_row(session, lemma, row)
        outcomes[outcome] += 1
        word = lemma.lemma_text if lemma else "?"
        if outcome != ALREADY:
            print(
                f"[{outcome}] {row['guid']} {word} {row['language']} {row['action']} "
                f"{row['field']}: {row['old_value'][:60]!r} -> {row['new_value'][:60]!r}"
            )
        if outcome == APPLIED and row["action"] in (
            "respell_translation",
            "set_fact",
            "not_comparable",
        ):
            to_sync.setdefault((row["guid"], row["language"]), False)

    for (guid, language), strict in to_sync.items():
        synced = get_lemma_by_guid(session, guid)
        if synced is None:
            outcomes[MISSING] += 1
            continue
        changes = sync_forms(session, synced, language, strict=strict)
        if changes:
            outcomes["forms corrected (words)"] += 1
            outcomes["forms corrected (forms)"] += len(changes)
            shown = "; ".join(changes[:4]) + (" ..." if len(changes) > 4 else "")
            print(f"[forms] {guid} {synced.lemma_text} {language}: {shown}")
    return outcomes


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument(
        "tsv", type=Path, nargs="+", help="Reviewed fixes; several files share one backup"
    )
    parser.add_argument("--execute", action="store_true", help="Commit (default: roll back)")
    parser.add_argument("--db-path", help="SQLite database override")
    args = parser.parse_args(argv)
    logging.getLogger().setLevel(logging.WARNING)

    rows = [row for path in args.tsv for row in read_rows(path)]
    rows.sort(key=lambda row: ACTION_ORDER.index(row["action"]))
    config = (
        DataSourceConfig(backend_type=BackendType.SQLITE, sqlite_path=args.db_path)
        if args.db_path
        else DataSourceConfig()
    )
    if args.execute:
        if config.backend_type != BackendType.SQLITE:
            parser.error("--execute needs a SQLite database, which it backs up first")
        print("Backup:", create_backup(config, "review-fixes"))
    session = create_session(config)
    try:
        outcomes = apply_rows(session, rows)
        if args.execute:
            session.commit()
        else:
            session.rollback()
    except BaseException:
        session.rollback()
        raise
    finally:
        session.close()

    print(f"\n{len(rows)} approved rows")
    for outcome, count in outcomes.most_common():
        print(f"  {count:5d}  {outcome}")
    print("Committed." if args.execute else "Dry run: nothing was changed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

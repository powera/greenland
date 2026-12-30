"""Reviewed fixes are applied once, and only over the value that was reviewed."""

from collections.abc import Iterator
from typing import Dict

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from scripts.apply_review_fixes import ALREADY, APPLIED, CHANGED, REJECTED, apply_rows
from storage.crud.grammar_fact import add_grammar_fact, get_grammar_fact_value
from storage.crud.lemma_fact import add_lemma_fact, get_lemma_fact_value
from storage.crud.uncertain_llm_result import get_uncertain_llm_result
from storage.models.schema import Base, DerivativeForm, Lemma, LemmaTranslation
from storage.models.uncertain_llm_result import TOPIC_TRANSLATION
from storage.translation_helpers import get_translation


@pytest.fixture
def session() -> Iterator[Session]:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as open_session:
        teacher = Lemma(
            lemma_text="teacher", definition_text="old", pos_type="noun", guid="N36_014"
        )
        open_session.add(teacher)
        open_session.flush()
        open_session.add(
            LemmaTranslation(lemma_id=teacher.id, language_code="lt", translation="mokytojas")
        )
        add_grammar_fact(open_session, teacher.id, "lt", "grammatical_gender", "masculine")
        for slot, text, base in (
            ("noun/lt_nominative_singular", "mokytojas", True),
            ("noun/lt_vocative_singular", "mokytoje", False),
            ("synonym", "pedagogas", False),
        ):
            open_session.add(
                DerivativeForm(
                    lemma_id=teacher.id,
                    language_code="lt",
                    grammatical_form=slot,
                    derivative_form_text=text,
                    is_base_form=base,
                )
            )
        open_session.flush()
        yield open_session
    engine.dispose()


def _row(action: str, old: str = "", new: str = "", field: str = "") -> Dict[str, str]:
    return {
        "action": action,
        "guid": "N36_014",
        "language": "lt",
        "field": field,
        "old_value": old,
        "new_value": new,
    }


def test_respelling_keeps_the_facts(session: Session) -> None:
    teacher = session.query(Lemma).one()
    outcomes = apply_rows(session, [_row("respell_translation", "mokytojas", "Mokytojas")])
    assert outcomes[APPLIED] == 1
    assert get_translation(session, teacher, "lt") == "Mokytojas"
    assert get_grammar_fact_value(session, teacher.id, "lt", "grammatical_gender") == "masculine"


def test_deleting_a_translation_leaves_a_note(session: Session) -> None:
    teacher = session.query(Lemma).one()
    row = {**_row("delete_translation", "mokytojas"), "note": "try dėstytojas"}
    assert apply_rows(session, [row])[APPLIED] == 1
    assert get_translation(session, teacher, "lt") is None
    assert _stored(session) == {}
    assert get_grammar_fact_value(session, teacher.id, "lt", "grammatical_gender") is None
    noted = get_uncertain_llm_result(session, TOPIC_TRANSLATION, "lt", lemma_id=teacher.id)
    assert noted is not None and "try dėstytojas" in (noted.note or "")
    assert apply_rows(session, [row]) == {ALREADY: 1}


def test_refused_translation_is_skipped(session: Session) -> None:
    outcomes = apply_rows(session, [_row("set_translation", "mokytojas", "mokytojas/a")])
    assert outcomes == {REJECTED: 1}


def _stored(session: Session) -> Dict[str, str]:
    return {
        form.grammatical_form: form.derivative_form_text for form in session.query(DerivativeForm)
    }


def test_definition_applies_once_and_not_over_other_text(session: Session) -> None:
    row = _row("set_definition", "old", "new")
    assert apply_rows(session, [row])[APPLIED] == 1
    assert apply_rows(session, [row])[ALREADY] == 1
    assert apply_rows(session, [_row("set_definition", "old", "newer")])[CHANGED] == 1


def test_level_change(session: Session) -> None:
    lemma = session.query(Lemma).one()
    lemma.difficulty_level = 19
    assert apply_rows(session, [_row("set_level", "19", "105")])[APPLIED] == 1
    assert lemma.difficulty_level == 105
    assert apply_rows(session, [_row("set_level", "105", "99999")])[REJECTED] == 1


def test_translation_clears_what_described_the_old_word(session: Session) -> None:
    lemma = session.query(Lemma).one()
    row = _row("set_translation", "mokytojas", "dėstytojas")
    assert apply_rows(session, [row])[APPLIED] == 1
    assert get_translation(session, lemma, "lt") == "dėstytojas"
    assert get_grammar_fact_value(session, lemma.id, "lt", "grammatical_gender") is None
    assert _stored(session) == {}


def test_sync_corrects_inflections_and_keeps_synonyms(session: Session) -> None:
    apply_rows(session, [_row("sync_forms")])
    stored = _stored(session)
    assert stored["noun/lt_vocative_singular"] == "mokytojau"
    assert stored["noun/lt_locative_singular"] == "mokytojuje"
    assert stored["synonym"] == "pedagogas"


def test_not_comparable_replaces_degrees_with_a_status(session: Session) -> None:
    lemma = session.query(Lemma).one()
    add_grammar_fact(session, lemma.id, "lt", "comparative", "x")
    assert apply_rows(session, [_row("not_comparable")])[APPLIED] == 1
    assert get_grammar_fact_value(session, lemma.id, "lt", "comparative") is None
    status = get_grammar_fact_value(session, lemma.id, "lt", "comparative_status")
    assert status == "not_applicable"


def test_empty_value_deletes_a_concept_fact(session: Session) -> None:
    lemma = session.query(Lemma).one()
    add_lemma_fact(session, lemma.id, "individuation", "collection")
    row = _row("set_concept_fact", "collection", "", "individuation")
    assert apply_rows(session, [row]) == {APPLIED: 1}
    assert get_lemma_fact_value(session, lemma.id, "individuation") is None
    assert apply_rows(session, [row]) == {ALREADY: 1}

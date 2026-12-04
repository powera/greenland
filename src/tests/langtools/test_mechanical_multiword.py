"""Multi-word English lemmas get no mechanical forms, of any part of speech.

The rules inflect the end of the string, which produced "send offs", "let
going" and "french fries's".  Head-aware rules are deferred, so the dispatcher
declines every multi-word lemma text instead.
"""

from __future__ import annotations

from typing import Iterator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

import storage.models  # noqa: F401 -- register every model before create_all
from langtools.mechanical_forms import (
    build_for_lemma_with_metadata,
    build_variant_paradigm,
    is_mechanically_safe_lemma_text,
)
from storage.crud.grammar_fact import add_grammar_fact
from storage.models.schema import Base, DerivativeForm, Lemma
from storage.release.mechanical_filter import clear_cache, is_derivable


@pytest.fixture()
def session() -> Iterator[Session]:
    clear_cache()
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as active:
        yield active
    clear_cache()


def _lemma(session: Session, text: str, pos_type: str, **facts: str) -> Lemma:
    lemma = Lemma(lemma_text=text, definition_text=text, pos_type=pos_type, guid=None)
    session.add(lemma)
    session.flush()
    for fact_type, value in facts.items():
        add_grammar_fact(
            session,
            lemma_id=lemma.id,
            language_code="en",
            fact_type=fact_type,
            fact_value=value,
        )
    return lemma


@pytest.mark.parametrize(
    ("text", "safe"),
    [
        ("dog", True),
        ("Shanghai", True),
        ("mother-in-law", True),
        ("  dog  ", True),
        ("ice cream", False),
        ("give up", False),
        ("put up with", False),
        ("United States", False),
        ("", False),
        ("   ", False),
    ],
)
def test_lemma_text_guard(text: str, safe: bool) -> None:
    assert is_mechanically_safe_lemma_text(text) is safe


@pytest.mark.parametrize(
    ("text", "pos_type", "facts"),
    [
        ("send off", "verb", {"past": "sent off", "past_participle": "sent off"}),
        ("french fries", "noun", {"countability": "countable"}),
        ("ice cream", "noun", {"countability": "uncountable"}),
        ("well known", "adjective", {"gradability": "periphrastic"}),
        ("all right", "adverb", {"gradability": "non_gradable"}),
    ],
)
def test_multi_word_lemmas_get_no_forms(
    session: Session, text: str, pos_type: str, facts: dict[str, str]
) -> None:
    lemma = _lemma(session, text, pos_type, **facts)

    assert build_for_lemma_with_metadata(session, lemma, "en") == (None, {})


def test_single_word_lemmas_still_get_forms(session: Session) -> None:
    send = _lemma(session, "send", "verb", past="sent", past_participle="sent")
    dog = _lemma(session, "dog", "noun", countability="countable")

    send_forms, _ = build_for_lemma_with_metadata(session, send, "en")
    dog_forms, _ = build_for_lemma_with_metadata(session, dog, "en")

    assert send_forms is not None and send_forms["3s_present"] == "sends"
    assert dog_forms is not None and dog_forms["plural"] == "dogs"


def test_multi_word_lemma_variants_get_no_forms(session: Session) -> None:
    lemma = _lemma(session, "ice cream", "noun", countability="uncountable")

    assert build_variant_paradigm(session, lemma, "en", "icecream") is None


def test_existing_multi_word_forms_are_no_longer_derivable(session: Session) -> None:
    """The export keeps what the rules no longer regenerate.

    Forms generated before the guard ("send offs") are therefore written to
    the release on the next export unless they are removed from the database.
    """
    lemma = _lemma(session, "send off", "verb", past="sent off", past_participle="sent off")
    form = DerivativeForm(
        language_code="en",
        grammatical_form="verb/en_3s_present",
        derivative_form_text="send offs",
        is_base_form=False,
    )

    assert not is_derivable(session, lemma, form)

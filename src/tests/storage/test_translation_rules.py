"""A translation that is not a dictionary form is refused when it is saved."""

from collections.abc import Iterator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from storage.crud.uncertain_llm_result import get_uncertain_llm_result
from storage.models.schema import Base, Lemma, LemmaTranslation
from storage.models.uncertain_llm_result import REASON_REJECTED, TOPIC_TRANSLATION
from storage.translation_helpers import get_translation, set_translation
from storage.translation_rules import TranslationRejectedError, find_translation_problems
from words.lemma_creation import store_llm_translation


@pytest.fixture
def session() -> Iterator[Session]:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as open_session:
        yield open_session
    engine.dispose()


@pytest.fixture
def hall(session: Session) -> Lemma:
    lemma = Lemma(lemma_text="hall", definition_text="A passage.", pos_type="noun", guid="N47_110")
    session.add(lemma)
    session.flush()
    return lemma


@pytest.mark.parametrize(
    ("language", "text", "english", "pos_type"),
    [
        ("de", "der Flur", "hall", "noun"),
        ("it", "l'accensione", "lighting", "noun"),
        ("pt-br", "o corredor", "hall", "noun"),
        ("de", "der Montag", "Monday", "noun"),
        ("de", "jemanden betäuben", "drug", "verb"),
        ("zh", "给某人打电话", "ring", "verb"),
        ("lt", "tėvas/motina", "parent", "noun"),
        ("zh", "坑 excavation", "excavation", "noun"),
    ],
)
def test_refused(language: str, text: str, english: str, pos_type: str) -> None:
    assert find_translation_problems(language, text, english, pos_type)


@pytest.mark.parametrize(
    ("language", "text", "english", "pos_type"),
    [
        ("es", "El Cairo", "Cairo", "noun"),
        ("de", "jemand", "someone", "pronoun"),
        ("sv", "något", "slightly", "adverb"),
        ("de", "Wie bitte?", "pardon", "interjection"),
        ("de", "Kyōto", "Kyoto", "noun"),
        ("zh", "T恤", "T-shirt", "noun"),
        ("en", "he/she", "he", "pronoun"),
    ],
)
def test_allowed(language: str, text: str, english: str, pos_type: str) -> None:
    assert not find_translation_problems(language, text, english, pos_type)


def test_set_translation_raises_and_writes_nothing(session: Session, hall: Lemma) -> None:
    set_translation(session, hall, "de", "Flur")
    with pytest.raises(TranslationRejectedError, match="article 'der'"):
        set_translation(session, hall, "de", "der Flur")
    session.expire_all()
    assert get_translation(session, hall, "de") == "Flur"


def test_a_person_can_store_it_anyway(session: Session, hall: Lemma) -> None:
    set_translation(session, hall, "de", "der Flur", allow_problems=True)
    assert get_translation(session, hall, "de") == "der Flur"
    # Saving it again unchanged is not refused.
    set_translation(session, hall, "de", "der Flur")


def test_a_refused_model_answer_is_recorded_not_raised(session: Session, hall: Lemma) -> None:
    assert store_llm_translation(session, hall, "de", "der Flur", source="test") is None
    assert session.query(LemmaTranslation).filter_by(language_code="de").count() == 0
    row = get_uncertain_llm_result(session, TOPIC_TRANSLATION, "de", lemma_id=hall.id)
    assert row is not None and row.reason == REASON_REJECTED
    assert store_llm_translation(session, hall, "de", "Flur", source="test") == "Flur"
    assert not get_uncertain_llm_result(session, TOPIC_TRANSLATION, "de", lemma_id=hall.id)

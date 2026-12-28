"""Each rule reports the error it is for and leaves its known exceptions alone."""

from collections.abc import Iterator
from typing import Dict, List, Optional, Tuple

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from quality.rule_checks import run_checks
from storage.models.grammar_fact import GrammarFact
from storage.models.schema import Base, Lemma, LemmaTranslation


@pytest.fixture
def session() -> Iterator[Session]:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as open_session:
        yield open_session
    engine.dispose()


def _hits(
    session: Session,
    check: str,
    english: str,
    pos: str = "noun",
    translations: Optional[Dict[str, str]] = None,
    facts: Optional[Dict[Tuple[str, str], str]] = None,
    definition: str = "",
) -> List[Tuple[object, object]]:
    lemma = Lemma(
        lemma_text=english,
        definition_text=definition,
        pos_type=pos,
        guid="N01_001",
        difficulty_level=5,
    )
    session.add(lemma)
    session.flush()
    for language, text in (translations or {}).items():
        session.add(LemmaTranslation(lemma_id=lemma.id, language_code=language, translation=text))
    for (language, fact_type), value in (facts or {}).items():
        session.add(
            GrammarFact(
                lemma_id=lemma.id, language_code=language, fact_type=fact_type, fact_value=value
            )
        )
    session.flush()
    session.expire_all()
    return [(row["language"], row["field"]) for row in run_checks(session, [check])]


def test_leading_article(session: Session) -> None:
    translations = {"de": "der Flur", "it": "l'ingresso", "es-419": "el pasillo", "fr": "couloir"}
    hits = _hits(session, "leading_article", "hall", translations=translations)
    assert {language for language, _ in hits} == {"de", "it", "es-419"}


def test_article_belonging_to_a_name_is_allowed(session: Session) -> None:
    translations = {"es": "El Cairo", "fr": "Le Caire"}
    assert not _hits(session, "leading_article", "Cairo", translations=translations)


def test_placeholder(session: Session) -> None:
    translations = {"de": "für jemanden schwärmen", "zh": "喜欢某人", "fr": "aimer"}
    hits = _hits(session, "placeholder", "fancy", "verb", translations)
    assert {language for language, _ in hits} == {"de", "zh"}


@pytest.mark.parametrize("english", ["someone", "anything", "somewhat"])
def test_indefinite_word_is_not_a_placeholder(session: Session, english: str) -> None:
    translations = {"de": "etwas", "es": "alguien"}
    assert not _hits(session, "placeholder", english, "pronoun", translations)


def test_traditional_character(session: Session) -> None:
    hits = _hits(
        session,
        "traditional_character",
        "cow",
        translations={"zh": "牛", "zh-tw": "頭"},
        facts={("zh", "measure_words"): "頭"},
    )
    assert hits == [("zh", "measure_words")]


@pytest.mark.parametrize(
    ("pos", "definition", "reported"),
    [
        ("verb", "The total number of points in a game.", True),
        ("verb", "To gain a point in a game.", False),
        ("noun", "To take a small amount of something.", True),
        ("noun", "A small amount of something.", False),
        ("adjective", "A creamy-white color.", True),
    ],
)
def test_definition_pos(session: Session, pos: str, definition: str, reported: bool) -> None:
    assert bool(_hits(session, "definition_pos", "word", pos, definition=definition)) is reported


def test_definition_model_text(session: Session) -> None:
    definition = "Not a term in the specified field."
    assert _hits(session, "definition_model_text", "until", definition=definition)


def test_fact_characters(session: Session) -> None:
    facts = {("lt", "3s_present"): "lıja", ("lt", "3s_past"): "lijo"}
    assert _hits(session, "fact_characters", "rain", "verb", facts=facts) == [("lt", "3s_present")]


def test_fact_conflicts(session: Session) -> None:
    facts = {
        ("en", "number_type"): "regular",
        ("en", "countability"): "uncountable",
        ("de", "plural_status"): "override",
        ("fr", "number_type"): "singulare_tantum",
        ("fr", "plural"): "musiques",
        ("sv", "plural_status"): "override",
        ("sv", "plural"): "låtar",
    }
    hits = _hits(session, "fact_conflict", "music", facts=facts)
    assert set(hits) == {("en", "number_type"), ("de", "plural"), ("fr", "plural")}

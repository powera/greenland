"""Character cleaning and checks for lemma translations."""

from typing import List

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from storage.integrity.translations import check_translation_characters
from storage.models.schema import Base, Lemma, LemmaTranslation
from storage.translation_charset import clean_translation_text, find_character_problems
from storage.translation_helpers import get_translation, set_translation


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("irridu­cibile", "irriducibile"),
        ("laçet", "laçet"),
        ("a fi", "a fi"),
        ("​lauk​ti ", "laukti"),
        # Bengali yya is a normal letter although NFC would split it.
        ("হাও\u09dfা", "হাও\u09dfা"),
        # A joiner shapes Kannada but means nothing between Latin letters.
        ("ಕ್‌ಕ", "ಕ್‌ಕ"),
        ("lau‌kti", "laukti"),
        # A control code marks a lost letter, so it stays for the check to find.
        ("ab\x00c", "ab\x00c"),
    ],
)
def test_clean_translation_text(raw: str, expected: str) -> None:
    assert clean_translation_text(raw) == expected


@pytest.mark.parametrize(
    ("language", "text", "english", "expected"),
    [
        ("kn", "ಮರಣಕಾರक", "deadly", ["wrong_script"]),
        ("uk", "красa", "beauty", ["wrong_script"]),
        ("zh", "坑 excavation", "excavation", ["wrong_script"]),
        ("th", "исчезнуть", "vanish", ["wrong_script"]),
        ("hi", "रेत टीला (Incorrect)", "dune", ["wrong_script", "model_note", "markup"]),
        ("lt", "pralinksmına", "cheer", ["unusual_letter"]),
        ("nl", "kal(er)", "balder", ["markup"]),
        ("bn", "ঘটনা\x00", "event", ["control_character"]),
        ("lt", "lauk­ti", "wait", ["needs_cleaning"]),
        # Legitimate.
        ("zh", "T恤", "T-shirt", []),
        ("ko", "USB 플래시 드라이브", "flash drive", []),
        ("es", "São Paulo", "São Paulo", []),
        ("fr", "s’abstenir", "abstain", []),
        ("es", "¿Dónde está el baño?", "Where is the toilet?", []),
        ("lt", "ir/arba", "and/or", []),
        ("vi", "ngữ", "language", []),
        ("fr", "note de bas de page", "footnote", []),
        ("es", "¿en serio?", "seriously", []),
        ("es", "après-ski", "après-ski", []),
        ("zh", "β射线", "beta radiation", []),
    ],
)
def test_find_character_problems(
    language: str, text: str, english: str, expected: List[str]
) -> None:
    assert find_character_problems(language, text, english) == expected


def test_writes_are_cleaned_and_check_repairs_old_rows() -> None:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as session:
        lemma = Lemma(lemma_text="wait", definition_text="To stay", pos_type="verb", guid="V11_031")
        session.add(lemma)
        session.flush()

        assert set_translation(session, lemma, "lt", "lauk­ti") == (None, "laukti")
        assert get_translation(session, lemma, "lt") == "laukti"
        session.add(LemmaTranslation(lemma_id=lemma.id, language_code="uk", translation="красa"))
        session.flush()

        # A row stored before writes were cleaned.
        session.connection().exec_driver_sql(
            "UPDATE lemma_translations SET translation = ? WHERE language_code = 'lt'",
            ("lauk­ti",),
        )
        session.expire_all()

        report = check_translation_characters(session)
        assert report["by_problem"] == {"needs_cleaning": 1, "wrong_script": 1}
        assert report["fixed_count"] == 0

        assert check_translation_characters(session, fix=True)["fixed_count"] == 1
        session.flush()
        session.expire_all()
        assert get_translation(session, lemma, "lt") == "laukti"
        assert check_translation_characters(session)["by_problem"] == {"wrong_script": 1}
    engine.dispose()

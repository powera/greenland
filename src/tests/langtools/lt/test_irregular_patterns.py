"""Lithuanian word patterns the general tables get wrong on their own."""

from typing import Dict

import pytest

from langtools.lt.adjectives import decline_adjective
from langtools.lt.conjugation import conjugate
from langtools.lt.declension import decline_noun


@pytest.mark.parametrize(
    ("noun", "gender", "expected"),
    [
        (
            "mokytojas",
            "masculine",
            {
                "locative_singular": "mokytojuje",
                "vocative_singular": "mokytojau",
                "nominative_plural": "mokytojai",
            },
        ),
        ("virėjas", "masculine", {"locative_singular": "virėjuje"}),
        ("vėjas", "masculine", {"locative_singular": "vėjyje", "vocative_singular": "vėjau"}),
        ("kalavijas", "masculine", {"vocative_singular": "kalavijau"}),
        (
            "muziejus",
            "masculine",
            {
                "genitive_singular": "muziejaus",
                "nominative_plural": "muziejai",
                "dative_plural": "muziejams",
                "instrumental_plural": "muziejais",
            },
        ),
        ("sūnus", "masculine", {"nominative_plural": "sūnūs", "dative_plural": "sūnums"}),
        ("šaknis", "feminine", {"genitive_plural": "šaknų"}),
        ("pilis", "feminine", {"genitive_plural": "pilių"}),
        ("dėdė", "masculine", {"genitive_singular": "dėdės", "gender": "masculine"}),
        ("sausis", "masculine", {"genitive_singular": "sausio"}),
    ],
)
def test_noun_patterns(noun: str, gender: str, expected: Dict[str, str]) -> None:
    forms = decline_noun(noun, gender)
    assert forms is not None
    assert {key: forms[key] for key in expected} == expected


def test_divided_locative_is_left_out() -> None:
    forms = decline_noun("radijas", "masculine")
    assert forms is not None
    assert "locative_singular" not in forms


@pytest.mark.parametrize("noun", ["miegamasis", "mokymasis", "tikintysis", "tėvas/motina"])
def test_nouns_the_rules_decline(noun: str) -> None:
    assert decline_noun(noun, "masculine") is None


@pytest.mark.parametrize(
    ("adjective", "nominative", "dative", "accusative"),
    [
        ("tuščias", "tušti", "tuštiems", "tuščius"),
        ("plokščias", "plokšti", "plokštiems", "plokščius"),
        ("žalias", "žali", "žaliems", "žalius"),
    ],
)
def test_soft_adjective_plurals(
    adjective: str, nominative: str, dative: str, accusative: str
) -> None:
    forms = decline_adjective(adjective)
    assert forms is not None
    assert forms["nominative_plural_m"] == nominative
    assert forms["dative_plural_m"] == dative
    assert forms["accusative_plural_m"] == accusative


@pytest.mark.parametrize(
    ("parts", "third_person"),
    [
        (("būti", "yra", "buvo"), "bus"),
        (("žūti", "žūva", "žuvo"), "žus"),
        (("įsigyti", "įsigyja", "įsigijo"), "įsigis"),
        (("siūti", "siuva", "siuvo"), "siūs"),
        (("vytis", "vejasi", "vijosi"), "vysis"),
        (("daryti", "daro", "darė"), "darys"),
        (("dalyti", "dalija", "dalijo"), "dalys"),
    ],
)
def test_third_person_future(parts: tuple[str, str, str], third_person: str) -> None:
    forms = conjugate(*parts)
    assert forms is not None
    assert forms["3s_future"] == forms["3p_future"] == third_person


def test_impersonal_verb_has_only_third_person() -> None:
    forms = conjugate("reikėti", "reikia", "reikėjo")
    assert forms is not None
    assert forms["3s_future"] == "reikės"
    assert not any(key.startswith(("1", "2")) for key in forms)

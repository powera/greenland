"""Form errors the accuracy review of levels 100-199 found in the rules."""

from typing import Dict

import pytest

from langtools.es.conjugation import conjugate as conjugate_es
from langtools.es.inflection import build_adjective_forms as es_adjective
from langtools.es.inflection import _noun_plural
from langtools.fr.conjugation import conjugate as conjugate_fr
from langtools.fr.inflection import build_adjective_forms as fr_adjective
from langtools.lt.adjectives import decline_adjective
from langtools.lt.conjugation import conjugate as conjugate_lt
from langtools.lt.declension import decline_noun


def _check(forms: object, expected: Dict[str, str]) -> None:
    assert isinstance(forms, dict)
    assert {key: forms.get(key) for key in expected} == expected


@pytest.mark.parametrize(
    ("adjective", "nominative", "dative"),
    [
        ("pranašesnis", "pranašesni", "pranašesniems"),
        ("nedidelis", "nedideli", "nedideliems"),
        ("didelis", "dideli", "dideliems"),
        ("medinis", "mediniai", "mediniams"),
    ],
)
def test_lithuanian_is_adjective_plurals(adjective: str, nominative: str, dative: str) -> None:
    _check(
        decline_adjective(adjective),
        {"nominative_plural_m": nominative, "dative_plural_m": dative},
    )


def test_lithuanian_non_adjectives_are_declined() -> None:
    assert decline_adjective("amžiaus") is None
    assert decline_adjective("bedarbis") is None


@pytest.mark.parametrize(
    ("noun", "gender", "expected"),
    [
        ("pušis", "feminine", {"genitive_plural": "pušų"}),
        ("krūtis", "feminine", {"genitive_plural": "krūtų"}),
        ("pilis", "feminine", {"genitive_plural": "pilių", "dative_singular": "piliai"}),
        (
            "debesis",
            "masculine",
            {
                "genitive_singular": "debesies",
                "dative_singular": "debesiui",
                "nominative_plural": "debesys",
                "genitive_plural": "debesų",
                "gender": "masculine",
            },
        ),
        (
            "žvėris",
            "masculine",
            {
                "genitive_singular": "žvėries",
                "nominative_plural": "žvėrys",
                "genitive_plural": "žvėrių",
                "dative_plural": "žvėrims",
            },
        ),
        ("brolis", "masculine", {"genitive_singular": "brolio", "nominative_plural": "broliai"}),
        ("vagis", "masculine", {"genitive_singular": "vagies", "nominative_plural": "vagys"}),
        (
            "atvejis",
            "masculine",
            {
                "genitive_singular": "atvejo",
                "dative_singular": "atvejui",
                "nominative_plural": "atvejai",
                "genitive_plural": "atvejų",
            },
        ),
    ],
)
def test_lithuanian_i_stems(noun: str, gender: str, expected: Dict[str, str]) -> None:
    _check(decline_noun(noun, gender), expected)


def test_lithuanian_third_person_future() -> None:
    _check(conjugate_lt("užkliūti", "užkliūva", "užkliuvo"), {"3s_future": "užklius"})
    _check(conjugate_lt("siūti", "siuva", "siuvo"), {"3s_future": "siūs"})


@pytest.mark.parametrize(
    ("verb", "expected"),
    [
        ("célébrer", {"1s_present": "célèbre", "1p_present": "célébrons"}),
        ("sécher", {"3p_present": "sèchent", "3s_future": "séchera"}),
        ("régner", {"3s_present": "règne"}),
        ("préférer", {"3s_present": "préfère"}),
        ("rester", {"3s_present": "reste"}),
        ("créer", {"3s_present": "crée"}),
    ],
)
def test_french_acute_stems(verb: str, expected: Dict[str, str]) -> None:
    _check(conjugate_fr(verb), expected)


def test_french_seul_and_decongeler() -> None:
    _check(fr_adjective("seul"), {"singular_f": "seule", "plural_f": "seules"})
    _check(fr_adjective("nul"), {"singular_f": "nulle"})
    _check(conjugate_fr("décongeler"), {"3s_present": "décongèle"})


def test_spanish_monosyllabic_forms_have_no_accent() -> None:
    _check(
        conjugate_es("guiar"),
        {
            "1s_preterite": "guie",
            "3s_preterite": "guio",
            "2p_present": "guiais",
            "3s_present": "guía",
        },
    )
    _check(conjugate_es("enviar"), {"1s_preterite": "envié", "2p_present": "enviáis"})


def test_noun_modifiers_do_not_agree() -> None:
    assert set((es_adjective("relámpago") or {}).values()) == {"relámpago"}
    assert set((fr_adjective("aller") or {}).values()) == {"aller"}


@pytest.mark.parametrize(
    ("noun", "plural"),
    [("ciempiés", "ciempiés"), ("rey", "reyes"), ("whisky", None), ("autobús", "autobuses")],
)
def test_spanish_noun_plurals(noun: str, plural: object) -> None:
    assert _noun_plural(noun) == plural

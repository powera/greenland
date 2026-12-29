"""Tests for the rule-based spelling-to-IPA converters."""

from typing import Optional

import pytest

from langtools.fr.ipa_rules import FINAL_CONSONANT, VERB_ENT
from langtools.lt.ipa_rules import STRESS
from langtools.word_to_ipa import ipa_rules_available, word_to_ipa


def _ipa(language: str, text: str) -> Optional[str]:
    result = word_to_ipa(language, text)
    return result.ipa if result else None


@pytest.mark.parametrize(
    "word, expected",
    [
        ("hielo", "ˈʝelo"),
        ("cacahuete", "kakaˈwete"),
        ("guerra", "ˈɡera"),
        ("bilingüe", "biˈlinɡwe"),
        ("Uruguay", "uɾuˈɡwaj"),
        ("alrededor", "alredeˈdoɾ"),
        ("rápidamente", "rapidaˈmente"),
        ("construir", "konstɾuˈiɾ"),
        ("inmersión", "inmeɾˈsjon"),
        ("enviar", "emˈbjaɾ"),
        ("obvio", "ˈobbjo"),
        ("deshielo", "desˈʝelo"),
        ("México", "ˈmexiko"),
        ("sala de estar", "ˈsala de esˈtaɾ"),
    ],
)
def test_spanish(word: str, expected: str) -> None:
    assert _ipa("es", word) == expected


def test_spanish_varieties_differ_in_soft_c_and_z() -> None:
    assert _ipa("es", "piscina") == "pisˈθina"
    assert _ipa("es-419", "piscina") == "piˈsina"
    assert _ipa("es", "zapato") == "θaˈpato"
    # Mexican Spanish reads es-419 text, so it takes the same sounds.
    assert _ipa("es-mx", "zapato") == "saˈpato"


@pytest.mark.parametrize(
    "word, expected",
    [
        ("le", "lə"),
        ("les", "le"),
        ("eau", "o"),
        ("feuille", "fœj"),
        ("ville", "vil"),
        ("bonheur", "bɔnœʁ"),
        ("samedi", "samdi"),
        ("appartement", "apaʁtəmɑ̃"),
        ("oublier", "ublije"),
        ("patient", "pasjɑ̃"),
        ("bien", "bjɛ̃"),
        ("nation", "nasjɔ̃"),
        ("question", "kɛstjɔ̃"),
        ("respect", "ʁɛspɛ"),
        ("univers", "ynivɛʁ"),
        ("trop", "tʁo"),
        ("islam", "islam"),
        ("évidemment", "evidamɑ̃"),
        ("huile", "ɥil"),
        ("l'eau", "lo"),
        ("vingt-neuf", "vɛ̃t nœf"),
        ("quatre-vingt-deux", "katʁ vɛ̃ dø"),
    ],
)
def test_french(word: str, expected: str) -> None:
    assert _ipa("fr", word) == expected


def test_french_flags_endings_the_spelling_leaves_open() -> None:
    content = word_to_ipa("fr", "content")
    pivot = word_to_ipa("fr", "tricot")
    plain = word_to_ipa("fr", "maison")
    assert content is not None and VERB_ENT in content.uncertain
    assert pivot is not None and FINAL_CONSONANT in pivot.uncertain
    assert plain is not None and plain.uncertain == ()


@pytest.mark.parametrize(
    "word, expected",
    [
        ("obuolỹs", "oːbuəˈlʲiːs"),
        ("vãkaras", "ˈvaːkaras"),
        ("kàsti", "ˈkasʲtʲɪ"),
        ("var̃das", "ˈvardas"),
        ("laĩkas", "ˈlaikas"),
        ("saulė́", "sauˈlʲeː"),
    ],
)
def test_lithuanian_reads_accent_marks(word: str, expected: str) -> None:
    result = word_to_ipa("lt", word)
    assert result is not None
    assert result.ipa == expected
    assert result.uncertain == ()


def test_lithuanian_without_marks_reports_unknown_stress() -> None:
    result = word_to_ipa("lt", "obuolys")
    assert result is not None
    assert result.ipa == "oːbuəlʲiːs"
    assert result.uncertain == (STRESS,)


@pytest.mark.parametrize(
    "word, expected",
    [
        ("daug", "dauk"),  # final devoicing
        ("vežti", "vʲɛʃʲtʲɪ"),  # voicing follows the next consonant
        ("iššokti", "ɪʃoːktʲɪ"),  # doubled consonant said once
        ("penki", "pʲɛŋʲkʲɪ"),
        ("žalias", "ʒalʲɛs"),  # i only softens
        ("stadionas", "stadʲɪjɔnas"),  # loanword i + o
        ("paimti", "paɪmʲtʲɪ"),  # prefix vowel stays apart
    ],
)
def test_lithuanian_sounds(word: str, expected: str) -> None:
    assert _ipa("lt", word) == expected


@pytest.mark.parametrize("language", ["es", "fr", "lt"])
@pytest.mark.parametrize("text", ["USB", "4 x", "", "..."])
def test_unreadable_text_gives_none(language: str, text: str) -> None:
    assert word_to_ipa(language, text) is None


def test_languages_without_rules_are_refused() -> None:
    assert ipa_rules_available("es-419")
    assert not ipa_rules_available("en")
    with pytest.raises(NotImplementedError):
        word_to_ipa("en", "cat")

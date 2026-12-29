"""Tests for the rule-based spelling-to-IPA converters."""

from typing import Optional

import pytest

from langtools.it import ipa_rules as it_rules
from langtools.fr.ipa_rules import FINAL_CONSONANT, VERB_ENT
from langtools.ko.ipa_rules import TENSING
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


@pytest.mark.parametrize(
    "word, expected",
    [
        ("città", "tʃitˈta"),
        ("pizza", "ˈpittsa"),
        ("azzurro", "adˈdzurro"),
        ("famiglia", "faˈmiʎa"),
        ("scienza", "ˈʃɛntsa"),
        ("farmacia", "farmaˈtʃia"),
        ("storia", "ˈstɔrja"),
        ("telefono", "teˈlɛfono"),
        ("organizzazione", "orɡaniddzaˈtsjone"),
        ("trentadue", "trentaˈdue"),
    ],
)
def test_italian(word: str, expected: str) -> None:
    result = word_to_ipa("it", word)
    assert result is not None
    assert result.ipa == expected
    assert result.uncertain == ()


def test_italian_flags_open_vowel() -> None:
    result = word_to_ipa("it", "oggi")
    assert result is not None and it_rules.OPEN_VOWEL in result.uncertain


@pytest.mark.parametrize(
    "word, european, brazilian",
    [
        ("cidade", "siˈdadɨ", "siˈdadʒi"),
        ("escola", "ˈʃkɔlɐ", "esˈkɔlɐ"),
        ("azul", "ɐˈzul", "aˈzuw"),
        ("português", "puɾtuˈɡeʃ", "poɾtuˈɡes"),
        ("leite", "ˈlɐjtɨ", "ˈlejtʃi"),
        ("homem", "ˈomɐ̃j̃", "ˈomẽj̃"),
        ("igual", "iˈɡwal", "iˈɡwaw"),
        ("rainha", "ʁɐˈiɲɐ", "ʁaˈiɲɐ"),
        ("pão", "pɐ̃w̃", "pɐ̃w̃"),
    ],
)
def test_portuguese(word: str, european: str, brazilian: str) -> None:
    assert _ipa("pt", word) == european
    assert _ipa("pt-br", word) == brazilian


@pytest.mark.parametrize(
    "word, expected",
    [
        ("güzel", "ɡyˈzel"),
        ("dağ", "daː"),
        ("doğum", "doˈum"),
        ("İstanbul", "isˈtanbul"),
        ("Irak", "ɯˈɾak"),
        ("Almanya", "alˈmanja"),
    ],
)
def test_turkish(word: str, expected: str) -> None:
    assert _ipa("tr", word) == expected


@pytest.mark.parametrize(
    "word, said",
    [
        ("학교", "학꾜"),
        ("한국말", "한궁말"),
        ("같이", "가치"),
        ("좋다", "조타"),
        ("많이", "마니"),
        ("읽고", "일꼬"),
        ("신라", "실라"),
        ("없어", "업써"),
        ("독립", "동닙"),
        ("꽃이", "꼬치"),
        ("닫히다", "다치다"),
        ("맏형", "마텽"),
        ("앓는", "알른"),
    ],
)
def test_korean_sound_changes(word: str, said: str) -> None:
    """Each word reads the same as its Standard Pronunciation respelling."""
    assert _ipa("ko", word) == _ipa("ko", said)


def test_korean_symbols_and_tensing_flag() -> None:
    assert _ipa("ko", "한국말") == "hanɡuŋmal"
    assert _ipa("ko", "시계") == "ɕiɡe"
    result = word_to_ipa("ko", "갈등")
    assert result is not None and result.uncertain == (TENSING,)


@pytest.mark.parametrize("language", ["es", "fr", "it", "ko", "lt", "pt", "tr"])
@pytest.mark.parametrize("text", ["USB", "4 x", "", "..."])
def test_unreadable_text_gives_none(language: str, text: str) -> None:
    assert word_to_ipa(language, text) is None


def test_languages_without_rules_are_refused() -> None:
    assert ipa_rules_available("es-419")
    assert not ipa_rules_available("en")
    with pytest.raises(NotImplementedError):
        word_to_ipa("en", "cat")

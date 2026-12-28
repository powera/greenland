"""The French and Spanish conjugators decline irregular verbs they do not know."""

import pytest

from langtools.es.conjugation import conjugate as conjugate_es
from langtools.es.conjugation import conjugate_for_dialect
from langtools.fr.conjugation import conjugate as conjugate_fr


@pytest.mark.parametrize(
    "verb",
    [
        "rire",
        "sourire",
        "craindre",
        "suivre",
        "traduire",
        "décrire",
        "omettre",
        "mentir",
        "se repentir",
        "s’abstenir",
        "accueillir",
        "acquérir",
        "émouvoir",
        "fuir",
    ],
)
def test_french_declines_uncovered_irregulars(verb: str) -> None:
    assert conjugate_fr(verb) is None


@pytest.mark.parametrize(
    ("verb", "nous_present"),
    [
        ("finir", "finissons"),
        ("ralentir", "ralentissons"),
        ("assortir", "assortissons"),
        ("répartir", "répartissons"),
        ("guérir", "guérissons"),
        ("vieillir", "vieillissons"),
        ("enfouir", "enfouissons"),
        ("attendre", "attendons"),
        ("mordre", "mordons"),
        ("comprendre", "comprenons"),
        ("partir", "partons"),
    ],
)
def test_french_still_builds_regular_and_tabled_verbs(verb: str, nous_present: str) -> None:
    forms = conjugate_fr(verb)
    assert forms is not None
    assert forms["1p_present"] == nous_present


@pytest.mark.parametrize(
    "verb",
    [
        "conmover",
        "desconcertar",
        "cernirse",
        "henchirse",
        "describir",
        "descubrir",
        "devolver",
        "fotografiar",
        "reunir",
        "prohibir",
        "redormir",
    ],
)
def test_spanish_declines_uncovered_irregulars(verb: str) -> None:
    assert conjugate_es(verb) is None
    assert conjugate_for_dialect(verb, "es-419") is None


@pytest.mark.parametrize(
    ("verb", "yo_present"),
    [
        ("montar", "monto"),
        ("pretender", "pretendo"),
        ("presentar", "presento"),
        ("contar", "cuento"),
        ("obtener", "obtengo"),
        ("escribir", "escribo"),
        ("cubrir", "cubro"),
        ("resolver", "resuelvo"),
        ("enviar", "envío"),
        ("sonreír", "sonrío"),
    ],
)
def test_spanish_still_builds_regular_and_tabled_verbs(verb: str, yo_present: str) -> None:
    forms = conjugate_es(verb)
    assert forms is not None
    assert forms["1s_present"] == yo_present

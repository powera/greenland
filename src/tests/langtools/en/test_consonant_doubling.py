"""Final-consonant doubling in English -ed / -ing forms."""

import pytest

from langtools.en.utils import generate_present_participle, should_double_final_consonant


@pytest.mark.parametrize(
    "verb, participle",
    [
        # Stress on the last syllable.
        ("confer", "conferring"),
        ("deter", "deterring"),
        ("forbid", "forbidding"),
        # Compounds that double like their last element, and "format".
        ("format", "formatting"),
        ("input", "inputting"),
        ("offset", "offsetting"),
        ("output", "outputting"),
        ("overlap", "overlapping"),
    ],
)
def test_polysyllables_that_double(verb: str, participle: str) -> None:
    assert generate_present_participle(verb) == participle


@pytest.mark.parametrize("verb", ["remember", "visit", "sober", "label", "constrain"])
def test_polysyllables_that_do_not_double(verb: str) -> None:
    assert not should_double_final_consonant(verb)

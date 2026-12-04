"""Suffix-rule candidates for varle's derivational scan (words.derivations.candidates)."""

from __future__ import annotations

from typing import Set, Tuple

import pytest

from words.derivations.candidates import (
    SUFFIX_RULES,
    ZERO_DERIVATION_RULE,
    Candidate,
    candidate_words,
)


def _pairs(word: str, pos_type: str) -> Set[Tuple[str, str | None]]:
    return {(candidate.text, candidate.pos_type) for candidate in candidate_words(word, pos_type)}


@pytest.mark.parametrize(
    ("word", "pos_type", "expected"),
    [
        # Forward: base -> derived.
        ("speculate", "verb", ("speculation", "noun")),
        ("speculate", "verb", ("speculative", "adjective")),
        ("perpetrate", "verb", ("perpetrator", "noun")),
        ("erupt", "verb", ("eruption", "noun")),
        ("inspect", "verb", ("inspector", "noun")),
        ("transmit", "verb", ("transmission", "noun")),
        ("subscribe", "verb", ("subscription", "noun")),
        ("presume", "verb", ("presumption", "noun")),
        ("comply", "verb", ("compliance", "noun")),
        ("comply", "verb", ("compliant", "adjective")),
        ("adapt", "verb", ("adaptable", "adjective")),
        ("use", "verb", ("user", "noun")),
        ("use", "verb", ("usage", "noun")),
        ("use", "verb", ("usable", "adjective")),
        ("pathogen", "noun", ("pathogenic", "adjective")),
        ("microscope", "noun", ("microscopic", "adjective")),
        ("volcano", "noun", ("volcanic", "adjective")),
        ("biology", "noun", ("biological", "adjective")),
        ("dense", "adjective", ("density", "noun")),
        ("happy", "adjective", ("happiness", "noun")),
        ("quick", "adjective", ("quickly", "adverb")),
        ("happy", "adjective", ("happily", "adverb")),
        ("simple", "adjective", ("simply", "adverb")),
        ("basic", "adjective", ("basically", "adverb")),
        ("dark", "adjective", ("darken", "verb")),
        # Reverse: derived -> base.
        ("speculation", "noun", ("speculate", "verb")),
        ("speculation", "noun", ("speculative", "adjective")),
        ("perpetrator", "noun", ("perpetrate", "verb")),
        ("eruption", "noun", ("erupt", "verb")),
        ("pathogenic", "adjective", ("pathogen", "noun")),
        ("introspective", "adjective", ("introspection", "noun")),
        ("quickly", "adverb", ("quick", "adjective")),
        ("happily", "adverb", ("happy", "adjective")),
        ("density", "noun", ("dense", "adjective")),
        ("maturation", "noun", ("mature", "verb")),
    ],
)
def test_rule_proposes_relative(word: str, pos_type: str, expected: Tuple[str, str]) -> None:
    assert expected in _pairs(word, pos_type)


def test_zero_derivation_candidate_comes_first() -> None:
    candidates = candidate_words("suspect", "verb")

    assert candidates[0] == Candidate("suspect", None, ZERO_DERIVATION_RULE)


def test_input_is_normalized() -> None:
    assert ("quickly", "adverb") in _pairs("  Quick ", "adjective")


def test_short_stems_are_not_produced() -> None:
    # "rate" minus "ate" leaves "r": no "ration".
    assert "ration" not in {text for text, _ in _pairs("rate", "verb")}


def test_each_spelling_and_pos_appears_once() -> None:
    candidates = candidate_words("speculate", "verb")
    keys = [(candidate.text, candidate.pos_type) for candidate in candidates]

    assert len(keys) == len(set(keys))


def test_candidates_never_repeat_the_word_in_its_own_pos() -> None:
    for candidate in candidate_words("generate", "verb"):
        assert (candidate.text, candidate.pos_type) != ("generate", "verb")


def test_adjective_does_not_get_comparative_from_agent_rule() -> None:
    # The -er agent rule is verb-only, so "dense" must not propose "denser".
    assert "denser" not in {text for text, _ in _pairs("dense", "adjective")}


@pytest.mark.parametrize(
    ("word", "pos_type"),
    [
        ("according to", "preposition"),
        ("red herring", "noun"),
        ("x-ray", "noun"),
        ("they", "pronoun"),
        ("", "noun"),
    ],
)
def test_out_of_scope_words_get_no_candidates(word: str, pos_type: str) -> None:
    assert candidate_words(word, pos_type) == []


def test_rule_parts_of_speech_differ() -> None:
    # Varle covers only part-of-speech-changing derivation.
    for rule in SUFFIX_RULES:
        assert rule.source_pos != rule.target_pos, rule.label

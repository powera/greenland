"""Tests for reports.sentence_shape: the subject/verb check over candidate tags."""

import unittest
from typing import Dict, List, Set

from reports.sentence_shape import (
    FLAG_NO_SUBJECT,
    FLAG_NO_VERB,
    FLAG_VERB_UNKNOWN,
    TAG_ADJ,
    TAG_AUX,
    TAG_DET,
    TAG_NOUN,
    TAG_NUM,
    TAG_PREP,
    TAG_PRON_SUBJ,
    TAG_UNKNOWN,
    TAG_VERB_BASE,
    TAG_VERB_FINITE,
    TAG_VERB_NONFINITE,
    ShapeResult,
    check_shape,
    tokenize,
)

FINITE_BASE = {TAG_VERB_FINITE, TAG_VERB_BASE}

# A tiny lexicon standing in for the database-backed tagger.
LEXICON: Dict[str, Set[str]] = {
    "he": {TAG_PRON_SUBJ},
    "you": {TAG_PRON_SUBJ},
    "there": {TAG_PRON_SUBJ},
    "my": {TAG_DET},
    "the": {TAG_DET},
    "a": {TAG_DET},
    "to": {TAG_PREP},
    "is": {TAG_AUX},
    "do": {TAG_AUX, TAG_VERB_FINITE, TAG_VERB_BASE},
    "mans": {TAG_NOUN},  # "man" is only a noun lemma
    "boat": {TAG_NOUN, TAG_VERB_FINITE, TAG_VERB_BASE},
    "mom": {TAG_NOUN},
    "likes": {TAG_NOUN, TAG_VERB_FINITE},
    "like": FINITE_BASE,
    "eating": {TAG_VERB_NONFINITE},
    "cereal": {TAG_NOUN},
    "open": {TAG_ADJ, TAG_VERB_FINITE, TAG_VERB_BASE},
    "door": {TAG_NOUN},
    "tea": {TAG_NOUN},
    "cat": {TAG_NOUN},
    "study": FINITE_BASE,  # only a verb lemma
    "examined": {TAG_VERB_FINITE, TAG_VERB_NONFINITE},
    "results": {TAG_NOUN},
    "number": {TAG_NOUN, TAG_VERB_FINITE, TAG_VERB_BASE},
    "7": {TAG_NUM},
    "lucky": {TAG_ADJ},
    "placenta": {TAG_NOUN},
    "supplies": {TAG_NOUN},  # "supply" is only a noun lemma
    "oxygen": {TAG_NOUN},
    "fetus": {TAG_NOUN},
    "receiving": {TAG_VERB_NONFINITE},
    "award": {TAG_NOUN},
    "was": {TAG_AUX},
    "honour": {TAG_NOUN},
}


def check(text: str) -> ShapeResult:
    tokens = tokenize(text)
    tags: List[Set[str]] = [LEXICON.get(token.lower(), {TAG_UNKNOWN}) for token in tokens]
    return check_shape(text, tokens, tags)


class TestTokenize(unittest.TestCase):
    def test_keeps_contractions_and_accents(self) -> None:
        self.assertEqual(tokenize("I don't like the café."), ["I", "don't", "like", "the", "café"])

    def test_drops_punctuation(self) -> None:
        self.assertEqual(tokenize("“Red” is red!"), ["Red", "is", "red"])


class TestCheckShape(unittest.TestCase):
    def test_noun_only_verb_is_flagged(self) -> None:
        result = check("He mans the boat.")
        self.assertEqual(result.flags, [FLAG_NO_VERB])
        self.assertIn("verb? mans", result.suspects)

    def test_one_verb_suspect_per_noun_run(self) -> None:
        # "supplies" is only a noun here; "oxygen" after it is not a suspect.
        result = check("The placenta supplies oxygen to the fetus.")
        self.assertEqual(result.flags, [FLAG_NO_VERB])
        self.assertEqual(result.suspects, ["verb? supplies"])

    def test_word_after_article_is_not_the_verb(self) -> None:
        # "boat" can be a verb, but not right after "the".
        self.assertTrue(check("He mans the boat.").flagged)

    def test_ordinary_sentence_passes(self) -> None:
        result = check("My mom likes eating cereal.")
        self.assertFalse(result.flagged)
        self.assertEqual(result.reading, "declarative")
        self.assertEqual(result.tokens[result.verb_index or 0], "likes")

    def test_fragment_with_participle_only_is_flagged(self) -> None:
        self.assertEqual(check("Eating cereal.").flags, [FLAG_NO_VERB])

    def test_imperative_needs_no_subject(self) -> None:
        result = check("Open the door.")
        self.assertFalse(result.flagged)
        self.assertEqual(result.reading, "imperative")

    def test_question_with_leading_auxiliary(self) -> None:
        self.assertFalse(check("Do you like tea?").flagged)

    def test_existential_there(self) -> None:
        self.assertFalse(check("There is a cat.").flagged)

    def test_auxiliary_after_number(self) -> None:
        # A plain verb right after "7" would be inside the noun phrase; "is" is not.
        result = check("The number 7 is lucky.")
        self.assertFalse(result.flagged)
        self.assertEqual(result.tokens[result.verb_index or 0], "is")

    def test_opening_gerund_is_a_subject(self) -> None:
        self.assertFalse(check("Receiving the award was an honour.").flagged)

    def test_verb_only_noun_is_flagged_as_no_subject(self) -> None:
        result = check("The study examined the results.")
        self.assertEqual(result.flags, [FLAG_NO_SUBJECT])
        self.assertIn("noun? study", result.suspects)

    def test_unknown_subject_is_tolerated(self) -> None:
        self.assertFalse(check("The clinician examined the results.").flagged)

    def test_unknown_verb_is_its_own_flag(self) -> None:
        result = check("He manned the boat.")
        self.assertEqual(result.flags, [FLAG_VERB_UNKNOWN])
        self.assertEqual(result.suspects, ["verb? manned"])


if __name__ == "__main__":
    unittest.main()

"""English paradigms built by rule, for langtools.mechanical_forms.

The word is the lemma text.  The builders read countability, number_type,
gradability, the irregular plural/comparative/superlative, and the verb
principal parts (past, past_participle) from the lemma's grammar facts.
"""

import weakref
from typing import Any, Callable, Dict, Optional, Set, Tuple

from sqlalchemy.orm import Session

from langtools.en.conjugation import expand_verb_forms
from langtools.en.inflection import (
    build_adjective_forms,
    build_adverb_forms,
    build_noun_forms,
    build_possessive_forms,
)
from langtools.mechanical_forms import Paradigm, read_facts

POS_TYPES: Tuple[str, ...] = ("noun", "adjective", "adverb", "verb")

USES_LEMMA_TEXT = True

BASE_FORM_KEYS: Dict[str, str] = {
    "noun": "singular",
    "adjective": "positive",
    "adverb": "positive",
    "verb": "infinitive",
}

# Builder output key -> GrammaticalForm value, per POS. Keys absent from a
# builder's result (a non-gradable adverb has no comparative) are simply not
# written; that is a correct paradigm, not a gap.
FORM_KEYS: Dict[str, Dict[str, str]] = {
    "noun": {
        "singular": "noun/en_singular",
        "plural": "noun/en_plural",
        "possessive_singular": "noun/en_possessive_singular",
        "possessive_plural": "noun/en_possessive_plural",
    },
    "adjective": {
        "positive": "adjective/en_positive",
        "comparative": "adjective/en_comparative",
        "superlative": "adjective/en_superlative",
    },
    "adverb": {
        "positive": "adverb/en_positive",
        "comparative": "adverb/en_comparative",
        "superlative": "adverb/en_superlative",
    },
    "verb": {
        "infinitive": "verb/en_infinitive",
        "past": "verb/en_3s_past",
        "past_participle": "verb/en_past_participle",
        "present_participle": "verb/en_present_participle",
        "3s_present": "verb/en_3s_present",
    },
}


def _stored_plural(session: Session, lemma: Any) -> Optional[str]:
    """The lemma's stored ``noun/en_plural`` text, if it has one."""
    # Imported lazily, like read_facts: langtools does not load storage models
    # at import time.
    from storage.models.schema import DerivativeForm
    from langtools.mechanical_inputs import current_inputs

    snapshot = current_inputs(session)
    if snapshot is not None:
        return snapshot.forms.get((lemma.id, "en"), {}).get("noun/en_plural")

    row = (
        session.query(DerivativeForm.derivative_form_text)
        .filter(
            DerivativeForm.lemma_id == lemma.id,
            DerivativeForm.language_code == "en",
            DerivativeForm.grammatical_form == "noun/en_plural",
        )
        .first()
    )
    return row[0] if row else None


# Session -> its known-word set.  Weak keys, so a closed session's set goes
# with it; a dict on the session itself would not work for JSONLSession.
_KNOWN_WORDS: "weakref.WeakKeyDictionary[Any, Set[str]]" = weakref.WeakKeyDictionary()


def known_english_words(session: Session) -> Callable[[str], bool]:
    """A lookup over every English word the database holds, lowercased.

    Lemma texts plus English inflections and variants, so a stem may match in
    any form: "bats" in "batsman" is a stored plural of "bat".  This is the
    dictionary for :func:`langtools.en.utils.man_compound_plural`.  Built once
    per session: a full forms pass asks for it once per lemma.  Words added
    later in the same session are not seen, which only costs a "-man"
    compound its rule-based plural.
    """
    from storage.models.schema import DerivativeForm, Lemma
    from storage.models.variant_form import VariantForm

    words = _KNOWN_WORDS.get(session)
    if words is None:
        words = set()
        for (text,) in session.query(Lemma.lemma_text):
            words.add(text.lower())
        for (text,) in session.query(DerivativeForm.derivative_form_text).filter(
            DerivativeForm.language_code == "en"
        ):
            words.add(text.lower())
        for (text,) in session.query(VariantForm.variant_form_text).filter(
            VariantForm.language_code == "en"
        ):
            words.add(text.lower())
        _KNOWN_WORDS[session] = words
    known: Set[str] = words
    return lambda word: word.lower() in known


def build_paradigm(
    session: Session, lemma: Any, pos_type: str, language_code: str, word: str
) -> Paradigm:
    """Build the English paradigm of *word* (the lemma text)."""
    if pos_type == "noun":
        countability, number_type, irregular_plural = read_facts(
            session, lemma.id, "en", "countability", "number_type", "plural"
        )
        forms = build_noun_forms(
            word,
            countability,
            number_type,
            irregular_plural,
            is_known_word=known_english_words(session),
        )
        # The plural the database already holds wins over the rule's: it may be
        # one the rules declined ("cactus"), and the possessive must agree
        # with the plural actually stored.  Not when the rules answered and
        # gave no plural (an uncountable noun): a stored "happinesses" is then
        # a leftover from before the fact, and letting it win would make it
        # look derivable, so the release export would withhold it rather
        # than show it.
        rule_says_no_plural = forms is not None and "plural" not in forms
        stored = None if rule_says_no_plural else _stored_plural(session, lemma)
        plural = stored or (forms or {}).get("plural")
        possessives = build_possessive_forms(
            word, plural, plurale_tantum=number_type == "plurale_tantum"
        )
        if forms is None and possessives is None:
            return None, {}
        return {**(forms or {}), **(possessives or {})}, {}

    if pos_type in ("adjective", "adverb"):
        gradability, comparative, superlative = read_facts(
            session, lemma.id, "en", "gradability", "comparative", "superlative"
        )
        builder: Callable[..., Optional[Dict[str, str]]] = (
            build_adjective_forms if pos_type == "adjective" else build_adverb_forms
        )
        return builder(word, gradability, comparative, superlative), {}

    if pos_type == "verb":
        past, past_participle = read_facts(session, lemma.id, "en", "past", "past_participle")
        # expand_verb_forms always returns a table; an irregular verb with no
        # stored past would get a wrong regular one, so require the facts.
        if not past or not past_participle:
            return None, {}
        paradigm = expand_verb_forms(
            {"infinitive": word, "past": past, "past_participle": past_participle}
        )
        # The full conjugator exposes person-specific past keys, while this
        # compact storage task keeps one representative simple-past slot.
        paradigm["past"] = past
        return paradigm, {}

    return None, {}


def build_variant_paradigm(
    session: Session, lemma: Any, pos_type: str, text: str
) -> Optional[Dict[str, str]]:
    """Inflect a spelling variant's base form ("grey" for "gray").

    The variant shares the lemma's grammar -- "grey" is as gradable as
    "gray", "donut" as countable as "doughnut" -- so the same facts select
    the pattern.  Only irregular *spellings* are dropped: an irregular
    plural stored for the lemma ("people") is not the variant's, and
    applying it would give the variant the lemma's spelling.

    A multi-word lemma gets no forms of its own, so nothing has ever settled
    its grammar, and the rules' defaults (countable, gradable) would be a
    guess: "spinning" beside "indoor cycling" is not "spinnings".  Its variant
    is inflected only once the deciding fact is stored.
    """
    multi_word = len((lemma.lemma_text or "").split()) > 1
    if pos_type == "noun":
        (countability,) = read_facts(session, lemma.id, "en", "countability")
        if multi_word and not countability:
            return None
        forms = build_noun_forms(
            text, countability, None, None, is_known_word=known_english_words(session)
        )
        possessives = build_possessive_forms(text, (forms or {}).get("plural"))
        if forms is None and possessives is None:
            return None
        return {**(forms or {}), **(possessives or {})}
    if pos_type in ("adjective", "adverb"):
        (gradability,) = read_facts(session, lemma.id, "en", "gradability")
        if multi_word and not gradability:
            return None
        builder: Callable[..., Optional[Dict[str, str]]] = (
            build_adjective_forms if pos_type == "adjective" else build_adverb_forms
        )
        return builder(text, gradability, None, None)
    return None

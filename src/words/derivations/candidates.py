"""Suffix rules that guess a word's derivational relatives by spelling.

Varle (``words.derivations``) scans one lemma sense for its word family:
speculation -> speculate, pathogen -> pathogenic, quick -> quickly.  Before
asking the model, it looks for relatives by rule, so the prompt can show the
senses that already exist and the corpus words that have no lemma yet.  The
model then confirms or rejects each candidate; the rules only have to propose,
so they over-generate on purpose (corporation -> corporate is a candidate, and
the model rejects it).

Every rule runs in both directions: speculate -> speculation forward, and
speculation -> speculate in reverse.  Only part-of-speech-changing derivation
is covered (the ``derivational`` relation type).  Same-POS affixes --
untimely, redo, psychologist -- are deliberately out of scope for now.

Pure string work: no database, no model.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Tuple

# The parts of speech varle scans.  Function words are not lemmas here.
DERIVATION_POS_TYPES: Tuple[str, ...] = ("noun", "verb", "adjective", "adverb")

# A rule that would leave a stem shorter than this is skipped: "ate" -> "ation"
# must not turn "rate" into "ration".  Two, not three, so "use" still reaches
# "user" and "usable"; the model rejects what the short stems over-generate.
MIN_STEM_LENGTH = 2

# Marks the candidate for the same spelling in another part of speech
# (suspect the verb, suspect the noun).
ZERO_DERIVATION_RULE = "zero"


@dataclass(frozen=True)
class SuffixRule:
    """``source_pos`` words ending ``source_suffix`` relate to ``target_pos``
    words ending ``target_suffix`` on the same stem.  An empty suffix means
    the bare stem (inspect -> inspector)."""

    source_pos: str
    source_suffix: str
    target_pos: str
    target_suffix: str

    @property
    def label(self) -> str:
        return (
            f"{self.source_pos}:-{self.source_suffix or '0'}"
            f">{self.target_pos}:-{self.target_suffix or '0'}"
        )


@dataclass(frozen=True)
class Candidate:
    """A spelling that may be a relative of the scanned word.

    ``pos_type`` is the part of speech the rule expects; for the zero rule it
    is None, meaning "any part of speech except the scanned word's own".
    """

    text: str
    pos_type: str | None
    rule: str


def _rule(source_pos: str, source_suffix: str, target_pos: str, target_suffix: str) -> SuffixRule:
    return SuffixRule(source_pos, source_suffix, target_pos, target_suffix)


SUFFIX_RULES: Tuple[SuffixRule, ...] = (
    # verb -> noun: the process or result
    _rule("verb", "ate", "noun", "ation"),  # speculate / speculation
    _rule("verb", "e", "noun", "ation"),  # observe / observation
    _rule("verb", "", "noun", "ation"),  # inform / information
    _rule("verb", "y", "noun", "ication"),  # apply / application
    _rule("verb", "ify", "noun", "ification"),  # classify / classification
    _rule("verb", "ize", "noun", "ization"),  # organize / organization
    _rule("verb", "", "noun", "ion"),  # inspect / inspection, erupt / eruption
    _rule("verb", "mit", "noun", "mission"),  # transmit / transmission
    _rule("verb", "duce", "noun", "duction"),  # reduce / reduction
    _rule("verb", "ceive", "noun", "ception"),  # receive / reception
    _rule("verb", "scribe", "noun", "scription"),  # subscribe / subscription
    _rule("verb", "ume", "noun", "umption"),  # presume / presumption
    _rule("verb", "ide", "noun", "ision"),  # decide / decision
    _rule("verb", "ude", "noun", "usion"),  # conclude / conclusion
    _rule("verb", "ode", "noun", "osion"),  # explode / explosion
    _rule("verb", "nd", "noun", "nsion"),  # expand / expansion
    _rule("verb", "", "noun", "ment"),  # enjoy / enjoyment
    _rule("verb", "", "noun", "al"),  # betray / betrayal
    _rule("verb", "e", "noun", "al"),  # arrive / arrival
    _rule("verb", "", "noun", "ance"),  # perform / performance
    _rule("verb", "e", "noun", "ance"),  # assure / assurance
    _rule("verb", "y", "noun", "iance"),  # comply / compliance
    _rule("verb", "", "noun", "ence"),  # exist / existence
    _rule("verb", "e", "noun", "ence"),  # interfere / interference
    _rule("verb", "", "noun", "age"),  # break / breakage
    _rule("verb", "e", "noun", "age"),  # use / usage
    # verb -> noun: the agent
    _rule("verb", "", "noun", "er"),  # teach / teacher
    _rule("verb", "e", "noun", "er"),  # bake / baker
    _rule("verb", "", "noun", "or"),  # inspect / inspector
    _rule("verb", "ate", "noun", "ator"),  # generate / generator, perpetrate / perpetrator
    _rule("verb", "", "noun", "ant"),  # assist / assistant
    _rule("verb", "", "noun", "ent"),  # correspond / correspondent
    _rule("verb", "e", "noun", "ent"),  # reside / resident
    # verb -> adjective
    _rule("verb", "", "adjective", "able"),  # adapt / adaptable
    _rule("verb", "e", "adjective", "able"),  # use / usable
    _rule("verb", "", "adjective", "ive"),  # protect / protective
    _rule("verb", "e", "adjective", "ive"),  # abuse / abusive
    _rule("verb", "ate", "adjective", "ative"),  # speculate / speculative
    _rule("verb", "", "adjective", "ative"),  # inform / informative
    _rule("verb", "", "adjective", "ant"),  # expect / expectant
    _rule("verb", "e", "adjective", "ant"),  # observe / observant
    _rule("verb", "y", "adjective", "iant"),  # comply / compliant
    _rule("verb", "", "adjective", "ent"),  # depend / dependent
    _rule("verb", "duce", "adjective", "ductive"),  # produce / productive
    _rule("verb", "ume", "adjective", "umptive"),  # presume / presumptive
    # noun -> verb
    _rule("noun", "", "verb", "ize"),  # symbol / symbolize
    _rule("noun", "y", "verb", "ize"),  # memory / memorize
    _rule("noun", "", "verb", "ify"),  # class / classify
    # noun -> adjective
    _rule("noun", "", "adjective", "al"),  # nation / national
    _rule("noun", "e", "adjective", "al"),  # culture / cultural
    _rule("noun", "", "adjective", "ic"),  # pathogen / pathogenic
    _rule("noun", "e", "adjective", "ic"),  # microscope / microscopic
    _rule("noun", "o", "adjective", "ic"),  # volcano / volcanic
    _rule("noun", "y", "adjective", "ic"),  # history / historic
    _rule("noun", "y", "adjective", "ical"),  # biology / biological
    _rule("noun", "", "adjective", "ous"),  # danger / dangerous
    _rule("noun", "e", "adjective", "ous"),  # fame / famous
    _rule("noun", "y", "adjective", "ious"),  # glory / glorious
    _rule("noun", "ion", "adjective", "ious"),  # religion / religious
    _rule("noun", "", "adjective", "ful"),  # hope / hopeful
    _rule("noun", "y", "adjective", "iful"),  # beauty / beautiful
    _rule("noun", "", "adjective", "less"),  # hope / hopeless
    _rule("noun", "", "adjective", "y"),  # dirt / dirty
    _rule("noun", "e", "adjective", "y"),  # noise / noisy
    _rule("noun", "", "adjective", "ly"),  # friend / friendly
    _rule("noun", "ence", "adjective", "ent"),  # patience / patient
    _rule("noun", "ance", "adjective", "ant"),  # importance / important
    _rule("noun", "ency", "adjective", "ent"),  # urgency / urgent
    _rule("noun", "ancy", "adjective", "ant"),  # pregnancy / pregnant
    _rule("noun", "ion", "adjective", "ive"),  # introspection / introspective
    # adjective -> noun
    _rule("adjective", "", "noun", "ness"),  # kind / kindness
    _rule("adjective", "y", "noun", "iness"),  # happy / happiness
    _rule("adjective", "", "noun", "ity"),  # real / reality
    _rule("adjective", "e", "noun", "ity"),  # dense / density
    _rule("adjective", "ble", "noun", "bility"),  # able / ability
    _rule("adjective", "ous", "noun", "osity"),  # curious / curiosity
    _rule("adjective", "t", "noun", "ce"),  # silent / silence
    _rule("adjective", "t", "noun", "cy"),  # urgent / urgency
    # adjective -> verb
    _rule("adjective", "", "verb", "en"),  # dark / darken
    _rule("adjective", "e", "verb", "en"),  # wide / widen
    _rule("adjective", "", "verb", "ize"),  # modern / modernize
    _rule("adjective", "e", "verb", "ify"),  # pure / purify
    _rule("adjective", "", "verb", "ify"),  # solid / solidify
    # adjective -> adverb
    _rule("adjective", "", "adverb", "ly"),  # quick / quickly
    _rule("adjective", "y", "adverb", "ily"),  # happy / happily
    _rule("adjective", "le", "adverb", "ly"),  # simple / simply
    _rule("adjective", "ic", "adverb", "ically"),  # basic / basically
    _rule("adjective", "ll", "adverb", "lly"),  # full / fully
    _rule("adjective", "ue", "adverb", "uly"),  # true / truly
)


def _apply(word: str, from_suffix: str, to_suffix: str) -> str | None:
    """Swap ``from_suffix`` for ``to_suffix`` if the stem stays long enough."""
    if not word.endswith(from_suffix):
        return None
    stem = word[: len(word) - len(from_suffix)]
    if len(stem) < MIN_STEM_LENGTH:
        return None
    result = stem + to_suffix
    return result if result != word else None


def candidate_words(word: str, pos_type: str) -> List[Candidate]:
    """Spellings that may be derivational relatives of ``word`` (a ``pos_type``).

    Returns each spelling once, in rule order, with the first rule that
    produced it.  The scanned word itself is always first, as the zero-
    derivation candidate.  Multi-word lemmas and parts of speech outside
    :data:`DERIVATION_POS_TYPES` get no candidates.
    """
    normalized = word.strip().lower()
    if not normalized or not normalized.isalpha() or pos_type not in DERIVATION_POS_TYPES:
        return []

    found: Dict[Tuple[str, str | None], Candidate] = {}
    found[(normalized, None)] = Candidate(normalized, None, ZERO_DERIVATION_RULE)
    for rule in SUFFIX_RULES:
        if pos_type == rule.source_pos:
            text = _apply(normalized, rule.source_suffix, rule.target_suffix)
            target_pos = rule.target_pos
        elif pos_type == rule.target_pos:
            text = _apply(normalized, rule.target_suffix, rule.source_suffix)
            target_pos = rule.source_pos
        else:
            continue
        if text is None:
            continue
        key = (text, target_pos)
        if key not in found:
            found[key] = Candidate(text, target_pos, rule.label)
    return list(found.values())

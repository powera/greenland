"""English-specific utility functions."""

from typing import Callable, List, Optional, Set, Tuple

# Verbs whose final syllable is stressed and therefore double the final
# consonant despite having more than one syllable (e.g. "prefer" -> "preferred").
# Multi-syllable verbs not listed here are assumed to have an unstressed final
# syllable and do not double.
_STRESSED_FINAL_SYLLABLE_VERBS: Set[str] = {
    "admit",
    "allot",
    "begin",
    "commit",
    "compel",
    "concur",
    "confer",
    "control",
    "defer",
    "deter",
    "emit",
    "equip",
    "excel",
    "forbid",
    "forget",
    "incur",
    "infer",
    "occur",
    "omit",
    "patrol",
    "permit",
    "prefer",
    "propel",
    "rebel",
    "recur",
    "refer",
    "regret",
    "submit",
    "transfer",
    "transmit",
    "upset",
}

# Verbs that double without final stress.  Most are compounds that keep the
# doubling of their last element ("put" -> "putting", so "input" -> "inputting");
# "format" is a plain exception.
_UNSTRESSED_DOUBLING_VERBS: Set[str] = {
    "format",
    "input",
    "offset",
    "output",
    "overlap",
}

_VOWELS = "aeiou"

# Nouns ending in "-ch" pronounced /k/, which take a plain "-s" rather than the
# sibilant "-es" ("stomach" -> "stomachs", not "stomaches").  The real
# conditioning factor is pronunciation, not spelling, so this list is a
# stopgap: once lemmas carry IPA, a "-ch" word whose transcription ends in /k/
# should take "-s" and this set should go away rather than grow.
HARD_CH_NOUNS: Set[str] = {
    "epoch",
    "eunuch",
    "loch",
    "monarch",
    "patriarch",
    "stomach",
}

# "man" itself and the one compound whose first part is not a modern word.
_MAN_BASE_NOUNS: Tuple[str, ...] = ("man", "woman")

# Shortest first part accepted as a word in a "man" compound.  Two-letter
# stems are noise, not words: "human" ("hu"), "Oman" ("o").
_MIN_MAN_COMPOUND_STEM = 3


def man_compound_plural(
    word: str, is_known_word: Optional[Callable[[str], bool]] = None
) -> Optional[str]:
    """The "-men" plural of a "man" compound, or ``None`` if *word* is not one.

    A noun ending in "man" is a compound of "man" -- and changes to "-men" --
    when what comes before "man" is itself an English word: "police|man",
    "chair|man", "bats|man".  Non-compounds take a plain "-s" ("human",
    "caiman", "shaman", "talisman"), and nothing in their spelling marks them,
    so the test is a dictionary lookup rather than a list of exceptions.
    *is_known_word* is that dictionary; without one only "man" and "woman"
    are recognised.

    ``None`` means "not shown to be a compound", not "takes -s": "fisherman"
    is a compound even if "fisher" is not in the dictionary.  Callers that
    must not guess should decline the word rather than add "-s".
    """
    lowered = word.lower()
    if lowered in _MAN_BASE_NOUNS:
        return word[:-2] + "en"
    if not lowered.endswith("man") or is_known_word is None:
        return None
    stem = lowered[:-3]
    if len(stem) < _MIN_MAN_COMPOUND_STEM or not stem.isalpha():
        return None
    if not is_known_word(stem):
        return None
    return word[:-2] + "en"


def _count_syllable_groups(word: str) -> int:
    """Approximate syllable count by counting runs of vowels.

    Good enough to separate monosyllables ("plan") from polysyllables
    ("remember"); exact stress placement is handled by the explicit
    :data:`_STRESSED_FINAL_SYLLABLE_VERBS` set.
    """
    groups = 0
    in_vowel_run = False
    for char in word:
        if char in _VOWELS:
            if not in_vowel_run:
                groups += 1
                in_vowel_run = True
        else:
            in_vowel_run = False
    return groups


def should_double_final_consonant(verb: str) -> bool:
    """Whether *verb* doubles its final consonant before ``-ed`` / ``-ing``.

    English doubles only when the word ends consonant-vowel-consonant *and*
    the final syllable carries the stress. Monosyllables are always stressed
    ("plan" -> "planned"); polysyllables double only when listed in
    :data:`_STRESSED_FINAL_SYLLABLE_VERBS` ("prefer" -> "preferred", but
    "remember" -> "remembered", not "rememberred").  The exceptions that double
    without final stress are in :data:`_UNSTRESSED_DOUBLING_VERBS`.
    """
    if len(verb) < 2:
        return False

    # Final consonant-vowel-consonant pattern, excluding w/x/y which never
    # double.  The "u" of "qu" spells /w/ rather than a vowel, so "quit" and
    # "equip" are CVC and do double ("quitting", "equipped").
    preceding_is_vowel = (
        len(verb) >= 3 and verb[-3] in _VOWELS and not (len(verb) >= 4 and verb[-4:-2] == "qu")
    )
    if not (verb[-1] in "bdgklmnprstz" and verb[-2] in _VOWELS and not preceding_is_vowel):
        return False

    if _count_syllable_groups(verb) <= 1:
        return True

    lowered = verb.lower()
    return lowered in _STRESSED_FINAL_SYLLABLE_VERBS or lowered in _UNSTRESSED_DOUBLING_VERBS


def strip_subject_pronoun(text: str) -> str:
    """Strip an English subject pronoun from the beginning of a verb phrase."""
    normalized = text.strip().lower()
    if not normalized:
        return ""

    combined_pronouns = ["he/she ", "she/he ", "he / she ", "she / he "]
    for pronoun in combined_pronouns:
        if normalized.startswith(pronoun):
            return normalized[len(pronoun) :].strip()

    pronouns = ["i ", "you ", "he ", "she ", "it ", "we ", "they "]
    for pronoun in pronouns:
        if normalized.startswith(pronoun):
            return normalized[len(pronoun) :].strip()
    return normalized


def clean_form(text: str) -> List[str]:
    """
    Clean an English grammatical form by handling alternatives.

    Args:
        text: Raw form text (may contain slashes for alternatives, etc.)

    Returns:
        List of cleaned forms (multiple if there are alternatives separated by /)
    """
    if not text or text.strip() in ("", "-", "\u2014", "\u2013", "—"):
        return []

    # Split by slash or comma to handle alternative forms
    forms: List[str] = []
    for part in text.split("/"):
        for subpart in part.split(","):
            cleaned = subpart.strip()
            if cleaned and cleaned not in ("-", "—", "\u2014", "\u2013"):
                forms.append(cleaned)

    return forms


def generate_regular_plural(
    word: str, is_known_word: Optional[Callable[[str], bool]] = None
) -> str:
    """
    Generate regular English plural form.

    This applies **spelling rules only**.  Whether a noun has a plural at all
    is a lexical property of the lemma - "diabetes" is uncountable, "jeans" is
    plurale tantum, "series" is unchanged - and no spelling rule can see that,
    so this function will happily return "diabeteses" if asked.  Callers that
    have the lemma's grammar facts should go through
    :func:`langtools.en.inflection.build_noun_forms`, which consults
    ``countability``/``number_type`` first and only falls back to here.

    Args:
        word: Singular noun
        is_known_word: Dictionary lookup for :func:`man_compound_plural`.
            Without it, only "man" and "woman" get "-men"; any other "-man"
            word gets "-s", which is wrong for "policeman".

    Returns:
        Plural form following regular rules
    """
    if not word:
        return word

    # Words ending in -s, -ss, -sh, -ch, -x, -z add -es
    if word.endswith(("s", "ss", "sh", "ch", "x", "z")):
        # "-ch" is only a sibilant when pronounced /tʃ/: "church" -> "churches"
        # but "stomach" -> "stomachs".  Spelling cannot tell them apart, so
        # the /k/ cases are listed.
        if word.endswith("ch") and word.lower() in HARD_CH_NOUNS:
            return word + "s"
        # A single "-z" on a stressed short vowel doubles: "quiz" -> "quizzes",
        # "fez" -> "fezzes".  "-ss" and "-zz" are already doubled, and "-s"
        # does not double at all ("bus" -> "buses", not "busses").
        if word.endswith("z") and should_double_final_consonant(word):
            return word + "z" + "es"
        return word + "es"

    # Words ending in consonant + y change y to -ies
    if word.endswith("y") and len(word) > 1 and word[-2] not in "aeiou":
        return word[:-1] + "ies"

    # Words ending in -f/-fe commonly go to -ves ("leaf" -> "leaves"), but a
    # doubled f never does: "-ff"/"-ffe" take a plain -s ("cliff" -> "cliffs",
    # "giraffe" -> "giraffes").  This is the single home of that rule; callers
    # such as inflection.build_noun_forms rely on it rather than repeating it.
    if word.endswith(("ff", "ffe")):
        return word + "s"
    if word.endswith("fe"):
        return word[:-2] + "ves"
    if word.endswith("f"):
        return word[:-1] + "ves"

    # Words ending in -o (some add -es, some just -s)
    # Common words that add -es: hero, potato, tomato, echo, veto
    # This is a heuristic
    if word.endswith("o") and word[-2:] not in ("oo", "io", "eo"):
        return word + "es"

    # "man" and its compounds: "policeman" -> "policemen", "woman" -> "women".
    man_plural = man_compound_plural(word, is_known_word)
    if man_plural is not None:
        return man_plural

    # Regular plural: add -s
    return word + "s"


def generate_3s_present(verb: str) -> str:
    """
    Generate 3rd person singular present form.

    Args:
        verb: Base/infinitive form

    Returns:
        3rd person singular present (e.g., walks, goes, watches)
    """
    if not verb:
        return verb

    # Verbs ending in -s, -ss, -sh, -ch, -x, -z add -es
    if verb.endswith(("s", "ss", "sh", "ch", "x", "z")):
        # A single "-z" on a stressed short vowel doubles: "quiz" -> "quizzes".
        if verb.endswith("z") and should_double_final_consonant(verb):
            return verb + "z" + "es"
        return verb + "es"

    # Verbs ending in consonant + y change y to -ies
    if verb.endswith("y") and len(verb) > 1 and verb[-2] not in "aeiou":
        return verb[:-1] + "ies"

    # Verbs ending in consonant + o add -es ("go" -> "goes", "veto" ->
    # "vetoes"); vowel + o takes plain -s ("shampoo" -> "shampoos").
    if verb.endswith("o") and len(verb) > 1 and verb[-2] not in _VOWELS:
        return verb + "es"

    # Regular: add -s
    return verb + "s"


def generate_past_tense(verb: str) -> str:
    """
    Generate regular past tense form.

    Args:
        verb: Base/infinitive form

    Returns:
        Past tense form (e.g., walked, tried)
    """
    if not verb:
        return verb

    # Already ends in -e: add -d
    if verb.endswith("e"):
        return verb + "d"

    # Ends in consonant + y: change y to -ied
    if verb.endswith("y") and len(verb) > 1 and verb[-2] not in "aeiou":
        return verb[:-1] + "ied"

    # A final "-ic" takes a "k" to keep the /k/ before a front vowel
    # ("panic" -> "panicked", "traffic" -> "trafficked").
    if verb.endswith("ic"):
        return verb + "ked"

    # Single consonant after single short vowel in a stressed final syllable:
    # double the consonant
    if should_double_final_consonant(verb):
        return verb + verb[-1] + "ed"

    # Regular: add -ed
    return verb + "ed"


def generate_present_participle(verb: str) -> str:
    """
    Generate present participle (gerund) form.

    Args:
        verb: Base/infinitive form

    Returns:
        Present participle form (e.g., walking, running)
    """
    if not verb:
        return verb

    # Ends in -ie: change to -ying
    if verb.endswith("ie"):
        return verb[:-2] + "ying"

    # Ends in -e (not -ee, -ye, -oe): drop the e
    if verb.endswith("e") and len(verb) > 1 and verb[-2] not in "eyo":
        return verb[:-1] + "ing"

    # A final "-ic" takes a "k" ("panic" -> "panicking")
    if verb.endswith("ic"):
        return verb + "king"

    # Single consonant after single short vowel in a stressed final syllable:
    # double the consonant
    if should_double_final_consonant(verb):
        return verb + verb[-1] + "ing"

    # Regular: add -ing
    return verb + "ing"


def generate_comparative(adjective: str) -> str:
    """
    Generate comparative form of an adjective.

    Args:
        adjective: Positive form

    Returns:
        Comparative form (e.g., bigger, happier)
    """
    if not adjective:
        return adjective

    # Short adjectives (1 syllable, or 2 syllables ending in -y, -le, -er, -ow)
    # use -er ending

    # Ends in -e: add -r
    if adjective.endswith("e"):
        return adjective + "r"

    # Ends in consonant + y: change y to -ier
    if adjective.endswith("y") and len(adjective) > 1 and adjective[-2] not in "aeiou":
        return adjective[:-1] + "ier"

    # Single consonant after a stressed short vowel: double the consonant
    # ("big" -> "bigger", "thin" -> "thinner").  should_double_final_consonant
    # is the single home of this rule, shared with the past-tense/participle
    # helpers and inflection.build_adjective_forms.
    if should_double_final_consonant(adjective):
        return adjective + adjective[-1] + "er"

    # Regular short adjective: add -er
    return adjective + "er"


def generate_superlative(adjective: str) -> str:
    """
    Generate superlative form of an adjective.

    Args:
        adjective: Positive form

    Returns:
        Superlative form (e.g., biggest, happiest)
    """
    if not adjective:
        return adjective

    # Ends in -e: add -st
    if adjective.endswith("e"):
        return adjective + "st"

    # Ends in consonant + y: change y to -iest
    if adjective.endswith("y") and len(adjective) > 1 and adjective[-2] not in "aeiou":
        return adjective[:-1] + "iest"

    # Single consonant after a stressed short vowel: double the consonant
    # ("big" -> "biggest", "thin" -> "thinnest").  See generate_comparative;
    # should_double_final_consonant is the single home of this rule.
    if should_double_final_consonant(adjective):
        return adjective + adjective[-1] + "est"

    # Regular short adjective: add -est
    return adjective + "est"


def candidate_base_forms(word: str) -> List[str]:
    """Guess the base forms an inflected English word could have come from.

    The inverse direction of the ``generate_*`` helpers above, and necessarily
    a weaker one: English spelling rules are many-to-one, so "saves" could come
    from "save" or "sav", and only a dictionary lookup can say which. Callers
    are expected to try each candidate against real lemmas and keep the ones
    that exist.

    Irregular forms ("came", "children") are out of reach here by construction;
    those are matched through their stored ``DerivativeForm`` rows instead.
    This function is the fallback for regular morphology on lemmas whose forms
    have not been generated yet.

    Args:
        word: A surface form, e.g. "tomatoes".

    Returns:
        Candidate base forms, most plausible first, without the input itself
        and without duplicates. Empty when nothing plausible applies.
    """
    lowered = word.strip().lower()
    if len(lowered) < 3:
        return []

    candidates: List[str] = []

    def _push(candidate: str) -> None:
        if len(candidate) >= 2 and candidate != lowered and candidate not in candidates:
            candidates.append(candidate)

    # Plurals and 3rd-person singulars.
    if lowered.endswith("ies"):
        _push(lowered[:-3] + "y")
    if lowered.endswith("ves"):
        _push(lowered[:-3] + "f")
        _push(lowered[:-3] + "fe")
    if lowered.endswith("es"):
        _push(lowered[:-2])
    if lowered.endswith("s") and not lowered.endswith("ss"):
        _push(lowered[:-1])

    # Past tense / past participle.
    if lowered.endswith("ied"):
        _push(lowered[:-3] + "y")
    if lowered.endswith("ed"):
        _push(lowered[:-2])
        _push(lowered[:-1])
        if _has_doubled_final_consonant(lowered[:-2]):
            _push(lowered[:-3])

    # Present participle / gerund.
    if lowered.endswith("ing"):
        _push(lowered[:-3])
        _push(lowered[:-3] + "e")
        if _has_doubled_final_consonant(lowered[:-3]):
            _push(lowered[:-4])

    # Comparatives and superlatives.
    if lowered.endswith("iest"):
        _push(lowered[:-4] + "y")
    if lowered.endswith("est"):
        _push(lowered[:-3])
        _push(lowered[:-2])
        if _has_doubled_final_consonant(lowered[:-3]):
            _push(lowered[:-4])
    if lowered.endswith("ier"):
        _push(lowered[:-3] + "y")
    if lowered.endswith("er"):
        _push(lowered[:-2])
        _push(lowered[:-1])
        if _has_doubled_final_consonant(lowered[:-2]):
            _push(lowered[:-3])

    return candidates


def _has_doubled_final_consonant(stem: str) -> bool:
    """True when a stem ends in a doubled consonant ("stopp", "runn")."""
    if len(stem) < 3:
        return False
    return stem[-1] == stem[-2] and stem[-1] not in "aeiou"

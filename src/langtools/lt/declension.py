"""Mechanical Lithuanian noun declension for common regular classes."""

from dataclasses import dataclass
from typing import Dict, List, Mapping, Optional, Set

from clients.wiktionary.types import NounNumberType
from langtools.lt.utils import palatalize_final

_CASES: tuple[str, ...] = (
    "nominative",
    "genitive",
    "dative",
    "accusative",
    "instrumental",
    "locative",
    "vocative",
)

_IRREGULAR_NOUNS: Set[str] = {
    "žmogus",
    "dievas",
    "sesuo",
    "duktė",
    "moteris",
    # The generic -is tables cannot recover these paradigms: dantis has
    # genitive danties/dantų, ausis and žuvis have ausų/žuvų, and širdis
    # alternates širdies/širdį with širdžiai/širdžių. Leave them to stored forms.
    "dantis",
    "ausis",
    "žuvis",
    "širdis",
    # Two genitive singulars: "petiẽs" (the more common, and the one the
    # sentence corpus uses) alongside the regular "pẽčio" this module's
    # masc_ys pattern would build.  A paradigm cannot carry both, and emitting
    # only the rarer one would contradict the attested text, so the word is
    # left to the LLM/Wiktionary path.  Its stem is regular otherwise -- the
    # palatalization below is what makes "pečio" right for the class.
    "petys",
}


# Regular nouns that end like the definite forms refused below.
_NOT_DEFINITE_NOUNS: Set[str] = {"ausis", "hasis", "sausis"}

# Feminine -is nouns whose genitive plural is hard: šaknų, not *šaknių.
_HARD_GENITIVE_PLURAL: Set[str] = {
    "debesis",
    "krūtis",
    "naktis",
    "obelis",
    "pušis",
    "šaknis",
    "šlaunis",
    "žąsis",
}

# Masculine nouns that decline like the feminine -is class, but with a dative
# in -iui: žvėries, žvėrys, žvėriui.
_MASCULINE_I_STEMS: Set[str] = {"debesis", "vagis", "žvėris"}

# -jas nouns that are not agents take -yje in the locative: vėjyje.
_JAS_LOCATIVE_YJE: Set[str] = {"kraujas", "vėjas"}
_AGENT_JAS_ENDINGS: tuple[str, ...] = ("tojas", "ėjas")

# -jus nouns decline like sūnus in the singular but take the -ai plural:
# muziejai, muziejams, not *muziejūs, *muziejums.
_JUS_PLURAL_SUFFIXES: Dict[str, str] = {
    "nominative": "ai",
    "genitive": "ų",
    "dative": "ams",
    "accusative": "us",
    "instrumental": "ais",
    "locative": "uose",
    "vocative": "ai",
}


def _is_definite_noun(noun: str) -> bool:
    """True for definite adjectives and reflexive nouns used as nouns.

    miegamasis, tikintysis and mokymasis have paradigms of their own
    (miegamojo, tikinčiojo, mokymosi) that no table here builds.
    """
    return noun.endswith(("asis", "usis", "ysis")) and noun not in _NOT_DEFINITE_NOUNS


@dataclass(frozen=True)
class DeclensionPattern:
    """Suffix table for a regular declension class."""

    class_name: str
    gender: str
    nominative_suffix: str
    singular_suffixes: Mapping[str, str]
    plural_suffixes: Mapping[str, str]


_PATTERNS: tuple[DeclensionPattern, ...] = (
    DeclensionPattern(
        class_name="masc_ius",
        gender="masculine",
        nominative_suffix="ius",
        singular_suffixes={
            "nominative": "ius",
            "genitive": "iaus",
            "dative": "iui",
            "accusative": "ių",
            "instrumental": "iumi",
            "locative": "iuje",
            "vocative": "iau",
        },
        plural_suffixes={
            "nominative": "iai",
            "genitive": "ių",
            "dative": "iams",
            "accusative": "ius",
            "instrumental": "iais",
            "locative": "iuose",
            "vocative": "iai",
        },
    ),
    DeclensionPattern(
        class_name="masc_us",
        gender="masculine",
        nominative_suffix="us",
        singular_suffixes={
            "nominative": "us",
            "genitive": "aus",
            "dative": "ui",
            "accusative": "ų",
            "instrumental": "umi",
            "locative": "uje",
            "vocative": "au",
        },
        plural_suffixes={
            "nominative": "ūs",
            "genitive": "ų",
            "dative": "ums",
            "accusative": "us",
            "instrumental": "umis",
            "locative": "uose",
            "vocative": "ūs",
        },
    ),
    DeclensionPattern(
        class_name="masc_ias",
        gender="masculine",
        nominative_suffix="ias",
        singular_suffixes={
            "nominative": "ias",
            "genitive": "io",
            "dative": "iui",
            "accusative": "ią",
            "instrumental": "iu",
            "locative": "yje",
            "vocative": "y",
        },
        plural_suffixes={
            "nominative": "iai",
            "genitive": "ių",
            "dative": "iams",
            "accusative": "ius",
            "instrumental": "iais",
            "locative": "iuose",
            "vocative": "iai",
        },
    ),
    DeclensionPattern(
        class_name="masc_ys",
        gender="masculine",
        nominative_suffix="ys",
        singular_suffixes={
            "nominative": "ys",
            "genitive": "io",
            "dative": "iui",
            "accusative": "į",
            "instrumental": "iu",
            "locative": "yje",
            "vocative": "y",
        },
        plural_suffixes={
            "nominative": "iai",
            "genitive": "ių",
            "dative": "iams",
            "accusative": "ius",
            "instrumental": "iais",
            "locative": "iuose",
            "vocative": "iai",
        },
    ),
    DeclensionPattern(
        class_name="masc_as",
        gender="masculine",
        nominative_suffix="as",
        singular_suffixes={
            "nominative": "as",
            "genitive": "o",
            "dative": "ui",
            "accusative": "ą",
            "instrumental": "u",
            "locative": "e",
            "vocative": "e",
        },
        plural_suffixes={
            "nominative": "ai",
            "genitive": "ų",
            "dative": "ams",
            "accusative": "us",
            "instrumental": "ais",
            "locative": "uose",
            "vocative": "ai",
        },
    ),
    DeclensionPattern(
        class_name="masc_is",
        gender="masculine",
        nominative_suffix="is",
        singular_suffixes={
            "nominative": "is",
            "genitive": "io",
            "dative": "iui",
            "accusative": "į",
            "instrumental": "iu",
            "locative": "yje",
            "vocative": "i",
        },
        plural_suffixes={
            "nominative": "iai",
            "genitive": "ių",
            "dative": "iams",
            "accusative": "ius",
            "instrumental": "iais",
            "locative": "iuose",
            "vocative": "iai",
        },
    ),
    DeclensionPattern(
        class_name="fem_is",
        gender="feminine",
        nominative_suffix="is",
        singular_suffixes={
            "nominative": "is",
            "genitive": "ies",
            "dative": "iai",
            "accusative": "į",
            "instrumental": "imi",
            "locative": "yje",
            "vocative": "ie",
        },
        plural_suffixes={
            "nominative": "ys",
            "genitive": "ių",
            "dative": "ims",
            "accusative": "is",
            "instrumental": "imis",
            "locative": "yse",
            "vocative": "ys",
        },
    ),
    DeclensionPattern(
        class_name="fem_a",
        gender="feminine",
        nominative_suffix="a",
        singular_suffixes={
            "nominative": "a",
            "genitive": "os",
            "dative": "ai",
            "accusative": "ą",
            "instrumental": "a",
            "locative": "oje",
            "vocative": "a",
        },
        plural_suffixes={
            "nominative": "os",
            "genitive": "ų",
            "dative": "oms",
            "accusative": "as",
            "instrumental": "omis",
            "locative": "ose",
            "vocative": "os",
        },
    ),
    DeclensionPattern(
        class_name="fem_ė",
        gender="feminine",
        nominative_suffix="ė",
        singular_suffixes={
            "nominative": "ė",
            "genitive": "ės",
            "dative": "ei",
            "accusative": "ę",
            "instrumental": "e",
            "locative": "ėje",
            "vocative": "e",
        },
        plural_suffixes={
            "nominative": "ės",
            "genitive": "ių",
            "dative": "ėms",
            "accusative": "es",
            "instrumental": "ėmis",
            "locative": "ėse",
            "vocative": "ės",
        },
    ),
)


# Vowels after which a preceding "i" only marks softness instead of being the
# ending's own vowel.
_BACK_VOWELS: frozenset[str] = frozenset("aąouųū")


def _join(stem: str, palatalized_stem: str, suffix: str) -> str:
    """Attach *suffix* to whichever stem its first vowel calls for.

    An "i" that only marks softness before a back vowel ("io", "iai", "ių")
    palatalizes a final t/d; every other ending takes the plain stem.  An "i"
    that is itself the ending's vowel does not: "dviratis", "dvirati",
    "nakties", "naktie" and "naktimi" keep their t.  The suffix itself is the
    condition, so no per-class table is needed.

    A stem in -j is already soft, so that softening "i" is not written:
    atvejis gives atvejo, atvejai, not *atvejio, *atvejiai.
    """
    if len(suffix) > 1 and suffix[0] == "i" and suffix[1] in _BACK_VOWELS:
        if stem.endswith("j"):
            return stem + suffix[1:]
        return palatalized_stem + suffix
    return stem + suffix


def _find_pattern(
    noun: str, grammatical_gender: Optional[str] = None
) -> Optional[DeclensionPattern]:
    normalized_noun = noun.strip().lower()
    matching_patterns: List[DeclensionPattern] = []
    for pattern in _PATTERNS:
        if normalized_noun.endswith(pattern.nominative_suffix):
            matching_patterns.append(pattern)

    if not matching_patterns:
        return None

    if normalized_noun in _MASCULINE_I_STEMS:
        return next(pattern for pattern in matching_patterns if pattern.class_name == "fem_is")

    if grammatical_gender:
        gender_matches = [
            pattern for pattern in matching_patterns if pattern.gender == grammatical_gender
        ]
        if len(gender_matches) == 1:
            return gender_matches[0]
        # dėdė and kolega are masculine but decline like any -ė / -a noun.
        if grammatical_gender == "masculine" and normalized_noun.endswith(("ė", "a")):
            return matching_patterns[0]
        return None

    if len(matching_patterns) == 1:
        return matching_patterns[0]

    # Ambiguous suffix (e.g., -is can be masculine or feminine) without gender fact.
    return None


def decline_noun(
    noun: str,
    grammatical_gender: Optional[str] = None,
    number_type: Optional[str] = None,
) -> Optional[Dict[str, str]]:
    """Decline a Lithuanian noun using a conservative regular-pattern set.

    ``number_type`` names exceptional number behaviour when it is known.  A
    plurale tantum has no singular to build a paradigm from, and its plural
    citation form is not a nominative singular the suffix table can read:
    "durys" ends in -ys and would otherwise match the masculine ``masc_ys``
    class alongside "traukinys", yielding a fabricated singular and the wrong
    gender.  Most plurale tantum endings (-ai, -os, -ės) already match no
    singular pattern and fall out on their own; -ys and -us do not, so the
    fact has to be consulted rather than inferred.

    Returns ``None`` when no safe mechanical pattern can be applied.
    """
    normalized_noun = noun.strip().lower()
    if not normalized_noun or normalized_noun in _IRREGULAR_NOUNS:
        return None
    if "/" in normalized_noun or _is_definite_noun(normalized_noun):
        return None

    if number_type and number_type != NounNumberType.REGULAR.value:
        return None

    pattern = _find_pattern(normalized_noun, grammatical_gender=grammatical_gender)
    if pattern is None:
        return None

    stem = normalized_noun[: -len(pattern.nominative_suffix)]
    # A t/d stem palatalizes before an -i- ending, so the stem is not constant
    # across the paradigm: "pavyzdys" gives "pavyzdžio" but "pavyzdys", and
    # "nykštys" gives "nykščiai" but "nykštį".  Which cases take an -i- ending
    # varies by class, so the suffix decides rather than a per-class flag.
    palatalized_stem = palatalize_final(stem)
    forms: Dict[str, str] = {}
    for case_name in _CASES:
        singular_suffix = pattern.singular_suffixes[case_name]
        plural_suffix = pattern.plural_suffixes[case_name]
        forms[f"{case_name}_singular"] = _join(stem, palatalized_stem, singular_suffix)
        forms[f"{case_name}_plural"] = _join(stem, palatalized_stem, plural_suffix)

    if normalized_noun.endswith("jas"):
        forms["vocative_singular"] = stem + "au"
        if normalized_noun in _JAS_LOCATIVE_YJE:
            forms["locative_singular"] = stem + "yje"
        elif normalized_noun.endswith(_AGENT_JAS_ENDINGS):
            forms["locative_singular"] = stem + "uje"
        else:
            # radijas, Tokijas: usage is divided, so the slot is left empty.
            del forms["locative_singular"]
    elif normalized_noun.endswith("jus"):
        for case_name, suffix in _JUS_PLURAL_SUFFIXES.items():
            forms[f"{case_name}_plural"] = stem + suffix
    elif normalized_noun in _HARD_GENITIVE_PLURAL:
        forms["genitive_plural"] = stem + "ų"

    gender = grammatical_gender or pattern.gender
    if normalized_noun in _MASCULINE_I_STEMS:
        gender = "masculine"
        forms["dative_singular"] = stem + "iui"

    forms["number_type"] = NounNumberType.REGULAR.value
    forms["declension_class"] = pattern.class_name
    forms["gender"] = gender
    return forms


def get_declension_requirements() -> Dict[str, str]:
    """Return metadata needed for high-accuracy mechanical declension."""
    return {
        "lemma": "Nominative singular lemma.",
        "declension_class": "Class label (e.g., -as, -is, -a, -ė, consonant-stem, mixed).",
        "gender": "Masculine/feminine, needed for overlapping endings.",
        "number_type": "Regular vs plurale tantum vs singulare tantum.",
        "irregular_flag": "Whether lemma is irregular or has stem alternations.",
        "stem_override": "Optional stored stem if not derivable from nominative.",
        "stress_pattern": "Needed for accent-correct output if accents are tracked.",
    }


def get_supported_declension_classes() -> List[str]:
    """Return the currently supported mechanical declension classes."""
    return [pattern.class_name for pattern in _PATTERNS]

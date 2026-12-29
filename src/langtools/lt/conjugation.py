"""Mechanical Lithuanian verb conjugation from three principal parts.

Lithuanian verb forms can be derived from three principal parts:
  1. Infinitive (e.g., "dirbti")
  2. 3rd person present (e.g., "dirba")
  3. 3rd person past (e.g., "dirbo")

The 3rd person present determines the conjugation class:
  - Conjugation I: ends in -a (e.g., dirba, eina, kenčia)
  - Conjugation II: ends in -i (e.g., myli, girdi, turi)
  - Conjugation III: ends in -o (e.g., rašo, skaito, daro)

The 3rd person past determines the past tense type:
  - ė-preterite: ends in -ė (e.g., kentė, rašė, valgė)
  - o-preterite: ends in -o (e.g., dirbo, mylėjo, ėjo)

Additional tenses derived from the infinitive stem:
  - Conditional (tariamoji nuosaka): infinitive stem + conditional endings
  - Imperative (liepiamoji nuosaka): infinitive stem + k / kite
  - Habitual past (būtasis dažninis): infinitive stem + davo (invariant)

The only truly irregular verb is būti (to be), whose present tense
cannot be derived mechanically and is hard-coded.
"""

import logging
import re
from typing import Dict, Optional

from langtools.lt.utils import palatalize_final

logger = logging.getLogger(__name__)

# Hard-coded forms for būti (to be) — the only irregular verb.
# Most of the past and future is regular, but we hard-code all forms
# for clarity and correctness.
_BUTI_FORMS: Dict[str, str] = {
    "1s_present": "esu",
    "2s_present": "esi",
    "3s_present": "yra",
    "1p_present": "esame",
    "2p_present": "esate",
    "3p_present": "yra",
    "1s_past": "buvau",
    "2s_past": "buvai",
    "3s_past": "buvo",
    "1p_past": "buvome",
    "2p_past": "buvote",
    "3p_past": "buvo",
    "1s_future": "būsiu",
    "2s_future": "būsi",
    "3s_future": "bus",
    "1p_future": "būsime",
    "2p_future": "būsite",
    "3p_future": "bus",
    "1s_conditional": "būčiau",
    "2s_conditional": "būtum",
    "3s_conditional": "būtų",
    "1p_conditional": "būtume",
    "2p_conditional": "būtumėte",
    "3p_conditional": "būtų",
    "2s_imperative": "būk",
    "2p_imperative": "būkite",
    "habitual_past": "būdavo",
}


# Verbs whose third person future shortens the root vowel, with any prefix: žus,
# lis, įsigis.  Lexical, so listed: siūti, ryti and vyti keep theirs (siūs), as
# do suffixed verbs (daryti -> darys).
_SHORTENING_FUTURE = re.compile(
    r"(?:ap|api|at|ati|į|iš|nu|pa|par|per|pra|pri|su|už)?(?:si)?"
    r"(?:bū|džiū|griū|kliū|pū|žū|gy|ly)ti"
)

# Verbs with no first or second person and no imperative.
_IMPERSONAL_VERBS = frozenset({"lyti", "reikėti", "snigti"})


# Kept as a module-level alias: the rule is shared with declension and now
# lives in langtools.lt.utils, but the call sites below read better unqualified.
_palatalize_final = palatalize_final


def _make_future_stem(infinitive: str) -> str:
    """Derive the future tense stem from the infinitive.

    Removes -ti, then appends -s with sibilant assimilation:
      - ž + s → š
      - š + s → š  (absorbed)
      - z + s → s
      - s + s → s  (absorbed)
    """
    if infinitive.endswith("ti"):
        inf_stem = infinitive[:-2]
    elif infinitive.endswith("tis"):
        # Reflexive — strip -tis for the stem computation
        inf_stem = infinitive[:-3]
    else:
        logger.warning(f"Infinitive '{infinitive}' does not end in -ti or -tis")
        return infinitive

    # Apply sibilant assimilation
    if inf_stem.endswith("ž"):
        return inf_stem[:-1] + "š"
    if inf_stem.endswith("š"):
        return inf_stem  # š + s → š
    if inf_stem.endswith("z"):
        return inf_stem[:-1] + "s"
    if inf_stem.endswith("s"):
        return inf_stem  # s + s → s
    return inf_stem + "s"


def _conjugate_present(present_3: str) -> Optional[Dict[str, str]]:
    """Derive all present tense forms from the 3rd person present.

    Conjugation I (ends in -a):
      1s: replace -a with -u
      2s: replace -a with -i (collapse double i)
      1p: 3p + me
      2p: 3p + te

    Conjugation II (ends in -i):
      1s: stem (with palatalization) + iu
      2s: same as 3p
      1p: 3p + me
      2p: 3p + te

    Conjugation III (ends in -o):
      1s: replace -o with -au
      2s: replace -o with -ai
      1p: 3p + me
      2p: 3p + te
    """
    if present_3.endswith("a"):
        # Conjugation I (-a type)
        form_1s = present_3[:-1] + "u"
        form_2s = present_3[:-1] + "i"
        # Collapse double 'i' (e.g., kenčia → kenčii → kenči)
        if form_2s.endswith("ii"):
            form_2s = form_2s[:-1]
        form_1p = present_3 + "me"
        form_2p = present_3 + "te"
    elif present_3.endswith("i"):
        # Conjugation II (-i type)
        stem = present_3[:-1]
        palatalized_stem = _palatalize_final(stem)
        form_1s = palatalized_stem + "iu"
        form_2s = present_3  # same as 3p
        form_1p = present_3 + "me"
        form_2p = present_3 + "te"
    elif present_3.endswith("o"):
        # Conjugation III (-o type)
        stem = present_3[:-1]
        form_1s = stem + "au"
        form_2s = stem + "ai"
        form_1p = present_3 + "me"
        form_2p = present_3 + "te"
    else:
        logger.warning(f"Cannot determine conjugation class from 3rd person present '{present_3}'")
        return None

    return {
        "1s_present": form_1s,
        "2s_present": form_2s,
        "3s_present": present_3,
        "1p_present": form_1p,
        "2p_present": form_2p,
        "3p_present": present_3,
    }


def _conjugate_past(past_3: str) -> Optional[Dict[str, str]]:
    """Derive all past tense forms from the 3rd person past.

    ė-preterite (ends in -ė):
      1s: stem (with palatalization of t→č, d→dž) + iau
      2s: stem + ei
      1p: 3p + me
      2p: 3p + te

    o-preterite (ends in -o):
      1s: stem + au
      2s: stem + ai
      1p: 3p + me
      2p: 3p + te
    """
    if past_3.endswith("ė"):
        # ė-preterite
        stem = past_3[:-1]
        palatalized_stem = _palatalize_final(stem)
        form_1s = palatalized_stem + "iau"
        form_2s = stem + "ei"
        form_1p = past_3 + "me"
        form_2p = past_3 + "te"
    elif past_3.endswith("o"):
        # o-preterite
        stem = past_3[:-1]
        form_1s = stem + "au"
        form_2s = stem + "ai"
        form_1p = past_3 + "me"
        form_2p = past_3 + "te"
    else:
        logger.warning(f"Cannot determine past type from 3rd person past '{past_3}'")
        return None

    return {
        "1s_past": form_1s,
        "2s_past": form_2s,
        "3s_past": past_3,
        "1p_past": form_1p,
        "2p_past": form_2p,
        "3p_past": past_3,
    }


def _conjugate_future(infinitive: str) -> Dict[str, str]:
    """Derive all future tense forms from the infinitive.

    Future stem = infinitive stem + s (with sibilant assimilation).
    Endings: -iu (1s), -i (2s), (bare stem, 3), -ime (1p), -ite (2p).
    """
    future_stem = _make_future_stem(infinitive)
    third_person = future_stem
    if _SHORTENING_FUTURE.fullmatch(infinitive):
        third_person = future_stem[:-2] + {"ū": "u", "y": "i"}[future_stem[-2]] + "s"

    return {
        "1s_future": future_stem + "iu",
        "2s_future": future_stem + "i",
        "3s_future": third_person,
        "1p_future": future_stem + "ime",
        "2p_future": future_stem + "ite",
        "3p_future": third_person,
    }


def _get_infinitive_stem(infinitive: str) -> Optional[str]:
    """Strip the -ti suffix to get the infinitive stem.

    Returns None for reflexive verbs (-tis) and unrecognized forms.
    """
    if infinitive.endswith("ti") and not infinitive.endswith("tis"):
        return infinitive[:-2]
    return None


def _conjugate_conditional(infinitive: str) -> Optional[Dict[str, str]]:
    """Derive all conditional (tariamoji nuosaka) forms from the infinitive.

    The conditional is formed from the infinitive stem with these endings:
      1s: stem + čiau
      2s: stem + tum
      3s: stem + tų
      1p: stem + tume
      2p: stem + tumėte
      3p: stem + tų  (same as 3s)

    The plural endings are asymmetric on purpose. 1pl drops the -mė- (dirbtume,
    not dirbtumėme) because me+me is too repetitive; 2pl keeps it (dirbtumėte)
    because mė+te is not. buti follows the same pattern: būtume / būtumėte.
    """
    stem = _get_infinitive_stem(infinitive)
    if stem is None:
        return None
    return {
        "1s_conditional": stem + "čiau",
        "2s_conditional": stem + "tum",
        "3s_conditional": stem + "tų",
        "1p_conditional": stem + "tume",
        "2p_conditional": stem + "tumėte",
        "3p_conditional": stem + "tų",
    }


def _conjugate_imperative(infinitive: str) -> Optional[Dict[str, str]]:
    """Derive imperative (liepiamoji nuosaka) forms from the infinitive.

    The imperative is formed from the infinitive stem:
      2s: stem + k
      2p: stem + kite
    """
    stem = _get_infinitive_stem(infinitive)
    if stem is None:
        return None
    return {
        "2s_imperative": stem + "k",
        "2p_imperative": stem + "kite",
    }


def _conjugate_habitual_past(infinitive: str) -> Optional[Dict[str, str]]:
    """Derive the habitual past (būtasis dažninis laikas) from the infinitive.

    The habitual past is invariant across all persons: infinitive stem + davo.
    This form expresses repeated or habitual past action ("used to...").
    """
    stem = _get_infinitive_stem(infinitive)
    if stem is None:
        return None
    return {
        "habitual_past": stem + "davo",
    }


def _conjugate_reflexive(infinitive: str, present_3: str, past_3: str) -> Optional[Dict[str, str]]:
    """Derive suffix reflexives from their own principal parts, not a lexical base."""
    if not present_3.endswith("si") or not past_3.endswith("si"):
        return None
    plain_forms = conjugate(infinitive[:-1], present_3[:-2], past_3[:-2])
    if plain_forms is None:
        return None
    # Any shortening applies only at the end of the word, not before -is.
    plain_forms["3s_future"] = plain_forms["3p_future"] = _make_future_stem(infinitive[:-1])
    forms: Dict[str, str] = {}
    for form_key, plain_form in plain_forms.items():
        if form_key == "2s_conditional":
            reflexive_form = plain_form + "eisi"
        elif form_key.startswith(("1p_", "2p_")):
            reflexive_form = plain_form[:-1] + "ės"
        elif (
            form_key.startswith("1s_")
            and plain_form.endswith("u")
            and not plain_form.endswith("au")
        ):
            reflexive_form = plain_form + "osi"
        elif (
            form_key.startswith("2s_")
            and plain_form.endswith("i")
            and not plain_form.endswith(("ai", "ei"))
        ):
            reflexive_form = plain_form[:-1] + "iesi"
        elif form_key == "2s_imperative":
            reflexive_form = plain_form + "is"
        elif form_key in ("3s_future", "3p_future"):
            reflexive_form = plain_form + "is"
        else:
            reflexive_form = plain_form + "si"
        forms[form_key] = reflexive_form
    return forms


def conjugate(infinitive: str, present_3: str, past_3: str) -> Optional[Dict[str, str]]:
    """Generate all Lithuanian verb forms from three principal parts.

    Given the infinitive, 3rd person present, and 3rd person past,
    mechanically derives forms for present, past, future, conditional,
    imperative, and habitual past tenses (32 forms total).

    Note: 3rd person singular and plural are identical in Lithuanian,
    so both 3s and 3p keys are set to the same value for finite tenses.
    The conditional likewise has identical 3s/3p forms.
    The habitual past is invariant across all persons ("habitual_past").

    Args:
        infinitive: The infinitive form (e.g., "dirbti").
        present_3: The 3rd person present form (e.g., "dirba").
        past_3: The 3rd person past form (e.g., "dirbo").

    Returns:
        Dict mapping form keys to conjugated forms,
        or None if the verb cannot be conjugated mechanically
        (e.g., unrecognized endings).
    """
    # Hard-code būti — the only truly irregular Lithuanian verb
    if infinitive == "būti":
        return dict(_BUTI_FORMS)

    if infinitive.endswith("tis"):
        return _conjugate_reflexive(infinitive, present_3, past_3)

    present_forms = _conjugate_present(present_3)
    if present_forms is None:
        return None

    past_forms = _conjugate_past(past_3)
    if past_forms is None:
        return None

    future_forms = _conjugate_future(infinitive)
    conditional_forms = _conjugate_conditional(infinitive)
    imperative_forms = _conjugate_imperative(infinitive)
    habitual_past_forms = _conjugate_habitual_past(infinitive)

    all_forms: Dict[str, str] = {}
    all_forms.update(present_forms)
    all_forms.update(past_forms)
    all_forms.update(future_forms)
    if conditional_forms is not None:
        all_forms.update(conditional_forms)
    if imperative_forms is not None:
        all_forms.update(imperative_forms)
    if habitual_past_forms is not None:
        all_forms.update(habitual_past_forms)
    if infinitive in _IMPERSONAL_VERBS:
        return {
            form_key: form
            for form_key, form in all_forms.items()
            if not form_key.startswith(("1", "2"))
        }
    return all_forms


# Backward-compatible alias. ``conjugate`` is the standard cross-language
# entrypoint name; Lithuanian additionally requires the 3rd-person present and
# past principal parts as arguments.
conjugate_verb = conjugate

"""Rule-based French verb conjugation.

Generates conjugations mechanically for regular French verbs based on
their infinitive ending (-er, -ir, -re), with hard-coded forms for
common irregular verbs and automatic handling of compound verbs
(e.g. comprendre = com + prendre).

Regular patterns handled:
  - First group (-er): parler, with orthographic adjustments for
    -ger (manger), -cer (commencer), -yer (payer/nettoyer), and the
    common stem changes:
      * e -> è before silent endings / throughout the future
        (lever -> lève / lèverai, acheter -> achète / achèterai)
      * é -> è before silent present endings only
        (préférer -> préfère, future préférerai keeps the é)
      * consonant doubling for appeler / jeter type verbs
        (appelle / appellerai, jette / jetterai)
  - Second group (-ir with -iss-): finir, choisir, etc.
  - Third group (-re regular): vendre, attendre, etc.

Note: Some -ir verbs belong to the third group (e.g. partir, dormir)
and do NOT follow the -iss- pattern.  These are included in the
irregular verbs table.  An irregular verb that is not in the table is
declined (see ``is_unsupported_irregular``), never conjugated as if it were
regular: its forms have to be stored, and stored forms the rules cannot
reproduce are exported to data/release.

Usage:
    from langtools.fr.conjugation import conjugate

    result, success = conjugate("parler")
    if success:
        print(result.forms["1s_present"])  # "parle"
        print(result.forms["3p_future"])   # "parleront"
"""

import re
from typing import Dict, List, Optional, Tuple

from langtools.fr.types import VerbConjugation

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_PERSONS = ["1s", "2s", "3s", "1p", "2p", "3p"]

# Standard endings by tense
_PRESENT_ER = ["e", "es", "e", "ons", "ez", "ent"]
_PRESENT_IR2 = ["is", "is", "it", "issons", "issez", "issent"]
_PRESENT_RE = ["s", "s", "", "ons", "ez", "ent"]
_IMPERFECT = ["ais", "ais", "ait", "ions", "iez", "aient"]
_FUTURE = ["ai", "as", "a", "ons", "ez", "ont"]

# Indices in _PERSONS where the present-tense ending is "silent"
# (relevant for stem changes: y -> i / e -> è / consonant doubling before
# these endings)
_SILENT_PRESENT_INDICES = {0, 1, 2, 5}  # je, tu, il/elle, ils/elles

# Vowels (including accented forms and y) used when detecting -er stem changes.
_VOWELS = "aàâäeéèêëiîïoôöuùûüy"

# é before a consonant group that opens the next syllable changes like é before
# a single consonant: célébrer -> célèbre, sécher -> sèche, régner -> règne.
_E_ACUTE_STEM = re.compile(r"é(?:[bcdfgptv][rl]|ch|gn|gu|qu)$")

# -eler / -eter verbs that take è (gèle) rather than doubling their
# consonant (appelle).  Everything else in -eler/-eter doubles.
_ER_E_GRAVE_EXCEPTIONS = {
    # -eter
    "acheter",
    "racheter",
    "fureter",
    "haleter",
    "crocheter",
    "corseter",
    # -eler
    "geler",
    "congeler",
    "décongeler",
    "dégeler",
    "surgeler",
    "regeler",
    "peler",
    "celer",
    "déceler",
    "receler",
    "ciseler",
    "démanteler",
    "écarteler",
    "marteler",
    "modeler",
    "remodeler",
    "harceler",
}


def _is_consonant(ch: str) -> bool:
    """Return True for an alphabetic character that is not a vowel (or y)."""
    return ch.isalpha() and ch.lower() not in _VOWELS


# ---------------------------------------------------------------------------
# Helpers to assemble form dictionaries
# ---------------------------------------------------------------------------


def _make_forms(
    present: List[str],
    imperfect: List[str],
    future: List[str],
    pp_m: str,
    pp_f: str,
) -> Dict[str, str]:
    """Assemble the 20-form dictionary expected by VerbConjugation."""
    forms: Dict[str, str] = {}
    for i, person in enumerate(_PERSONS):
        forms[f"{person}_present"] = present[i]
        forms[f"{person}_impf"] = imperfect[i]
        forms[f"{person}_future"] = future[i]
    forms["pc_m"] = pp_m
    forms["pc_f"] = pp_f
    return forms


# Present participles not built from the nous stem (nous avons -> *avant).
_IRREGULAR_PRESENT_PARTICIPLES: Dict[str, str] = {
    "être": "étant",
    "avoir": "ayant",
    "savoir": "sachant",
}


def _add_non_finite_forms(infinitive: str, forms: Dict[str, str]) -> Dict[str, str]:
    """Add the infinitive, participle plurals and present participle to *forms*.

    The plurals follow the singulars: +s unless the form already ends in -s
    (pris), with the circumflex of dû dropped (dus).  A participle whose
    feminine equals its masculine (été) never agrees, so it is the same in
    every slot.
    """
    completed = dict(forms)
    completed["infinitive"] = infinitive
    pp_m = forms["pc_m"]
    pp_f = forms["pc_f"]
    if pp_m == pp_f:
        completed["pc_mp"] = pp_m
        completed["pc_fp"] = pp_f
    else:
        if pp_m.endswith(("s", "x")):
            completed["pc_mp"] = pp_m
        elif pp_m.endswith("û"):
            completed["pc_mp"] = pp_m[:-1] + "us"
        else:
            completed["pc_mp"] = pp_m + "s"
        completed["pc_fp"] = pp_f + "s"

    nous = forms["1p_present"]
    if infinitive in _IRREGULAR_PRESENT_PARTICIPLES:
        completed["present_participle"] = _IRREGULAR_PRESENT_PARTICIPLES[infinitive]
    elif nous.endswith("ons"):
        completed["present_participle"] = nous[:-3] + "ant"
    return completed


def _future_from_stem(stem: str) -> List[str]:
    return [stem + e for e in _FUTURE]


def _imperfect_from_stem(stem: str) -> List[str]:
    return [stem + e for e in _IMPERFECT]


# ---------------------------------------------------------------------------
# Regular conjugation helpers
# ---------------------------------------------------------------------------


def _conjugate_er(infinitive: str) -> Dict[str, str]:
    """First-group (-er) conjugation with orthographic and stem changes.

    Handles -ger / -cer softening, -yer (y -> i), and the e/é/doubling
    stem changes documented in the module docstring.
    """
    stem = infinitive[:-2]

    is_ger = stem.endswith("g")
    is_cer = stem.endswith("c")
    is_yer = stem.endswith("y")

    # Detect a stem-changing vowel: 'e' or 'é' sitting at stem[-2], i.e.
    # followed by exactly one consonant before the -er ending.  A stem ending
    # in two consonants (rester) keeps its stable /ɛ/ and never changes.
    change: Optional[str] = None  # "grave" (e->è) | "acute" (é->è) | "double"
    acute_ending = _E_ACUTE_STEM.search(stem)
    if acute_ending:
        change = "acute"
    elif len(stem) >= 2 and stem[-2] in ("e", "é") and _is_consonant(stem[-1]):
        if stem[-2] == "é":
            change = "acute"
        elif stem.endswith(("el", "et")):
            change = "grave" if infinitive in _ER_E_GRAVE_EXCEPTIONS else "double"
        else:
            change = "grave"

    # Stems used by the various changes (only meaningful when ``change`` set).
    # lev -> lèv ; préfér -> préfèr ; célébr -> célèbr
    vowel_index = acute_ending.start() if acute_ending else len(stem) - 2
    grave_stem = stem[:vowel_index] + "è" + stem[vowel_index + 1 :]
    double_stem = stem + stem[-1:]  # appel -> appell ; jet -> jett

    def _present_stem(index: int, ending: str) -> str:
        silent = index in _SILENT_PRESENT_INDICES
        if is_yer and silent:
            return stem[:-1] + "i"
        if change in ("grave", "acute") and silent:
            return grave_stem
        if change == "double" and silent:
            return double_stem
        if is_ger and ending.startswith("o"):
            return stem + "e"  # mangeons / protégeons
        if is_cer and ending.startswith("o"):
            return stem[:-1] + "ç"  # commençons / dépeçons
        return stem

    # -- present --
    present = [_present_stem(i, ending) + ending for i, ending in enumerate(_PRESENT_ER)]

    # -- imperfect (nous-present stem; only -ger/-cer softening applies) --
    imperfect: List[str] = []
    for ending in _IMPERFECT:
        s = stem
        if is_ger and ending.startswith("a"):
            s = stem + "e"  # mangeais
        elif is_cer and ending.startswith("a"):
            s = stem[:-1] + "ç"  # commençais
        # -yer/-e_er/-é_er keep their base stem before pronounced endings
        imperfect.append(s + ending)

    # -- future stem --
    if change == "grave":
        future_stem = grave_stem + "er"  # lèver / achèter
    elif change == "double":
        future_stem = double_stem + "er"  # appeller / jetter
    elif is_yer:
        future_stem = infinitive[:-3] + "ier"  # payer -> paier
    else:
        # "acute" (préférer) keeps its é in the future; plain -er/-ger/-cer
        # build the future on the full infinitive.
        future_stem = infinitive
    future = _future_from_stem(future_stem)

    # -- past participle (always built from the base stem) --
    pp_m = stem + "é"
    pp_f = stem + "ée"

    return _make_forms(present, imperfect, future, pp_m, pp_f)


def _conjugate_ir(infinitive: str) -> Dict[str, str]:
    """Second-group (-ir with -iss-) conjugation."""
    stem = infinitive[:-2]  # fin- from finir

    present = [stem + e for e in _PRESENT_IR2]
    imperfect = _imperfect_from_stem(stem + "iss")
    future = _future_from_stem(infinitive)
    pp_m = stem + "i"
    pp_f = stem + "ie"

    return _make_forms(present, imperfect, future, pp_m, pp_f)


def _conjugate_re(infinitive: str) -> Dict[str, str]:
    """Regular third-group (-re) conjugation (e.g. vendre)."""
    stem = infinitive[:-2]  # vend- from vendre

    present = [stem + e for e in _PRESENT_RE]
    imperfect = _imperfect_from_stem(stem)
    future_stem = infinitive[:-1]  # vendr- (drop final e)
    future = _future_from_stem(future_stem)
    pp_m = stem + "u"
    pp_f = stem + "ue"

    return _make_forms(present, imperfect, future, pp_m, pp_f)


# ---------------------------------------------------------------------------
# Irregular verbs — compact representation
# ---------------------------------------------------------------------------
# Each entry stores:
#   present   : 6-element list [1s, 2s, 3s, 1p, 2p, 3p]
#   future_stem: stem for the future tense (+ ai/as/a/ons/ez/ont)
#   pp        : (masculine, feminine) past participle
#   impf_stem : optional override; when absent, derived from present[3]
#               by stripping the final "-ons"

_IrregDict = Dict[str, Dict[str, object]]

_IRREGULAR_DATA: _IrregDict = {
    # ── être / avoir ─────────────────────────────────────────────
    "être": {
        "present": ["suis", "es", "est", "sommes", "êtes", "sont"],
        "future_stem": "ser",
        "pp": ("été", "été"),
        "impf_stem": "ét",
    },
    "avoir": {
        "present": ["ai", "as", "a", "avons", "avez", "ont"],
        "future_stem": "aur",
        "pp": ("eu", "eue"),
    },
    # ── aller ────────────────────────────────────────────────────
    "aller": {
        "present": ["vais", "vas", "va", "allons", "allez", "vont"],
        "future_stem": "ir",
        "pp": ("allé", "allée"),
    },
    # ── faire ────────────────────────────────────────────────────
    "faire": {
        "present": ["fais", "fais", "fait", "faisons", "faites", "font"],
        "future_stem": "fer",
        "pp": ("fait", "faite"),
    },
    "asseoir": {
        "present": ["assieds", "assieds", "assied", "asseyons", "asseyez", "asseyent"],
        "future_stem": "assiér",
        "pp": ("assis", "assise"),
    },
    # ── -oir verbs ───────────────────────────────────────────────
    "pouvoir": {
        "present": ["peux", "peux", "peut", "pouvons", "pouvez", "peuvent"],
        "future_stem": "pourr",
        "pp": ("pu", "pu"),
    },
    "vouloir": {
        "present": ["veux", "veux", "veut", "voulons", "voulez", "veulent"],
        "future_stem": "voudr",
        "pp": ("voulu", "voulue"),
    },
    "devoir": {
        "present": ["dois", "dois", "doit", "devons", "devez", "doivent"],
        "future_stem": "devr",
        "pp": ("dû", "due"),
    },
    "savoir": {
        "present": ["sais", "sais", "sait", "savons", "savez", "savent"],
        "future_stem": "saur",
        "pp": ("su", "sue"),
    },
    "recevoir": {
        "present": ["reçois", "reçois", "reçoit", "recevons", "recevez", "reçoivent"],
        "future_stem": "recevr",
        "pp": ("reçu", "reçue"),
    },
    "voir": {
        "present": ["vois", "vois", "voit", "voyons", "voyez", "voient"],
        "future_stem": "verr",
        "pp": ("vu", "vue"),
    },
    "prévoir": {
        "present": ["prévois", "prévois", "prévoit", "prévoyons", "prévoyez", "prévoient"],
        "future_stem": "prévoir",
        "pp": ("prévu", "prévue"),
    },
    # ── -ire verbs ───────────────────────────────────────────────
    "dire": {
        "present": ["dis", "dis", "dit", "disons", "dites", "disent"],
        "future_stem": "dir",
        "pp": ("dit", "dite"),
    },
    "écrire": {
        "present": ["écris", "écris", "écrit", "écrivons", "écrivez", "écrivent"],
        "future_stem": "écrir",
        "pp": ("écrit", "écrite"),
    },
    "lire": {
        "present": ["lis", "lis", "lit", "lisons", "lisez", "lisent"],
        "future_stem": "lir",
        "pp": ("lu", "lue"),
    },
    "conduire": {
        "present": [
            "conduis",
            "conduis",
            "conduit",
            "conduisons",
            "conduisez",
            "conduisent",
        ],
        "future_stem": "conduir",
        "pp": ("conduit", "conduite"),
    },
    # ── -re verbs (irregular) ────────────────────────────────────
    "battre": {
        "present": ["bats", "bats", "bat", "battons", "battez", "battent"],
        "future_stem": "battr",
        "pp": ("battu", "battue"),
    },
    "plaindre": {
        "present": ["plains", "plains", "plaint", "plaignons", "plaignez", "plaignent"],
        "future_stem": "plaindr",
        "pp": ("plaint", "plainte"),
    },
    "produire": {
        "present": ["produis", "produis", "produit", "produisons", "produisez", "produisent"],
        "future_stem": "produir",
        "pp": ("produit", "produite"),
    },
    "inscrire": {
        "present": ["inscris", "inscris", "inscrit", "inscrivons", "inscrivez", "inscrivent"],
        "future_stem": "inscrir",
        "pp": ("inscrit", "inscrite"),
    },
    "prendre": {
        "present": ["prends", "prends", "prend", "prenons", "prenez", "prennent"],
        "future_stem": "prendr",
        "pp": ("pris", "prise"),
    },
    "mettre": {
        "present": ["mets", "mets", "met", "mettons", "mettez", "mettent"],
        "future_stem": "mettr",
        "pp": ("mis", "mise"),
    },
    "connaître": {
        "present": [
            "connais",
            "connais",
            "connaît",
            "connaissons",
            "connaissez",
            "connaissent",
        ],
        "future_stem": "connaîtr",
        "pp": ("connu", "connue"),
    },
    "naître": {
        "present": ["nais", "nais", "naît", "naissons", "naissez", "naissent"],
        "future_stem": "naîtr",
        "pp": ("né", "née"),
    },
    "vivre": {
        "present": ["vis", "vis", "vit", "vivons", "vivez", "vivent"],
        "future_stem": "vivr",
        "pp": ("vécu", "vécue"),
    },
    "boire": {
        "present": ["bois", "bois", "boit", "buvons", "buvez", "boivent"],
        "future_stem": "boir",
        "pp": ("bu", "bue"),
    },
    "croire": {
        "present": ["crois", "crois", "croit", "croyons", "croyez", "croient"],
        "future_stem": "croir",
        "pp": ("cru", "crue"),
    },
    # ── -ir verbs (third group — NOT second group -iss-) ─────────
    "venir": {
        "present": ["viens", "viens", "vient", "venons", "venez", "viennent"],
        "future_stem": "viendr",
        "pp": ("venu", "venue"),
    },
    "tenir": {
        "present": ["tiens", "tiens", "tient", "tenons", "tenez", "tiennent"],
        "future_stem": "tiendr",
        "pp": ("tenu", "tenue"),
    },
    "partir": {
        "present": ["pars", "pars", "part", "partons", "partez", "partent"],
        "future_stem": "partir",
        "pp": ("parti", "partie"),
    },
    "sortir": {
        "present": ["sors", "sors", "sort", "sortons", "sortez", "sortent"],
        "future_stem": "sortir",
        "pp": ("sorti", "sortie"),
    },
    "dormir": {
        "present": ["dors", "dors", "dort", "dormons", "dormez", "dorment"],
        "future_stem": "dormir",
        "pp": ("dormi", "dormie"),
    },
    "sentir": {
        "present": ["sens", "sens", "sent", "sentons", "sentez", "sentent"],
        "future_stem": "sentir",
        "pp": ("senti", "sentie"),
    },
    "servir": {
        "present": ["sers", "sers", "sert", "servons", "servez", "servent"],
        "future_stem": "servir",
        "pp": ("servi", "servie"),
    },
    "mourir": {
        "present": ["meurs", "meurs", "meurt", "mourons", "mourez", "meurent"],
        "future_stem": "mourr",
        "pp": ("mort", "morte"),
    },
    "courir": {
        "present": ["cours", "cours", "court", "courons", "courez", "courent"],
        "future_stem": "courr",
        "pp": ("couru", "courue"),
    },
    "ouvrir": {
        "present": ["ouvre", "ouvres", "ouvre", "ouvrons", "ouvrez", "ouvrent"],
        "future_stem": "ouvrir",
        "pp": ("ouvert", "ouverte"),
    },
    "couvrir": {
        "present": ["couvre", "couvres", "couvre", "couvrons", "couvrez", "couvrent"],
        "future_stem": "couvrir",
        "pp": ("couvert", "couverte"),
    },
    "offrir": {
        "present": ["offre", "offres", "offre", "offrons", "offrez", "offrent"],
        "future_stem": "offrir",
        "pp": ("offert", "offerte"),
    },
    "souffrir": {
        "present": ["souffre", "souffres", "souffre", "souffrons", "souffrez", "souffrent"],
        "future_stem": "souffrir",
        "pp": ("souffert", "soufferte"),
    },
    # ── envoyer (irregular future) ───────────────────────────────
    "envoyer": {
        "present": ["envoie", "envoies", "envoie", "envoyons", "envoyez", "envoient"],
        "future_stem": "enverr",
        "pp": ("envoyé", "envoyée"),
    },
}

# ---------------------------------------------------------------------------
# Compound verbs — (prefix, base_infinitive)
# The conjugated forms are prefix + base_form for every cell.
# Only verbs that reliably follow this pattern are listed here.
# ---------------------------------------------------------------------------

_COMPOUND_VERBS: Dict[str, Tuple[str, str]] = {
    "reproduire": ("re", "produire"),
    # venir family
    "souvenir": ("sou", "venir"),
    "revenir": ("re", "venir"),
    "devenir": ("de", "venir"),
    "parvenir": ("par", "venir"),
    "prévenir": ("pré", "venir"),
    "survenir": ("sur", "venir"),
    "intervenir": ("inter", "venir"),
    "convenir": ("con", "venir"),
    # tenir family
    "retenir": ("re", "tenir"),
    "obtenir": ("ob", "tenir"),
    "maintenir": ("main", "tenir"),
    "appartenir": ("appar", "tenir"),
    "contenir": ("con", "tenir"),
    "soutenir": ("sou", "tenir"),
    "entretenir": ("entre", "tenir"),
    # prendre family
    "reprendre": ("re", "prendre"),
    "comprendre": ("com", "prendre"),
    "apprendre": ("ap", "prendre"),
    "surprendre": ("sur", "prendre"),
    "entreprendre": ("entre", "prendre"),
    # mettre family
    "permettre": ("per", "mettre"),
    "admettre": ("ad", "mettre"),
    "remettre": ("re", "mettre"),
    "soumettre": ("sou", "mettre"),
    "promettre": ("pro", "mettre"),
    "commettre": ("com", "mettre"),
    "transmettre": ("trans", "mettre"),
    # faire family
    "défaire": ("dé", "faire"),
    "refaire": ("re", "faire"),
    # dire family (only redire; contredire/interdire differ in 2p)
    "redire": ("re", "dire"),
    # écrire family
    "réécrire": ("ré", "écrire"),
    # lire family
    "relire": ("re", "lire"),
    "élire": ("é", "lire"),
    # voir family (NOT prévoir — its future is regular)
    "revoir": ("re", "voir"),
    # vivre family
    "survivre": ("sur", "vivre"),
    "revivre": ("re", "vivre"),
    # naître family
    "renaître": ("re", "naître"),
    # courir family
    "parcourir": ("par", "courir"),
    "secourir": ("se", "courir"),
    "concourir": ("con", "courir"),
    # ouvrir / couvrir family
    "rouvrir": ("r", "ouvrir"),
    "découvrir": ("dé", "couvrir"),
    "recouvrir": ("re", "couvrir"),
    # envoyer family
    "renvoyer": ("r", "envoyer"),
    # conduire family
    "reconduire": ("re", "conduire"),
    # connaître family
    "reconnaître": ("re", "connaître"),
    # recevoir family
    # partir / sortir / dormir / sentir / servir
    "repartir": ("re", "partir"),
    "ressortir": ("res", "sortir"),
    "endormir": ("en", "dormir"),
    "rendormir": ("ren", "dormir"),
    "ressentir": ("res", "sentir"),
    "consentir": ("con", "sentir"),
    "desservir": ("des", "servir"),
}

# ---------------------------------------------------------------------------
# Expanding irregular / compound data into full form dicts
# ---------------------------------------------------------------------------


def _impf_stem_for(entry: Dict[str, object]) -> str:
    """Return the imperfect stem for an irregular verb entry.

    Uses the explicit ``impf_stem`` override when present; otherwise
    derives it from the nous-present form by stripping *-ons*.
    """
    override = entry.get("impf_stem")
    if isinstance(override, str):
        return override
    present = entry["present"]
    assert isinstance(present, list)
    nous: str = present[3]
    if nous.endswith("ons"):
        return nous[:-3]
    return nous  # pragma: no cover – safety fallback


def _expand_irregular(entry: Dict[str, object]) -> Dict[str, str]:
    """Expand a compact irregular-verb entry into 20 forms."""
    present = entry["present"]
    assert isinstance(present, list)
    future_stem = entry["future_stem"]
    assert isinstance(future_stem, str)
    pp = entry["pp"]
    assert isinstance(pp, tuple)
    pp_m: str = pp[0]
    pp_f: str = pp[1]

    impf_stem = _impf_stem_for(entry)
    return _make_forms(
        present,
        _imperfect_from_stem(impf_stem),
        _future_from_stem(future_stem),
        pp_m,
        pp_f,
    )


def _expand_compound(prefix: str, base_entry: Dict[str, object]) -> Dict[str, str]:
    """Expand a compound verb by prefixing every form of its base."""
    present = base_entry["present"]
    assert isinstance(present, list)
    future_stem = base_entry["future_stem"]
    assert isinstance(future_stem, str)
    pp = base_entry["pp"]
    assert isinstance(pp, tuple)

    compound_present = [prefix + f for f in present]
    impf_stem = prefix + _impf_stem_for(base_entry)
    compound_future_stem = prefix + future_stem
    pp_m = prefix + pp[0]
    pp_f = prefix + pp[1]

    return _make_forms(
        compound_present,
        _imperfect_from_stem(impf_stem),
        _future_from_stem(compound_future_stem),
        pp_m,
        pp_f,
    )


# ---------------------------------------------------------------------------
# Verbs built on a stripped base: con-cevoir is not con + recevoir
# ---------------------------------------------------------------------------
# (prefix, base, part of the base to drop): "concevoir" is "con" + "recevoir"
# with its "re" removed, so "reçois" -> "conçois" and "recevr-" -> "concevr-".
# Listing these in _COMPOUND_VERBS built "conreçois".

_STEM_COMPOUNDS: Dict[str, Tuple[str, str, str]] = {
    "concevoir": ("con", "recevoir", "re"),
    "apercevoir": ("aper", "recevoir", "re"),
    "décevoir": ("dé", "recevoir", "re"),
    "percevoir": ("per", "recevoir", "re"),
}


def _strip_entry(entry: Dict[str, object], strip: str) -> Dict[str, object]:
    """Return a copy of an irregular entry with *strip* removed from each form."""

    def _cut(text: str) -> str:
        return text[len(strip) :] if text.startswith(strip) else text

    present = entry["present"]
    assert isinstance(present, list)
    future_stem = entry["future_stem"]
    assert isinstance(future_stem, str)
    pp = entry["pp"]
    assert isinstance(pp, tuple)
    stripped: Dict[str, object] = {
        "present": [_cut(form) for form in present],
        "future_stem": _cut(future_stem),
        "pp": (_cut(pp[0]), _cut(pp[1])),
    }
    impf_stem = entry.get("impf_stem")
    if isinstance(impf_stem, str):
        stripped["impf_stem"] = _cut(impf_stem)
    return stripped


# ---------------------------------------------------------------------------
# Conditional, present subjunctive, passé simple and imperative
# ---------------------------------------------------------------------------
# These are stored for reading running text (see forms_config
# VERB_MECHANICAL_FORMS).  All four derive from forms already built:
#   conditional  -- the future stem + the imperfect endings (parlerais)
#   subjunctive  -- the 3p present stem for je/tu/il/ils, the imperfect for
#                   nous/vous (viennent -> vienne, venions)
#   imperative   -- the present, with -es/-as dropping their s (parle, va)
#   passé simple -- a stem and one of four ending sets; regular verbs take
#                   theirs from the infinitive, irregular ones from the table
#                   below.  An irregular verb missing from it gets no passé
#                   simple rather than a guessed one.

_PASSE_SIMPLE_ENDINGS: Dict[str, List[str]] = {
    "a": ["ai", "as", "a", "âmes", "âtes", "èrent"],
    "i": ["is", "is", "it", "îmes", "îtes", "irent"],
    "u": ["us", "us", "ut", "ûmes", "ûtes", "urent"],
    "in": ["ins", "ins", "int", "înmes", "întes", "inrent"],
}

# Irregular-table verb -> (passé simple stem, ending set).
_IRREGULAR_PASSE_SIMPLE: Dict[str, Tuple[str, str]] = {
    "être": ("f", "u"),
    "avoir": ("e", "u"),
    "aller": ("all", "a"),
    "faire": ("f", "i"),
    "asseoir": ("ass", "i"),
    "pouvoir": ("p", "u"),
    "vouloir": ("voul", "u"),
    "devoir": ("d", "u"),
    "savoir": ("s", "u"),
    "recevoir": ("reç", "u"),
    "voir": ("v", "i"),
    "prévoir": ("prév", "i"),
    "dire": ("d", "i"),
    "écrire": ("écriv", "i"),
    "lire": ("l", "u"),
    "conduire": ("conduis", "i"),
    "battre": ("batt", "i"),
    "plaindre": ("plaign", "i"),
    "produire": ("produis", "i"),
    "inscrire": ("inscriv", "i"),
    "prendre": ("pr", "i"),
    "mettre": ("m", "i"),
    "connaître": ("conn", "u"),
    "naître": ("naqu", "i"),
    "vivre": ("véc", "u"),
    "boire": ("b", "u"),
    "croire": ("cr", "u"),
    "venir": ("v", "in"),
    "tenir": ("t", "in"),
    "partir": ("part", "i"),
    "sortir": ("sort", "i"),
    "dormir": ("dorm", "i"),
    "sentir": ("sent", "i"),
    "servir": ("serv", "i"),
    "mourir": ("mour", "u"),
    "courir": ("cour", "u"),
    "ouvrir": ("ouvr", "i"),
    "couvrir": ("couvr", "i"),
    "offrir": ("offr", "i"),
    "souffrir": ("souffr", "i"),
    "envoyer": ("envoy", "a"),
}

# Present subjunctives not built from the 3p present / imperfect stems.
_IRREGULAR_SUBJUNCTIVE: Dict[str, List[str]] = {
    "être": ["sois", "sois", "soit", "soyons", "soyez", "soient"],
    "avoir": ["aie", "aies", "ait", "ayons", "ayez", "aient"],
    "aller": ["aille", "ailles", "aille", "allions", "alliez", "aillent"],
    "faire": ["fasse", "fasses", "fasse", "fassions", "fassiez", "fassent"],
    "pouvoir": ["puisse", "puisses", "puisse", "puissions", "puissiez", "puissent"],
    "savoir": ["sache", "saches", "sache", "sachions", "sachiez", "sachent"],
    "vouloir": ["veuille", "veuilles", "veuille", "voulions", "vouliez", "veuillent"],
}

# Imperatives taken from the subjunctive rather than the present: (tu, nous, vous).
_IRREGULAR_IMPERATIVE: Dict[str, Tuple[str, str, str]] = {
    "être": ("sois", "soyons", "soyez"),
    "avoir": ("aie", "ayons", "ayez"),
    "savoir": ("sache", "sachons", "sachez"),
    "vouloir": ("veuille", "veuillons", "veuillez"),
}

_IMPERATIVE_PERSONS = ("2s", "1p", "2p")


def _compound_base(verb: str) -> Optional[Tuple[str, str, str]]:
    """Return ``(prefix, base, strip)`` when *verb* is built on another verb."""
    if verb in _COMPOUND_VERBS:
        prefix, base = _COMPOUND_VERBS[verb]
        return prefix, base, ""
    return _STEM_COMPOUNDS.get(verb)


def _passe_simple(verb: str) -> Optional[List[str]]:
    """Return the six passé simple forms of *verb*, or None when unknown."""
    stem: str
    ending_set: str
    compound = _compound_base(verb)
    if verb in _IRREGULAR_PASSE_SIMPLE:
        stem, ending_set = _IRREGULAR_PASSE_SIMPLE[verb]
    elif compound is not None and compound[1] in _IRREGULAR_PASSE_SIMPLE:
        prefix, base, strip = compound
        base_stem, ending_set = _IRREGULAR_PASSE_SIMPLE[base]
        if strip and base_stem.startswith(strip):
            base_stem = base_stem[len(strip) :]
        stem = prefix + base_stem
    elif verb in _IRREGULAR_FORMS:
        return None
    elif verb.endswith("er") and len(verb) > 2:
        stem = verb[:-2]
        endings = _PASSE_SIMPLE_ENDINGS["a"]
        forms: List[str] = []
        for ending in endings:
            # Soft g / c before a and â (mangeai, commençâmes), not before è.
            if stem.endswith("g") and ending[0] in "aâ":
                forms.append(stem + "e" + ending)
            elif stem.endswith("c") and ending[0] in "aâ":
                forms.append(stem[:-1] + "ç" + ending)
            else:
                forms.append(stem + ending)
        return forms
    elif verb.endswith(("ir", "re")) and len(verb) > 2:
        stem, ending_set = verb[:-2], "i"
    else:
        return None
    return [stem + ending for ending in _PASSE_SIMPLE_ENDINGS[ending_set]]


def _irregular_for(verb: str, table: Dict[str, List[str]]) -> Optional[List[str]]:
    """Look *verb* up in *table*, prefixing a compound's base (refaire -> refasse)."""
    if verb in table:
        return table[verb]
    compound = _compound_base(verb)
    if compound is not None and not compound[2] and compound[1] in table:
        return [compound[0] + form for form in table[compound[1]]]
    return None


def _add_derived_moods(verb: str, forms: Dict[str, str]) -> Dict[str, str]:
    """Add conditional, subjunctive, passé simple and imperative to *forms*.

    *verb* is the non-reflexive infinitive and *forms* its plain paradigm.
    A mood whose inputs are missing is left out rather than guessed.
    """
    completed = dict(forms)

    future_1s = forms.get("1s_future", "")
    if future_1s.endswith("ai"):
        for person, ending in zip(_PERSONS, _IMPERFECT):
            completed[f"{person}_cond"] = future_1s[:-2] + ending

    subjunctive = _irregular_for(verb, _IRREGULAR_SUBJUNCTIVE)
    if subjunctive is None:
        third_plural = forms.get("3p_present", "")
        impf_1p = forms.get("1p_impf", "")
        impf_2p = forms.get("2p_impf", "")
        if third_plural.endswith("ent") and impf_1p and impf_2p:
            stem = third_plural[:-3]
            subjunctive = [stem + "e", stem + "es", stem + "e", impf_1p, impf_2p, third_plural]
    if subjunctive is not None:
        for person, form in zip(_PERSONS, subjunctive):
            completed[f"{person}_subj"] = form

    passe_simple = _passe_simple(verb)
    if passe_simple is not None:
        for person, form in zip(_PERSONS, passe_simple):
            completed[f"{person}_ps"] = form

    imperative: Optional[Tuple[str, str, str]] = _IRREGULAR_IMPERATIVE.get(verb)
    if imperative is None:
        tu = forms.get("2s_present", "")
        nous = forms.get("1p_present", "")
        vous = forms.get("2p_present", "")
        if tu and nous and vous:
            # -er verbs, ouvrir-type verbs and aller lose the s: parle, ouvre, va.
            if tu.endswith(("es", "as")):
                tu = tu[:-1]
            imperative = (tu, nous, vous)
    if imperative is not None:
        for person, form in zip(_IMPERATIVE_PERSONS, imperative):
            completed[f"{person}_imp"] = form

    return completed


# ---------------------------------------------------------------------------
# Pre-built lookup table (populated once at import time)
# ---------------------------------------------------------------------------

_IRREGULAR_FORMS: Dict[str, Dict[str, str]] = {}

for _verb, _entry in _IRREGULAR_DATA.items():
    _IRREGULAR_FORMS[_verb] = _expand_irregular(_entry)

for _verb, (_prefix, _base) in _COMPOUND_VERBS.items():
    if _base in _IRREGULAR_DATA:
        _IRREGULAR_FORMS[_verb] = _expand_compound(_prefix, _IRREGULAR_DATA[_base])

for _verb, (_prefix, _base, _strip) in _STEM_COMPOUNDS.items():
    _IRREGULAR_FORMS[_verb] = _expand_compound(
        _prefix, _strip_entry(_IRREGULAR_DATA[_base], _strip)
    )

# clean up module-level loop variables
del _verb, _entry, _prefix, _base, _strip

# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


# The -re verbs that follow vendre.  Every other -re verb is irregular.
_REGULAR_RE_ENDINGS = ("andre", "endre", "ondre", "erdre", "ordre")

# Third-group -ir families.  The third group is closed (new -ir verbs all take
# -iss-), so matching its endings is enough to tell the two groups apart.
_IRREGULAR_IR_ENDINGS = (
    "oir",
    "enir",
    "quérir",
    "férir",
    "courir",
    "mourir",
    "ouvrir",
    "ffrir",
    "cueillir",
    "aillir",
    "bouillir",
    "dormir",
    "mentir",
    "sentir",
    "repentir",
    "partir",
    "sortir",
    "servir",
    "vêtir",
    "fuir",
    "gésir",
    "haïr",
    "ouïr",
)

# Second-group verbs that happen to end like one of the families above.
_REGULAR_IR_LOOKALIKES = frozenset(
    {
        "asservir",
        "assortir",
        "impartir",
        "jaillir",
        "rejaillir",
        "réassortir",
        "répartir",
    }
)


def is_unsupported_irregular(infinitive: str) -> bool:
    """True for an irregular verb the tables do not cover.

    The regular rules would produce plausible non-words for these (il ri, nous
    mentissons), so the conjugator declines them.  Expects a non-reflexive
    infinitive.
    """
    verb = infinitive.strip()
    if verb in _IRREGULAR_FORMS:
        return False
    if verb.endswith("re"):
        return not verb.endswith(_REGULAR_RE_ENDINGS) or verb.endswith("prendre")
    if verb.endswith(("ir", "ïr")):
        return verb.endswith(_IRREGULAR_IR_ENDINGS) and verb not in _REGULAR_IR_LOOKALIKES
    return False


def conjugate(infinitive: str) -> Optional[Dict[str, str]]:
    """Conjugate a French verb, returning a ``{form_key: form}`` dict or ``None``.

    This is the standard cross-language mechanical-conjugation entrypoint
    (matching ``langtools.<lang>.conjugation.conjugate`` in the other
    languages).  Use :func:`conjugate_detailed` when the confidence/notes
    metadata is needed.
    """
    conjugation, success = conjugate_detailed(infinitive)
    if not success or not conjugation.forms:
        return None
    if "infinitive" in conjugation.forms:
        return dict(conjugation.forms)
    return _add_derived_moods(
        conjugation.word, _add_non_finite_forms(conjugation.word, conjugation.forms)
    )


def conjugate_detailed(infinitive: str) -> Tuple[VerbConjugation, bool]:
    """Conjugate a French verb using rule-based logic.

    Returns ``(VerbConjugation, True)`` on success, or
    ``(VerbConjugation(word=infinitive), False)`` when the verb
    cannot be conjugated (unrecognised ending, or an irregular verb the
    tables do not cover).

    The function checks, in order:
      1. Hard-coded irregular and compound verbs
      2. Regular first-group  (-er)
      3. Regular second-group (-ir, with -iss-)
      4. Regular third-group  (-re)

    Irregular -ir and -re verbs missing from the tables are declined between
    steps 1 and 2 rather than conjugated by the regular rules.
    """
    verb = infinitive.strip().replace("’", "'")
    base_verb = verb[3:] if verb.startswith("se ") else verb[2:] if verb.startswith("s'") else None
    if base_verb is not None:
        # Defective: only third persons are used. Decline until partial
        # mechanical paradigms are supported rather than inventing je/nous.
        if base_verb == "ensuivre":
            return VerbConjugation(word=verb), False
        if not base_verb or any(char.isspace() for char in base_verb):
            return VerbConjugation(word=verb), False
        base_result, base_success = conjugate_detailed(base_verb)
        if not base_success or not base_result.forms:
            return VerbConjugation(word=verb), False
        reflexive_forms = _add_derived_moods(
            base_verb, _add_non_finite_forms(base_verb, base_result.forms)
        )
        clitics = {"1s": "me", "2s": "te", "3s": "se", "1p": "nous", "2p": "vous", "3p": "se"}
        # The affirmative imperative puts a stressed pronoun after the verb:
        # lève-toi, levons-nous, levez-vous.
        imperative_clitics = {"2s": "toi", "1p": "nous", "2p": "vous"}
        for form_key, form_value in list(reflexive_forms.items()):
            person = form_key.split("_", 1)[0]
            if form_key.endswith("_imp"):
                reflexive_forms[form_key] = f"{form_value}-{imperative_clitics[person]}"
                continue
            clitic = clitics.get(person)
            if form_key == "present_participle":
                clitic = "se"
            if clitic:
                elide = clitic in ("me", "te", "se") and (
                    form_value[0] in "aàâäeéèêëiîïoôöuùûüyœ"
                    or (
                        form_value.startswith("h")
                        # The citation form records whether h permits elision:
                        # s'habiller versus se hâter.
                        and verb.startswith("s'")
                    )
                )
                reflexive_forms[form_key] = (
                    clitic[0] + "'" + form_value if elide else clitic + " " + form_value
                )
        reflexive_forms["infinitive"] = verb
        return (
            VerbConjugation(
                word=verb,
                forms=reflexive_forms,
                confidence=base_result.confidence,
                notes="reflexive",
            ),
            True,
        )
    if any(char.isspace() for char in verb):
        return VerbConjugation(word=verb), False
    if not verb:
        return VerbConjugation(word=infinitive), False

    # 1. Irregular / compound lookup
    if verb in _IRREGULAR_FORMS:
        return (
            VerbConjugation(
                word=verb,
                forms=_IRREGULAR_FORMS[verb],
                confidence=1.0,
                notes="irregular",
            ),
            True,
        )

    if is_unsupported_irregular(verb):
        return VerbConjugation(word=verb), False

    # 2. Regular -er
    if verb.endswith("er") and len(verb) > 2:
        return (
            VerbConjugation(
                word=verb,
                forms=_conjugate_er(verb),
                confidence=1.0,
                notes="regular -er",
            ),
            True,
        )

    # 3. Regular -ir (second group, with -iss-)
    if verb.endswith("ir") and len(verb) > 2:
        return (
            VerbConjugation(
                word=verb,
                forms=_conjugate_ir(verb),
                confidence=1.0,
                notes="regular -ir (second group)",
            ),
            True,
        )

    # 4. Regular -re
    if verb.endswith("re") and len(verb) > 2:
        return (
            VerbConjugation(
                word=verb,
                forms=_conjugate_re(verb),
                confidence=1.0,
                notes="regular -re",
            ),
            True,
        )

    return VerbConjugation(word=verb), False


def is_known_irregular(infinitive: str) -> bool:
    """Return True if the verb is in the irregular / compound table."""
    return infinitive.strip() in _IRREGULAR_FORMS


def list_irregular_verbs() -> List[str]:
    """Return a sorted list of all irregular and compound verbs handled."""
    return sorted(_IRREGULAR_FORMS.keys())

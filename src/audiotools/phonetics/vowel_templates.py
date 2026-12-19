"""Vowel formant templates and the nearest-template vowel classifier."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Dict, Iterable, List, Tuple

import numpy as np

# Cardinal vowel chart (approximate F1, F2 in Hz for an average adult).
# Used to label vowel segments. Picks nearest in (F1, F2) space.
CARDINAL_VOWELS = {
    "i": (310, 2200),  # beet
    "ɪ": (400, 1900),  # bit
    "e": (475, 2100),  # bait-ish
    "ɛ": (550, 1800),  # bet
    "æ": (700, 1700),  # bat
    "ɑ": (720, 1100),  # father
    "ɔ": (600, 900),  # bought
    "o": (500, 850),  # boat-ish
    "ʊ": (450, 950),  # book
    "u": (320, 800),  # boot
    "ʌ": (600, 1200),  # but
    "ə": (500, 1500),  # schwa
}

# Measured vowel references: (F1, F2) in Hz at 20% and at 80% of the vowel,
# so diphthongs and the inherent drift of English vowels are part of the
# template. A vowel is labeled by the nearest template in log-Hz space,
# over both time points (Hillenbrand et al. 1995 showed two time samples
# classify better than one steady-state point).
#
# Sources:
#   English: Hillenbrand, Getty, Clark & Wheeler (1995), JASA 97:3099,
#     means of 45 men / 48 women, /hVd/ words, columns "20%" and "80%".
#   /a/ and the Spanish set: Bradlow (1995), JASA 97:1916, 4 Spanish men
#     (one steady value, used at both points). Women: scaled by the
#     Hillenbrand women/men ratio for /ɑ/ (F1 x1.22, F2 x1.17).
#   /aɪ/ /aʊ/ /ɔɪ/: composed. Onset = the measured /a/ or /ɔ/ above,
#     offset = Hillenbrand's 20% value for /ɪ/ or /ʊ/; American /aɪ/ ends
#     near [ɪ] (Shport et al., ICPhS 2023).
VowelTemplate = Tuple[Tuple[float, float], Tuple[float, float]]

_EN_MALE: Dict[str, VowelTemplate] = {
    "i": ((346, 2312), (343, 2317)),
    "ɪ": ((434, 2032), (466, 1841)),
    "eɪ": ((479, 2089), (400, 2229)),
    "ɛ": ((584, 1817), (561, 1745)),
    "æ": ((592, 1923), (632, 1720)),
    "ɑ": ((754, 1304), (706, 1461)),
    "ɔ": ((654, 1020), (658, 1265)),
    "oʊ": ((511, 936), (435, 898)),
    "ʊ": ((468, 1122), (483, 1490)),
    "u": ((385, 1015), (368, 1028)),
    "ʌ": ((622, 1181), (574, 1493)),
    "ɝ": ((485, 1371), (442, 1484)),
    "aɪ": ((638, 1353), (434, 2032)),
    "aʊ": ((638, 1353), (468, 1122)),
    "ɔɪ": ((654, 1020), (434, 2032)),
}
_EN_FEMALE: Dict[str, VowelTemplate] = {
    "i": ((446, 2755), (429, 2760)),
    "ɪ": ((482, 2378), (533, 2167)),
    "eɪ": ((534, 2514), (447, 2693)),
    "ɛ": ((728, 2089), (672, 2038)),
    "æ": ((677, 2335), (808, 1924)),
    "ɑ": ((930, 1521), (853, 1735)),
    "ɔ": ((804, 1180), (812, 1576)),
    "oʊ": ((603, 1078), (472, 996)),
    "ʊ": ((517, 1225), (567, 1753)),
    "u": ((465, 1139), (447, 1116)),
    "ʌ": ((762, 1402), (663, 1831)),
    "ɝ": ((536, 1586), (495, 1690)),
    "aɪ": ((778, 1583), (482, 2378)),
    "aʊ": ((778, 1583), (517, 1225)),
    "ɔɪ": ((804, 1180), (482, 2378)),
}


def _static(values: Dict[str, Tuple[float, float]]) -> Dict[str, VowelTemplate]:
    return {sym: (f, f) for sym, f in values.items()}


_ES_MALE = _static(
    {
        "i": (286, 2147),
        "e": (458, 1814),
        "a": (638, 1353),
        "o": (460, 1019),
        "u": (322, 992),
    }
)
# Martínez Celdrán (2007), Peninsular Spanish women, as reproduced in
# secondary sources (Bradlow measured men only).
_ES_FEMALE = _static(
    {
        "i": (369, 2685),
        "e": (576, 2367),
        "a": (886, 1712),
        "o": (586, 1201),
        "u": (390, 937),
    }
)

# Mandarin monophthongs: PACLIC 2006 paper Y06-1037, Table 3 (212 female /
# 126 male broadcasting students, isolated vowels, LPC with trajectory
# tracking). ɿ follows z c s, ʅ follows zh ch sh r.
_ZH_MONO_MALE: Dict[str, Tuple[float, float]] = {
    "i": (279, 2240),
    "u": (342, 701),
    "y": (280, 1992),
    "o": (532, 817),
    "ɤ": (501, 1163),
    "a": (795, 1168),
    "ɿ": (355, 1410),
    "ʅ": (351, 1719),
    "ə": (525, 1179),
    "ɛ": (705, 1789),
}
_ZH_MONO_FEMALE: Dict[str, Tuple[float, float]] = {
    "i": (311, 2871),
    "u": (354, 762),
    "y": (305, 2411),
    "o": (654, 947),
    "ɤ": (622, 1334),
    "a": (952, 1371),
    "ɿ": (399, 1762),
    "ʅ": (416, 2092),
    "ə": (656, 1370),
    "ɛ": (856, 2119),
}
# Mandarin diphthongs, composed from the monophthongs above (onset at 20%,
# offset at 80%), as for the English /aɪ/: ai, ei, ao, ou falling; ia, ie,
# ua, uo, üe rising.
_ZH_DIPHTHONGS = {
    "ai": ("a", "i"),
    "ei": ("ɛ", "i"),
    "au": ("a", "u"),
    "ou": ("o", "u"),
    "ia": ("i", "a"),
    "iɛ": ("i", "ɛ"),
    "ua": ("u", "a"),
    "uo": ("u", "o"),
    "yɛ": ("y", "ɛ"),
}


def _zh_templates(mono: Dict[str, Tuple[float, float]]) -> Dict[str, VowelTemplate]:
    out = _static(mono)
    for sym, (onset, offset) in _ZH_DIPHTHONGS.items():
        out[sym] = (mono[onset], mono[offset])
    return out


VOWEL_TEMPLATES: Dict[Tuple[str, str], Dict[str, VowelTemplate]] = {
    ("en", "male"): _EN_MALE,
    ("en", "female"): _EN_FEMALE,
    ("es", "male"): _ES_MALE,
    ("es", "female"): _ES_FEMALE,
    ("zh", "male"): _zh_templates(_ZH_MONO_MALE),
    ("zh", "female"): _zh_templates(_ZH_MONO_FEMALE),
}

# Provisional oral vowel inventories. These share acoustic targets rather
# than claiming measured means for each language. Length, stress, and
# nasality are not identifiable from these two formant samples alone.
# Each glide uses its first and last symbol as the two trajectory targets.
_PROVISIONAL_VOWELS: Dict[str, Tuple[str, Tuple[str, ...]]] = {
    "fr": ("iyueøoɛœɔəa", ()),
    "lt": ("iɪeuʊoæɛaɑ", ("ai", "au", "ei", "ie", "uo", "ui")),
    "de": ("iɪyʏeɛøœaəɐoɔuʊ", ("aɪ", "aʊ", "ɔʏ")),
    "pt": ("ieɛɐaɔouɨ", ("aj", "aw", "ɐj", "oj", "ɛw", "ew", "iw", "uj")),
    "pt-br": ("ieɛɐaɔou", ("aj", "aw", "ej", "oj", "ɛw", "ew", "iw", "uj")),
    "nl": ("iɪyeɛøəaɑɔou", ("ɛi", "œy", "ɑu")),
    "it": ("ieɛaɔou", ()),
    "sv": ("iɪyʏʉɵueɛæøœɑaɔoʊə", ()),
}


def _provisional_templates(language: str, sex: str) -> Dict[str, VowelTemplate]:
    """Bootstrap uncalibrated languages from shared F1/F2 landmarks."""
    spanish = VOWEL_TEMPLATES[("es", sex)]
    english = VOWEL_TEMPLATES[("en", sex)]
    mandarin = VOWEL_TEMPLATES[("zh", sex)]
    points = {symbol: target[0] for symbol, target in spanish.items()}
    for symbol in ("ɪ", "ɛ", "ʊ", "ɑ", "æ"):
        points[symbol] = english[symbol][0]
    points["y"] = mandarin["y"][0]
    # Approximate intermediate targets, in Hz, scaled for higher voices.
    scale = 1.0 if sex == "male" else 1.2
    for symbol, (f1, f2) in {
        "ø": (400, 1600),
        "œ": (550, 1500),
        "ʏ": (395, 1700),
        "ɔ": (580, 950),
        "ə": (490, 1400),
        "ɐ": (590, 1450),
        "ɨ": (320, 1500),
        "ʉ": (315, 1350),
        "ɵ": (430, 1250),
    }.items():
        points[symbol] = (f1 * scale, f2 * scale)
    points["j"], points["w"] = points["i"], points["u"]
    vowels, glides = _PROVISIONAL_VOWELS[language]
    targets = _static({symbol: points[symbol] for symbol in vowels})
    for glide in glides:
        targets[glide] = (points[glide[0]], points[glide[-1]])
    return targets


for _language in _PROVISIONAL_VOWELS:
    for _sex in ("male", "female"):
        VOWEL_TEMPLATES[(_language, _sex)] = _provisional_templates(_language, _sex)


# Vowels that only occur straight after a sibilant initial: the Mandarin
# apical vowels follow z c s zh ch sh r. Elsewhere they are not offered;
# their templates sit mid-space and otherwise absorb centralized readings
# of other vowels. Uses the segmenter's own previous segment (FRICATIVE or
# STOP-BURST, the latter covering affricates), not the text.
AFTER_SIBILANT_ONLY: Dict[str, set] = {"zh": {"ɿ", "ʅ"}}

# Mean F0 below this is treated as a male voice when picking templates.
MALE_F0_CEILING_HZ = 165.0

# Where in a vowel segment the onset and offset points are read. The
# templates are Hillenbrand's 20%/80% values, but his /hVd/ words have
# almost no onset transition; in real words stops and nasals pull F1 down
# at the vowel edges, so the measured points sit further inside.
VOWEL_ONSET_FRAC = 0.2
VOWEL_OFFSET_FRAC = 0.8


def _nearest_vowel(f1: float, f2: float) -> str:
    """Return IPA label of nearest cardinal vowel in log-formant space."""
    if f1 <= 0 or f2 <= 0:
        return "?"
    best = "?"
    best_d = float("inf")
    for sym, (rf1, rf2) in CARDINAL_VOWELS.items():
        # log-Hz distance approximates perceptual distance better than Hz.
        d = (np.log(f1) - np.log(rf1)) ** 2 + (np.log(f2) - np.log(rf2)) ** 2
        if d < best_d:
            best_d = d
            best = sym
    return best


VowelProfile = Tuple[Tuple[str, VowelTemplate], ...]


def load_vowel_profile(path: Path) -> VowelProfile:
    """Read English exemplars in Hz, with no filename or word lookup."""
    rows = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(rows, list) or not rows:
        raise ValueError("Expected a nonempty list of English vowel exemplars")
    profile: List[Tuple[str, VowelTemplate]] = []
    for row in rows:
        if (
            not isinstance(row, list)
            or len(row) != 5
            or not isinstance(row[0], str)
            or row[0] not in _EN_MALE
        ):
            raise ValueError("Expected [IPA, F1_20, F2_20, F1_80, F2_80]")
        if not all(type(n) in (int, float) and 0 < n < 10000 for n in row[1:]):
            raise ValueError("Expected positive formant frequencies below 10000 Hz")
        symbol, a, b, c, d = row
        profile.append((symbol, ((a, b), (c, d))))
    return tuple(profile)


def _classify_vowel_trajectory(
    p20: Tuple[float, float],
    p80: Tuple[float, float],
    templates: Iterable[Tuple[str, VowelTemplate]],
) -> str:
    """Nearest template over both time points, in log-Hz space."""
    best = "?"
    best_d = float("inf")
    for sym, (t20, t80) in templates:
        d = 0.0
        for (f1, f2), (r1, r2) in ((p20, t20), (p80, t80)):
            d += (np.log(f1) - np.log(r1)) ** 2 + (np.log(f2) - np.log(r2)) ** 2
        if d < best_d:
            best_d = d
            best = sym
    return best

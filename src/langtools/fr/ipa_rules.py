"""French spelling to broad IPA.

Conventions:

* No stress mark: French stress falls on the last syllable of the phrase.
* A schwa is dropped where everyday speech drops it (samedi /samdi/) and kept in
  a first syllable or between consonant clusters (appartement /apaʁtəmɑ̃/).
* brun keeps /œ̃/, and patte and pâte share /a/.
* Words are read alone, so there is no liaison.

Reading happens in two steps.  ``_mark_ending`` decides which final letters are
silent, writing a silent e as ``_`` (the consonant before it is heard) and
silent consonants as ``-`` (they still close a nasal vowel).  Then ``_RULES``
is tried in order at each position.  Words the rules cannot get right are in
``_WORDS``.  A few endings can be read two ways depending on the word;
``_doubts`` names them.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

from langtools.word_to_ipa import IpaResult, join_words

VERB_ENT = "final -ent is silent in a verb form"
FINAL_CONSONANT = "final consonant may or may not be silent"
LOANWORD = "loanword spelling"

_READABLE = re.compile(r"[a-zàâäçéèêëîïôöùûüÿœæ]+")
_VOWELS = "aeiouyàâäéèêëîïôöùûüÿœæ"

_WORDS: Dict[str, str] = {
    "à": "a",
    "abbaye": "abei",
    "août": "ut",
    "aiguille": "eɡɥij",
    "alcool": "alkɔl",
    "autochtone": "otɔktɔn",
    "automne": "otɔn",
    "baptême": "batɛm",
    "cacahuète": "kakawɛt",
    "bidonville": "bidɔ̃vil",
    "chaos": "kao",
    "charisme": "kaʁism",
    "dehors": "dəɔʁ",
    "vingtième": "vɛ̃tjɛm",
    "chef": "ʃɛf",
    "chrétien": "kʁetjɛ̃",
    "chrétienne": "kʁetjɛn",
    "clef": "kle",
    "cuiller": "kɥijɛʁ",
    "cuillère": "kɥijɛʁ",
    "cuillerée": "kɥijəʁe",
    "dix": "dis",
    "donc": "dɔ̃k",
    "doigt": "dwa",
    "est": "ɛst",
    "et": "e",
    "eu": "y",
    "examen": "ɛɡzamɛ̃",
    "faon": "fɑ̃",
    "femme": "fam",
    "fils": "fis",
    "fier": "fjɛʁ",
    "gars": "ɡa",
    "gentil": "ʒɑ̃ti",
    "gentille": "ʒɑ̃tij",
    "hier": "jɛʁ",
    "huit": "ɥit",
    "huitième": "ɥitjɛm",
    "jean": "dʒin",
    "jeans": "dʒins",
    "longtemps": "lɔ̃tɑ̃",
    "lys": "lis",
    "messieurs": "mesjø",
    "mille": "mil",
    "million": "miljɔ̃",
    "milliard": "miljaʁ",
    "millier": "milje",
    "moelle": "mwal",
    "moelleuse": "mwaløz",
    "moelleux": "mwalø",
    "monsieur": "məsjø",
    "neuf": "nœf",
    "oignon": "ɔɲɔ̃",
    "oui": "wi",
    "ouest": "wɛst",
    "paon": "pɑ̃",
    "parfum": "paʁfœ̃",
    "pays": "pei",
    "paysage": "peizaʒ",
    "paysan": "peizɑ̃",
    "paysanne": "peizan",
    "poêle": "pwal",
    "pizza": "pidza",
    "poids": "pwa",
    "plus": "ply",
    "pouls": "pu",
    "quand": "kɑ̃",
    "que": "kə",
    "second": "səɡɔ̃",
    "seconde": "səɡɔ̃d",
    "secondaire": "səɡɔ̃dɛʁ",
    "sens": "sɑ̃s",
    "sept": "sɛt",
    "septième": "sɛtjɛm",
    "six": "sis",
    "soixante": "swasɑ̃t",
    "solennellement": "sɔlanɛlmɑ̃",
    "sculpture": "skyltyʁ",
    "sculpteur": "skyltœʁ",
    "sculpter": "skylte",
    "solennel": "sɔlanɛl",
    "steak": "stɛk",
    "temps": "tɑ̃",
    "tennis": "tenis",
    "tous": "tus",
    "tranquille": "tʁɑ̃kil",
    "ville": "vil",
    "village": "vilaʒ",
    "villa": "vila",
    "wagon": "vaɡɔ̃",
    "week": "wik",
    "yaourt": "jauʁt",
    "zinc": "zɛ̃ɡ",
}

# Words whose last consonant goes against the usual rule for that letter.
_HEARD_FINAL = frozenset(
    """
    as atlas hélas pancréas vasistas gas texas madras judas
    os cosmos tétanos albatros rhinocéros thermos chaos pathos tournedos
    bis iris oasis lis maïs métis cassis pénis clitoris vis pubis
    aloès palmarès cacatoès mars ours laps biceps triceps forceps reps
    brut net but août déficit transit granit dot mat mazout scout kit chut zut foot
    internet accessit inuit prétérit coït azimut rut sprint yacht
    sud bled raid stand fjord weekend caïd lad
    chips
    gang zigzag blog iceberg grog tag gag
    gaz quiz fez
    mer hiver fer cher ver cancer enfer amer super leader poster hamster éther
    reporter joker poker laser scanner soccer ester hier cutter master bunker gangster
    islam harem intérim tandem macadam imam requiem idem
    abdomen spécimen pollen lichen hymen gluten dolmen cyclamen
    barman gentleman superman clown
    """.split()
)
_SILENT_FINAL = frozenset(
    """
    jus plus dessus refus abus obus confus inclus exclus intrus talus nus pus reclus
    tabac estomac porc croc accroc caoutchouc clerc marc escroc broc
    outil fusil persil sourcil nombril cul soûl chenil coutil
    nerf cerf plomb aplomb surplomb
    aspect respect suspect prompt exempt
    """.split()
)

# (pattern, sound).  Tried in order; the first match wins.
_N = r"(?=[bcçdfgjklpqrstvwxz-]|$)"  # a following n or m makes the vowel nasal
_V = f"(?=[{_VOWELS}])"
_AFTER_CLUSTER = r"(?<=[bcdfgptv][lr])"
_RULES: List[Tuple[re.Pattern[str], str]] = [
    (re.compile(pattern), sound)
    for pattern, sound in [
        # --- silent endings
        (r"[_-]+", ""),
        # --- vowel + il(l)
        (r"(?<=[cg])ueil(?:l(?:i(?=[eèé]))?)?", "œj"),
        (r"œil(?:l)?", "œj"),
        (r"(?:eu|œu)il(?:li(?=er)|l)?", "œj"),
        (r"ouill|ouil(?=[-]?$)", "uj"),
        (r"[aâ]ill|ail(?=[-]?$)", "aj"),
        (r"eill|eil(?=[-]?$)", "ɛj"),
        (r"(?<=[cgq])uill(?=i)", "ɥij"),
        (r"(?<!q)(?<!g)uill", "ɥij"),
        (r"^ill|(?<=dist)ill|(?<=énic)ill", "il"),
        (r"(?<=^m)ill(?=[ieé])", "il"),
        (r"(?<=ch)ill|(?<=[bcdfgjklmnpqrstvz])ill|(?<=[qg]u)ill", "ij"),
        # --- nasal vowels
        (rf"ïn{_N}", "ɛ̃"),
        (rf"oin{_N}", "wɛ̃"),
        (rf"(?:ai|ei)[mn]{_N}", "ɛ̃"),
        (rf"(?<=[bcdfgptv][lr])ien{_N}", "ijɛ̃"),
        (r"ien(?=-?$)", "jɛ̃"),
        (r"(?<=[vt])ien(?=dr)|(?<=b)ien(?=[tfv])", "jɛ̃"),
        (r"(?<=[éyï])en(?=-?$)", "ɛ̃"),
        (r"(?<=^p)en(?=ta)|(?<=ag)en(?=da)|(?<=app)en(?=di)|(?<=b)en(?=z)", "ɛ̃"),
        (r"(?<=plac)en(?=t)|(?<=cons)en(?=s)", "ɛ̃"),
        (rf"^en(?=ivr|orgu|amour)|^emm(?=[eêaiéu])", "ɑ̃M"),
        (r"^enn(?=u|o)", "ɑ̃n"),
        (rf"(?:e|a|â)[mn]{_N}|aen{_N}", "ɑ̃"),
        (rf"(?:i|y|î)[mn]{_N}", "ɛ̃"),
        (rf"(?:o)[mn]{_N}", "ɔ̃"),
        (r"um(?=-?$)", "ɔm"),
        (rf"(?<!e)u[mn]{_N}", "œ̃"),
        (rf"eun{_N}", "œ̃"),
        # --- vowel groups
        (r"eaux?|aux?(?=$)", "o"),
        (r"au(?=r)", "ɔ"),
        (r"au", "o"),
        (r"aï(?=[_-]*$)", "aj"),
        (r"aî|ai", "ɛ"),
        (rf"ay{_V}", "ɛj"),
        (r"ay|ey(?=-?$)", "ɛ"),
        (rf"ey{_V}", "ɛj"),
        (r"ei|eî", "ɛ"),
        (rf"oy{_V}", "waj"),
        (r"oi|oî|oy", "wa"),
        (rf"uy{_V}", "ɥij"),
        (r"(?:eu|œu|eû)(?=[-_]*$)", "ø"),
        (r"(?:eu|œu)(?=s[_eaoi]|t[ier_]|dr|x|z|ch)|eû", "ø"),
        (r"eu|œu", "œ"),
        (r"œ(?=[bcdfglmnpstz][aeiouyé])", "e"),
        (r"œ|æ", "ɛ"),
        (r"oo(?=[dfklmnt]|p[_-]*$)", "u"),
        (r"oo(?=-?$)", "o"),
        (rf"{_AFTER_CLUSTER}(?:ou|oû)", "u"),
        (r"(?:ou)(?=[aeéèêiï])(?!ie?[_-]*$)", "w"),
        (r"ou|où|oû", "u"),
        (r"(?<!^)(?<![gq])u(?=i)", "ɥ"),
        # --- e
        (r"(?<=^[a-z])e$", "ə"),
        (r"e(?=mmen-$)", "a"),
        (rf"(?:(?<=^int)|(?<=^hyp)|(?<=^sup))e(?=r[{_VOWELS}])", "ɛ"),
        (r"é", "e"),
        (r"[èêë]", "ɛ"),
        (r"(?<=^[lmtdsc])e(?=-$)", "e"),
        (r"e(?=-?$)", "ɛ"),
        (r"(?<=^r)e(?=ss)|(?<=^d)e(?=ssous|ssus)", "ə"),
        (r"^e(?=(?:ff|ss|sc[eéh]))", "e"),
        (r"(?<=^d)e(?=ss)", "e"),
        (r"e(?=(?:ch|ph|th|gn|[bcdfgptv][lr])[_aeiouyéèêâôûîàœ])", "ə"),
        (r"e(?=(?:[bcçdfghjklmnpqrstvz]{2}|x|c-?$|[bcdfgklmnpqrstvz]-?_?$))", "ɛ"),
        (r"e", "ə"),
        # --- glides and single vowels
        (rf"{_AFTER_CLUSTER}[iy]{_V}", "ij"),
        (rf"(?<=[{_VOWELS}])[ïy]{_V}", "j"),
        (rf"[iy]{_V}", "j"),
        (r"[iîïyÿ]", "i"),
        (r"[aàâä]", "a"),
        (r"ô", "o"),
        (r"o(?=-?$)|o(?=s[eiéa_][^s]*$)|o(?=tion)", "o"),
        (r"[oö]", "ɔ"),
        (rf"(?<![bcdfgptv][lr])u(?=[aeéèêo])", "ɥ"),
        (r"[uûüù]", "y"),
        # --- consonants
        (r"ch(?=[rln])|(?<=or)ch(?=[ie]d|es)|(?<=é)ch(?=o[_-]*$)|(?<=^)ch(?=œu|or|ao|ol)", "k"),
        (r"(?<=ps[yi])ch(?=[oiéè])|(?<=mito)ch|(?<=ar)ch(?=éo|aï)|(?<=te)ch(?=n)", "k"),
        (r"sch|ch|(?<!^dé)sh", "ʃ"),
        (r"cc(?=[eiéèêy])", "ks"),
        (r"sc(?=[eiéèêy_])|ç|c(?=[eiéèêëîïy_](?!$)|_$|[eiéèy])", "s"),
        (r"(?<=^a)qu(?=a)|(?<=é)qu(?=a[t-])|^qu(?=ad(?!rill)|art?z|atuor)", "kw"),
        (r"cqu|ck|cc|qu|[ckq]", "k"),
        (r"(?<=dia)gn|(?<=sta)gn|(?<=ma)gn(?=um)|(?<=co)gn(?=it)|^gn", "ɡn"),
        (r"gn", "ɲ"),
        (r"gg(?=[eé])", "ɡʒ"),
        (r"ge(?=[aoâô])|g(?=[eiéèêîy_])", "ʒ"),
        (r"gu(?=a)", "ɡw"),
        (r"(?<=lin)gu(?=is)", "ɡɥ"),
        (r"gu(?=[eiéèêîy_])|gg|g", "ɡ"),
        (r"(?<=dam)n|m(?=n(?<=damn))", "n"),
        (r"j", "ʒ"),
        (r"ph", "f"),
        (r"b(?=[st])", "p"),
        (r"p(?=t)(?<=comp)|p(?=t)(?<=^bap)", ""),
        (r"th", "t"),
        (r"(?<![sx])ti(?=on)", "sj"),
        (r"(?<![sx])ti(?=el|eu[xs-]|al|aux|enc|air_|emmen-|um)|(?<=[aou])ti(?=an-$)", "sj"),
        (r"(?<=^ini)ti(?=a)", "sj"),
        (r"(?<=a)ti(?=_)|(?<=é)ti(?=_)|(?<=iner)ti(?=_)", "si"),
        (r"(?<=p)ti(?=en)", "sj"),
        (rf"(?<=tran)s{_V}", "z"),
        # A prefix keeps its s sharp: antisémite, homosexuel (but chromosome).
        (rf"(?<=éro|omo|nti|uto|oto|cro|éco|ono|élé)(?<!chromo)s{_V}", "s"),
        (rf"(?<=[{_VOWELS}])s(?=[{_VOWELS}_h])", "z"),
        (rf"(?:(?<=^e)|(?<=^he)|(?<=^ine)|(?<=[éo]e))x(?=h?[{_VOWELS}])", "ɡz"),
        (r"(?:(?<=^deu)|(?<=^di)|(?<=^si))x(?=i[eè]m)", "z"),
        (r"^x", "ɡz"),
        (r"xc(?=[eiéè])|x", "ks"),
        (r"w", "w"),
        (r"r", "ʁ"),
        (r"h", ""),
        (r"([bdflmnpstvz])", r"\1"),
    ]
]

_CONSONANT_SOUNDS = "pbtdkɡfvszʃʒmnɲŋlʁ"
_VOWEL_SOUNDS = "aeiouyɛœøɔə̃"
_COMBINING_TILDE = "̃"


def _ending_is_heard(word: str) -> bool:
    """Whether the final consonant of *word* is pronounced."""
    if word in _HEARD_FINAL:
        return True
    if word in _SILENT_FINAL:
        return False
    last = word[-1]
    if last in "bhklqrjvm":
        return True
    if last == "p":
        return not re.search(r"(?:[lc]oup|[cr]amp|champ|drap|trop|sirop|galop)$", word)
    if last == "f":
        return True
    if last == "c":
        return not word.endswith("nc")
    if last == "s":
        return word.endswith("ss") or (
            word.endswith("us") and word[-3:-2] not in ("o", "a", "e", "d", "")
        )
    if last == "x":
        return bool(re.search(r"(?:[aey]|(?<![rno])i|ny)x$", word)) and not word.endswith("aix")
    if last == "t":
        return bool(re.search(r"(?:[^s]st|(?<!n)ct|pt|xt)$", word))
    return False


def _mark_ending(word: str) -> str:
    """Write silent final letters as ``_`` (e) or ``-`` (consonants)."""
    if re.fullmatch(r"[lmtdsc]es", word):
        return word[:-1] + "-"
    if re.fullmatch(r"[^aeiouyéèêâîôû]+e", word):
        return word
    if re.search(r"(?:ai|oi)ent$", word):
        return word[:-3] + "-"
    if word.endswith("es") and len(word) > 3:
        return word[:-2] + "_"
    if word.endswith("e"):
        return word[:-1] + "_"
    if word[-1] in _VOWELS or word[-1] == "ç":
        return word
    if word.endswith("er") and word not in _HEARD_FINAL and len(word) > 3:
        return word[:-2] + "é"
    if re.search(r"[^v]ers$", word) and word not in _HEARD_FINAL and len(word) > 5:
        return word[:-3] + "é"
    if word.endswith("ez"):
        return word[:-2] + "é"
    if word.endswith("ied") or word.endswith("ieds"):
        return word.rstrip("s")[:-2] + "é"
    if word[-1] in "nm" and word in _HEARD_FINAL:
        return word + "_"
    if word[-1] in "nm" or _ending_is_heard(word):
        return word
    if word.endswith("vers"):
        return word[:-1]
    if re.search(r"ients?$", word) and not re.search(r"(?:^|[^aou])[vt]ients?$", word):
        # client, patient: -ient has the vowel of -iant, except in tient and vient.
        return re.sub(r"ents?$", "an-", word)
    if word.endswith("inct") or (word in _SILENT_FINAL and word.endswith("ct")):
        return word[:-2] + "-"
    stem = word[:-1]
    # A plural s leaves the consonant under it to follow its own rule: parcs,
    # but temps, corps, grands.
    if word[-1] in "sx" and stem[-1] not in _VOWELS + "nm":
        if _ending_is_heard(stem) and not re.search(r"(?:rp|mp|rt)$", stem):
            return stem + "-"
    while stem and stem[-1] in "dgpt":
        stem = stem[:-1]
    return stem + "-"


def _scan(marked: str) -> str:
    sounds: List[str] = []
    position = 0
    while position < len(marked):
        for pattern, sound in _RULES:
            match = pattern.match(marked, position)
            if match and match.end() > position:
                sounds.append(match.expand(sound) if "\\" in sound else sound)
                position = match.end()
                break
        else:
            raise ValueError(f"No French reading rule for {marked[position:]!r} in {marked!r}")
    return "".join(sounds)


def _tidy(ipa: str, word: str) -> str:
    """Merge doubled consonants, then drop the schwas speech leaves out."""
    # M marks a nasal vowel followed by its own consonant: emmener, enivrer.
    ipa = ipa.replace("M", "n" if re.match(r"en", word) else "m")
    ipa = re.sub(rf"([{_CONSONANT_SOUNDS}])\1+", r"\1", ipa)
    ipa = re.sub(r"ə(?=[aeiouyɛœøɔ])", "", ipa)
    # A schwa between two of the same consonant stays: trésorerie.
    droppable = rf"(?<=[{_VOWEL_SOUNDS}])([{_CONSONANT_SOUNDS}])ə(?!\1)(?=[{_CONSONANT_SOUNDS}jw]+[{_VOWEL_SOUNDS}])"
    return re.sub(droppable, r"\1", ipa)


def _doubts(word: str) -> Tuple[str, ...]:
    doubts: List[str] = []
    if re.search(r"[^aeiou](?<!m)ent$", word) and len(word) > 4:
        doubts.append(VERB_ENT)
    if re.search(r"[aio]s$|[aiou]t$|[aiou]d$|[aiou]g$|en$", word):
        listed = word in _HEARD_FINAL or word in _SILENT_FINAL
        common = re.search(r"(?:ois|ais|ait|oit|oid|aud|ien|yen|éen|at|ant|ou[spt])$", word)
        if not listed and not common:
            doubts.append(FINAL_CONSONANT)
    if re.search(r"w|k|sh|oo|ee|[^o]ing$|zz|[^aeiouy]y$", word):
        doubts.append(LOANWORD)
    return tuple(doubts)


def _word_to_ipa(word: str) -> Optional[IpaResult]:
    if not _READABLE.fullmatch(word):
        return None
    if len(word) == 1 and word not in _VOWELS:
        return None  # a letter's name, not a word
    if word in _WORDS:
        return IpaResult(_WORDS[word])
    if word.endswith("s") and word[:-1] in _WORDS:
        return IpaResult(_WORDS[word[:-1]])
    ending = ""
    spelling = word
    if re.search(r"[^o]ing$", word) and len(word) > 4:
        spelling, ending = word[:-3], "iŋ"
        ipa = _scan(spelling) + ending
    else:
        ipa = _scan(_mark_ending(spelling))
    ipa = _tidy(ipa, word)
    return IpaResult(ipa, _doubts(word)) if ipa else None


def _read_token(token: str) -> Optional[IpaResult]:
    """Read a word with any elided word in front of it: l'eau, aujourd'hui."""
    if token == "aujourd'hui":
        return IpaResult("oʒuʁdɥi")
    *elided, word = token.split("'")
    prefix = ""
    for part in elided:
        if part not in (
            "l",
            "d",
            "j",
            "m",
            "t",
            "s",
            "n",
            "c",
            "qu",
            "jusqu",
            "lorsqu",
            "puisqu",
            "quelqu",
        ):
            return None
        prefix += _scan(part) if part != "c" else "s"
    result = _word_to_ipa(word)
    if result is None:
        return None
    return IpaResult(prefix + result.ipa, result.uncertain)


def text_to_ipa(text: str, language: str = "fr") -> Optional[IpaResult]:
    """Transcribe lowercase French *text*."""
    # Inside a compound number vingt sounds its t (but not in quatre-vingt-deux)
    # and dix its x: vingt-neuf /vɛ̃t nœf/, dix-huit /diz ɥit/.
    unit = r"(?=-(?:deux|trois|quatre|cinq|six|sept|huit|neuf))"
    respelled = re.sub(rf"(?<!quatre-)\bvingt{unit}|\bvingt(?= et un)", "vinte", text)
    respelled = re.sub(r"\bdix(?=-(?:huit|neuf))", "dize", respelled)
    respelled = respelled.replace("oeu", "œu")
    words = [word for word in re.split(r"[\s\-,!?]+", respelled) if word]
    return join_words(words, _read_token)

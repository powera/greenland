"""Italian spelling to broad IPA.

Italian spelling gives most sounds, but writes the stress only when it falls on
the last vowel, and never says whether a stressed e or o is open.  Endings
settle many words (-zione, -mente, -abile); the rest get the likeliest reading
and are flagged ``STRESS`` or ``OPEN_VOWEL``.

Conventions:

* Double consonants are written twice (/ˈpittsa/, /ˈnotte/).  /ʎ ɲ ʃ ts dz/ are
  always long between vowels, so that length is left out.
* s between vowels is /z/, the usual northern and broadcast reading.
* z is /ts/, or /dz/ at the start of a word and in -izzare.  Other zz is
  flagged ``Z_SOUND`` unless listed.
* Glides are /j w/.  Stress is marked on words of two or more syllables.
"""

from __future__ import annotations

import re
from typing import Dict, List, Optional, Tuple

from langtools.word_to_ipa import IpaResult, join_words

STRESS = "stress is not written"
OPEN_VOWEL = "stressed e or o may be open or closed"
Z_SOUND = "z may be ts or dz"
LOANWORD = "loanword spelling"

_READABLE = re.compile(r"[a-zàèéìíòóùú]+")
_VOWELS = "aeiouàèéìíòóùú"
_PLAIN = str.maketrans("àèéìíòóùú", "aeeiioouu")
_ACCENTED = "àèéìíòóùú"

_NUCLEUS, _GLIDE, _SILENT, _CONSONANT = "N", "G", "S", "C"

# Words ending in i + vowel where the i is stressed: farmacia, energia, zio.
_STRESSED_I = re.compile(
    r"^[^aeiou]*i[aeio]$|^add?io$|^(?:pendi|mormori|ronzi|lecca)o$"
    r"|(?:log|erg|alg|mag|teg|bug|org|urg|farmac|poliz|craz|graf|sof|trof|nom|tom|[lcnx]em|[^d]ogam"
    r"|[^s]t|[aeo]s|cris|fob|man|fon|iron|armon|agon|compagn|malincon|eri|er|gr|metr|scop|rap|top"
    r"|arch|patr|pazz|foll|melod|parod|dermat|garanz|abbaz|giur|dinast|turch)i[ae]$|^invio$|^rinvio$"
)
_GLIDE_ANYWAY = re.compile(
    r"(?:mater|arter|nes|^ser|^sos|niger|liber|siber|miser|cer|ambros|as|fer|accadem|german|roman|alban)i[ae]$"
)
_HIATUS = re.compile(
    r"(?<=[aeou])i(?=n[aeio]$|st[aei]$|sm[oi]$|r[ei]$|t[oaie]$)|(?<=pa)u(?=r)|(?<=ba)u(?=l)"
)

# Endings with the stress two syllables from the end.
_EARLY = re.compile(
    r"(?:(?<!am)(?<!nem)(?<!ant)(?<!fat)(?<!form)(?<!rubr)(?<!vesc)(?<!pud)(?<!lombr)(?<!tr)"
    r"(?:ic[oaie]|ich[ei])"
    r"|[aiou]bil[ei]|evol[ei]|[aeiou]g?gin[ei]|(?:al|rol|nt|ot|ar|in|sp|st|nf)[aeio]si|tesi|[tn]u[ae]|[ou]min[ie]|udin[ei]|rdin[ei]|rmin[ei]"
    r"|[ei]sim[oaie]|ssim[oaie]|(?<!s)[td]im[oaie]|nim[oaie]"
    r"|(?:log|graf|metr|fon|crat|fag|gon|drom|nom|[bn]ivor|[ti]fer|gen|mostat)[oi]|id[oaie]"
    r"|[cg]ol[oaie]|[ae]ndol[ao])$"
)
# Endings with the stress on the next-to-last syllable.
_LATE = re.compile(
    r"(?:zion[ei]|[ai]due|tric[ei]|[tnd]uo|ment[eio]|ier[aeio]|[aeiou]r[ei]|at[oaie]|ut[oaie]|al[ei]|an[oaie]|in[oaie]"
    r"|on[eia]|os[oaie]|iv[oaie]|ur[ae]|es[eia]|ad[eaio]|uol[oaie]|iol[oaie]|is[oaei]|un[oaei]"
    r"|ev[oaie]|as[oaie]|us[oaie])$"
)
_EARLY_WORDS = frozenset(
    """
    polline fulmine rondine esercito illecito insolito mentore lemure dispari glicine platino
    nettare disputa pattino dibattito battito trapano crimine brindisi fascino nomina canada
    elemosina ripristino esplicito implicito parentesi enfasi passera papera attimo
    macchina pagina lamina femmina giovane organo cofano cofani giovani zenzero numero camera
    lettera libero albero cenere polvere vipera tenero povero genere essere leggere scrivere
    mettere prendere chiudere correre credere perdere ridere vendere vivere rompere piangere
    vincere spingere stringere cuocere nascere crescere conoscere decidere uccidere dividere
    rispondere nascondere scendere accendere spendere difendere offendere dipendere permettere
    promettere smettere muovere piovere ricevere bevere friggere leggere dirigere proteggere
    distruggere aggiungere raggiungere dipingere fingere volgere svolgere togliere scegliere
    raccogliere sciogliere discutere esprimere riflettere descrivere iscrivere sorridere
    popolo tavolo capitolo pentola scatola nuvola favola semplice complice codice giudice
    medico zucchero suocera suocero passero papavero gambero anatra subito credito
    debito merito abito limite visita transito compito facile difficile utile inutile fragile
    simile umile fertile sterile agile missile rettile isola fossile
    mandorla polizza edera opera ovest ostrica cattedra fegato sabato stomaco
    monaco sindaco intonaco parroco equivoco modulo angelo diavolo apostolo cavolo trappola
    zoccolo spettacolo ospite principe sangue lampada mobile nobile automobile interprete
    zingaro barbaro margine vergine asino origano sedano
    pettine ordine cardine disordine cimice indice vertice vortice pollice
    calice salice forbice telefono microfono sinonimo anonimo massimo
    """.split()
)
_LATE_WORDS = frozenset(
    """
    sincero intero severo primavera pantera sera bandiera vedere potere volere dovere sapere avere
    piacere cadere tenere temere godere rimanere bere sedere valere parere tacere giacere dolere
    ottenere mantenere contenere possedere civile aprile gentile febbrile maschile
    femminile infantile fucile barile cortile sottile campanile stile virile ostile radice vernice
    attrice cornice infelice felice matita salita uscita vita partita ferita
    marito vestito appetito favorito preferito pulito servito finito
    """.split()
)

_OPEN = re.compile(
    r"(?:ent[ei]|enz[ae]|ell[oaie]|es[ti][oaie]|orio|oria|ogi[ao]|erb[ao]|erso|orsa)$"
)
_CLOSED = re.compile(
    r"(?:ment[eio]|ett[oaie]|ezz[aei]|es[ei]|ecci[oa]|esc[oai]|on[ei]|or[ei]|os[oaie]|ond[oaie]"
    r"|egn[oai]|ev[eo]le|esim[oaie]|er[ei]|on[an]a|ever[oa])$"
)
_DZ_WORDS = re.compile(
    r"mezz|azzurr|zanzar|rozz|(?<!ra)gazz|bizzarr|dozzin|pranz|bronz|romanz|ramanz|orizzont|garz"
    r"|^lazzar|manz[oi]|benzin|zenz|aziend|barz|(?<!p)(?<!sch)(?<!dr)(?<!ndir)izz(?=[aoie])"
)
_TS_WORDS = re.compile(
    r"ezz[aei]$|pizz|piazz|pazz|razza|ragazz|lazz|schizz|drizz|ndirizz|palazz|tazz"
)
# The s after these is the first letter of a second element, so it stays /s/.
_S_SEAM = re.compile(
    r"^(?:sotto|contro|anti|mono|venti|(?:tr|quar|cinqu|sess|sett|ott|nov)anta)(?=s)"
)


def _roles(word: str) -> List[str]:
    """Say what each letter does: syllable nucleus, glide, silent or consonant."""
    stressed_i = bool(_STRESSED_I.search(word)) and not _GLIDE_ANYWAY.search(word)
    hiatus = {match.start() for match in _HIATUS.finditer(word)}
    roles: List[str] = []
    for index, letter in enumerate(word):
        following = word[index + 1] if index + 1 < len(word) else ""
        before = word[:index]
        next_is_vowel = bool(following) and following in _VOWELS
        after_nucleus = bool(roles) and roles[-1] == _NUCLEUS
        role = _NUCLEUS
        if letter == "h":
            role = _SILENT
        elif letter not in _VOWELS:
            role = _CONSONANT
        elif index in hiatus:
            role = _NUCLEUS
        elif letter == "i" and next_is_vowel:
            if stressed_i and index == len(word) - 2:
                role = _NUCLEUS
            elif re.search(r"(?:c|g|gl)$", before):
                role = _SILENT
            else:
                role = _GLIDE
        elif letter == "u" and next_is_vowel:
            if before[-1:] in ("q", "g") or (
                following in "oò" and word not in ("tuo", "suo", "duo")
            ):
                role = _GLIDE
        elif letter in "iu" and after_nucleus and word[index - 1] != letter:
            role = _GLIDE
        roles.append(role)
    return roles


def _is_heavy(word: str, start: int, end: int) -> bool:
    """Whether the consonants between two vowels close the first one's syllable."""
    cluster = word[start + 1 : end].rstrip("iu").replace("h", "")
    if cluster in ("z", "gn", "gl") or (cluster == "sc" and word[end - 1 : end + 1] != "ch"):
        return True
    return len(cluster) >= 2 and not (cluster[0] in "bcdfgptv" and cluster[1] in "lr")


def _find_stress(word: str, nuclei: List[int]) -> Tuple[int, bool]:
    """The stressed letter's index, and whether the spelling settles it."""
    for index in nuclei:
        if word[index] in _ACCENTED:
            return index, True
    if len(nuclei) <= 2:
        return nuclei[0], True
    if word[-1] not in _VOWELS:
        return nuclei[-1], False
    if word in _EARLY_WORDS:
        return nuclei[-3], True
    if word in _LATE_WORDS:
        return nuclei[-2], True
    if nuclei[-2:] == [len(word) - 2, len(word) - 1] and word[-2] == "i":
        return nuclei[-2], True  # energia, farmacia
    if _is_heavy(word, nuclei[-2], nuclei[-1]):
        return nuclei[-2], True
    if _EARLY.search(word):
        return nuclei[-3], True
    if re.search(r"ere$|ersi$|[iu]l[oaie]$|it[oaie]$", word):
        return nuclei[-2], word.endswith("ito") and len(nuclei) > 3
    if re.search(r"[mtbpd]er[oai]$|[tpbv]ol[oaei]$", word):
        return nuclei[-3], False
    return nuclei[-2], bool(_LATE.search(word))


def _vowel_quality(word: str, stressed: int, nuclei: List[int]) -> Tuple[str, bool]:
    """The stressed vowel's sound, and whether the spelling settles it."""
    letter = word[stressed]
    if letter in "èò":
        return {"è": "ɛ", "ò": "ɔ"}[letter], True
    if letter == "ó" or letter == "é":
        return letter.translate(_PLAIN), True
    if letter not in "eo":
        return letter.translate(_PLAIN), True
    opened = {"e": "ɛ", "o": "ɔ"}[letter]
    before = word[stressed - 1] if stressed else ""
    if (letter, before) in (("e", "i"), ("o", "u")) and not word.endswith("mente"):
        return opened, True  # piede, uomo
    if _CLOSED.search(word) and nuclei[-2] == stressed:
        return letter, True
    if _OPEN.search(word) and nuclei[-2] == stressed:
        return opened, True
    if len(nuclei) >= 3 and nuclei[-3] == stressed:
        return opened, True  # medico, telefono
    return opened, False


def _read_consonants(word: str, roles: List[str], index: int) -> Tuple[str, int, bool]:
    """The consonant at *index*: (sound, letters used, whether z is doubtful)."""
    rest = word[index:]
    previous = word[index - 1] if index else ""
    letter = rest[0]
    doubled = rest[1:2] == letter
    body = rest[1:] if doubled else rest
    soft = body[1:2] != "" and body[1] in "eièéìí"
    used = 1 + doubled
    # A long affricate only doubles its closure: /ttʃ/, /ddʒ/, /tts/.
    if letter in "cg":
        if letter == "g" and body.startswith("gn") and not doubled:
            return "ɲ", 2, False
        if letter == "g" and re.match(r"gli(?![bcdfglmnprstvz])", body) and previous != "n":
            return "ʎ", 2, False
        if letter == "c" and rest.startswith("cq"):
            return "kk", 2, False
        if soft:
            return (
                {"c": "tʃ", "g": "dʒ"}[letter].rjust(2 + doubled, "td"[letter == "g"]),
                used,
                False,
            )
        return {"c": "k", "g": "ɡ"}[letter] * used, used, False
    if letter == "s":
        if re.match(r"sc[eièéìí]", rest):
            return "ʃ", 2, False
        if doubled:
            return "ss", 2, False
        following = rest[1:2]
        between = bool(previous) and roles[index - 1] != _CONSONANT and following in _VOWELS
        seam = _S_SEAM.match(word)
        between = between and not (seam is not None and seam.end() == index)
        voiced = bool(following) and (between or following in "bdglmnrv")
        return ("z" if voiced else "s"), 1, False
    if letter == "z":
        voiced = index == 0 or (bool(_DZ_WORDS.search(word)) and not rest.startswith("zion"))
        sound = "dz" if voiced else "ts"
        doubtful = doubled and not voiced and not _TS_WORDS.search(word)
        return sound.rjust(2 + doubled, sound[0]), used, doubtful
    simple: Dict[str, str] = {"q": "k", "j": "j", "x": "ks", "y": "i", "w": "w"}
    return simple.get(letter, letter) * (used if letter != "x" else 1), used, False


def _onset_start(sounds: List[str], stressed: int) -> int:
    """Where to put the stress mark: before the consonants that open the syllable."""
    start = stressed
    while start > 0 and sounds[start - 1] in ("j", "w", ""):
        start -= 1
    if start == 0 or sounds[start - 1][0] in "aeiouɛɔ":
        return start
    start -= 1
    current = sounds[start]
    if start and current in ("r", "l") and sounds[start - 1][-1:] in tuple("pbtdkɡfv"):
        start -= 1
    while start and sounds[start - 1] in ("s", "z"):
        start -= 1
    return start


def _word_to_ipa(word: str) -> Optional[IpaResult]:
    if not _READABLE.fullmatch(word):
        return None
    roles = _roles(word)
    nuclei = [index for index, role in enumerate(roles) if role == _NUCLEUS]
    if not nuclei:
        return None
    stressed, stress_known = _find_stress(word, nuclei)
    quality, quality_known = _vowel_quality(
        word, stressed, nuclei if len(nuclei) > 1 else [0, *nuclei]
    )

    sounds: List[str] = []
    stress_at = 0
    z_doubtful = False
    index = 0
    while index < len(word):
        role = roles[index]
        letter = word[index].translate(_PLAIN)
        if role == _CONSONANT:
            sound, used, doubtful = _read_consonants(word, roles, index)
            z_doubtful = z_doubtful or doubtful
            sounds.append(sound)
            index += used
            continue
        if role == _GLIDE:
            sounds.append({"i": "j", "u": "w"}[letter])
        elif role == _SILENT:
            sounds.append("")
        elif index == stressed:
            stress_at = len(sounds)
            sounds.append(quality)
        else:
            sounds.append(letter)
        index += 1

    if len(nuclei) > 1:
        start = _onset_start(sounds, stress_at)
        opening = sounds[start]
        split = len(opening) > 1 and opening[0] == opening[1]  # citt-à: /tʃitˈta/
        if split and start > 0:
            sounds[start] = opening[0] + "ˈ" + opening[1:]
        else:
            sounds.insert(start, "ˈ")

    uncertain: List[str] = []
    if not stress_known:
        uncertain.append(STRESS)
    if not quality_known:
        uncertain.append(OPEN_VOWEL)
    if z_doubtful:
        uncertain.append(Z_SOUND)
    if re.search(r"[jkwxy]|sh|th|ph|oo|ee|[^aeiouàèéìíòóùúlnr]$", word):
        uncertain.append(LOANWORD)
    return IpaResult("".join(sounds), tuple(uncertain))


def text_to_ipa(text: str, language: str = "it") -> Optional[IpaResult]:
    """Transcribe lowercase Italian *text*."""
    # An elided word joins the next one: l'acqua /ˈlakkwa/ is written /l ˈakkwa/.
    joined: List[str] = []
    prefixes: List[str] = []
    for token in (part for part in re.split(r"[\s\-,!?]+", text) if part):
        *elided, word = token.split("'")
        joined.extend(part for part in elided if part)
        prefixes.extend(part for part in elided if part)
        if word:
            joined.append(word)

    def convert(word: str) -> Optional[IpaResult]:
        if word in prefixes and not re.search(f"[{_VOWELS}]", word):
            return IpaResult({"c": "tʃ"}.get(word, word))
        return _word_to_ipa(word)

    return join_words(joined, convert)

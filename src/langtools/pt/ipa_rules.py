"""Portuguese spelling to broad IPA, for European (pt) and Brazilian (pt-br).

Portuguese spelling settles the stress.  It leaves two things open: whether a
stressed e or o without an accent is open (``OPEN_VOWEL``), and which of its
four sounds x has between vowels (``X_SOUND``).

Conventions:

* European: unstressed a e o are /ɐ ɨ u/, final s and z are /ʃ/ (/ʒ/ before a
  voiced consonant), and unstressed initial es- is /ʃ/.
* Brazilian: only final unstressed a e o are reduced, to /ɐ i u/; t and d are
  /tʃ dʒ/ before /i/; l closing a syllable is /w/.
* The strong r is /ʁ/ and the weak one /ɾ/ in both.
* Glides are /j w/, nasal after a nasal vowel.  Stress is marked on words of
  two or more syllables.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Dict, List, Optional, Tuple

from langtools.dialect_overrides import get_translation_language
from langtools.word_to_ipa import IpaResult, join_words

OPEN_VOWEL = "stressed e or o may be open or closed"
X_SOUND = "x may be ʃ, s, z or ks"
LOANWORD = "loanword spelling"

_READABLE = re.compile(r"[a-zàáâãçéêíóôõú]+")
_VOWELS = "aeiouàáâãéêíóôõú"
_ACUTE = "áéíóúâêô"
_BASE = str.maketrans("àáâãéêíóôõú", "aaaaeeiooou")
_TILDE = "̃"

# Words where the u of que, qui, gue, gui is heard.
_HEARD_U = re.compile(
    r"cinquent|frequ[eê]|tranqui|sequ[eê]n|sequest|consequ[eê]n|eloqu|lingui[cçs]|lingu[ií]s|pingui"
    r"|bilíngue|aguent|equest|delinqu|quinqu|ubiqu|sagui|ungu[eê]n|equino"
)
_RESPELLINGS: Dict[str, str] = {
    "táxi": "tácsi",
    "sexo": "sécso",
    "sexual": "secsual",
    "tóxico": "tócsico",
    "oxigênio": "ocsigênio",
    "oxigénio": "ocsigénio",
    "reflexo": "reflécso",
    "complexo": "complécso",
    "boxe": "bócse",
    "esposa": "espôsa",
    "raposa": "rapôsa",
    "próximo": "próssimo",
    "próxima": "próssima",
    "máximo": "mássimo",
    "máxima": "mássima",
    "aproximar": "aprossimar",
    "auxílio": "aussílio",
    "auxiliar": "aussiliar",
    "trouxe": "trousse",
    "sintaxe": "sintasse",
}

_OPEN = re.compile(
    r"(?:el|ol|[aeiou]?osa|el[oa]s?|eir|est[ao]|ert[ao]|ol[ae]s?|ot[ae]|ost[ae]|ort[aeo]|ov[ae]|od[ae]|ec[ao]|ern[ao])$"
)
_CLOSED = re.compile(
    r"(?:ez|er|es|or|ez[ao]|es[ao]|oso|ej[ao]|eç[ao]|oç[ao]|ogo|ovo|olh[ao]|elh[ao]|orr[ao]|e[ao]|oa)$"
)


class _Word:
    """One word being read: its letters, syllable nuclei and stress."""

    def __init__(self, word: str) -> None:
        self.word = word
        self.nuclei: List[int] = []
        #: Letters written but not said, and vowel letters said as glides.
        self.silent: set[int] = set()
        self.glides: set[int] = set()
        self._find_nuclei()
        self.stressed = self._find_stress()

    def _find_nuclei(self) -> None:
        word = self.word
        heard = {
            index
            for match in _HEARD_U.finditer(word)
            for index in range(match.start(), match.end())
        }
        for index, letter in enumerate(word):
            if letter not in _VOWELS:
                continue
            before = word[index - 1] if index else ""
            after = word[index + 1 : index + 2]
            if letter == "u" and before in ("q", "g") and after and after in _VOWELS:
                if after in "eéêií" and index not in heard:
                    self.silent.add(index)
                else:
                    self.glides.add(index)
                continue
            if self.nuclei and self.nuclei[-1] == index - 1:
                nasal_pair = word[index - 1 : index + 1] in ("ão", "ãe", "õe")
                if nasal_pair or (letter in "iu" and self._closes_diphthong(index)):
                    self.glides.add(index)
                    continue
            self.nuclei.append(index)

    def _closes_diphthong(self, index: int) -> bool:
        """Whether the i or u at *index* leans on the vowel before it."""
        word = self.word
        if word[index - 1] == word[index] or word[index - 1] in "íú":
            return word[index - 1] in "íú" and word[index - 1 : index + 1] != "íi"
        rest = word[index + 1 :]
        # ra-inha, ca-ir, ru-im, ju-iz, a-inda: the i has its own syllable.
        return not re.match(r"nh|[lrzmn](?:$|[^aeiouáéíóúâêôãõ])", rest)

    def _find_stress(self) -> int:
        word = self.word
        if not self.nuclei:
            return -1
        for index in self.nuclei:
            if word[index] in _ACUTE:
                return index
        # The tilde of pão does not carry the stress of pãozinho or cristãmente.
        derived = re.search(r"(?:zinh[oa]s?|mente)$", word)
        for index in self.nuclei if not derived else []:
            if word[index] in "ãõ":
                return index
        if len(self.nuclei) > 1 and re.search(r"(?:[aeo]s?|am|ens?)$|em$", word):
            if self.nuclei[-1] >= len(word) - 3 and not re.search(r"[aeo][iu]s?$", word):
                return self.nuclei[-2]
        return self.nuclei[-1]


def _quality(word: str, index: int) -> Tuple[str, bool]:
    """The sound of the stressed vowel, and whether the spelling settles it."""
    letter = word[index]
    marked = {
        "á": "a",
        "à": "a",
        "â": "ɐ",
        "é": "ɛ",
        "ê": "e",
        "ó": "ɔ",
        "ô": "o",
        "í": "i",
        "ú": "u",
    }
    if letter in marked:
        return marked[letter], True
    after = word[index + 1 : index + 3]
    before_nasal = after[:1] in ("m", "n") and after != ""
    if letter == "a":
        return ("ɐ" if before_nasal else "a"), True
    if letter not in "eo":
        return letter, True
    if before_nasal or after[:1] in ("i", "u"):
        return letter, True
    opened = {"e": "ɛ", "o": "ɔ"}[letter]
    ending = word[index:]
    if _CLOSED.fullmatch(ending):
        return letter, True
    if _OPEN.fullmatch(ending):
        return opened, ending[-1] not in "ao" or ending in ("ela", "osa", "ola")
    return (letter if letter == "o" and ending.endswith("o") else opened), False


def _unstressed(word: str, index: int, final: bool, european: bool) -> str:
    letter = word[index].translate(_BASE)
    if final:
        return {"a": "ɐ", "e": "ɨ" if european else "i", "o": "u"}.get(letter, letter)
    if not european:
        return letter
    if index == 0 or word[:index] == "h":
        return {"a": "ɐ", "e": "i", "o": "o"}.get(letter, letter)
    if letter == "o" and word[index + 1 : index + 2] == "u":
        return "o"
    if letter == "a" and re.match(r"l(?![aeiouáéíóúâêôãõh])", word[index + 1 :]):
        return "a"
    if letter == "e" and word[index + 1 : index + 2] in tuple("aoáóãôâ"):
        return "i"
    return {"a": "ɐ", "e": "ɨ", "o": "u"}.get(letter, letter)


def _read_consonant(word: str, index: int, european: bool) -> Tuple[str, int, bool]:
    """The consonant at *index*: (sound, letters used, whether x is doubtful)."""
    rest = word[index:]
    letter = rest[0]
    after = rest[1:2]
    before = word[index - 1] if index else ""
    soft = bool(after) and after in "eiéêí"
    vowel_before = bool(before) and before in _VOWELS
    vowel_after = bool(after) and after in _VOWELS
    hiss, buzz = ("ʃ", "ʒ") if european else ("s", "z")

    pairs = {"ch": "ʃ", "lh": "ʎ", "nh": "ɲ", "rr": "ʁ", "ss": "s", "zz": "ts", "ph": "f"}
    pairs.update({"th": "t", "sh": "ʃ"})
    if rest[:2] in pairs:
        return pairs[rest[:2]], 2, False
    if re.match(r"(?:sc|xc)[eiéêí]", rest):
        return ("ʃs" if european else "s"), 2, False
    if re.match(r"sç", rest):
        return ("ʃs" if european else "s"), 2, False
    if letter in "sz" and not vowel_after:
        following = after or ""
        return (buzz if following and following in "bdgvmnlrjz" else hiss), 1, False
    if letter == "s":
        voiced = vowel_before or word[:index].endswith("tran")
        return ("z" if voiced else "s"), 1, False
    if letter == "x":
        if index == 0 or not vowel_before or before in "iu" or word[:index].endswith("en"):
            return "ʃ", 1, False
        if not vowel_after:
            return hiss, 1, False
        if re.fullmatch(r"(?:in|re|co|pre)?h?e", word[:index]):
            return "z", 1, False
        return "ʃ", 1, True
    if letter == "c":
        return (
            ("s" if soft else "k"),
            1 + (after == "c" and not re.match(r"cc[eiéêí]", rest)),
            False,
        )
    if letter == "g":
        return ("ʒ" if soft else "ɡ"), 1, False
    if letter == "r":
        strong = index == 0 or before in "nls"
        return ("ʁ" if strong else "ɾ"), 1, False
    if letter == "l":
        return ("l" if vowel_after or european else "w"), 1 + (after == "l"), False
    simple = {"ç": "s", "q": "k", "j": "ʒ", "h": "", "y": "i"}
    return simple.get(letter, letter), 1 + (after == letter), False


def _word_to_ipa(word: str, european: bool) -> Optional[IpaResult]:
    if not _READABLE.fullmatch(word):
        return None
    spelling = _RESPELLINGS.get(word, re.sub(r"fix(?=[aoe])", "fics", word))
    if word == "muito":
        return IpaResult("ˈmũjtu")
    parsed = _Word(spelling)
    if not parsed.nuclei:
        return None
    text, stressed = parsed.word, parsed.stressed
    alone = len(parsed.nuclei) == 1
    sounds: List[str] = []
    stress_at = 0
    uncertain: List[str] = []
    index = 0
    while index < len(text):
        letter = text[index]
        if index in parsed.silent:
            index += 1
            continue
        if letter not in _VOWELS:
            sound, used, doubtful = _read_consonant(text, index, european)
            if doubtful and X_SOUND not in uncertain:
                uncertain.append(X_SOUND)
            sounds.append(sound)
            index += used
            continue
        if index in parsed.glides:
            glide = {"i": "j", "e": "j"}.get(letter, "w")
            nasal = text[index - 1] in "ãõ" if index else False
            # ou is a plain /o/ in both varieties.
            if not (letter == "u" and text[index - 1] in "oô"):
                sounds.append(glide + (_TILDE if nasal else ""))
            index += 1
            continue

        is_stressed = index == stressed
        after = text[index + 1 :]
        nasal_coda = re.match(r"[mn](?=s?$|[^aeiouàáâãéêíóôõúhmn])", after)
        if is_stressed:
            stress_at = len(sounds)
        if letter in "ãõ" or nasal_coda:
            plain = letter.translate(_BASE)
            vowel = "ɐ" if plain == "a" else plain
            ending = nasal_coda is not None and re.fullmatch(r"[mn]s?", after) is not None
            if ending and plain == "e":
                sounds.append(("ɐ" if european else "e") + _TILDE)
                sounds.append("j" + _TILDE)
            else:
                sounds.append(vowel + _TILDE)
                if ending and plain == "a" and letter == "a" and not is_stressed:
                    sounds.append("w" + _TILDE)
            index += 2 if nasal_coda else 1
            continue

        next_vowel = bool(after) and after[0] in _VOWELS
        # A glide does not fit after a cluster: cri-an-ça.
        cluster = re.search(r"[bcdfgptv][lr]$", text[:index]) is not None
        if is_stressed or alone:
            sound, known = _quality(text, index)
            if alone and not is_stressed:
                known = True
            if alone and text in (
                "e",
                "o",
                "a",
                "os",
                "as",
                "de",
                "do",
                "da",
                "dos",
                "das",
                "se",
                "que",
                "me",
                "te",
            ):
                sound, known = _unstressed(text, index, True, european), True
                sound = "i" if text == "e" else sound
            if not known:
                uncertain.append(OPEN_VOWEL)
            if european and sound == "e" and after[:1] == "i" and index + 1 in parsed.glides:
                sound = "ɐ"
            sounds.append(sound)
        elif letter in "iu" and next_vowel and index + 1 in parsed.nuclei and not cluster:
            sounds.append("j" if letter == "i" else "w")
        elif letter in "eo" and next_vowel and index > stressed and index + 1 in parsed.nuclei:
            sounds.append("j" if letter == "e" else "w")  # área, mágoa
        else:
            final = index > stressed and re.fullmatch(r"s?", after) is not None
            sound = _unstressed(text, index, final, european)
            if european and letter == "e" and index + 1 in parsed.glides:
                sound = "ɐ" if after[0] == "i" else "e"
            if european and letter == "a" and index + 1 in parsed.glides:
                sound = "a"
            if (
                european
                and index == 0
                and letter == "e"
                and re.match(r"s[^aeiouáéíóúâêôãõs]", after)
            ):
                sound = ""  # escola /ˈʃkɔlɐ/
            sounds.append(sound)
        index += 1

    if len(parsed.nuclei) > 1:
        sounds.insert(_onset_start(sounds, stress_at), "ˈ")
    ipa = "".join(sounds)
    if not european:
        ipa = re.sub(r"t(?=ˈ?[ij])", "tʃ", ipa)
        ipa = re.sub(r"d(?=ˈ?[ij])", "dʒ", ipa)
    if re.search(r"[kwy]|sh|th|ph|oo|ee|([bdfgpt])\1|[^aeiouàáâãéêíóôõúlmnrsz]$", word):
        uncertain.append(LOANWORD)
    return IpaResult(unicodedata.normalize("NFC", ipa), tuple(uncertain))


def _onset_start(sounds: List[str], stressed: int) -> int:
    """Where to put the stress mark: before the consonants that open the syllable."""
    start = stressed
    while start > 0 and sounds[start - 1] in ("j", "w", ""):
        start -= 1
    if start == 0 or sounds[start - 1][0] in "aeiouɐɛɔɨ" or _TILDE in sounds[start - 1]:
        return start
    start -= 1
    if start and sounds[start] in ("l", "ɾ") and sounds[start - 1] in tuple("pbtdkɡfv"):
        start -= 1
    if all(sound == "" or sound[0] not in "aeiouɐɛɔɨ" for sound in sounds[:start]):
        return 0
    return start


def text_to_ipa(text: str, language: str = "pt") -> Optional[IpaResult]:
    """Transcribe lowercase Portuguese *text* in the variety *language* names."""
    european = get_translation_language(language) == "pt"
    words = [word for word in re.split(r"[\s\-,!?]+", text) if word]
    return join_words(words, lambda word: _word_to_ipa(word, european))

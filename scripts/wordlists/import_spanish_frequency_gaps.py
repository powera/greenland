#!/usr/bin/env python3
"""Add 54 senses for common Spanish words with no matching sense in Barsukas.

The words are common Spanish words by general frequency, mostly from the top
7,500, that had no matching sense.  The examples specify the intended use for
Barsukas sense matching.

Most entries are one English word that Spanish splits in two, where only one
half was held: "time" was only tiempo, never vez; "letter" only carta, never
letra; "save" only guardar, never salvar.  The rest are ordinary words with no
lemma for the sense at all (passport, nightmare, well-being).

Left out on purpose:

* Pronouns, relatives and other grammatical words (eso, cuando, quien), names,
  abbreviations, and unaccented spellings (tambien).
* Inflections of words already held.  Many come from 115 verbs, ser, estar
  and tener among them, that have no stored imperfect: a form-generation gap.
* Synonyms of a translation already held (marido, rostro, dueño, papá).
* ahí against allí, and chico/chica against niño/niña: deferred.
* plaza: "town square" exists, with the translation "plaza mayor".  That is a
  translation to review, not a missing sense.
* The noun "use": a synonym of "usage" (N41_342), not a lemma of its own.
* Vulgar words.

EXPLICIT_SENSES are those whose meaning sits close to an unlabelled sense
already held, so the model's matcher could report them as covered.  They carry
reviewed definitions and translations and make no model call.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from api.lemmas import AddLemmaInput
from scripts.wordlists.wordlist_import_helper import SenseEntry, SenseList, run_sense_import

S = SenseEntry

TAGS = ("spanish-frequency-review",)


def _senses(level: int, domain: str, *entries: SenseEntry) -> SenseList:
    """One level's entries; each entry sets its own label or is ``unique``."""
    return SenseList(level=level, domain=domain, label=domain, tags=TAGS, entries=entries)


# One English word, two Spanish words: the half that was missing.
SPLIT_SENSES: tuple[SenseList, ...] = (
    _senses(
        106,
        "describing and qualifying words",
        S(
            "certain",
            "Particular but not named, as in 'a certain person' (cierto).",
            "particular",
            pos="adjective",
        ),
    ),
    _senses(
        145,
        "movement",
        S("lower", "Move something to a lower position (bajar).", "move down", pos="verb"),
        S("brake", "Slow or stop a vehicle using its brakes (frenar).", "slow down", pos="verb"),
    ),
    _senses(
        151,
        "opinions, intentions and communication",
        S("lie", "A false statement made in order to deceive (mentira).", "falsehood", pos="noun"),
        S("correct", "Put right an error or fault (corregir).", "fix an error", pos="verb"),
    ),
    _senses(
        172,
        "drinks",
        S("glass", "A drinking container made of glass (vaso).", "drinking glass", pos="noun"),
    ),
    _senses(
        175,
        "having and giving",
        S("return", "Give something back to its owner (devolver).", "give back", pos="verb"),
    ),
    _senses(
        176,
        "money, payments and agreements",
        S("credit", "An arrangement to pay later or borrow money (crédito).", "financial"),
    ),
    _senses(
        220,
        "periods and times",
        S("while", "A period of time, usually short, as in 'for a while' (rato).", "short period"),
        S("term", "A fixed period for which something lasts (plazo).", "fixed period", pos="noun"),
        S("youth", "The time of life when a person is young (juventud).", "time of life"),
    ),
    _senses(
        250,
        "position and direction",
        S("back", "Toward the rear, as in 'step back' (atrás).", "to the rear", pos="adverb"),
    ),
    _senses(
        265,
        "thoughts and ideas",
        S("will", "The power to decide on and carry out one's actions (voluntad).", "volition"),
        S("mental", "Relating to the mind and thinking (mental).", "of the mind", pos="adjective"),
    ),
    _senses(
        299,
        "government and society",
        S(
            "military",
            "Relating to soldiers or armed forces (militar).",
            "relating to armed forces",
            pos="adjective",
        ),
    ),
    _senses(
        300,
        "life, risk and well-being",
        S("emergency", "Any sudden dangerous situation needing action (emergencia).", "general"),
    ),
    _senses(
        309,
        "groups and communities",
        S(
            "social",
            "Relating to society and how people live together (social).",
            "of society",
            pos="adjective",
        ),
    ),
    _senses(
        312,
        "relationships and social interaction",
        S(
            "promise",
            "A statement that one will surely do something (promesa).",
            "pledge",
            pos="noun",
        ),
    ),
    _senses(
        319,
        "everyday actions",
        S("save", "Rescue someone or something from danger (salvar).", "rescue", pos="verb"),
    ),
    _senses(
        329,
        "academic fields and ideas",
        S("medicine", "The science and practice of treating illness (medicina).", "field of study"),
        S("subject", "An area of knowledge taught in school (materia, asignatura).", "school"),
    ),
    _senses(
        340,
        "biology",
        S("cell", "The smallest living unit of an organism (célula).", "biology", pos="noun"),
    ),
    _senses(
        341,
        "digital information and access",
        S(
            "access",
            "Get into or open a place, system or file (acceder).",
            "gain entry",
            pos="verb",
        ),
    ),
    _senses(
        460,
        "letters, numbers and symbols",
        S("letter", "A written symbol of an alphabet, such as A or B (letra).", "alphabet"),
    ),
)

# Ordinary words with no lemma for the sense under any Spanish translation.
MISSING_WORDS: tuple[SenseList, ...] = (
    _senses(175, "having and giving", S("donation", "Something donated.", unique=True)),
    _senses(194, "everyday objects", S("backpack", "A bag worn on the back.", unique=True)),
    _senses(
        220,
        "periods and times",
        S("last night", "During the night before today (anoche).", unique=True, pos="adverb"),
        S("semester", "Half of an academic year.", unique=True),
    ),
    _senses(265, "thoughts and ideas", S("nightmare", "A frightening dream.", unique=True)),
    _senses(
        296,
        "work and employment",
        S("planning", "The process of making plans (planificación).", unique=True, pos="noun"),
    ),
    _senses(
        300,
        "life, risk and well-being",
        S("be born", "Come into life; start to exist (nacer).", unique=True, pos="verb"),
        S("suffering", "Physical or mental pain (sufrimiento).", unique=True, pos="noun"),
        S("well-being", "The state of being healthy and content (bienestar).", unique=True),
    ),
    _senses(305, "jobs", S("seller", "A person who sells things (vendedor).", unique=True)),
    _senses(312, "relationships", S("betrayal", "The act of betraying trust.", unique=True)),
    _senses(
        324,
        "adverbs",
        S("hopefully", "It is to be hoped that (ojalá).", unique=True, pos="adverb"),
    ),
    _senses(
        329,
        "academic fields and ideas",
        S("doctorate", "The highest university degree.", unique=True),
        S("master's degree", "A degree taken after a bachelor's degree.", unique=True),
    ),
    _senses(400, "writing", S("template", "A model document to copy (plantilla).", unique=True)),
    _senses(421, "law", S("kidnapping", "The crime of abducting a person.", unique=True)),
    _senses(440, "everyday documents", S("passport", "A travel document.", unique=True)),
    _senses(303, "complex feelings", S("fed up", "Tired and annoyed (harto).", unique=True)),
    _senses(360, "working life", S("vocation", "Work one feels called to do.", unique=True)),
    _senses(370, "qualities", S("urgency", "The need to act quickly.", unique=True)),
    _senses(1044, "construction", S("facade", "The front of a building.", unique=True)),
    _senses(1085, "units of measurement", S("hectare", "10,000 square metres.", unique=True)),
    _senses(
        1309, "leisure and social occasions", S("raffle", "A prize draw (sorteo).", unique=True)
    ),
)

EXPLICIT_SENSES: tuple[AddLemmaInput, ...] = (
    dict(
        lemma_text="time",
        pos_type="noun",
        pos_subtype="time_period",
        disambiguation="occasion",
        difficulty_level=220,
        definition_text=(
            "One occasion or instance when something happens or is done, as in "
            "'the first time' or 'three times'."
        ),
        translations={"es": "vez", "fr": "fois", "zh": "次"},
    ),
    dict(
        lemma_text="but",
        pos_type="conjunction",
        pos_subtype="conjunction_other",
        disambiguation="but rather",
        difficulty_level=304,
        definition_text=(
            "Used after a negative to introduce what is true instead, as in 'not red but blue'."
        ),
        translations={"es": "sino", "fr": "mais", "zh": "而是"},
    ),
    dict(
        lemma_text="so",
        pos_type="adverb",
        pos_subtype="intensity",
        disambiguation="to such a degree",
        difficulty_level=227,
        definition_text="To such a great degree, as in 'it is so big'.",
        translations={"es": "tan", "fr": "si", "zh": "这么"},
    ),
    dict(
        lemma_text="then",
        pos_type="adverb",
        pos_subtype="relative_time",
        disambiguation="at that time",
        difficulty_level=227,
        definition_text="At that time in the past or future, as in 'I was young then'.",
        translations={"es": "entonces", "fr": "alors", "zh": "那时"},
    ),
    dict(
        lemma_text="corner",
        pos_type="noun",
        pos_subtype="building_part",
        disambiguation="inside a room",
        difficulty_level=120,
        definition_text="The space inside a room or box where two walls or sides come together.",
        translations={"es": "rincón", "fr": "coin", "zh": "角落"},
    ),
    dict(
        lemma_text="wall",
        pos_type="noun",
        pos_subtype="building_structure",
        disambiguation="outdoor structure",
        difficulty_level=110,
        definition_text=(
            "A solid outdoor structure of stone, brick or concrete that surrounds or "
            "divides an area of land."
        ),
        translations={"es": "muro", "fr": "mur", "zh": "围墙"},
    ),
    dict(
        lemma_text="joke",
        pos_type="noun",
        pos_subtype="communication_information",
        disambiguation="funny story",
        difficulty_level=280,
        definition_text="A short story or saying with a funny ending, told to make people laugh.",
        translations={"es": "chiste", "fr": "blague", "zh": "笑话"},
    ),
)

if __name__ == "__main__":
    raise SystemExit(
        run_sense_import(
            SPLIT_SENSES + MISSING_WORDS,
            __doc__ or "Import Spanish frequency gaps",
            explicit_senses=EXPLICIT_SENSES,
        )
    )

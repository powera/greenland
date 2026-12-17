#!/usr/bin/env python3
"""Add Core WordNet gaps: missing everyday senses, missing words, variants (Dec 2026).

Source: Core WordNet (``core-wordnet.txt``, about 5000 of the most frequent
WordNet senses, Boyd-Graber et al.), compared with our English lemmas by
``core_wordnet_gaps.py`` on Dorothy Day (``data/core_wordnet``) on 2026-12-16.
Only headwords were taken from it; every gloss and hint below is our own, and
the senses and definitions are written by the add_sense/add_word pipeline.
WordNet 3.0 Copyright 2006 by Princeton University.  All rights reserved.

Three sections, in the order they run:

* Everyday senses (``add_sense``) for the report's ``niche_only`` rows: every
  sense we held of the spelling and part of speech was a rare field sense --
  "deck" only as cards, "draft" only as the sports draft.  Left out, because the
  sense we hold already is the Core one and only its rating looked low: arena,
  braid, calf, cassette, cheat, constellation, cough, delay, drown, facade,
  far, freckle, graze, haunt, hay, hen, heroin, horseshoe, hostage, kidnap,
  lock, marathon, meadow, mill, nun, obese, pasture, ranch, reptile, slam,
  sleep, sow, stab, straighten, stroke (caress), urgency, wheat.  Prominence
  only splits a token between competing senses, so a lone "uncommon" sense
  costs nothing.  Mars and Venus keep their planet and god senses as they are.
  "green" the colour and the Green party are left out: colours are adjectives.
* Missing words (``add_word``) for the report's ``missing`` nouns and
  adjectives.  The missing verbs and phrasal verbs (abridge, acquit, break
  down, work out ...) and the ``other_pos`` rows are a separate batch, held
  back until add_word stops swapping verbs for synonyms.  Left out here:
  misspellings in the source (hypnothize, instal, swop), nonremittal, the
  vulgar "bitch", orgy, "human body" (compositional), plural-only senses of
  held nouns (terms, grounds) and "thanks", which belong to a sense pass, and
  "specified".  "spokesman" waits to be a gender variant of "spokesperson",
  "tumour" a spelling of "tumor", "adviser" a spelling of "advisor" and "dorm"
  a clipping of "dormitory", and "Koran" a spelling of "Quran", once each
  exists.  The Bible and the Quran sit at 281 beside the religions; other
  named scriptures (Torah, Vedas, sutras) are left for later.
* Variants (``add_variant``, no LLM) for Core spellings of lemmas we hold:
  UK spellings (cheque, licence, authorise) and everyday equivalents.

Levels follow the named band for everyday words and the 1000+ topic levels
for specialist ones; few go below 200.

Running without ``--execute`` only prints the plan and makes no HTTP requests.
The variant section needs a Barsukas new enough to serve
``POST /api/v1/lemma/<guid>/variants``.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import NamedTuple, Sequence

import requests

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from api import BarsukasAPIError
from api.lemmas import add_variant
from scripts.wordlists.wordlist_import_helper import (
    SenseEntry,
    SenseList,
    parse_args,
    run_leveled_import,
    run_sense_import,
)

DOMAIN = "everyday English (the ordinary, non-specialist meaning)"
RUN_TAG = "core_wordnet_2026_12"

VC = "very_common"
C = "common"
U = "uncommon"


def S(term: str, label: str, hint: str, pos: str, prominence: str) -> SenseEntry:
    """One everyday sense; every entry names its own disambiguation label."""
    return SenseEntry(term, hint, disambiguation=label, pos=pos, prominence=prominence)


def _level(level: int, *entries: SenseEntry) -> SenseList:
    # The per-level tag keeps two senses of one headword at different levels
    # distinguishable on a re-run.
    return SenseList(
        level=level,
        domain=DOMAIN,
        label="everyday",
        tags=(RUN_TAG, f"{RUN_TAG}_L{level}"),
        entries=entries,
    )


SENSE_LISTS = (
    _level(
        210,  # Vehicles 2
        S("deck", "ship", "a floor of a ship, as in 'on the top deck'", "noun", C),
    ),
    _level(
        255,  # Roads and Routes
        S("drive", "journey", "a trip in a car, as in 'a long drive home'", "noun", VC),
    ),
    _level(
        270,  # Abstract Concepts 2
        S("pursuit", "quest", "the act of trying to get or achieve something", "noun", C),
        S(
            "sacrifice",
            "giving up",
            "giving up something you value for something more important",
            "noun",
            C,
        ),
    ),
    _level(
        281,  # Religions and Beliefs
        S(
            "sacrifice",
            "ritual offering",
            "killing an animal or person, or offering something, to a god",
            "noun",
            U,
        ),
    ),
    _level(
        295,  # Writing and Communication
        S("draft", "version", "an early version of a piece of writing or a plan", "noun", VC),
    ),
    _level(
        296,  # Work and Employment
        S(
            "advisor",
            "consultant",
            "a person whose job is to give advice on a subject",
            "noun",
            VC,
        ),
    ),
    _level(
        299,  # Government and Society
        S("rally", "mass meeting", "a large public meeting held to support a cause", "noun", C),
    ),
    _level(
        300,  # Life, Risk and Well-Being
        S(
            "vulnerable",
            "exposed to harm",
            "easily hurt or harmed, physically or emotionally",
            "adjective",
            VC,
        ),
    ),
    _level(
        303,  # More Complex Feelings
        S("drive", "motivation", "a strong wish and energy to achieve things", "noun", C),
    ),
    _level(
        312,  # Relationships and Social Interaction
        S(
            "opponent",
            "adversary",
            "a person who is against someone or something, in a contest or an argument",
            "noun",
            VC,
        ),
    ),
    _level(
        381,  # Science, Technology and Materials
        S("rotation", "turning", "the act of turning around a centre or an axis", "noun", C),
    ),
    _level(
        421,  # Law, Government and Society
        S(
            "bail",
            "legal release",
            "money paid so an accused person can leave prison until the trial",
            "noun",
            C,
        ),
        S(
            "revoke",
            "cancel officially",
            "to officially cancel a law, permit or decision",
            "verb",
            VC,
        ),
    ),
    _level(
        450,  # Illnesses and Medicines
        S(
            "stroke",
            "medical",
            "a sudden illness when blood stops reaching part of the brain",
            "noun",
            C,
        ),
    ),
    _level(
        470,  # Creating and Moving Verbs
        S(
            "land",
            "come down",
            "to come down onto the ground or a surface, as a bird or a ball does",
            "verb",
            C,
        ),
        S("dribble", "drip", "to flow slowly in drops or a thin stream", "verb", C),
    ),
    _level(
        475,  # Managing and Changing
        S(
            "transfer",
            "moving",
            "the act of moving someone or something, or money, from one place to another",
            "noun",
            VC,
        ),
    ),
    _level(
        1026,  # Weather and Climate
        S("draft", "air current", "a current of cool air in a room", "noun", U),
    ),
    _level(
        1038,  # War and Diplomacy
        S(
            "draft",
            "conscription",
            "the system of ordering people to serve in the armed forces",
            "noun",
            U,
        ),
    ),
    _level(
        1044,  # Construction and Civil Engineering
        S("drive", "driveway", "a private road leading up to a house", "noun", U),
        S(
            "fixture",
            "fitted object",
            "something fixed in a building, such as a light or a bath",
            "noun",
            C,
        ),
        S(
            "clearance",
            "gap",
            "the space between two things, such as a vehicle and a bridge",
            "noun",
            U,
        ),
    ),
)


WORD_GROUPS: Sequence[tuple[int, Sequence[str]]] = (
    (120, ["aisle"]),  # Parts of Buildings
    (195, ["garbage"]),  # Household and Useful Objects
    (199, ["notebook"]),  # Everyday Objects 3
    (200, ["bathtub"]),  # Everyday Objects 4
    (205, ["kit", "leash", "rung", "strap"]),  # Tools and Equipment
    (210, ["freighter", "gas pedal", "railcar", "trolley", "yacht"]),  # Vehicles 2
    (215, ["cruise", "safari"]),  # Holidays and Events
    (219, ["marsh"]),  # Landforms and Natural Features
    (220, ["twilight"]),  # Periods and Times
    (222, ["means"]),  # Ideas, Roles and Results
    (223, ["aquarium", "lounge", "maze", "salon"]),  # People, Things and Activities 2
    (225, ["latest", "prolonged"]),  # Time and Duration
    (255, ["crossing", "motorist", "pedestrian", "pier"]),  # Roads and Routes
    (264, ["hunting"]),  # Sports and Leisure Activities
    (265, ["brainstorm"]),  # Thoughts and Ideas
    (276, ["calorie"]),  # Quantities and Measurement
    (279, ["buffet", "leftovers"]),  # Food and Cooking 2
    (281, ["abbey", "Bible", "Quran"]),  # Religions and Beliefs
    (296, ["supervisor"]),  # Work and Employment
    (
        299,  # Government and Society
        ["delegate", "demonstrator", "housing", "patrol", "right wing", "spokesperson"],
    ),
    (300, ["mourning", "suntan", "survivor"]),  # Life, Risk and Well-Being
    (303, ["grimace", "grudge", "moving", "optimism"]),  # More Complex Feelings
    (309, ["clique", "inhabitant", "squad", "villager"]),  # Groups and Communities
    (310, ["foreigner", "freshman", "imposter", "retiree", "teenager"]),  # People and Roles 2
    (311, ["craftsman", "investigator", "laborer"]),  # Jobs 3
    (312, ["clash", "confrontation", "courtesy", "snub"]),  # Relationships
    (
        318,  # Describing Qualities 2
        ["colorful", "enjoyable", "feminine", "finished", "hilarious", "surprising", "tasty"],
    ),
    (320, ["slippery"]),  # Describing Qualities 3
    (329, ["applied", "seminar", "theorist", "thinker"]),  # Academic Fields and Ideas
    (341, ["graphics"]),  # Digital Information and Access
    (355, ["bland"]),  # Describing Qualities 4
    (
        359,  # Personality Traits 2
        [
            "aloof",
            "arrogant",
            "assertive",
            "charismatic",
            "discreet",
            "gregarious",
            "optimistic",
            "talented",
            "talkative",
        ],
    ),
    (381, ["detector"]),  # Science, Technology and Materials
    (384, ["extraterrestrial"]),  # Objects in Space
    (391, ["complication", "established", "guideline", "opposed"]),  # Ideas, Conditions, Roles
    (400, ["slogan"]),  # Writing and Communication 2
    (405, ["jockey"]),  # Sports and Competition
    (421, ["blackmail", "loot", "looting"]),  # Law, Government and Society
    (430, ["considerable", "expected", "limited", "restricted", "varied"]),  # Qualities 5
    (
        440,  # Language and Everyday Documents
        ["bracket", "bulletin", "directory", "leaflet", "questionnaire", "voucher", "written"],
    ),
    (
        450,  # Illnesses and Medicines
        [
            "AIDS",
            "coma",
            "crutch",
            "dressing",
            "paralyzed",
            "pill",
            "referral",
            "tumor",
            "ulcer",
            "X-ray",
        ],
    ),
    (451, ["addicted", "drunkenness"]),  # Drugs and Addiction
    (1004, ["pastel"]),  # Visual Art and Design
    (1006, ["folk music", "rehearsal"]),  # Music and Performance
    (1011, ["bowel", "buttocks", "color-blind"]),  # Anatomy and Body Systems
    (1017, ["cutting", "houseplant"]),  # Plants and Botany
    (1018, ["convulsion", "radiation sickness"]),  # Disease and Epidemiology
    (1024, ["crevice"]),  # Geology and Earth Processes
    (1026, ["muggy"]),  # Weather and Climate
    (1029, ["forestry"]),  # Agriculture and Land Management
    (1030, ["crusade"]),  # History and Political Power
    (1036, ["constituency", "electorate"]),  # Government and Civic Institutions
    (1038, ["bloodshed", "casualty", "tactic", "veteran"]),  # War and Diplomacy
    (1040, ["vat"]),  # Industrial Technology and Processes
    (1042, ["compartment"]),  # Mechanics and Machines
    (1044, ["gutter", "slab", "villa"]),  # Construction and Civil Engineering
    (1046, ["short circuit"]),  # Electronics and Electrical Engineering
    (1048, ["computing", "joystick", "multimedia"]),  # Computing and Software
    (1060, ["horoscope"]),  # Religion and Social Theory
    (1062, ["apathy", "inhibition", "preoccupation", "trance"]),  # Psychology and Cognition
    (
        1064,  # Society and Social Behavior
        ["chauvinist", "crackpot", "gaffe", "integrated"],
    ),
    (1070, ["alimony"]),  # Legal Terms and Proceedings
    (1072, ["fluctuation"]),  # Economics and Markets
    (1074, ["auditor", "dividend"]),  # Finance and Accounting
    (
        1076,  # Business and Organizations
        [
            "brewery",
            "conglomerate",
            "insider",
            "redundancy",
            "retailer",
            "strikebreaker",
            "treasurer",
            "tycoon",
        ],
    ),
    (1078, ["landowner"]),  # Agriculture and Farm Life
    (1094, ["flatware"]),  # Kitchen Equipment and Recipe Measures
    (1095, ["morsel"]),  # Food and Cooking 4
    (1112, ["ghostwriter", "nuance", "wisecrack"]),  # Communication and Rhetoric
    (1180, ["agile", "brink", "fastidious", "incongruous"]),  # Advanced Description
)


class VariantEntry(NamedTuple):
    """A variant of a lemma we already hold, keyed by that lemma's GUID."""

    guid: str
    note: str
    variant_text: str
    variant_kind: str


VARIANTS: Sequence[VariantEntry] = (
    VariantEntry("N75_021", "check (bank)", "cheque", "spelling"),
    VariantEntry("N50_084", "license (document)", "licence", "spelling"),
    VariantEntry("N59_070", "license (official permission)", "licence", "spelling"),
    VariantEntry("V06_062", "authorize", "authorise", "spelling"),
    VariantEntry("N07_114", "café", "cafe", "spelling"),
    VariantEntry("N06_109", "hot dog", "hotdog", "spelling"),
    VariantEntry("N09_002", "pants", "trousers", "equivalent"),
    VariantEntry("N36_075", "flight attendant", "steward", "equivalent"),
)


def run_variants(variants: Sequence[VariantEntry]) -> int:
    """Print the variant plan; with --execute, add each through the lemma API."""
    args = parse_args(__doc__ or "")
    print("Variants of held lemmas (no LLM):")
    for entry in variants:
        print(f"  {entry.variant_text!r} ({entry.variant_kind}) on {entry.note} {entry.guid}")
    print()
    if not args.execute:
        return 0
    try:
        for entry in variants:
            response = add_variant(entry.guid, entry.variant_text, variant_kind=entry.variant_kind)
            status = response.get("data", {}).get("status") if isinstance(response, dict) else None
            print(f"  {entry.variant_text} on {entry.guid}: {status}")
    except (BarsukasAPIError, requests.exceptions.RequestException) as error:
        print(f"Variants stopped: {error}", file=sys.stderr)
        return 1
    return 0


def main() -> int:
    sense_status = run_sense_import(SENSE_LISTS, __doc__ or "")
    word_status = run_leveled_import(WORD_GROUPS, (), __doc__ or "")
    variant_status = run_variants(VARIANTS)
    return max(sense_status, word_status, variant_status)


if __name__ == "__main__":
    raise SystemExit(main())

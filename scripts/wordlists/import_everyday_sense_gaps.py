#!/usr/bin/env python3
"""Add the everyday senses missing beside sports and game senses (Dec 2026).

From ``src/reports/sense_gaps.py``: CEFR rates each of these spellings A1-B1
for the part of speech given, but every sense we held for it was a rare
topic-level one -- "check" only in chess and ice hockey, "character" only as a
mahjong suit, "liberty" only as a Go term.  The sports and games imports added
those field senses beside headwords whose ordinary meaning had never been added.

The first batch is the report's ``niche_only`` section (two or more niche
senses), the second its ``single_niche`` section (one).  Left out:

* Senses that are already the everyday one, only rated rare/uncommon -- bishop
  the cleric, captain the rank, athlete, robin, glasses.  Their ratings were
  raised directly; they need no new lemma.
* "go" (an attempt / a turn) -- B2 at best, and a synonym of "turn".
* "fall" as autumn and "check" as a restaurant bill -- US synonyms, which belong
  as synonym rows on "autumn" and "bill" rather than as lemmas.
* "green" the colour -- colour nouns are not held separately.
* "deal" (deal with) -- a phrasal verb; see docs/phrasal_verbs_plan.md.
* "bye" -- CEFR's A1 entry is the interjection, misfiled as a noun.
* "dig" -- no everyday sense worth a lemma at B1.  For "bowl" the verb, the
  missing piece was the sport: "bowling" is added as its own headword.

New senses carry an explicit prominence, since the server's level-based default
("uncommon" below 1000) is for a secondary meaning.  The rating splits a
spelling's frequency across every part of speech, so a noun whose verb is the
main use ("a run", "a walk") is "common", not "very_common".  The existing
field senses stay "rare".

Running without ``--execute`` only prints the plan and makes no HTTP requests.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.wordlists.wordlist_import_helper import SenseEntry, SenseList, run_sense_import

DOMAIN = "everyday English (the ordinary, non-specialist meaning)"
RUN_TAG = "sense_gap_2026_12"

VC = "very_common"
C = "common"


def S(term: str, label: str, hint: str, pos: str, prominence: str) -> SenseEntry:
    """One everyday sense; every entry names its own disambiguation label."""
    return SenseEntry(term, hint, disambiguation=label, pos=pos, prominence=prominence)


def _level(level: int, *entries: SenseEntry) -> SenseList:
    # The per-level tag keeps two senses of one headword at different levels
    # ("block" the piece and the city block) distinguishable on a re-run.
    return SenseList(
        level=level,
        domain=DOMAIN,
        label="everyday",
        tags=(RUN_TAG, f"{RUN_TAG}_L{level}"),
        entries=entries,
    )


SENSE_LISTS = (
    _level(
        101,  # Size and Patterns
        S(
            "diamond",
            "shape",
            "a shape with four equal straight sides standing on one corner",
            "noun",
            C,
        ),
        S("round", "circular", "shaped like a circle or a ball", "adjective", VC),
    ),
    _level(
        106,  # Describing and Qualifying Words
        S(
            "teenage",
            "age",
            "aged between 13 and 19, or relating to people of that age",
            "adjective",
            VC,
        ),
    ),
    _level(
        115,  # More Places in Town
        S(
            "block",
            "city block",
            "the area of a town bounded by four streets, as in 'two blocks away'",
            "noun",
            C,
        ),
        S("bar", "drinks", "a place where alcoholic drinks are sold and drunk", "noun", VC),
        S(
            "stall",
            "market",
            "a table or small stand where goods are sold, as at a market",
            "noun",
            C,
        ),
    ),
    _level(
        120,  # Parts of Buildings
        S("opening", "gap", "a hole or gap that something can pass through", "noun", C),
    ),
    _level(
        133,  # Health and Body
        S(
            "touch",
            "sense",
            "the act of touching, or the sense by which you feel things",
            "noun",
            C,
        ),
    ),
    _level(
        145,  # Movement and Sending
        S(
            "move",
            "relocation",
            "a change of place, home or position, as in 'the move to London'",
            "noun",
            C,
        ),
        S("return", "coming back", "the act of coming or going back to a place", "noun", C),
        S(
            "entry",
            "entering",
            "the act of going in, or the right to go in, as in 'no entry'",
            "noun",
            C,
        ),
        S("twist", "turning", "a turning or twisting movement or shape", "noun", C),
    ),
    _level(
        176,  # Money, Payments and Agreements
        S(
            "check",
            "bank",
            "a written order telling a bank to pay money from an account (British 'cheque')",
            "noun",
            C,
        ),
    ),
    _level(
        184,  # Materials and Substances 3
        S(
            "diamond",
            "gemstone",
            "a very hard, clear, precious stone used in jewellery and cutting tools",
            "noun",
            VC,
        ),
    ),
    _level(
        185,  # Electronics and Devices
        S("tape", "record", "to record sound or pictures, as in 'tape a programme'", "verb", C),
    ),
    _level(
        194,  # Everyday Objects 2
        S(
            "block",
            "solid piece",
            "a solid piece of wood, stone, ice or similar material with flat sides",
            "noun",
            C,
        ),
        S(
            "bar",
            "long piece",
            "a long, straight piece of metal or wood, or a block of soap or chocolate",
            "noun",
            C,
        ),
        S("straw", "drinking", "a thin tube for sucking a drink into the mouth", "noun", C),
    ),
    _level(
        195,  # Household and Useful Objects
        S(
            "pack",
            "packet",
            "a small box or bag of things sold together, as in 'a pack of gum'",
            "noun",
            C,
        ),
    ),
    _level(
        204,  # Weapons and Combat
        S("shot", "gunfire", "the act of firing a gun, or the sound of it", "noun", VC),
        S("strike", "attack", "a sudden military attack, especially from the air", "noun", C),
        S(
            "capture",
            "catch",
            "to catch a person or animal and keep them as a prisoner",
            "verb",
            VC,
        ),
    ),
    _level(
        210,  # Vehicles 2
        S(
            "lane",
            "traffic",
            "one of the marked strips a road is divided into for traffic",
            "noun",
            C,
        ),
    ),
    _level(
        215,  # Holidays and Events
        S(
            "opening",
            "beginning",
            "the start of something, or a ceremony to open a new building or event",
            "noun",
            C,
        ),
    ),
    _level(
        216,  # Appointments, Services and Scheduling
        S(
            "check",
            "inspection",
            "an examination to make sure something is correct, safe or working",
            "noun",
            C,
        ),
    ),
    _level(
        221,  # Abstract Ideas and Concepts
        S(
            "character",
            "personality",
            "the qualities that make a person or place what it is",
            "noun",
            C,
        ),
        S("combination", "mixture", "two or more things joined or mixed together", "noun", VC),
    ),
    _level(
        222,  # Ideas, Roles and Results
        S("fix", "solution", "a solution to a problem, as in 'a quick fix'", "noun", C),
        S("substitute", "replacement", "a person or thing used in place of another", "noun", C),
        S("slip", "mistake", "a small mistake, as in 'a slip of the tongue'", "noun", C),
    ),
    _level(
        255,  # Roads and Routes
        S(
            "turn",
            "direction",
            "a change of direction, as in 'take the next left turn' or 'a turn in the road'",
            "noun",
            C,
        ),
        S("lane", "narrow road", "a narrow road, especially in the country", "noun", C),
    ),
    _level(
        260,  # Everyday Activities 2
        S("try", "attempt", "an attempt to do something, as in 'have a try'", "noun", C),
        S("walk", "journey on foot", "a journey on foot, as in 'go for a walk'", "noun", C),
        S("routine", "habit", "the usual order in which you do things every day", "noun", VC),
    ),
    _level(
        264,  # Sports and Leisure Activities
        S(
            "handball",
            "sport",
            "a team game in which players throw a ball into the other team's goal",
            "noun",
            VC,
        ),
        # A new headword: "bowl" the verb was only the cricket sense, and the
        # ten-pin sport had no lemma at all.
        SenseEntry(
            "bowling",
            "the game of rolling a heavy ball down a lane to knock over pins",
            unique=True,
            pos="noun",
            prominence=VC,
        ),
    ),
    _level(
        279,  # Food and Cooking 2
        S(
            "slice",
            "piece",
            "a thin flat piece cut from bread, meat, cake or other food",
            "noun",
            VC,
        ),
    ),
    _level(
        280,  # Ideas, Rights and Beliefs
        S("liberty", "freedom", "the freedom to live, act and speak as you choose", "noun", VC),
    ),
    _level(
        295,  # Writing and Communication
        S(
            "entry",
            "listed item",
            "an item written in a diary, dictionary, list or competition",
            "noun",
            C,
        ),
    ),
    _level(
        296,  # Work and Employment
        S(
            "strike",
            "work stoppage",
            "a time when workers refuse to work, to protest or demand something",
            "noun",
            C,
        ),
        S("promote", "job", "to move someone to a higher position or rank at work", "verb", C),
    ),
    _level(
        300,  # Life, Risk and Well-Being
        S("fall", "falling", "the act of falling to the ground, as in 'a bad fall'", "noun", C),
    ),
    _level(
        311,  # Jobs 3
        S(
            "dealer",
            "seller",
            "a person or business that buys and sells a particular kind of goods, as in 'a car dealer'",
            "noun",
            VC,
        ),
    ),
    _level(
        316,  # Titles and Ranks
        S(
            "rank",
            "position",
            "a position in an organization, especially the army or police",
            "noun",
            C,
        ),
    ),
    _level(
        330,  # Arts and Creative Works
        S("character", "story", "a person in a book, play or film", "noun", VC),
        S("shot", "photograph", "a photograph, or a single scene in a film", "noun", C),
        S("single", "song", "a song or piece of music sold or released on its own", "noun", C),
        S("twist", "plot", "an unexpected development in a story or situation", "noun", C),
    ),
    _level(
        405,  # Sports and Competition
        S(
            "round",
            "stage",
            "one stage in a competition or series of events, as in 'the second round'",
            "noun",
            C,
        ),
    ),
    _level(
        429,  # Time and Historical Periods
        S(
            "chariot",
            "ancient vehicle",
            "a two-wheeled vehicle pulled by horses, used in ancient warfare and racing",
            "noun",
            VC,
        ),
    ),
    _level(
        440,  # Language and Everyday Documents
        S("slip", "paper", "a small piece of paper, as in 'a payment slip'", "noun", C),
    ),
    _level(
        445,  # Sports and Movement
        S("run", "running", "an act or period of running, as in 'go for a run'", "noun", C),
        S("throw", "throwing", "the act of throwing something, as in 'a good throw'", "noun", C),
    ),
    _level(
        475,  # Managing and Changing
        S(
            "promote",
            "publicize",
            "to advertise something or help it become known or successful",
            "verb",
            C,
        ),
    ),
)


if __name__ == "__main__":
    raise SystemExit(run_sense_import(SENSE_LISTS, __doc__ or ""))

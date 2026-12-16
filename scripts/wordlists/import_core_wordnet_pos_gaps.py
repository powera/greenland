#!/usr/bin/env python3
"""Add Core WordNet verbs and missing parts of speech (Dec 2026).

Second batch from the Core WordNet comparison (see
``import_core_wordnet_gaps.py`` for the source; Core WordNet, Boyd-Graber et
al., ``core_wordnet_gaps.py`` on Dorothy Day, 2026-12-16).  Only headwords were
taken from it; every gloss and hint below is our own.  WordNet 3.0 Copyright
2006 by Princeton University.  All rights reserved.

Everything goes through ``add_sense`` with the part of speech fixed and a
hint, not ``add_word``: add_word's sense discovery tends to rename a verb's
sense to a synonym ("place" -> "put") and queue it, while add_sense keeps the
headword it is given.  Two groups:

* The report's ``missing`` verbs and phrasal verbs, the ones the first batch
  held back.  Left out: misspellings in the source (instal; hypnothize is
  added as "hypnotize", swop as "swap"), "authorise" (a spelling variant of
  "authorize", added by the first batch) and the second senses of choke,
  scramble, tease and explode, which can follow once the first exists.
* The ``other_pos`` rows: a spelling we hold, but not in the part of speech
  Core lists -- "ring" and "step" only as nouns, "late" and "early" only as
  adverbs.  Two words from the sentence-token check join them: the verbs
  "book" and "award", which leave "booked" and "awarded" nowhere to link.
  Left out: colour nouns (black, blue, red: colours are adjectives), "few",
  "first", "other", "unlike" and "zero" (function-word or numeral overlap),
  "damn", and rare senses (cash advance, compact car, ski lift, birdcall,
  social call, drop as a cliff, post as mail, wake as a vigil, sweet as a
  dessert, overall the garment, parallel as an analogue, the contrary,
  manufacture, resident, handicap, level as raze, whip, pawn, plot as a
  diagram).

Three Core nouns are UK or clipped words for lemmas we hold, and are added as
variants instead (no LLM): bike on bicycle, flat on apartment, lift on
elevator.

Levels: the named band for everyday words, the 1000+ topic levels for
specialist ones; only the most basic verbs (step, park, kiss, ring, book ...)
go below 200.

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
    run_sense_import,
)

DOMAIN = "everyday English (the ordinary, non-specialist meaning)"
RUN_TAG = "core_wordnet_pos_2026_12"

VC = "very_common"
C = "common"
U = "uncommon"


def V(term: str, label: str, hint: str, prominence: str = C) -> SenseEntry:
    """A verb sense."""
    return SenseEntry(term, hint, disambiguation=label, pos="verb", prominence=prominence)


def N(term: str, label: str, hint: str, prominence: str = C) -> SenseEntry:
    """A noun sense."""
    return SenseEntry(term, hint, disambiguation=label, pos="noun", prominence=prominence)


def A(term: str, label: str, hint: str, prominence: str = C) -> SenseEntry:
    """An adjective sense."""
    return SenseEntry(term, hint, disambiguation=label, pos="adjective", prominence=prominence)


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
        145,  # Movement and Sending
        V("step", "walk", "to move one foot forward or onto something, as in 'step outside'"),
        V("trip", "stumble", "to catch your foot on something and almost fall"),
    ),
    _level(
        153,  # Getting, Changing and Doing Verbs
        V("park", "vehicle", "to stop a car and leave it in a place", VC),
        V("kiss", "lips", "to touch someone with your lips to show love or to greet them", VC),
        V(
            "ring",
            "make a bell sound",
            "to make the sound of a bell or phone, as in 'the phone rang'",
        ),
        V("copy", "imitate", "to do or make something the same way as someone else"),
        V("spell", "letters", "to say or write the letters of a word in order", VC),
    ),
    _level(
        176,  # Money, Payments and Agreements
        V("refund", "repay", "to give money back to a customer"),
        V("reward", "give a reward", "to give someone something for doing well"),
        V("insure", "insurance", "to buy insurance against loss or damage to something"),
    ),
    _level(
        204,  # Weapons and Combat
        V("attack", "assault", "to use violence against a person or place", VC),
        V("bomb", "bombs", "to attack a place with bombs"),
    ),
    _level(
        205,  # Tools and Equipment
        N("load", "burden", "something heavy that is carried, as in 'a heavy load'"),
        N("post", "stake", "a strong upright pole fixed in the ground", U),
    ),
    _level(
        210,  # Vehicles 2
        V("board", "get on", "to get on a ship, train, bus or plane"),
        N("sail", "canvas", "a large sheet of cloth on a boat that catches the wind"),
        N("flat", "flat tire", "a tire with no air in it", U),
    ),
    _level(
        214,  # Existence and Perception Verbs
        V("mind", "object", "to be annoyed or worried by something, as in 'do you mind?'", VC),
        V("suit", "be convenient", "to be acceptable or convenient for someone"),
        V("match", "go together", "to be the same as or look good with something else"),
        V("trouble", "worry", "to make someone feel worried or upset", U),
    ),
    _level(
        216,  # Appointments, Services and Scheduling
        V("book", "reserve", "to arrange to have a seat, room or ticket", VC),
    ),
    _level(
        219,  # Landforms and Natural Features
        N("well", "water hole", "a deep hole in the ground from which water is taken"),
    ),
    _level(
        220,  # Periods and Times
        N("break", "pause", "a short time when you stop working or resting", VC),
        N("dark", "darkness", "the lack of light, as in 'afraid of the dark'"),
    ),
    _level(
        222,  # Ideas, Roles and Results
        N("progress", "advancement", "movement toward a goal or a better state", VC),
        N("use", "using", "the act of using something, as in 'for personal use'", VC),
    ),
    _level(
        223,  # People, Things and Activities 2
        N("stand", "stall", "a small table or structure where things are sold"),
        N("taste", "sense", "the sense that lets you know the flavor of food"),
    ),
    _level(
        225,  # Time and Duration
        A("late", "after the expected time", "arriving or happening after the usual time", VC),
        A("early", "before the expected time", "arriving or happening near the beginning", VC),
        A("current", "present", "happening or existing now", VC),
        A("daily", "every day", "happening every day, as in 'a daily walk'"),
    ),
    _level(
        230,  # Communication, Feelings and Discovery
        N("call", "phone call", "an act of telephoning someone", VC),
        V("ring", "telephone", "to telephone someone, as in 'I'll ring you tomorrow'", U),
    ),
    _level(
        249,  # Regions and Directions
        N("left", "side", "the left side or direction, as in 'on the left'"),
        A("forward", "front", "toward or at the front", U),
    ),
    _level(
        255,  # Roads and Routes
        N("stop", "bus stop", "a place where a bus or train stops for passengers", VC),
        N("lift", "ride", "a free ride in someone's car", U),
        N("toll", "road fee", "money paid to use a road or bridge"),
    ),
    _level(
        260,  # Everyday Activities 2
        V("nap", "short sleep", "to sleep for a short time during the day"),
        V("sip", "drink slowly", "to drink in small amounts"),
        V("yawn", "tiredness", "to open your mouth wide and breathe in when tired or bored"),
        V("shiver", "cold", "to shake slightly because you are cold or afraid"),
        V("undress", "clothes", "to take off your clothes"),
        V("sightsee", "tourism", "to visit famous places as a tourist", U),
        V("hike", "walk", "to go for a long walk in the countryside"),
        V("recycle", "reuse", "to treat used materials so they can be used again"),
        V("photocopy", "copy", "to make a copy of a document on a machine", U),
        V("work out", "exercise", "to exercise to keep fit"),
    ),
    _level(
        264,  # Sports and Leisure Activities
        V("wrestle", "fight", "to fight by holding and trying to throw someone down"),
    ),
    _level(
        270,  # Abstract Concepts 2
        N("contrast", "difference", "a clear difference between two things"),
        N("opposite", "reverse", "a person or thing that is completely different from another"),
    ),
    _level(
        276,  # Quantities and Measurement
        N("decrease", "reduction", "a fall in amount or number"),
        N("limit", "maximum", "the greatest amount allowed or possible", VC),
        N("rise", "increase", "an increase in amount, number or level"),
        N("drop", "liquid", "a very small amount of liquid, as in 'a drop of rain'", VC),
    ),
    _level(
        278,  # Farming and Livestock
        V("bark", "dog", "to make the short loud sound a dog makes"),
    ),
    _level(
        279,  # Food and Cooking 2
        N("peel", "skin of fruit", "the outer skin of a fruit or vegetable"),
    ),
    _level(
        280,  # Ideas, Rights and Beliefs
        N("good", "goodness", "what is morally right, as in 'good and evil'"),
        N("stand", "position", "an opinion that someone states publicly", U),
        A("just", "fair", "fair and morally right, as in 'a just cause'", U),
    ),
    _level(
        281,  # Religions and Beliefs
        V("fast", "not eat", "to eat no food for a period, often for religious reasons", U),
    ),
    _level(
        296,  # Work and Employment
        N("leave", "time off", "time allowed away from work, as in 'sick leave'"),
        N("professional", "expert", "a person who does a job that needs special training"),
    ),
    _level(
        299,  # Government and Society
        V("march", "walk in protest", "to walk with others to protest or as soldiers do"),
    ),
    _level(
        300,  # Life, Risk and Well-Being
        A("well", "healthy", "in good health, as in 'I don't feel well'", VC),
        V("overeat", "eat too much", "to eat more than you need", U),
    ),
    _level(
        303,  # More Complex Feelings
        V("disappoint", "let down", "to make someone sad by not being as good as they hoped", VC),
        V("resent", "feel bitter", "to feel angry because you think something is unfair"),
        V("yearn", "long for", "to want something very much", U),
        V("tempt", "attract", "to make someone want to do something, often something wrong"),
        V("indulge", "enjoy freely", "to allow yourself to have something you enjoy"),
        V("splurge", "spend freely", "to spend a lot of money on something you enjoy", U),
        V("stun", "shock", "to surprise or shock someone very much"),
        V("calm", "soothe", "to make someone less upset or excited"),
        N("regret", "sorrow", "a feeling of sadness about something you did or did not do"),
        N("urge", "strong desire", "a strong wish to do something"),
        A("content", "satisfied", "happy and satisfied with what you have"),
    ),
    _level(
        310,  # People and Roles 2
        N("graduate", "former student", "a person who has finished a degree or school"),
    ),
    _level(
        312,  # Relationships and Social Interaction
        V("brag", "boast", "to talk proudly about what you have or have done"),
        V("tease", "make fun of", "to laugh at someone in a playful or unkind way"),
        V("harass", "pester", "to keep annoying or threatening someone"),
        V("mistreat", "treat badly", "to treat a person or animal cruelly"),
        V("ostracize", "exclude", "to refuse to include someone in a group", U),
        V("abuse", "insult", "to speak to someone rudely and cruelly"),
        V("bargain", "negotiate", "to argue about the price or terms of something"),
        V("compromise", "meet halfway", "to agree by each side giving up part of what it wants"),
        V("snuggle", "cuddle", "to lie or sit close to someone for warmth or love"),
        V("eavesdrop", "listen secretly", "to listen secretly to other people's conversation"),
        V("bow", "bend in respect", "to bend your head or body to greet or show respect"),
        V("please", "make happy", "to make someone happy or satisfied"),
        V("fool around", "behave playfully", "to behave in a silly or careless way"),
        N("quarrel", "argument", "an angry argument"),
        N("welcome", "greeting", "a friendly greeting given to someone arriving"),
    ),
    _level(
        316,  # Titles and Ranks
        N("crown", "headdress", "a ring of gold and jewels worn by a king or queen"),
    ),
    _level(
        318,  # Describing Qualities 2
        A("right", "correct", "correct or true, as in 'the right answer'", VC),
        A("still", "motionless", "not moving"),
        A("human", "of people", "relating to people, as in 'human nature'", VC),
    ),
    _level(
        319,  # Everyday Action Verbs
        V("knock", "on a door", "to hit a door with your hand to get attention", VC),
        V("slap", "hit", "to hit someone with the flat inside of your hand"),
        V("sniff", "smell", "to breathe in quickly through your nose, often to smell"),
        V("shrug", "shoulders", "to raise your shoulders to show you do not know or care"),
        V("crouch", "squat", "to bend your knees and lower your body close to the ground"),
        V("tiptoe", "walk quietly", "to walk quietly on your toes"),
        V("stride", "walk", "to walk with long steps"),
        V("stumble", "trip", "to nearly fall while walking"),
        V("tumble", "fall", "to fall suddenly and roll over"),
        V("wriggle", "squirm", "to twist and turn your body"),
        V("twitch", "jerk", "to make a small sudden movement you cannot control"),
        V("gasp", "breathe in", "to breathe in suddenly and loudly from shock or effort"),
        V("choke", "airway", "to be unable to breathe because something blocks your throat"),
        V("plug", "block", "to fill or block a hole"),
        V("screw", "fasten", "to fasten something with screws"),
        V("hook", "fasten", "to fasten or hang something with a hook", U),
        V("drain", "empty", "to let liquid flow out of something"),
        V("leak", "escape", "to let liquid or gas escape through a hole"),
        V("pop", "burst", "to burst with a short loud sound"),
        V("snap", "break", "to break suddenly with a sharp sound"),
        V("stamp", "feet", "to put your foot down hard and loudly"),
        V("tick", "clock", "to make the short regular sound a clock makes", U),
        V("flush", "toilet", "to clean a toilet by making water flow through it"),
    ),
    _level(
        321,  # Change and Effects
        V("thaw", "melt", "to become soft or liquid after being frozen"),
        V("ignite", "set on fire", "to start burning or make something start burning"),
        V("explode", "blow up", "to burst violently, as a bomb does", VC),
        V("widen", "make wider", "to become or make something wider"),
        V("enlarge", "make bigger", "to make something larger"),
        V("deteriorate", "worsen", "to become worse"),
        V("intensify", "strengthen", "to become or make something stronger or more extreme"),
        V("prosper", "thrive", "to be successful, especially with money"),
    ),
    _level(
        330,  # Arts and Creative Works
        N("craft", "skill", "skill in making things by hand"),
        N("taste", "preference", "the kinds of things a person likes, as in 'taste in music'"),
        A("live", "not recorded", "performed in front of people, not recorded", VC),
    ),
    _level(
        341,  # Digital Information and Access
        V("update", "make current", "to add the newest information or changes to something", VC),
        V("swipe", "touchscreen", "to move a finger across a touch screen"),
    ),
    _level(
        359,  # Personality Traits 2
        A("mature", "grown-up", "behaving in a sensible adult way"),
    ),
    _level(
        370,  # Shapes and Qualities 2
        A("even", "flat", "flat and smooth, or at the same level"),
    ),
    _level(
        380,  # Math and Quantities 2
        A("even", "divisible by two", "able to be divided exactly by two, as 2, 4, 6"),
    ),
    _level(
        381,  # Science, Technology and Materials
        A("liquid", "fluid", "in the form of a liquid, not a solid or a gas"),
    ),
    _level(
        391,  # Ideas, Conditions and Roles
        N("catch", "drawback", "a hidden problem, as in 'what's the catch?'", U),
        A("concrete", "specific", "real and specific, not abstract, as in 'concrete evidence'"),
        A("joint", "shared", "shared or done by two or more people"),
        A("representative", "typical", "typical of a larger group", U),
    ),
    _level(
        400,  # Writing and Communication 2
        V("revise", "improve a text", "to change a piece of writing to improve or correct it"),
    ),
    _level(
        405,  # Sports and Competition
        V("award", "give a prize", "to officially give a prize or money to someone"),
    ),
    _level(
        415,  # Everyday Action Verbs 2
        V("misplace", "lose", "to put something somewhere and then forget where"),
        V("dump", "throw away", "to get rid of something you do not want"),
        V("budge", "move slightly", "to move a little, often used with 'not'"),
        V("rock", "sway", "to move gently backward and forward or from side to side"),
        V("fan", "cool", "to move the air with a fan or your hand to cool something", U),
        V("flash", "shine briefly", "to shine brightly for a moment"),
        V("soar", "fly high", "to fly high in the air"),
        V("hover", "stay in the air", "to stay in one place in the air"),
        V("linger", "stay", "to stay somewhere longer than needed"),
        V("cower", "shrink in fear", "to bend down or move back because you are afraid", U),
        V("slump", "sit heavily", "to sit or fall down heavily, as if very tired"),
        V("swap", "exchange", "to give something and receive something else in return"),
        V("ditch", "abandon", "to get rid of or leave something or someone", U),
        V("break down", "stop working", "to stop working, as a car or machine does"),
        V("wear out", "become useless", "to become thin or broken from use"),
    ),
    _level(
        421,  # Law, Government and Society
        V("acquit", "find not guilty", "to decide in court that someone is not guilty"),
        V("prosecute", "bring to trial", "to officially accuse someone of a crime in court"),
        V("deport", "expel", "to force a foreigner to leave a country"),
        V("impound", "seize", "to take something away by legal authority"),
        V("extort", "obtain by threats", "to get money from someone by threats", U),
        V("plagiarize", "copy work", "to use another person's work as your own"),
        V("legislate", "make laws", "to make laws"),
        V("plot", "plan secretly", "to plan secretly to do something harmful"),
        V("break in", "burgle", "to enter a building by force to steal"),
    ),
    _level(
        440,  # Language and Everyday Documents
        V("underline", "draw a line", "to draw a line under a word"),
        V("register", "enroll", "to put your name on an official list"),
    ),
    _level(
        450,  # Illnesses and Medicines
        V("inject", "needle", "to put a drug into the body with a needle"),
        V("hiccup", "spasm", "to make a sudden sound in the throat that you cannot control", U),
        V("poison", "harm with poison", "to harm or kill someone with poison"),
        N("burn", "injury", "an injury caused by fire or heat"),
        N("break", "fracture", "a place where a bone is broken", U),
    ),
    _level(
        455,  # Thinking and Influence Verbs
        V("speculate", "guess", "to guess possible answers without knowing for sure"),
        V("precede", "come before", "to come before something in time or order"),
    ),
    _level(
        470,  # Creating and Moving Verbs
        V("branch", "divide", "to divide into smaller parts, as a road or a tree does", U),
        V("swarm", "crowd", "to move together in a large crowd", U),
    ),
    _level(
        471,  # Making, Handling and Moving Verbs
        V("fling", "throw", "to throw something carelessly or with force"),
        V("hurl", "throw hard", "to throw something with great force"),
        V("pluck", "pull out", "to pull something out or off quickly, such as a feather"),
        V("topple", "fall over", "to fall over or make something fall over"),
        V("inflate", "fill with air", "to fill something with air or gas"),
        V("crop", "cut", "to cut off the edges of a picture or the top of hair"),
        V("eject", "throw out", "to push or throw something or someone out"),
        V("displace", "move out", "to force someone or something out of its usual place"),
        V("circulate", "spread", "to move around or pass from person to person"),
        V("force", "push", "to move something using physical strength"),
    ),
    _level(
        475,  # Managing and Changing
        V("activate", "switch on", "to make a device or process start working"),
        V("consolidate", "combine", "to join several things into one"),
        V("modernize", "update", "to make something more modern"),
        V("substitute", "replace", "to use someone or something instead of another"),
        V("master", "learn fully", "to learn to do something very well", C),
        V("time", "measure duration", "to measure how long something takes"),
        V("overwhelm", "overpower", "to be too much for someone to deal with"),
        V("overlook", "miss", "to fail to notice something"),
        V("embark", "begin", "to start something new, as in 'embark on a career'"),
        V("clear", "empty", "to remove things or people from a place"),
    ),
    _level(
        480,  # Speaking and Explaining
        V("mutter", "mumble", "to speak quietly and unclearly"),
        V("snarl", "speak angrily", "to say something in an angry, unfriendly way", U),
        V("proclaim", "announce", "to say something publicly and officially"),
        V("digress", "go off topic", "to talk about something not connected to the main subject"),
        V("jest", "joke", "to say something as a joke", U),
        V("applaud", "clap", "to clap your hands to show approval"),
    ),
    _level(
        481,  # Formal Communication and Influence Verbs
        V("denounce", "condemn", "to criticize someone or something strongly in public"),
        V("coerce", "force", "to make someone do something by threats"),
        V("provoke", "cause a reaction", "to cause a strong reaction, often anger"),
        V("evoke", "bring to mind", "to bring a feeling or memory into the mind"),
        V("mislead", "deceive", "to make someone believe something untrue"),
        V("fabricate", "invent", "to invent a false story or false evidence"),
        V("falsify", "fake", "to change a document or record so it is false"),
        V("captivate", "charm", "to hold someone's attention with charm or beauty"),
        V("stereotype", "pigeonhole", "to judge a person by a fixed idea about their group"),
        V("feign", "pretend", "to pretend to feel or have something", U),
        V("dedicate", "devote", "to give your time or a work to a person or purpose"),
        V("relinquish", "give up", "to give up power, a claim or a possession", U),
    ),
    _level(
        1012,  # Clinical Medicine and Treatment
        V("amputate", "cut off", "to remove a limb in a medical operation"),
        V("screen", "test", "to test people for a disease or examine them carefully", U),
    ),
    _level(
        1011,  # Anatomy and Body Systems
        N("beat", "pulse", "one stroke of the heart, as in 'heartbeat'", U),
    ),
    _level(
        1013,  # Animals and Zoology
        N("mold", "fungus", "a soft green or black growth on old food or damp walls"),
    ),
    _level(
        1018,  # Disease and Epidemiology
        A("terminal", "fatal", "of an illness that will cause death", U),
    ),
    _level(
        1026,  # Weather and Climate
        V("storm", "weather", "to rain, snow or blow hard", U),
    ),
    _level(
        1038,  # War and Diplomacy
        V("desert", "abandon duty", "to leave the army without permission", U),
        V("behead", "decapitate", "to cut someone's head off", U),
        V("mastermind", "plan", "to plan and direct a complicated operation", U),
    ),
    _level(
        1042,  # Mechanics and Machines
        V("perforate", "pierce", "to make a hole or holes through something", U),
    ),
    _level(
        1044,  # Construction and Civil Engineering
        V("excavate", "dig", "to dig in the ground to uncover old buried objects"),
    ),
    _level(
        1062,  # Psychology and Cognition
        V("hypnotize", "trance", "to put someone into a state like sleep", U),
    ),
    _level(
        1074,  # Finance and Accounting
        V("lease", "rent", "to rent property or equipment for a fixed time"),
        V("profit", "make money", "to gain money or an advantage from something"),
        V("remunerate", "pay", "to pay someone for work", U),
        V("redeem", "exchange", "to exchange a voucher or coupon for goods or money", U),
        V("overcharge", "charge too much", "to ask someone for too much money"),
    ),
    _level(
        1076,  # Business and Organizations
        V("market", "sell", "to advertise and sell a product"),
        V("cater", "provide food", "to provide food and drinks for an event", U),
    ),
    _level(
        1112,  # Communication and Rhetoric
        V("abridge", "shorten", "to make a book or speech shorter", U),
    ),
)


def _form_word_level(level: int, *entries: SenseEntry) -> SenseList:
    """A list of batch-1 words that add_word could not add (see FORM_WORD_LISTS)."""
    return SenseList(
        level=level,
        domain=DOMAIN,
        label="everyday",
        tags=(RUN_TAG, f"{RUN_TAG}_formword_L{level}"),
        entries=entries,
    )


# Core nouns and adjectives the first batch could not add: add_word treats a
# spelling as present when it is stored as any form of another word -- "moving"
# of move, "graphics" of graphic, "AIDS" of aid -- or as a legacy synonym row
# (strap on "bag").  add_sense has no such check.  Left as plain forms: finished,
# applied, established, opposed, integrated, restricted, varied, prolonged,
# expected, hunting, cutting, computing.  "confrontation" is a retry (the first
# run returned no definitions) and "pill" adds the sense its pending row named.
FORM_WORD_LISTS = (
    _form_word_level(
        205,  # Tools and Equipment
        N("strap", "band", "a strip of leather or cloth used to fasten or carry something"),
    ),
    _form_word_level(
        222,  # Ideas, Roles and Results
        N("means", "method", "a way of doing something, as in 'a means of transport'"),
    ),
    _form_word_level(
        255,  # Roads and Routes
        N("crossing", "place to cross", "a place where people can cross a road or border"),
    ),
    _form_word_level(
        279,  # Food and Cooking 2
        N("leftovers", "food", "food left after a meal, eaten later"),
        N("dressing", "salad", "a sauce for salads"),
    ),
    _form_word_level(
        299,  # Government and Society
        N("housing", "homes", "houses and flats for people to live in", VC),
    ),
    _form_word_level(
        303,  # More Complex Feelings
        A("moving", "touching", "causing strong feelings of sadness or sympathy"),
    ),
    _form_word_level(
        312,  # Relationships and Social Interaction
        N("confrontation", "conflict", "an angry argument or fight between people or groups"),
    ),
    _form_word_level(
        318,  # Describing Qualities 2
        A("surprising", "unexpected", "causing surprise", VC),
    ),
    _form_word_level(
        341,  # Digital Information and Access
        N("graphics", "images", "pictures and images, especially made by computer"),
    ),
    _form_word_level(
        430,  # Describing Qualities 5
        A("considerable", "large", "large in size or amount", VC),
        A("limited", "small in amount", "small in amount or number, as in 'limited time'", VC),
    ),
    _form_word_level(
        440,  # Language and Everyday Documents
        A("written", "in writing", "done in writing, as in 'a written exam'"),
    ),
    _form_word_level(
        450,  # Illnesses and Medicines
        N("AIDS", "disease", "a serious disease of the immune system caused by HIV", VC),
        N("pill", "contraceptive", "a pill taken to prevent pregnancy, as in 'on the pill'", U),
        N("dressing", "wound", "a cover put on a wound to protect it", U),
    ),
    _form_word_level(
        1042,  # Mechanics and Machines
        N("compartment", "section", "a separate section of a container, vehicle or train"),
    ),
)


class VariantEntry(NamedTuple):
    """A variant of a lemma we already hold, keyed by that lemma's GUID."""

    guid: str
    note: str
    variant_text: str
    variant_kind: str


VARIANTS: Sequence[VariantEntry] = (
    VariantEntry("N40_007", "bicycle", "bike", "abbreviation"),
    VariantEntry("N07_026", "apartment", "flat", "equivalent"),
    VariantEntry("N07_117", "elevator", "lift", "equivalent"),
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
    sense_status = run_sense_import((*SENSE_LISTS, *FORM_WORD_LISTS), __doc__ or "")
    variant_status = run_variants(VARIANTS)
    return max(sense_status, variant_status)


if __name__ == "__main__":
    raise SystemExit(main())

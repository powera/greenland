#!/usr/bin/env python3
"""Add common second senses of words we hold, from Core WordNet (Dec 2026).

Third batch from the Core WordNet comparison (see ``import_core_wordnet_gaps.py``
for the source; Core WordNet, Boyd-Graber et al., ``core_wordnet_gaps.py`` on
Dorothy Day, 2026-12-16).  Only headwords were taken from it; every gloss and
hint below is our own.  WordNet 3.0 Copyright 2006 by Princeton University.
All rights reserved.

These are the report's ``fewer_senses`` rows: Core lists more senses of a
spelling and part of speech than we hold -- "charge" without the accusation,
"degree" without the academic degree, "mouse" only as the animal.  All 378
groups were read by hand.  Most need nothing: our sense already is Core's,
or Core's extra sense is rare or technical (a gear's tooth, a ship's list,
radioactive decay, the Confederacy as "the South").  The senses below are the
ones a learner meets, each with its own hint.

Every entry goes through ``add_sense``, which first asks whether one of the
headword's existing senses already is the one described.  Where our held sense
carries no label, the hint may describe it; the call then reports ``covered``
and tags it rather than adding a duplicate, at the cost of one call.

Left out on purpose: colour nouns (orange, navy, silver), ordinals ("second"),
coin sides (heads, tails), the racial sense of "white", and senses that are
other words' business ("holiday" as vacation, "story" as storey).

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
RUN_TAG = "core_wordnet_senses_2026_12"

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
        165,  # Plants and Growth
        N("bed", "garden", "an area of ground where flowers or vegetables are grown", U),
    ),
    _level(
        175,  # Having and Giving
        N("present", "gift", "something you give someone, as on a birthday", VC),
    ),
    _level(
        176,  # Money, Payments and Agreements
        N("note", "banknote", "a piece of paper money"),
        N("quarter", "coin", "a coin worth 25 cents"),
        N("tip", "gratuity", "extra money given to a waiter or driver for good service"),
    ),
    _level(
        185,  # Electronics and Devices
        N("tape", "recording", "a recording made on magnetic tape", U),
        N("volume", "loudness", "how loud a sound is, as in 'turn up the volume'"),
    ),
    _level(
        190,  # Clothing and Accessories 2
        N("bow", "ribbon", "a knot with two loops, tied in a ribbon or shoelace", U),
    ),
    _level(
        200,  # Everyday Objects 4
        N("chest", "box", "a large strong box for storing things", U),
        N("leg", "furniture", "one of the parts that hold up a table or chair", U),
        N("outlet", "electric socket", "a place in a wall where you plug in electrical things"),
        N("scale", "weighing", "a device for weighing things or people"),
        N("tissue", "paper", "a piece of soft paper used to blow your nose"),
    ),
    _level(
        205,  # Tools and Equipment
        N("file", "tool", "a metal tool with a rough surface for smoothing", U),
        N("roll", "cylinder", "something rolled into a tube shape, as in 'a roll of tape'"),
    ),
    _level(
        210,  # Vehicles 2
        N("conductor", "fare collector", "a person who checks tickets on a train or bus", U),
        N("engine", "locomotive", "the vehicle that pulls a train", U),
        N("horn", "car horn", "the device in a vehicle that makes a loud warning sound"),
        N("track", "railway", "the rails that a train runs on"),
        N("vessel", "ship", "a ship or large boat", U),
        N("wing", "aircraft", "one of the long flat parts that hold a plane in the air"),
    ),
    _level(
        214,  # Existence and Perception Verbs
        V("look", "seem", "to seem or appear, as in 'you look tired'", VC),
        V("follow", "obey", "to act according to rules or advice"),
        V("endure", "last", "to continue to exist for a long time", U),
    ),
    _level(
        215,  # Holidays and Events
        N("attraction", "tourist site", "a place or event people visit for interest or fun"),
        N("ball", "dance", "a large formal party with dancing", U),
    ),
    _level(
        216,  # Appointments, Services and Scheduling
        N("conflict", "clash of plans", "two events planned for the same time", U),
        N("slot", "time slot", "a time allowed for something in a schedule", U),
    ),
    _level(
        220,  # Periods and Times
        N("age", "era", "a long period of history, as in 'the Stone Age'"),
        N("quarter", "three months", "a period of three months in a year", U),
    ),
    _level(
        222,  # Ideas, Roles and Results
        N("addition", "something added", "a thing or person added, as in 'a new addition'"),
    ),
    _level(
        223,  # People, Things and Activities 2
        N("garage", "repair shop", "a business that repairs cars"),
        N("hall", "corridor", "a passage inside a building that leads to rooms"),
        N("level", "floor", "a floor of a building, as in 'the parking level'"),
        N("lobby", "entrance hall", "the area just inside the entrance of a hotel or building"),
        N("register", "cash register", "the machine in a shop that holds money", U),
        N("selection", "range", "a group of things to choose from", U),
        N("sign", "notice", "a board with words or pictures giving information"),
        N("swing", "playground", "a seat hanging on ropes or chains for swinging on"),
    ),
    _level(
        224,  # Units and Measurements
        N("degree", "temperature", "a unit for measuring temperature", VC),
        N("foot", "unit of length", "a unit of length equal to 12 inches", VC),
        N("yard", "unit of length", "a unit of length equal to three feet"),
    ),
    _level(
        249,  # Regions and Directions
        N("back", "rear", "the part of something farthest from the front"),
        N("country", "countryside", "land outside towns, as in 'live in the country'"),
        N("end", "far point", "the farthest part of something, as in 'the end of the road'"),
        N("pole", "Earth's pole", "the most northern or southern point of the Earth"),
    ),
    _level(
        255,  # Roads and Routes
        N("connection", "transfer", "a train, bus or flight you change to on a trip", U),
        N("course", "route", "the direction or path something follows", U),
        N("line", "railway line", "a railway route, as in 'the Northern line'", U),
        N("lot", "piece of land", "an area of land, as in 'a parking lot'"),
        N("shoulder", "roadside", "the strip of ground at the edge of a road", U),
        N("ticket", "fine", "a notice to pay a fine for a traffic offence"),
        N("way", "route", "the road or path to a place, as in 'on the way home'", VC),
    ),
    _level(
        265,  # Thoughts and Ideas
        N("angle", "point of view", "a way of thinking about something", U),
        N("claim", "assertion", "a statement that something is true"),
    ),
    _level(
        270,  # Abstract Concepts 2
        N("blow", "setback", "a sudden shock or disappointment", U),
        N("shift", "change", "a change in position or direction", U),
    ),
    _level(
        276,  # Quantities and Measurement
        N("ceiling", "upper limit", "the highest amount allowed", U),
        N("grain", "particle", "a very small hard piece, as in 'a grain of sand'"),
    ),
    _level(
        279,  # Food and Cooking 2
        N("order", "food request", "a request for food or goods, as in 'take your order'"),
        V("try", "taste", "to taste food or drink to see if you like it"),
    ),
    _level(
        280,  # Ideas, Rights and Beliefs
        N("honor", "integrity", "being honest and doing what is morally right"),
        N("value", "principle", "a belief about what is important, as in 'family values'"),
        A("wrong", "immoral", "morally bad, as in 'stealing is wrong'"),
    ),
    _level(
        281,  # Religions and Beliefs
        N("service", "worship", "a religious ceremony"),
    ),
    _level(
        296,  # Work and Employment
        N("head", "leader", "the person in charge, as in 'head of the department'"),
        N("position", "job", "a job in an organization"),
        N("trade", "skilled job", "a job that needs skill with the hands, as plumbing"),
    ),
    _level(
        299,  # Government and Society
        N("authority", "officials", "the people or organization with official power", VC),
        N("march", "protest", "an organized walk by many people to protest"),
        N("movement", "social cause", "a group of people working together for a cause"),
        V("run", "stand for office", "to try to be elected, as in 'run for president'"),
    ),
    _level(
        300,  # Life, Risk and Well-Being
        N("abuse", "cruel treatment", "cruel or violent treatment of a person or animal"),
        N("balance", "steadiness", "the ability to stay upright without falling"),
        N("care", "looking after", "the work of looking after someone, as in 'child care'", VC),
        N("body", "corpse", "a dead person", U),
        N("drill", "practice", "a practice of what to do in an emergency, as a fire drill", U),
        N("fat", "body fat", "the soft layer under the skin that stores energy"),
        N("home", "care home", "a place where old or sick people live and are cared for", U),
    ),
    _level(
        303,  # More Complex Feelings
        N("attachment", "fondness", "a feeling of love or loyalty toward someone", U),
        N("comfort", "consolation", "help that makes someone feel less sad"),
        N("control", "self-control", "the ability to stay calm and not show strong feelings"),
        N("dream", "ambition", "something you hope very much to do or have", VC),
        N("feeling", "hunch", "a belief you cannot explain, as in 'I have a feeling'"),
        N("heart", "feelings", "the center of a person's emotions, as in 'a kind heart'"),
        N("memory", "remembered event", "something you remember, as in 'happy memories'", VC),
        N("pain", "sorrow", "emotional suffering"),
        N("peace", "calm", "a calm, quiet state of mind"),
        N("shame", "pity", "a situation that is sad or disappointing, as in 'what a shame'"),
        V("move", "touch emotionally", "to make someone feel strong emotion"),
        V("stand", "tolerate", "to accept something unpleasant, as in 'I can't stand it'"),
        A("bitter", "resentful", "angry and hurt because of unfair treatment"),
    ),
    _level(
        305,  # Jobs 2
        N("model", "fashion", "a person who wears clothes for photographs or shows"),
    ),
    _level(
        312,  # Relationships and Social Interaction
        N("bond", "connection", "a close feeling that unites people"),
        N("company", "companionship", "being with other people, as in 'enjoy your company'"),
        N("consideration", "thoughtfulness", "kindness to others and their feelings", U),
        N(
            "date",
            "romantic meeting",
            "an arranged meeting with someone you are romantically interested in",
        ),
        N("hand", "help", "help with a task, as in 'give me a hand'", U),
        N("host", "party host", "a person who invites and receives guests"),
        N("model", "role model", "a person others admire and copy", U),
        N("proposal", "marriage", "an offer of marriage"),
        N("side", "faction", "one of two groups in an argument or game, as in 'take sides'"),
        V("admit", "let in", "to allow someone to enter a place"),
        V("meet", "be introduced", "to see and talk to someone for the first time", VC),
        V("see", "visit", "to visit or spend time with someone, as in 'see a doctor'"),
        A("close", "intimate", "having a strong friendship or relationship", VC),
        A("single", "unmarried", "not married or not in a relationship"),
    ),
    _level(
        314,  # Chemistry and Elements
        N("reaction", "chemical", "a chemical change when substances combine"),
        N("solution", "mixture", "a liquid with something dissolved in it", U),
    ),
    _level(
        318,  # Describing Qualities 2
        A("free", "available", "not busy or not being used, as in 'is this seat free?'", VC),
        A("light", "bright", "full of light, as in 'a light room'"),
        A("present", "in attendance", "being in a place, as in 'present at the meeting'"),
    ),
    _level(
        321,  # Change and Effects
        V("rise", "sun", "to come up in the sky, as the sun does"),
        V("set", "sun", "to go down below the horizon, as the sun does"),
    ),
    _level(
        329,  # Academic Fields and Ideas
        N("credit", "course credit", "a unit showing a student has completed part of a course", U),
        N("degree", "academic", "a qualification from a university"),
        N("history", "subject", "the study of past events as a school subject"),
        N("paper", "essay", "a piece of academic writing"),
    ),
    _level(
        330,  # Arts and Creative Works
        N("background", "scene", "the part of a picture or view behind the main things"),
        N("film", "camera film", "material used in older cameras to take photographs", U),
        N("flash", "camera", "a bright light on a camera for taking photos in the dark", U),
        N("host", "presenter", "a person who presents a TV or radio show"),
        N("instrument", "musical", "an object used to make music, as a piano or violin", VC),
        N("network", "broadcasting", "a group of TV or radio stations", U),
        N("plot", "story", "the events that make up a story"),
        N("program", "broadcast", "a show on television or radio"),
        N("scene", "part of a play", "a part of a play or film in one place"),
        N("series", "TV series", "a set of TV programs with the same characters or subject"),
        V("paint", "make art", "to make a picture with paint"),
        V("play", "act", "to act a part in a play or film"),
    ),
    _level(
        332,  # Birds, Reptiles and Amphibians
        N("bill", "beak", "a bird's beak", U),
    ),
    _level(
        333,  # Fish, Insects and Sea Creatures
        N("scale", "fish skin", "one of the small flat plates covering a fish", U),
    ),
    _level(
        341,  # Digital Information and Access
        N("mouse", "computer", "a small device moved by hand to control a computer", VC),
        N("program", "software", "a set of instructions that a computer runs", VC),
        N("site", "website", "a website", VC),
    ),
    _level(
        355,  # Describing Qualities 4
        A("soft", "quiet", "quiet and gentle, as in 'a soft voice'"),
        A("thick", "dense", "not flowing easily, as in 'thick soup'"),
    ),
    _level(
        359,  # Personality Traits 2
        A("cold", "unfriendly", "not friendly or showing no feeling"),
        A("good", "virtuous", "morally right and kind, as in 'a good person'"),
        A("particular", "fussy", "hard to please, with strong likes and dislikes", U),
        A("warm", "friendly", "kind and friendly"),
        A("wild", "uncontrolled", "behaving in a noisy, excited way without control"),
    ),
    _level(
        370,  # Shapes and Qualities 2
        N("band", "strip", "a narrow strip of material or color", U),
        N("ring", "circle", "a circle shape, as in 'sit in a ring'", U),
        N("space", "empty area", "an empty area, as in 'a parking space'", VC),
        N("tip", "point", "the pointed or narrow end of something"),
    ),
    _level(
        380,  # Math and Quantities 2
        N("curve", "graph line", "a line on a graph", U),
        N("product", "multiplication", "the number you get by multiplying", U),
        N("table", "chart", "a set of facts or numbers arranged in rows and columns"),
        N("value", "number", "a number or amount, as in 'the value of x'"),
    ),
    _level(
        381,  # Science, Technology and Materials
        N("charge", "electric", "the amount of electricity something holds", U),
        N("film", "thin layer", "a very thin layer covering a surface", U),
        N("law", "scientific law", "a statement of how something in nature always works", U),
        N("pressure", "physical force", "the force pressing on a surface, as in 'air pressure'"),
        N("property", "characteristic", "a quality that something has", U),
    ),
    _level(
        383,  # Describing Appearance 2
        N("nail", "fingernail", "the hard layer at the end of a finger or toe", VC),
    ),
    _level(
        391,  # Ideas, Conditions and Roles
        N("authority", "expert", "a person who knows a lot about a subject", U),
        N("background", "context", "the situation or events that explain something", U),
        N("care", "caution", "attention to avoid mistakes or danger, as in 'take care'"),
        N("command", "mastery", "very good knowledge or control of something", U),
        N("course", "plan of action", "a way of acting, as in 'the best course of action'", U),
        N("end", "goal", "an aim or purpose, as in 'a means to an end'", U),
        N("nature", "character", "the basic qualities of a person or thing", VC),
        N("strength", "strong point", "a good quality or ability"),
        A("common", "shared", "shared by two or more people, as in 'common interests'"),
    ),
    _level(
        400,  # Writing and Communication 2
        N("speaker", "talker", "a person who speaks, especially to an audience"),
    ),
    _level(
        405,  # Sports and Competition
        N("lead", "first place", "the position ahead of others in a race or game"),
        V("tie", "draw", "to finish a game with the same score"),
    ),
    _level(
        406,  # Board Games
        N("card", "playing card", "one of a set of cards used for games"),
        N("marble", "glass ball", "a small glass ball used in children's games", U),
    ),
    _level(
        409,  # Food and Ingredients 3
        N("oil", "cooking", "oil from plants used for cooking"),
        N("pop", "soda", "a sweet fizzy drink", U),
    ),
    _level(
        421,  # Law, Government and Society
        N("charge", "accusation", "an official claim that someone committed a crime"),
        N(
            "condition",
            "requirement",
            "something that must be done or true, as in 'terms and conditions'",
        ),
        N("order", "command", "an official instruction to do something"),
        N("record", "criminal record", "a list of crimes a person has committed", U),
        V("charge", "accuse", "to formally accuse someone of a crime"),
        V("try", "put on trial", "to judge someone in a court", U),
    ),
    _level(
        430,  # Describing Qualities 5
        N("chance", "likelihood", "how likely it is that something will happen"),
        N("degree", "extent", "an amount or level, as in 'to some degree'"),
        A("great", "large", "large in amount, as in 'a great number'", U),
    ),
    _level(
        440,  # Language and Everyday Documents
        N("card", "ID card", "a card showing who you are, as an identity card"),
        N("guide", "guidebook", "a book with information for visitors"),
        N("line", "line of text", "a row of words on a page"),
        N("paper", "newspaper", "a newspaper", VC),
        N("passage", "text extract", "a short part of a text"),
        N("reference", "citation", "a mention of a source of information"),
        N("title", "name of a work", "the name of a book, film or song", VC),
        N("volume", "book", "one book in a set", U),
        V("enter", "sign up", "to put your name down for a competition or exam", U),
    ),
    _level(
        445,  # Sports and Movement
        N("step", "footstep", "one movement of the foot in walking"),
        N("weight", "exercise", "a heavy object lifted for exercise", U),
    ),
    _level(
        450,  # Illnesses and Medicines
        N("operation", "surgery", "cutting into the body to repair or remove something"),
    ),
    _level(
        451,  # Drugs and Addiction
        N("grass", "marijuana", "marijuana", U),
        N("speed", "amphetamine", "an illegal drug that makes people active", U),
    ),
    _level(
        455,  # Thinking and Influence Verbs
        V("see", "understand", "to understand, as in 'I see what you mean'"),
    ),
    _level(
        460,  # Letters, Numbers and Symbols
        N("arrow", "symbol", "a sign showing a direction"),
        N("capital", "letter", "a large letter, such as A rather than a"),
        N("period", "punctuation", "the dot at the end of a sentence"),
        N("star", "asterisk", "the symbol *", U),
    ),
    _level(
        475,  # Managing and Changing
        V("close", "finish", "to end something, as in 'close the meeting'"),
        V("deny", "refuse", "to refuse to give or allow something", U),
        V("run", "operate", "to work or function, as in 'the engine is running'"),
        V("set", "adjust", "to make a device ready, as in 'set the alarm'"),
    ),
    _level(
        1006,  # Music and Performance
        N("harmony", "music", "notes played or sung together in a pleasant way", U),
        N("note", "musical", "a single sound in music, or its written sign"),
        N("pop", "music", "modern popular music"),
        V("play", "instrument", "to make music on an instrument", VC),
    ),
    _level(
        1011,  # Anatomy and Body Systems
        N("hemisphere", "brain", "one of the two halves of the brain", U),
        A("nervous", "of the nerves", "relating to the nerves, as in 'the nervous system'", U),
    ),
    _level(
        1013,  # Animals and Zoology
        N("track", "trail", "marks left on the ground by an animal or person", U),
    ),
    _level(
        1016,  # Genetics and Cellular Biology
        N("selection", "natural", "the process by which better-adapted living things survive", U),
    ),
    _level(
        1017,  # Plants and Botany
        N("bulb", "plant", "a round underground part from which some plants grow", U),
    ),
    _level(
        1018,  # Disease and Epidemiology
        N("growth", "lump", "a lump of tissue that grows in the body", U),
    ),
    _level(
        1020,  # Advanced Geography and Migration
        N("east", "Asia", "the countries of Asia, as in 'the Far East'", U),
        N("west", "Western world", "Europe and North America, as in 'the West'", U),
    ),
    _level(
        1024,  # Geology and Earth Processes
        N("deposit", "sediment", "a layer of material left by water or wind", U),
    ),
    _level(
        1026,  # Weather and Climate
        N("bolt", "lightning", "a flash of lightning", U),
        N("front", "weather", "the edge of a mass of warm or cold air", U),
        A("clear", "cloudless", "without clouds, as in 'a clear sky'"),
    ),
    _level(
        1030,  # History and Political Power
        N("rule", "reign", "the period or power of a ruler or government"),
    ),
    _level(
        1035,  # Nobility, Clergy and Foreign Titles
        N("court", "royal", "a king or queen and the people around them", U),
    ),
    _level(
        1036,  # Government and Civic Institutions
        N("house", "legislature", "a part of a parliament, as in 'the House of Commons'", U),
        N("lobby", "interest group", "a group trying to influence lawmakers", U),
        N("representative", "lawmaker", "an elected member of a legislature", U),
        N("sphere", "area of influence", "an area of power or interest", U),
        V("recognize", "accept officially", "to accept officially, as a country or a right", U),
    ),
    _level(
        1038,  # War and Diplomacy
        N("cover", "shelter", "a place that protects from attack or weather", U),
        N("force", "military unit", "an organized group of soldiers or police"),
        N("front", "battle line", "the place where armies fight", U),
        N("mole", "spy", "a spy inside an organization", U),
        N("operation", "military", "an organized military action", U),
        N("service", "armed forces", "time spent in the army or navy", U),
    ),
    _level(
        1040,  # Industrial Technology and Processes
        N("plant", "factory", "a factory or place where power is produced"),
    ),
    _level(
        1042,  # Mechanics and Machines
        N("service", "maintenance", "a check and repair of a vehicle or machine", U),
    ),
    _level(
        1044,  # Construction and Civil Engineering
        N("court", "courtyard", "an open space surrounded by buildings", U),
        N("development", "housing", "a group of new buildings built together", U),
    ),
    _level(
        1046,  # Electronics and Electrical Engineering
        N("conductor", "electrical", "a material that lets electricity or heat pass through", U),
        N("shock", "electric", "a sudden pain from electricity passing through the body", U),
    ),
    _level(
        1048,  # Computing and Software
        N("memory", "computer", "the part of a computer that stores data"),
        N("worm", "malware", "a harmful program that copies itself across networks", U),
    ),
    _level(
        1060,  # Religion and Social Theory
        N("sign", "zodiac", "one of the twelve star signs in astrology", U),
    ),
    _level(
        1062,  # Psychology and Cognition
        N("reason", "rationality", "the ability to think clearly and logically", U),
        N("subject", "research participant", "a person studied in an experiment", U),
    ),
    _level(
        1064,  # Society and Social Behavior
        N("cheek", "impudence", "rude behavior without respect", U),
        N("class", "social class", "a group of people with the same social and economic position"),
        N("race", "ethnic group", "a group of people seen as sharing physical traits and ancestry"),
        A("dirty", "obscene", "about sex in a rude way, as in 'a dirty joke'", U),
    ),
    _level(
        1070,  # Legal Terms and Proceedings
        N("action", "lawsuit", "a legal case brought against someone", U),
        N("bar", "legal profession", "the profession of lawyers", U),
        V("defend", "in court", "to act as someone's lawyer in court", U),
        V("leave", "bequeath", "to give something to someone after you die", U),
    ),
    _level(
        1072,  # Economics and Markets
        N("trust", "corporate", "a group of companies that limit competition", U),
    ),
    _level(
        1074,  # Finance and Accounting
        N("loss", "financial", "money lost by a business"),
        N("return", "tax return", "a form for reporting income to the tax office", U),
        N("statement", "bank statement", "a record of money paid into and out of an account"),
    ),
    _level(
        1076,  # Business and Organizations
        N("chain", "chain of stores", "a group of shops or hotels owned by one company"),
        N("competition", "rival businesses", "businesses trying to win the same customers"),
        N("director", "board member", "a person who manages a company"),
        N("division", "department", "a part of a large organization", U),
        N("fair", "trade fair", "an event where companies show their products", U),
        N("outlet", "store", "a shop that sells a company's goods", U),
        N("quotation", "price quote", "a statement of what a job will cost", U),
        N("stock", "inventory", "goods a shop has available to sell"),
    ),
    _level(
        1078,  # Agriculture and Farm Life
        N("skin", "animal hide", "the skin of an animal used for leather", U),
        N("stock", "livestock", "farm animals", U),
    ),
    _level(
        1094,  # Kitchen Equipment and Recipe Measures
        N("range", "stove", "a large cooking stove", U),
    ),
    _level(
        1110,  # Linguistics and Language
        N("language", "terminology", "the words used in a field, as in 'legal language'", U),
        N("sign", "gesture", "a hand movement in sign language", U),
        N("tongue", "language", "a language, as in 'mother tongue'", U),
    ),
    _level(
        1112,  # Communication and Rhetoric
        N("source", "informant", "a person who gives information to a reporter", U),
    ),
    _level(
        1180,  # Advanced Description, Appearance and Degree
        N("gravity", "seriousness", "the seriousness of a situation", U),
    ),
)


if __name__ == "__main__":
    raise SystemExit(run_sense_import(SENSE_LISTS, __doc__ or ""))

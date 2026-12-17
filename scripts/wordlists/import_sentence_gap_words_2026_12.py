#!/usr/bin/env python3
"""Add the words our own example sentences use but the dictionary lacks (Dec 2026).

Source: every English sentence translation in the database (34,476 on
2026-12-16), run through ``reports/text_annotate.py``.  A word is a candidate
when it is used at least twice and resolves to no lemma, form or variant.  The
714 candidates were sorted by hand; this script holds the ones to add.  Each
goes through ``add_sense`` with its part of speech fixed and a hint naming the
sense the sentences use, so a word gets exactly the senses listed: add_word
would store every sense it can find at the target level, and swaps verbs for
synonyms.  Where a word has a second common sense we lack, it is listed too,
at its own level: deposit (bank) beside deposit (leave a layer), back
(support) beside back (reverse), icon (famous figure) beside icon (on screen).

Three groups:

* New words: hiker, technician, supplier, pianist, riverbank, outage ...
* Agent nouns of words we hold: swimmer, climber, traveler, investor ...
* Verbs whose noun or adjective we hold, which leave sentence forms such as
  "scheduled" and "interviewed" with nothing to link to, plus new verbs.

Left out on purpose: medical and clinical terms (oncologist, regimen,
chemotherapy ...), sports-only words (striker, sideline, par-four; the verbs
field, tackle, bat, ground, flag, clip), family relations (sibling, nibling and
their kin go in separately), irregular past tenses of verbs we hold (rang, blew,
strode, flung -- a forms gap, fixed by lape2 and the form pass), -ly adverbs,
hyphenated compounds and fragments, and low-value technical words (echolocation,
phosphor, congruent ...).  The everyday health words (migraine, insomnia,
fracture) are kept.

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
RUN_TAG = "sentence_gap_2026_12_16"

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
    return SenseList(
        level=level,
        domain=DOMAIN,
        label="everyday",
        tags=(RUN_TAG, f"{RUN_TAG}_L{level}"),
        entries=entries,
    )


SENSE_LISTS = (
    _level(
        120,  # Parts of Buildings
        N("rooftop", "roof", "the outer surface of a building's roof"),
        N("windowsill", "ledge", "the flat shelf at the bottom of a window"),
        N("faucet", "tap", "a device that controls the flow of water from a pipe"),
        N("wallpaper", "wall covering", "decorative paper used to cover the walls of a room"),
    ),
    _level(
        176,  # Money, Payments and Agreements
        V("price", "set a price", "to decide how much something will cost"),
        V("deposit", "bank", "to put money into a bank account"),
        N("deposit", "bank", "an amount of money paid into a bank account"),
    ),
    _level(
        185,  # Electronics and Devices
        A("rechargeable", "battery", "able to have its battery charged again"),
    ),
    _level(
        190,  # Clothing and Accessories 2
        N("blouse", "shirt", "a woman's shirt"),
        N("pendant", "necklace", "a piece of jewelry that hangs from a chain around the neck"),
        N("zipper", "fastener", "a fastener with two rows of metal or plastic teeth"),
    ),
    _level(
        119,  # Furniture
        N("mattress", "bed", "the thick soft part of a bed that you lie on"),
        N("chandelier", "light", "a decorative hanging light with several branches"),
    ),
    _level(
        195,  # Household and Useful Objects
        N(
            "appliance",
            "household machine",
            "a machine used in the home, such as a fridge or washer",
        ),
        N("detergent", "soap", "a liquid or powder used for washing clothes or dishes"),
        N("lotion", "cream", "a liquid cream put on the skin"),
        N("timer", "clock", "a device that measures time and signals when it is up"),
    ),
    _level(
        200,  # Everyday Objects 4
        N("knob", "handle", "a round handle or button that you turn"),
    ),
    _level(
        204,  # Weapons and Combat
        N("attacker", "assailant", "a person who attacks someone"),
        N("shooter", "gunman", "a person who shoots a gun"),
    ),
    _level(
        205,  # Tools and Equipment
        N("badge", "emblem", "a small piece of metal or cloth worn to show membership or rank"),
        N("pouch", "small bag", "a small bag or pocket, or a pocket of skin on an animal"),
        N("spool", "reel", "a cylinder that thread, wire or film is wound on", U),
    ),
    _level(
        210,  # Vehicles 2
        N("runway", "airstrip", "a strip of ground where planes take off and land"),
        N("headlight", "car light", "one of the front lights of a vehicle"),
    ),
    _level(
        215,  # Holidays and Events
        N("campsite", "camping place", "a place where people put up tents to camp"),
        N("campfire", "outdoor fire", "a fire made outdoors when camping"),
        N("firework", "explosive display", "a device that explodes in colored light in the sky"),
        N("souvenir", "keepsake", "something you buy to remember a place you visited"),
        N("graduation", "ceremony", "the ceremony or act of finishing school or university"),
    ),
    _level(
        216,  # Appointments, Services and Scheduling
        V("schedule", "plan a time", "to arrange for something to happen at a certain time", VC),
    ),
    _level(
        219,  # Landforms and Natural Features
        N("hillside", "slope", "the sloping side of a hill"),
        N("hilltop", "summit", "the top of a hill"),
        N("riverbank", "shore", "the land along the side of a river"),
    ),
    _level(
        220,  # Periods and Times
        N("nightfall", "dusk", "the time in the evening when it gets dark", U),
    ),
    _level(
        222,  # Ideas, Roles and Results
        N("basics", "fundamentals", "the simplest and most important facts or skills of a subject"),
    ),
    _level(
        223,  # People, Things and Activities 2
        N("bookstore", "shop", "a shop that sells books"),
        N("casino", "gambling", "a building where people gamble"),
        N("pub", "bar", "a bar, especially in Britain, that serves drinks and food"),
        N("spa", "health resort", "a place where people go for health and beauty treatments"),
        N("plaza", "square", "an open public square in a town"),
        N("nightlife", "evening entertainment", "bars, clubs and entertainment open at night"),
    ),
    _level(
        225,  # Time and Duration
        A("longtime", "long-standing", "having existed for a long time, as in 'a longtime friend'"),
        A("upcoming", "soon", "happening soon"),
    ),
    _level(
        249,  # Regions and Directions
        A("uphill", "upward", "going up a slope", U),
    ),
    _level(
        254,  # World Geography and Places
        N("skyline", "city outline", "the outline of buildings against the sky"),
    ),
    _level(
        255,  # Roads and Routes
        N("lighthouse", "tower", "a tower with a bright light that guides ships"),
        N("driveway", "private road", "a short private road leading to a house"),
        N("roadside", "edge of road", "the area beside a road"),
        N("streetlamp", "streetlight", "a lamp on a tall post that lights a street"),
        N("commute", "journey to work", "the regular trip between home and work"),
        N("congestion", "traffic", "too much traffic, so vehicles move slowly"),
        N("detour", "other route", "a longer route taken to avoid something"),
        V("paddle", "row", "to move a small boat through water with a paddle"),
    ),
    _level(
        260,  # Everyday Activities 2
        V("iron", "press clothes", "to make clothes smooth with a hot iron"),
    ),
    _level(
        264,  # Sports and Leisure Activities
        N("hiker", "walker", "a person who goes on long walks in the countryside"),
        N(
            "diver",
            "underwater swimmer",
            "a person who swims underwater, often with breathing equipment",
        ),
        N("swimmer", "person swimming", "a person who swims"),
        N("climber", "person climbing", "a person who climbs mountains or rocks"),
        N("skier", "person skiing", "a person who skis"),
        N("snowboarder", "person snowboarding", "a person who rides a snowboard", U),
    ),
    _level(
        276,  # Quantities and Measurement
        N("buildup", "accumulation", "a gradual increase in the amount of something"),
        N("overload", "too much", "too large an amount of something"),
    ),
    _level(
        279,  # Food and Cooking 2
        A("homemade", "made at home", "made at home rather than bought"),
    ),
    _level(
        281,  # Religions and Beliefs
        N("pastor", "minister", "a Christian minister in charge of a church"),
    ),
    _level(
        296,  # Work and Employment
        N("consultant", "adviser", "an expert who gives professional advice"),
        N("coworker", "colleague", "a person you work with"),
        N("paperwork", "documents", "the forms and documents a task requires"),
        N("paycheck", "wages", "the money paid to a worker, or the check it comes on"),
        N("internship", "work placement", "a period of work, often unpaid, to gain experience"),
        N("teamwork", "cooperation", "people working together as a team"),
        A("unpaid", "without pay", "done without being paid, or not yet paid"),
    ),
    _level(
        299,  # Government and Society
        N("lawmaker", "legislator", "a person who makes laws, such as a member of parliament"),
        N("protester", "demonstrator", "a person who takes part in a protest"),
        V("campaign", "work for a cause", "to work in an organized way to achieve a goal"),
        V("back", "support", "to support a person or plan, as in 'back a candidate'"),
        V("protest", "object publicly", "to say or show publicly that you oppose something"),
    ),
    _level(
        300,  # Life, Risk and Well-Being
        N("childcare", "looking after children", "the care of children while parents work"),
        N("evacuation", "leaving danger", "moving people away from a dangerous place"),
        N("inactivity", "lack of exercise", "not being active or moving enough", U),
        A("risky", "dangerous", "involving risk or danger"),
        A("sleepless", "without sleep", "without sleep, as in 'a sleepless night'"),
        A("stressful", "causing stress", "making you feel worried or under pressure"),
        A("unsafe", "dangerous", "not safe"),
        A("drowsy", "sleepy", "feeling sleepy"),
        A("numb", "without feeling", "unable to feel anything in a part of the body"),
        V("nurse", "care for", "to take care of someone who is sick"),
    ),
    _level(
        303,  # More Complex Feelings
        N("morale", "team spirit", "the confidence and enthusiasm of a person or group"),
        N("bravery", "courage", "the quality of being brave"),
        N("unease", "worry", "a feeling of worry or discomfort", U),
        A("heartfelt", "sincere", "deeply and sincerely felt"),
        A("soothing", "calming", "making someone feel calm or less pain"),
        A("unsure", "uncertain", "not certain or confident"),
        V("soothe", "calm", "to make someone feel calm"),
        V("subdue", "bring under control", "to bring someone or something under control", U),
        V("waver", "hesitate", "to be unsure and unable to decide", U),
    ),
    _level(
        305,  # Jobs 2
        N("instructor", "teacher", "a person who teaches a skill, such as driving or a sport"),
    ),
    _level(
        310,  # People and Roles 2
        N("mentor", "adviser", "an experienced person who advises someone with less experience"),
        N("organizer", "planner", "a person who arranges an event or activity"),
        N("homeowner", "owner", "a person who owns their home"),
        N("newcomer", "new arrival", "a person who has recently arrived somewhere"),
        N("shopper", "customer", "a person who is shopping"),
        N("toddler", "young child", "a young child who is learning to walk"),
        N("newborn", "baby", "a baby that has just been born"),
        N("passerby", "pedestrian", "a person who happens to be walking past", U),
        N("traveler", "person traveling", "a person who is traveling"),
        N("beginner", "novice", "a person who is just starting to learn something"),
        N("caller", "phone caller", "a person who makes a phone call"),
        N("supporter", "fan", "a person who supports a team, person or idea"),
        N("islander", "island resident", "a person who lives on an island", U),
    ),
    _level(
        311,  # Jobs 3
        N("technician", "skilled worker", "a worker trained to look after technical equipment"),
        N("contractor", "builder", "a person or company paid to do building or other work"),
        N("counselor", "adviser", "a person trained to give advice on personal problems"),
        N("bartender", "barman", "a person who serves drinks at a bar"),
        N("shopkeeper", "store owner", "a person who owns or runs a small shop"),
        N("stylist", "hairdresser", "a person who cuts and styles hair"),
        N("zookeeper", "zoo worker", "a person who looks after animals in a zoo", U),
        N("handler", "animal trainer", "a person who trains or controls an animal"),
        N("jeweler", "jewelry maker", "a person who makes or sells jewelry"),
    ),
    _level(
        312,  # Relationships and Social Interaction
        N("mediator", "go-between", "a person who helps two sides reach an agreement"),
        N("admirer", "fan", "a person who admires someone"),
        N(
            "reunion",
            "gathering",
            "a meeting of people who have not seen each other for a long time",
        ),
        V("back", "reverse", "to drive a vehicle backward, as in 'back out of the garage'"),
        V("revere", "respect deeply", "to respect and admire someone very much", U),
        V("reprimand", "scold", "to tell someone officially that they did wrong", U),
        V("usher", "show the way", "to lead someone to a place", U),
        V("mediate", "negotiate", "to help two sides reach an agreement", U),
    ),
    _level(
        318,  # Describing Qualities 2
        A("fake", "not real", "not real but made to look real"),
        A("spectacular", "impressive", "very impressive or exciting to see"),
        A("unpopular", "disliked", "not liked by many people"),
    ),
    _level(
        319,  # Everyday Action Verbs
        V("tuck", "push in", "to push the edge of something into a place to keep it neat"),
        V("splash", "spray water", "to make water or liquid fly about"),
        V("squeak", "high sound", "to make a short high sound"),
        V("suck", "draw in", "to pull liquid or air into the mouth"),
    ),
    _level(
        321,  # Change and Effects
        V("slow", "reduce speed", "to become slower or make something slower"),
        V("narrow", "become narrower", "to become narrower"),
        V("cool", "lower temperature", "to become cooler"),
        V("warm", "raise temperature", "to make something warmer"),
        V("deepen", "make deeper", "to become deeper or stronger"),
        V("brighten", "make brighter", "to become brighter or make something brighter"),
        V("loosen", "make looser", "to make something less tight"),
        V("tighten", "make tighter", "to make something tighter"),
        V("flatten", "make flat", "to make something flat"),
        V("ripen", "become ripe", "to become ready to eat, as fruit does"),
        V("surface", "come up", "to come up to the surface of water"),
    ),
    _level(
        329,  # Academic Fields and Ideas
        N("lab", "laboratory", "a room or building for scientific experiments"),
        N("dissertation", "thesis", "a long piece of writing for a university degree", U),
    ),
    _level(
        330,  # Arts and Creative Works
        N("setting", "surroundings", "the place and time where a story or event happens"),
        N(
            "icon",
            "famous figure",
            "a famous person or thing seen as a symbol, as in 'a fashion icon'",
        ),
        N("pianist", "piano player", "a person who plays the piano"),
        N("comedian", "comic", "a person whose job is to make people laugh"),
        N("magician", "conjurer", "a person who performs magic tricks"),
        N("villain", "bad character", "the bad character in a story or film"),
        N("storyteller", "teller of stories", "a person who tells stories"),
        N("filmmaker", "film director", "a person who makes films"),
        N("guitarist", "guitar player", "a person who plays the guitar"),
        N("replica", "copy", "an exact copy of something"),
        N("craftsmanship", "skill", "skill in making things by hand"),
        A("handmade", "made by hand", "made by hand, not by machine"),
        A("vintage", "old and good", "old but of high quality, as in 'vintage clothes'"),
        A("backstage", "behind the stage", "behind the stage of a theater", U),
        V("stage", "put on", "to organize and present a play or event"),
        V("style", "arrange hair", "to arrange hair or clothes in a particular way"),
        V("photograph", "take a photo", "to take a photograph of something"),
        V("rehearse", "practice", "to practice a play or music before a performance"),
        V("unveil", "reveal", "to show something new to the public for the first time"),
    ),
    _level(
        341,  # Digital Information and Access
        N("setting", "device option", "a position or option chosen on a machine or app", VC),
        N(
            "media",
            "mass communication",
            "TV, newspapers, the internet and other ways of spreading news",
            VC,
        ),
        N("font", "typeface", "a style of printed letters"),
        N("playlist", "song list", "a list of songs to be played"),
        N(
            "spreadsheet",
            "table of data",
            "a computer program or document with data in rows and columns",
        ),
        N("icon", "screen symbol", "a small picture on a computer screen"),
        N("login", "sign-in", "the act of signing in to a computer system"),
        N("streaming", "online media", "watching or listening to media over the internet"),
        V("stream", "play online", "to play video or music over the internet"),
        V("email", "send an email", "to send someone an email", VC),
        V("upgrade", "improve", "to replace something with a better version"),
        V("reset", "set again", "to set a device back to its original state"),
        V("customize", "personalize", "to change something to suit a person"),
        V("unlock", "open a lock", "to open a lock with a key or code"),
    ),
    _level(
        355,  # Describing Qualities 4
        A("blurry", "unclear", "not clear or sharp in outline"),
        A("grassy", "covered in grass", "covered with grass"),
        A("spacious", "roomy", "having a lot of space"),
        A("leaky", "leaking", "having a hole that lets liquid out"),
    ),
    _level(
        359,  # Personality Traits 2
        A("fearless", "brave", "not afraid of anything"),
        A("insensitive", "tactless", "not noticing or caring how others feel"),
        A("playful", "fun-loving", "full of fun and enjoying playing"),
        A("sarcastic", "mocking", "saying the opposite of what you mean to mock someone"),
        A("trustworthy", "reliable", "able to be trusted"),
        A("witty", "clever", "clever and funny with words"),
    ),
    _level(
        380,  # Math and Quantities 2
        A("divisible", "can be divided", "able to be divided exactly by a number", U),
    ),
    _level(
        381,  # Science, Technology and Materials
        N("droplet", "small drop", "a very small drop of liquid"),
        N("fume", "gas", "smoke or gas that smells strong or is harmful"),
        A("airtight", "sealed", "not letting air in or out"),
    ),
    _level(
        391,  # Ideas, Conditions and Roles
        N("flaw", "defect", "a mistake or weakness in something"),
        A("significant", "important", "large or important enough to notice", VC),
        A("unresolved", "unsettled", "not yet solved or decided"),
    ),
    _level(
        400,  # Writing and Communication 2
        N("bestseller", "popular book", "a book that sells very many copies"),
        N("reviewer", "critic", "a person who writes reviews of books, films or products"),
        N("interviewer", "questioner", "a person who asks the questions in an interview"),
        A("concise", "brief", "short and clear, using few words"),
    ),
    _level(
        409,  # Food and Ingredients 3
        A("spicy", "hot", "having a strong hot flavor from spices"),
        N("popcorn", "snack", "corn heated until it bursts open, eaten as a snack"),
        N("seafood", "fish and shellfish", "fish and shellfish eaten as food"),
        N("cranberry", "berry", "a small sour red berry"),
        N("sweetener", "sugar substitute", "something added to food to make it sweet"),
    ),
    _level(
        415,  # Everyday Action Verbs 2
        V("group", "put together", "to put people or things into groups"),
        V("suspend", "hang", "to hang something from above, as in 'suspended from the ceiling'", U),
        V("coil", "wind", "to wind into rings or spirals", U),
        V("hand", "pass", "to give something to someone with your hand"),
        V("drape", "hang loosely", "to hang cloth loosely over something", U),
        V("flutter", "flap", "to move up and down quickly and lightly"),
        V("shimmer", "glimmer", "to shine with a soft, trembling light", U),
        V("skid", "slide", "to slide sideways out of control"),
        V("swerve", "turn suddenly", "to change direction suddenly"),
        V("unfold", "open out", "to open something that was folded"),
        V("unroll", "open a roll", "to open something that was rolled up", U),
        V("vibrate", "shake", "to shake quickly with small movements"),
        V("strut", "walk proudly", "to walk in a proud, confident way", U),
    ),
    _level(
        421,  # Law, Government and Society
        N("scammer", "fraudster", "a person who cheats people out of money"),
        N("fake", "forgery", "a copy made to deceive people", U),
        V("grill", "interrogate", "to question someone closely and for a long time", U),
        V("overturn", "reverse a decision", "to officially change a legal decision", U),
        V(
            "suspend",
            "bar temporarily",
            "to stop someone going to school or work for a time as a punishment",
        ),
        N("allegation", "accusation", "a claim that someone has done something wrong"),
        N("wrongdoing", "misconduct", "illegal or dishonest behavior", U),
        N("courthouse", "court building", "the building where law courts meet"),
        N("courtroom", "court room", "the room where a trial takes place"),
        V("judge", "assess", "to form an opinion about someone or something"),
        V("sentence", "punish", "to officially give a punishment in a court"),
        V("fine", "penalize", "to make someone pay money as a punishment"),
    ),
    _level(
        430,  # Describing Qualities 5
        A("substantial", "considerable", "large in amount or importance", VC),
        V("top", "exceed", "to be more or better than something, as in 'top the charts'"),
        A("avoidable", "preventable", "able to be avoided"),
        A("believable", "credible", "able to be believed"),
        A("effortless", "easy", "needing no effort"),
        A("faulty", "defective", "not working correctly"),
        A("impractical", "unrealistic", "not sensible or workable in practice"),
        A("interchangeable", "swappable", "able to be exchanged for each other", U),
        A("unavoidable", "inevitable", "impossible to avoid"),
        A("unreliable", "undependable", "not able to be trusted or depended on"),
    ),
    _level(
        440,  # Language and Everyday Documents
        N("catalog", "product list", "a list or book of items for sale"),
        V("circle", "draw a circle", "to draw a circle around something, as an answer"),
        V("enclose", "include in a letter", "to put something in an envelope with a letter", U),
        N("checklist", "list", "a list of things to check or do"),
        N("handbook", "manual", "a book of instructions or information"),
        N("encyclopedia", "reference book", "a book or website with information on many subjects"),
        N("visa", "travel permit", "an official mark allowing you to enter a country"),
        A("handwritten", "written by hand", "written by hand, not printed"),
    ),
    _level(
        445,  # Sports and Movement
        N("workout", "exercise session", "a session of physical exercise"),
        V("exercise", "train", "to do physical activity to stay fit"),
    ),
    _level(
        450,  # Illnesses and Medicines
        N("migraine", "headache", "a very bad headache"),
        N("itching", "itch", "a feeling on the skin that makes you want to scratch"),
        N("insomnia", "sleeplessness", "being unable to sleep"),
        N("acne", "spots", "a skin condition with spots on the face"),
        N("influenza", "flu", "a common infectious illness, the flu", U),
        N("diarrhea", "stomach illness", "an illness in which waste from the bowels is watery"),
        N("dizziness", "giddiness", "a feeling that everything is spinning"),
        N("fracture", "broken bone", "a crack or break in a bone"),
        N("nicotine", "tobacco chemical", "the addictive chemical in tobacco"),
        N("dehydration", "lack of water", "a harmful lack of water in the body"),
        N("nursing", "profession", "the job of caring for sick people"),
        V("inhale", "breathe in", "to breathe air, smoke or medicine into the lungs"),
        V("disinfect", "sterilize", "to clean something to kill germs"),
    ),
    _level(
        455,  # Thinking and Influence Verbs
        V(
            "underestimate",
            "misjudge",
            "to think something is smaller or less important than it is",
        ),
        V("surface", "become known", "to become known after being hidden, as problems do", U),
        V("judge", "decide a contest", "to decide the winner of a competition"),
    ),
    _level(
        470,  # Creating and Moving Verbs
        V("circle", "go around", "to move in a circle around something"),
        V("guide", "lead", "to show someone the way"),
    ),
    _level(
        475,  # Managing and Changing
        V(
            "exchange",
            "swap money",
            "to give something and receive something else, such as currency",
        ),
        V("trade", "swap", "to exchange one thing for another"),
        V("transport", "carry", "to move people or goods from one place to another"),
        V("stock", "supply", "to fill a place with goods or supplies"),
        V("position", "place", "to put something or someone in a particular place"),
        V("specialize", "focus", "to concentrate on one area of work or study"),
        V("navigate", "find the way", "to find your way somewhere"),
        V("oversee", "supervise", "to watch over work to make sure it is done well"),
        V("expire", "end", "to come to an end, as a document or contract does"),
        V("finalize", "complete", "to make the final decisions about something"),
        V("reorganize", "rearrange", "to organize something again in a new way"),
        V("redirect", "send elsewhere", "to send something to a different place"),
        V("replenish", "refill", "to fill something up again", U),
        V("enrich", "improve", "to improve the quality of something", U),
        V("elevate", "raise", "to raise something to a higher level"),
        V("impair", "damage", "to make something weaker or worse", U),
        V("overturn", "tip over", "to turn over, or make something turn over"),
        V("suspend", "stop for now", "to stop something for a time"),
        V("top", "cover the top", "to put something on top of something"),
        V("dispute", "argue against", "to say that something is not true or correct"),
        V("silence", "make quiet", "to make someone or something stop speaking or making noise"),
        V("shield", "protect", "to protect someone or something from harm"),
        V("subject", "expose", "to make someone experience something unpleasant", U),
    ),
    _level(
        480,  # Speaking and Explaining
        V(
            "interview",
            "ask questions",
            "to ask someone questions, for a job, a report or research",
            VC,
        ),
        V("voice", "express", "to say what you think or feel"),
        V("reassure", "comfort", "to make someone feel less worried"),
        V("instruct", "teach", "to tell or teach someone how to do something"),
    ),
    _level(
        1004,  # Visual Art and Design
        N("cartoonist", "artist", "a person who draws cartoons", U),
        N("palette", "paint board", "a board for mixing paints, or a range of colors", U),
        A("floral", "flowery", "decorated with flowers or relating to flowers"),
        N("carving", "sculpture", "an object or pattern cut into wood or stone"),
        V("embroider", "sew decoration", "to decorate cloth with patterns of stitches", U),
    ),
    _level(
        1006,  # Music and Performance
        N("saxophonist", "sax player", "a person who plays the saxophone", U),
        N("soloist", "solo performer", "a musician who performs alone", U),
        N("acrobat", "performer", "a performer who does difficult jumps and balancing acts", U),
        N("lyric", "song words", "the words of a song"),
        N("ovation", "applause", "loud applause from an audience", U),
    ),
    _level(
        1011,  # Anatomy and Body Systems
        N("saliva", "spit", "the liquid made in the mouth", U),
        N("eyesight", "vision", "the ability to see"),
    ),
    _level(
        1013,  # Animals and Zoology
        N("zoologist", "animal scientist", "a scientist who studies animals", U),
        N("snout", "nose", "the long nose and mouth of an animal such as a pig", U),
        N("tusk", "long tooth", "a very long tooth of an elephant or walrus", U),
        N("tentacle", "arm", "a long flexible arm of an octopus or similar animal", U),
        N("female", "female animal", "a female animal or person", U),
        A("venomous", "poisonous", "able to inject poison by biting or stinging", U),
        V("stalk", "hunt", "to follow an animal or person quietly to catch them", U),
        V("gallop", "run fast", "to run fast, as a horse does", U),
        V("chirp", "bird sound", "to make the short high sound of a small bird", U),
    ),
    _level(
        1014,  # Ecology and Conservation
        N("wetland", "marshland", "an area of wet land, such as a marsh or swamp", U),
        N("seagrass", "sea plant", "grass-like plants that grow under the sea", U),
        N("undergrowth", "bushes", "bushes and plants growing under trees", U),
        V("pollute", "contaminate", "to make air, water or land dirty and harmful"),
        V("domesticate", "tame", "to make an animal or plant used to living with people", U),
    ),
    _level(
        1016,  # Genetics and Cellular Biology
        N("microorganism", "microbe", "a living thing too small to see without a microscope", U),
    ),
    _level(
        1017,  # Plants and Botany
        N("botanist", "plant scientist", "a scientist who studies plants", U),
        N("wildflower", "wild plant", "a flower that grows wild", U),
        N("orchid", "flower", "a plant with brightly colored, unusually shaped flowers", U),
        N("tulip", "flower", "a cup-shaped spring flower that grows from a bulb", U),
        N("jasmine", "flower", "a climbing plant with sweet-smelling white flowers", U),
        N("lotus", "water flower", "a water plant with large flowers", U),
        N("eucalyptus", "tree", "a tall tree from Australia with strong-smelling leaves", U),
        N("seedling", "young plant", "a young plant grown from a seed", U),
    ),
    _level(
        1024,  # Geology and Earth Processes
        N("seabed", "sea floor", "the ground at the bottom of the sea", U),
        V("deposit", "leave a layer", "to leave a layer of something, as a river leaves mud", U),
    ),
    _level(
        1026,  # Weather and Climate
        N("gust", "wind", "a sudden strong rush of wind", U),
        V("stream", "flow", "to flow steadily, as in 'tears streamed down her face'", U),
        N("rainwater", "rain", "water that has fallen as rain", U),
        N("visibility", "how far you can see", "how far you can see in the weather conditions", U),
        V("forecast", "predict", "to say what the weather or a future event will be"),
        V("rain", "fall as rain", "to fall from the sky as rain", VC),
    ),
    _level(
        1030,  # History and Political Power
        N("dictator", "tyrant", "a ruler with total power"),
        N("settler", "colonist", "a person who goes to live in a new place"),
        N("parchment", "old paper", "material made from animal skin, used for writing long ago", U),
    ),
    _level(
        1036,  # Government and Civic Institutions
        V("preside", "chair", "to be in charge of a meeting or court", U),
        V("recount", "count again", "to count votes again", U),
        V("emigrate", "move abroad", "to leave your country to live in another"),
    ),
    _level(
        1038,  # War and Diplomacy
        N("negotiator", "bargainer", "a person who negotiates", U),
        N("ceasefire", "truce", "an agreement to stop fighting"),
        N("outpost", "remote base", "a small military camp far from the main army", U),
        N("wreckage", "debris", "the broken parts left after a crash or attack", U),
        V("battle", "fight", "to fight or struggle against something"),
        V("deploy", "send into action", "to send soldiers or equipment somewhere to be used", U),
    ),
    _level(
        1040,  # Industrial Technology and Processes
        N("refinery", "processing plant", "a factory where oil or sugar is made pure", U),
    ),
    _level(
        1044,  # Construction and Civil Engineering
        N("floorboard", "plank", "one of the long boards that make up a wooden floor", U),
        N("developer", "property", "a person or company that builds on land to sell", U),
        N("renovation", "refurbishment", "the work of repairing and improving a building"),
        N("awning", "canopy", "a cloth or plastic cover over a window or door", U),
        N("builder", "construction worker", "a person who builds houses or other buildings"),
        V("renovate", "refurbish", "to repair and improve an old building"),
        V("redesign", "design again", "to change the design of something"),
        V("rebuild", "build again", "to build something again after it was damaged"),
        V("reconstruct", "rebuild", "to build or create something again"),
        V("repaint", "paint again", "to paint something again", U),
        V("pave", "surface a road", "to cover a road or path with stones or concrete", U),
        V("insulate", "keep heat in", "to cover something to stop heat or sound getting out", U),
        V("enclose", "surround", "to surround something with a wall or fence", U),
    ),
    _level(
        1046,  # Electronics and Electrical Engineering
        N(
            "thermostat",
            "temperature control",
            "a device that keeps a room at a set temperature",
            U,
        ),
        N("outage", "power cut", "a time when electricity or a service is not available"),
    ),
    _level(
        1048,  # Computing and Software
        N("developer", "programmer", "a person who writes computer software"),
    ),
    _level(
        1052,  # Materials and Chemical Processes
        A("stainless", "rustproof", "of steel: not rusting", U),
        N("vinyl", "plastic", "a strong plastic used for records and floor coverings", U),
    ),
    _level(
        1056,  # Physical Science and Astronomy
        N(
            "observatory",
            "telescope building",
            "a building with a large telescope for watching the stars",
            U,
        ),
    ),
    _level(
        1060,  # Religion and Social Theory
        N("zodiac", "star signs", "the twelve signs of astrology", U),
    ),
    _level(
        1062,  # Psychology and Cognition
        V("meditate", "focus the mind", "to sit quietly and calm the mind"),
        V("grieve", "mourn", "to feel great sadness after someone dies"),
    ),
    _level(
        1064,  # Society and Social Behavior
        N("hypocrisy", "insincerity", "claiming beliefs or values you do not act on", U),
        A("close-knit", "closely united", "of a group: with members who support each other", U),
        A(
            "disruptive",
            "causing disorder",
            "causing trouble and stopping things working normally",
            U,
        ),
    ),
    _level(
        1070,  # Legal Terms and Proceedings
        N("confidentiality", "secrecy", "keeping information private", U),
        A("disciplinary", "punitive", "relating to punishment for breaking rules", U),
    ),
    _level(
        1074,  # Finance and Accounting
        N(
            "investor",
            "financial backer",
            "a person who puts money into a business to make a profit",
        ),
        N("insurer", "insurance company", "a company that provides insurance", U),
        N("audit", "financial check", "an official examination of accounts"),
        N("borrower", "debtor", "a person who borrows money"),
        N("lender", "creditor", "a person or bank that lends money"),
        V("reimburse", "pay back", "to pay back money someone has spent", U),
        V("sublet", "rent out", "to rent out a place you are renting yourself", U),
    ),
    _level(
        1076,  # Business and Organizations
        N("supplier", "provider", "a company that supplies goods to another business"),
        N("entrepreneur", "business founder", "a person who starts a business"),
        N("sponsor", "backer", "a person or company that pays for an event or team"),
        N("shipment", "delivery", "a load of goods sent together"),
        N("startup", "new company", "a newly started business"),
        N("fundraiser", "charity event", "an event held to raise money"),
        N("pricing", "setting prices", "the way prices are decided"),
    ),
    _level(
        1078,  # Agriculture and Farm Life
        V("farm", "raise crops or animals", "to grow crops or raise animals"),
    ),
    _level(
        1090,  # Food and Cooking 3
        A("chewy", "needs chewing", "needing a lot of chewing", U),
        A("tangy", "sharp-tasting", "having a strong sharp taste", U),
        A("smoky", "smoke-flavored", "tasting or smelling of smoke", U),
        N("couscous", "grain dish", "small grains of wheat, cooked and eaten with other food", U),
        N("potluck", "shared meal", "a meal where each guest brings a dish", U),
    ),
    _level(
        1091,  # Ingredients, Herbs and Seasonings
        A("herbal", "made from herbs", "made from herbs, as in 'herbal tea'", U),
        N("rosemary", "herb", "a herb with needle-like leaves used in cooking", U),
    ),
    _level(
        1092,  # Cooking Methods and Preparation
        V("slice", "cut", "to cut into thin flat pieces"),
        V("grill", "cook", "to cook food over or under strong direct heat"),
        V("brew", "make tea or beer", "to make tea, coffee or beer"),
    ),
    _level(
        1093,  # Baking, Pastry and Desserts
        N("cupcake", "small cake", "a small cake baked in a paper cup", U),
    ),
    _level(
        1094,  # Kitchen Equipment and Recipe Measures
        N("countertop", "worktop", "the flat work surface in a kitchen", U),
    ),
    _level(
        1112,  # Communication and Rhetoric
        N("keynote", "main speech", "the main speech at a conference", U),
        N("anthology", "collection", "a book of writings by different authors", U),
        V("recount", "tell", "to tell the story of something that happened", U),
        V("edit", "revise", "to correct and change a text, film or photo"),
    ),
    _level(
        1180,  # Advanced Description, Appearance and Degree
        A("hardy", "tough", "able to survive hard conditions", U),
        A("sparse", "thin", "small in number and spread out", U),
        N("sheen", "shine", "a soft shine on a surface", U),
        A("understated", "subtle", "not showy or exaggerated", U),
        A("dazzling", "brilliant", "extremely bright or impressive", U),
    ),
)


if __name__ == "__main__":
    raise SystemExit(run_sense_import(SENSE_LISTS, __doc__ or ""))

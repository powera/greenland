#!/usr/bin/env python3
"""Add English senses for common French words with no matching sense in Barsukas.

The words come from a check of the top 1,000 French nouns and top 1,000 French
verbs by frequency, against the French translations already held.  The
frequency list stays off the repo and nothing from it is imported: it only
pointed at the gaps.  The senses below are ordinary English senses with our
own wording; the French word in each hint is the one that exposed the gap.

Left out on purpose:

* Informal words and abbreviations for senses already held (papa, mec, flic,
  boulot, télé, prof, rigoler, piger ...): French variants, listed off-repo
  for the variant pass.
* Standard French synonyms of a translation already held (quitter for partir,
  haïr for détester, soirée, souci ...): listed off-repo for translation
  review.  That includes prevent -> prévenir, which should be
  empêcher.
* Informal verbs whose English sense is itself missing (larguer "dump",
  engueuler "tell off", tabasser "beat up", flipper "freak out"): they become
  variants once those senses exist.
* Productive re- verbs (recommencer, refaire, redonner, revivre ...).
* Vulgar words.  They may later get a 1xxx level, mainly so they can be
  excluded.
* Words with no clean English headword: bonsoir (only "hello" is held among
  greetings), faillir "almost do", tarder "be slow to", raccompagner "see
  someone home", rapprocher "bring closer", délirer, égorger.
* Tagging artifacts in the source (sous-titrage, saurer, haver) and words that
  are mainly parts of idioms (faire gaffe, avoir tort, à propos, sans cesse).

EXPLICIT_SENSES are new senses of a headword whose existing unlabelled sense
is close enough that the model's matcher could report them as covered: tell a
story, take someone somewhere, manage to do, save money, move house, and
permission in its everyday meaning.  They carry reviewed definitions and
translations and make no model call.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from api.lemmas import AddLemmaInput
from scripts.wordlists.wordlist_import_helper import SenseEntry, SenseList, run_sense_import

S = SenseEntry

TAGS = ("french-frequency-review",)


def _senses(level: int, domain: str, *entries: SenseEntry) -> SenseList:
    """One level's entries; each entry sets its own label or is ``unique``."""
    return SenseList(level=level, domain=domain, label=domain, tags=TAGS, entries=entries)


SENSES: tuple[SenseList, ...] = (
    _senses(
        133,
        "health and body",
        S(
            "sleep",
            "The natural state of rest in which one is asleep (sommeil).",
            unique=True,
            pos="noun",
        ),
        S(
            "cough",
            "Push air out of the lungs with a sudden noise (tousser).",
            unique=True,
            pos="verb",
        ),
        S(
            "limp",
            "Walk unevenly because of an injured leg or foot (boiter).",
            unique=True,
            pos="verb",
        ),
        S("gain weight", "Become heavier; put on weight (grossir).", unique=True, pos="verb"),
    ),
    _senses(
        136,
        "reactions and emotional expression",
        S("get angry", "Become angry with someone (se fâcher).", unique=True, pos="verb"),
        S("displease", "Make someone unhappy or annoyed (déplaire).", unique=True, pos="verb"),
    ),
    _senses(
        140,
        "technology and computers",
        S("hang up", "End a telephone call (raccrocher).", "end a phone call", pos="verb"),
    ),
    _senses(
        145,
        "movement and sending",
        S("bring back", "Return someone or something to a place (ramener).", "return", pos="verb"),
        S(
            "catch up",
            "Reach someone who is ahead by going faster (rattraper).",
            "reach",
            pos="verb",
        ),
        S("move in", "Start living in a new home (emménager).", unique=True, pos="verb"),
        S(
            "divert",
            "Make something change course or go a different way (détourner).",
            "redirect",
            pos="verb",
        ),
    ),
    _senses(
        150,
        "thinking, decisions and judgments",
        S(
            "reason",
            "Think in a logical way to reach a conclusion (raisonner).",
            "think logically",
            pos="verb",
        ),
    ),
    _senses(
        153,
        "getting, changing and doing verbs",
        S(
            "take advantage",
            "Make good use of a chance; make the most of something (profiter).",
            unique=True,
            pos="verb",
        ),
        S(
            "force",
            "Make someone do something they do not want to do (obliger).",
            "compel",
            pos="verb",
        ),
    ),
    _senses(
        160,
        "more body parts",
        S(
            "body hair",
            "Hair that grows on the body rather than the head (poil).",
            unique=True,
            pos="noun",
        ),
    ),
    _senses(
        176,
        "money, payments and agreements",
        S("buy back", "Buy again something one sold or lost (racheter).", "repurchase", pos="verb"),
    ),
    _senses(
        185,
        "electronics and devices",
        S(
            "cassette",
            "A small plastic case holding magnetic tape for sound or video (cassette).",
            unique=True,
            pos="noun",
        ),
    ),
    _senses(
        196,
        "events and processes",
        S(
            "leak",
            "An escape of liquid or gas through a hole or crack (fuite).",
            "escape of liquid or gas",
            pos="noun",
        ),
    ),
    _senses(
        204,
        "weapons and combat",
        S(
            "hostage",
            "A person held prisoner until demands are met (otage).",
            unique=True,
            pos="noun",
        ),
        S(
            "kidnap",
            "Take someone away by force and hold them (kidnapper).",
            unique=True,
            pos="verb",
        ),
        S(
            "strangle",
            "Kill or hurt someone by squeezing their throat (étrangler).",
            unique=True,
            pos="verb",
        ),
        S(
            "stab",
            "Push a knife or other sharp object into someone (poignarder).",
            unique=True,
            pos="verb",
        ),
        S(
            "knock out",
            "Make someone unconscious with a blow (assommer).",
            "make unconscious",
            pos="verb",
        ),
    ),
    _senses(
        210,
        "vehicles",
        S(
            "trunk",
            "The closed storage space at the back of a car (coffre).",
            "car storage",
            pos="noun",
        ),
        S(
            "land",
            "Of an aircraft or its passengers, come down onto the ground (atterrir).",
            "aircraft",
            pos="verb",
        ),
        S(
            "take off",
            "Of an aircraft, leave the ground and begin to fly (décoller).",
            "aircraft",
            pos="verb",
        ),
    ),
    _senses(
        214,
        "existence and perception verbs",
        S("stink", "Have a strong, unpleasant smell (puer).", unique=True, pos="verb"),
    ),
    _senses(
        216,
        "appointments, services and scheduling",
        S("delay", "Make something happen later than planned (retarder).", "make late", pos="verb"),
    ),
    _senses(
        222,
        "ideas, roles and results",
        S(
            "blunder",
            "A careless and embarrassing mistake (gaffe).",
            "careless mistake",
            pos="noun",
        ),
    ),
    _senses(
        260,
        "everyday activities",
        S(
            "get ready",
            "Prepare oneself to do something or go somewhere (s'apprêter).",
            unique=True,
            pos="verb",
        ),
    ),
    _senses(
        264,
        "sports and leisure activities",
        S("surf", "Ride on waves standing on a board (surfer).", "ride waves", pos="verb"),
    ),
    _senses(
        281,
        "religions and beliefs",
        S(
            "baptize",
            "Admit someone to a Christian church with water (baptiser).",
            unique=True,
            pos="verb",
        ),
        S("resurrect", "Bring someone back to life (ressusciter).", unique=True, pos="verb"),
        S("haunt", "Of a ghost, appear repeatedly in a place (hanter).", unique=True, pos="verb"),
    ),
    _senses(
        300,
        "life, risk and well-being",
        S("drown", "Die, or kill someone, under water (noyer).", unique=True, pos="verb"),
        S(
            "sacrifice",
            "Give up something valued for something more important (sacrifier).",
            "give up",
            pos="verb",
        ),
    ),
    _senses(
        303,
        "more complex feelings",
        S(
            "humiliate",
            "Make someone feel ashamed and foolish (humilier).",
            unique=True,
            pos="verb",
        ),
        S("obsess", "Fill someone's mind all the time (obséder).", unique=True, pos="verb"),
    ),
    _senses(
        310,
        "people and roles",
        S(
            "traitor",
            "A person who betrays their country, cause or friends (traître).",
            unique=True,
            pos="noun",
        ),
        S(
            "assassin",
            "A person who murders someone, often an important person (assassin).",
            unique=True,
            pos="noun",
        ),
    ),
    _senses(
        312,
        "relationships and social interaction",
        S("break up", "End a romantic relationship (rompre).", "end a relationship", pos="verb"),
        S("joke", "Say funny things; not be serious (plaisanter).", unique=True, pos="verb"),
        S("chat", "Talk in a friendly, informal way (bavarder).", "talk informally", pos="verb"),
        S(
            "cheat",
            "Act dishonestly to gain an advantage, as in a game or test (tricher).",
            "act dishonestly",
            pos="verb",
        ),
        S("flatter", "Praise someone too much or insincerely (flatter).", unique=True, pos="verb"),
        S(
            "scold",
            "Speak angrily to someone for doing something wrong (gronder).",
            unique=True,
            pos="verb",
        ),
        S("avenge", "Punish someone in return for a wrong done (venger).", unique=True, pos="verb"),
    ),
    _senses(
        319,
        "everyday actions",
        S("stroke", "Move one's hand gently over something (caresser).", "caress", pos="verb"),
        S("slam", "Shut something loudly and with force (claquer).", "shut loudly", pos="verb"),
        S("lock", "Fasten with a key or lock (verrouiller).", "fasten with a key", pos="verb"),
        S("untie", "Undo a knot or something tied (détacher).", unique=True, pos="verb"),
        S("gnaw", "Bite at something again and again (ronger).", unique=True, pos="verb"),
        S("straighten", "Make or become straight (redresser).", unique=True, pos="verb"),
        S("crack", "Break without coming completely apart (craquer).", "break partly", pos="verb"),
    ),
    _senses(
        383,
        "describing appearance",
        S("make up", "Put cosmetics on the face (maquiller).", "cosmetics", pos="verb"),
    ),
    _senses(
        481,
        "formal communication and influence verbs",
        S(
            "insinuate",
            "Suggest something unpleasant in an indirect way (insinuer).",
            unique=True,
            pos="verb",
        ),
    ),
)

EXPLICIT_SENSES: tuple[AddLemmaInput, ...] = (
    dict(
        lemma_text="tell",
        pos_type="verb",
        pos_subtype="communication",
        disambiguation="narrate",
        difficulty_level=151,
        definition_text="To give an account of a story or of events in words.",
        translations={"es": "contar", "fr": "raconter", "zh": "讲"},
    ),
    dict(
        lemma_text="take",
        pos_type="verb",
        pos_subtype="directional_movement",
        disambiguation="accompany someone",
        difficulty_level=145,
        definition_text="To go somewhere with someone, leading or carrying them there.",
        translations={"es": "llevar", "fr": "emmener", "zh": "带"},
    ),
    dict(
        lemma_text="manage",
        pos_type="verb",
        pos_subtype="aspectual",
        disambiguation="succeed in doing",
        difficulty_level=153,
        definition_text="To succeed in doing something, especially something difficult.",
        translations={"es": "lograr", "fr": "réussir à", "zh": "设法"},
    ),
    dict(
        lemma_text="save",
        pos_type="verb",
        pos_subtype="possession",
        disambiguation="money",
        difficulty_level=176,
        definition_text="To keep money instead of spending it, so as to use it later.",
        translations={"es": "ahorrar", "fr": "économiser", "zh": "存钱"},
    ),
    dict(
        lemma_text="move",
        pos_type="verb",
        pos_subtype="directional_movement",
        disambiguation="change home",
        difficulty_level=145,
        definition_text="To leave one home and go to live in another.",
        translations={"es": "mudarse", "fr": "déménager", "zh": "搬家"},
    ),
    dict(
        lemma_text="permission",
        pos_type="noun",
        pos_subtype="concept_idea",
        disambiguation="being allowed",
        difficulty_level=280,
        definition_text="The act of allowing someone to do something, or the freedom to do it.",
        translations={"es": "permiso", "fr": "permission", "zh": "许可"},
    ),
)

if __name__ == "__main__":
    raise SystemExit(
        run_sense_import(
            SENSES,
            __doc__ or "Import French frequency gaps",
            explicit_senses=EXPLICIT_SENSES,
        )
    )

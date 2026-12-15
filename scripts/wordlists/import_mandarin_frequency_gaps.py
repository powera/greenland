#!/usr/bin/env python3
"""Queue 88 senses for common Mandarin words with no matching sense in Barsukas.

The words are the top 1,500 Mandarin words by general frequency that had no
matching sense. The examples specify the intended use for Barsukas sense
matching. Existing senses with
different Mandarin wording belong in translation review. This batch leaves
out personal pronouns, particles, classifier uses, productive token bundles,
and modal ability and permission. It includes the earlier short/full, know,
lose, and miss/free/run batches. Before executing, narrow A18_004 to length
or duration, A05_046 to capacity, and A18_073 to age so the importer can
distinguish the new senses from those entries.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from api.lemmas import AddLemmaInput
from scripts.wordlists.wordlist_import_helper import SenseEntry, SenseList, run_sense_import

S = SenseEntry

SENSES = (
    SenseList(
        level=103,
        domain="physical height",
        label="stature",
        tags=("physical-appearance",),
        entries=(
            SenseEntry(
                "short",
                hint="Of a person, having below-average height (Mandarin 矮).",
                pos="adjective",
            ),
        ),
        pos_subtype="physical_property",
    ),
    SenseList(
        level=279,
        domain="hunger and satiety",
        label="after eating",
        tags=("satiety",),
        entries=(
            SenseEntry(
                "full",
                hint="Having eaten enough to feel satisfied (Mandarin 饱 / 飽).",
                pos="adjective",
            ),
        ),
    ),
    SenseList(
        level=152,
        domain="personal acquaintance",
        label="be acquainted with",
        tags=("acquaintance",),
        entries=(
            SenseEntry(
                "know",
                hint="Be personally acquainted with someone (认识 / 認識).",
                pos="verb",
            ),
        ),
    ),
    SenseList(
        level=152,
        domain="learned skills",
        label="know how",
        tags=("learned-ability",),
        entries=(
            SenseEntry(
                "know",
                hint="Know how to do something through learning, as in 'I know how to swim' (会 / 會).",
                pos="verb",
            ),
        ),
    ),
    SenseList(
        level=264,
        domain="games and competition",
        label="lose a game",
        tags=("competition",),
        entries=(
            SenseEntry(
                "lose",
                hint="Be defeated in a game or match (Mandarin 输 / 輸).",
                pos="verb",
            ),
        ),
    ),
    SenseList(
        level=216,
        domain="travel and transportation",
        label="fail to catch",
        tags=("transportation",),
        entries=(
            SenseEntry(
                "miss",
                hint="Fail to catch a departing bus, train, or other service (错过 / 錯過).",
                pos="verb",
            ),
        ),
    ),
    SenseList(
        level=176,
        domain="prices and payments",
        label="of no cost",
        tags=("prices",),
        entries=(
            SenseEntry(
                "free",
                hint="Available without payment, as in free admission (免费 / 免費).",
                pos="adjective",
            ),
        ),
    ),
    SenseList(
        level=296,
        domain="business management",
        label="manage a business",
        tags=("business",),
        entries=(
            SenseEntry(
                "run",
                hint="Manage and operate a business, shop, or similar enterprise (经营 / 經營).",
                pos="verb",
            ),
        ),
    ),
    SenseList(
        level=152,
        domain="thought and communication",
        label="thought and communication",
        tags=("mandarin-frequency-review",),
        entries=(
            S("claim", "Assert that a statement is true (称).", "assert", pos="verb"),
            S("read", "Say written words aloud (读).", "read aloud", pos="verb"),
            S(
                "character",
                "A written glyph, especially a Chinese character (字).",
                "writing symbol",
                pos="noun",
            ),
            S("mean", "Intend to do something (本来想); I meant to call.", "intend", pos="verb"),
            S(
                "point",
                "The main meaning or purpose of a remark (意思).",
                "intended meaning",
                pos="noun",
            ),
            S(
                "follow",
                "Understand an explanation as it proceeds (听懂).",
                "understand",
                pos="verb",
            ),
            S(
                "sense",
                "The intended meaning of a word or expression (意思).",
                "meaning of an expression",
                pos="noun",
            ),
            S("idea", "An opinion or view about something (意思).", "opinion", pos="noun"),
            S(
                "word",
                "A brief conversation or remark, as in 'have a word' (话).",
                "brief conversation",
                pos="noun",
            ),
        ),
    ),
    SenseList(
        level=153,
        domain="everyday actions and changes",
        label="everyday actions",
        tags=("mandarin-frequency-review",),
        entries=(
            S(
                "get up",
                "Rise from a sitting or lying position (起来).",
                "rise to one’s feet",
                pos="verb",
            ),
            S(
                "turn",
                "Reach a particular age, as in turn eighteen (满).",
                "reach an age",
                pos="verb",
            ),
            S(
                "switch on",
                "Start a device or light by operating its switch (开).",
                "activate a device",
                pos="verb",
            ),
            S(
                "switch off",
                "Stop a device or turn off a light at its switch (关).",
                "deactivate a device",
                pos="verb",
            ),
            S(
                "change",
                "Exchange one item for another, as in change trains (换).",
                "switch or exchange",
                pos="verb",
            ),
            S(
                "settle",
                "Resolve a dispute by coming to an agreement (解决).",
                "resolve a dispute",
                pos="verb",
            ),
            S(
                "take",
                "Bring or carry something along, as in take an umbrella (拿).",
                "bring along",
                pos="verb",
            ),
            S(
                "shoot",
                "Take a photograph or record a video (拍).",
                "photograph or film",
                pos="verb",
            ),
            S("catch", "Take someone into custody (抓).", "apprehend", pos="verb"),
            S("count", "Be considered or qualify as something (算).", "qualify", pos="verb"),
        ),
    ),
    SenseList(
        level=216,
        domain="services, arrangements, and events",
        label="services and events",
        tags=("mandarin-frequency-review",),
        entries=(
            S("hold", "Organize and conduct an event (举行).", "conduct an event", pos="verb"),
            S("call", "Convene a meeting (召开).", "convene", pos="verb"),
            S("attend", "Be in attendance at school regularly (读).", "go to school", pos="verb"),
            S(
                "take office",
                "Begin holding an official position (就任).",
                "assume a post",
                pos="verb",
            ),
            S("cover", "Report on an event for the media (报道).", "report on", pos="verb"),
            S(
                "proceed",
                "Go ahead with a planned action or process (进行).",
                "go ahead with an action",
                pos="verb",
            ),
            S("sit", "Take an examination as a candidate (参加考试).", "take an exam", pos="verb"),
            S("grade", "A mark awarded for work or a test (成绩).", "academic mark", pos="noun"),
            S(
                "case",
                "A matter investigated by police or heard in court (案件).",
                "legal case",
                pos="noun",
            ),
            S(
                "scheme",
                "An organized program, such as a public housing scheme (方案).",
                "organized program",
                pos="noun",
            ),
        ),
    ),
    SenseList(
        level=296,
        domain="work, organizations, and public life",
        label="work and organizations",
        tags=("mandarin-frequency-review",),
        entries=(
            S(
                "office",
                "A position of public responsibility or authority (职).",
                "official position",
                pos="noun",
            ),
            S(
                "handle",
                "Take responsibility for dealing with a task or issue (负责).",
                "deal with",
                pos="verb",
            ),
            S(
                "body",
                "An organized institution with an official function (机关).",
                "institution",
                pos="noun",
            ),
            S(
                "group",
                "A number of companies under common ownership (集团).",
                "corporate group",
                pos="noun",
            ),
            S(
                "major",
                "A university student's main subject of study (专业).",
                "main field of study",
                pos="noun",
            ),
            S(
                "business",
                "The activities or services an organization carries out (业务).",
                "operations",
                pos="noun",
            ),
            S(
                "trade",
                "A particular occupation or line of business (行业).",
                "occupation or industry",
                pos="noun",
            ),
            S(
                "base",
                "A place from which an organization carries out operations (基地).",
                "operations center",
                pos="noun",
            ),
            S(
                "partner",
                "A co-owner or collaborator in a business (合作伙伴).",
                "business associate",
                pos="noun",
            ),
        ),
    ),
    SenseList(
        level=106,
        domain="qualities and descriptions",
        label="qualities and descriptions",
        tags=("mandarin-frequency-review",),
        entries=(
            S(
                "old",
                "Of an object, no longer new, as in an old coat (旧).",
                "no longer new",
                pos="adjective",
            ),
            S(
                "so-so",
                "Of mediocre quality, as in the food was just okay (一般).",
                "mediocre",
                pos="adjective",
            ),
            S(
                "disclose",
                "Make previously private information public (公开).",
                "make public",
                pos="verb",
            ),
            S(
                "relative",
                "Dependent on what it is compared with, as in relative cost (相对).",
                "comparative",
                pos="adjective",
            ),
        ),
    ),
    SenseList(
        level=295,
        domain="media and online communication",
        label="media and online communication",
        tags=("mandarin-frequency-review",),
        entries=(
            S(
                "television station",
                "An organization that broadcasts television programs (电视台).",
                "broadcaster",
                pos="noun",
            ),
            S(
                "netizen",
                "A member of the online public, especially someone active online (网友).",
                "online participant",
                pos="noun",
            ),
        ),
    ),
    SenseList(
        level=176,
        domain="agreements",
        label="agreements",
        tags=("mandarin-frequency-review",),
        entries=(
            S(
                "other party",
                "The person or group on the other side of an agreement or dispute (对方).",
                "opposite party",
                pos="noun",
            ),
        ),
    ),
    SenseList(
        level=225,
        domain="time and duration",
        label="time and duration",
        tags=("mandarin-frequency-review",),
        entries=(
            S(
                "for the first time",
                "On the first occasion that something happens or someone does it (首次).",
                "first occurrence",
                pos="adverb",
            ),
            S(
                "to this day",
                "Up to and including the present, especially after a long time (至今).",
                "until now",
                pos="adverb",
            ),
        ),
    ),
    SenseList(
        level=227,
        domain="linking, time and degree",
        label="linking, time and degree",
        tags=("mandarin-frequency-review",),
        entries=(
            S(
                "since then",
                "From a specified past event until now (以来).",
                "from then until now",
                pos="adverb",
            ),
            S(
                "as before",
                "In the same way or condition as previously (照旧).",
                "unchanged from before",
                pos="adverb",
            ),
            S(
                "all along",
                "Continuously throughout the time in question (一直).",
                "the whole time",
                pos="adverb",
            ),
        ),
    ),
    SenseList(
        level=295,
        domain="writing and communication",
        label="writing and communication",
        tags=("mandarin-frequency-review",),
        entries=(
            S(
                "medium",
                "A means of mass communication such as radio or television (媒体).",
                "communication channel",
                pos="noun",
            ),
        ),
    ),
    SenseList(
        level=299,
        domain="government and society",
        label="government and society",
        tags=("mandarin-frequency-review",),
        entries=(
            S(
                "center",
                "The central authorities, as in a decision from the center (中央).",
                "central authority",
                pos="noun",
            ),
        ),
    ),
    SenseList(
        level=329,
        domain="academic study",
        label="academic study",
        tags=("mandarin-frequency-review",),
        entries=(
            S(
                "major",
                "Specialize in a main subject at university (主修).",
                "study as a main subject",
                pos="verb",
            ),
        ),
    ),
)

ADDITIONAL_SENSES = (
    SenseList(
        level=153,
        domain="actions, decisions, and organized work",
        label="actions and decisions",
        tags=("mandarin-frequency-review",),
        entries=(
            S(
                "draft",
                "Prepare an initial version of a plan or rules (制定).",
                "prepare a text",
                pos="verb",
            ),
            S(
                "apply",
                "Put a method, rule, or technology to use (应用).",
                "put to use",
                pos="verb",
            ),
            S(
                "launch",
                "Introduce a product or service to the public (推出).",
                "introduce to market",
                pos="verb",
            ),
            S(
                "conduct",
                "Carry out a survey, study, or investigation (开展).",
                "carry out",
                pos="verb",
            ),
            S(
                "bear",
                "Accept or carry responsibility for an outcome (负责任).",
                "be responsible for",
                pos="verb",
            ),
            S(
                "pick",
                "Select someone or something from a set of options (选).",
                "choose",
                pos="verb",
            ),
            S(
                "promote",
                "Encourage progress or development, as with a reform (推动).",
                "advance a cause",
                pos="verb",
            ),
            S("form", "Combine to make a group, body, or whole (组成).", "constitute", pos="verb"),
            S(
                "grab",
                "Seize a person or object with a sudden motion (抓).",
                "seize suddenly",
                pos="verb",
            ),
            S(
                "station",
                "Place a person or unit at a location for duty (驻).",
                "assign to duty",
                pos="verb",
            ),
        ),
    ),
    SenseList(
        level=140,
        domain="web technology and media",
        label="web technology and media",
        tags=("mandarin-frequency-review",),
        entries=(
            S(
                "link",
                "A clickable reference leading to another web resource (链接).",
                "hyperlink",
                pos="noun",
            ),
            S(
                "web address",
                "The address used to reach a website or page (网址).",
                "URL",
                pos="noun",
            ),
            S(
                "film",
                "A work of cinema, such as a feature or documentary (影片).",
                "motion picture",
                pos="noun",
            ),
            S(
                "clip",
                "A short extract from a video or recording (片段).",
                "short recording",
                pos="noun",
            ),
        ),
    ),
    SenseList(
        level=222,
        domain="public life and institutions",
        label="public life and institutions",
        tags=("mandarin-frequency-review",),
        entries=(
            S(
                "number",
                "A numerical identifier assigned to a record, room, or other item (号).",
                "assigned identifier",
                pos="noun",
            ),
            S(
                "talent",
                "A person with abilities valuable to an organization or society (人才).",
                "skilled person",
                pos="noun",
            ),
            S(
                "line of work",
                "A type of work or professional activity (行业).",
                "occupational field",
                pos="noun",
            ),
            S(
                "floor area",
                "The area of floor space in a building or room (面积).",
                "building measurement",
                pos="noun",
            ),
            S(
                "military affairs",
                "Matters relating to the armed forces and defense (军事).",
                "armed forces and defense",
                pos="noun",
            ),
            S(
                "people",
                "The ordinary citizens of a country considered collectively (人民).",
                "citizens collectively",
                pos="noun",
            ),
        ),
    ),
)

# These reviewed senses should bypass the model's existing-sense matcher.
EXPLICIT_SENSES: tuple[AddLemmaInput, ...] = (
    dict(
        lemma_text="address",
        pos_type="verb",
        pos_subtype="communication",
        disambiguation="call by a title",
        difficulty_level=151,
        definition_text="To use a particular name or title when speaking to someone.",
        translations={"zh": "称呼", "fr": "appeler", "es": "llamar"},
    ),
    dict(
        lemma_text="address",
        pos_type="verb",
        pos_subtype="physical_action",
        disambiguation="deal with a problem",
        difficulty_level=153,
        definition_text="To take action to deal with a problem or concern.",
        translations={"zh": "处理", "fr": "traiter", "es": "abordar"},
    ),
    dict(
        lemma_text="address",
        pos_type="noun",
        pos_subtype="communication_information",
        disambiguation="formal speech",
        difficulty_level=295,
        definition_text="A formal speech delivered to an audience.",
        translations={"zh": "致辞", "fr": "discours", "es": "discurso"},
    ),
    dict(
        lemma_text="serve",
        pos_type="verb",
        pos_subtype="physical_action",
        disambiguation="serve food",
        difficulty_level=279,
        definition_text="To present food or drink to someone for them to eat or drink.",
        translations={"zh": "上菜", "fr": "servir", "es": "servir"},
    ),
    dict(
        lemma_text="serve",
        pos_type="verb",
        pos_subtype="social_interaction",
        disambiguation="hold a role",
        difficulty_level=296,
        definition_text="To hold an appointed or elected position or perform a particular role.",
        translations={"zh": "担任", "fr": "exercer", "es": "desempeñar"},
    ),
    dict(
        lemma_text="serve",
        pos_type="verb",
        pos_subtype="social_interaction",
        disambiguation="serve a sentence",
        difficulty_level=299,
        definition_text="To spend the period of imprisonment imposed by a court.",
        translations={"zh": "服刑", "fr": "purger", "es": "cumplir"},
    ),
    dict(
        lemma_text="serve",
        pos_type="verb",
        pos_subtype="stative_relation",
        disambiguation="serve a purpose",
        difficulty_level=222,
        definition_text="To fulfill a particular purpose or function.",
        translations={"zh": "起作用", "fr": "servir", "es": "servir"},
    ),
)

if __name__ == "__main__":
    raise SystemExit(
        run_sense_import(
            SENSES + ADDITIONAL_SENSES,
            __doc__ or "Import Mandarin frequency gaps",
            explicit_senses=EXPLICIT_SENSES,
        )
    )

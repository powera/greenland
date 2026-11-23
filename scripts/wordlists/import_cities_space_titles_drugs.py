#!/usr/bin/env python3
"""Cities, planets and gods, titles, and drugs, from the unlinked-token queue.

A pass over /word-tokens/unlinked on 2026-11-23 found four groups that sense
discovery will not fill on its own, and that the in-flight form batches will
not link either:

* Cities.  Only the 44 at World Cities (235) exist -- Boston, Jerusalem,
  Philadelphia and even Vilnius are missing.
  - 236 World Cities 2 (A2): major cities outside North America, weighted to
    the pivot languages (Hanoi, Kuala Lumpur, Delhi, Lyon) and the Baltic.
  - 237 North American Cities (A2): beside U.S. States (240).
  - 1022 Historic and Ancient Cities (C1): Babylon, Constantinople, Troy.
  Bombay, Peking, Calcutta and Saigon become ``equivalent`` variants of the
  modern cities rather than lemmas of their own.
* Planets and gods.  "Mars" and "Venus" are the planet and the Roman god, and
  neither exists.  Planets are capitalized ``celestial_object`` lemmas like the
  constellations (1055); gods are ``spiritual_being``, each with its own label,
  so "Mars (planet)" and "Mars (Roman god)" are two lemmas.
  - 382 The Planets (B1): the named planets only; named moons, asteroids
    and stars may join them later.
  - 384 Objects in Space (B1): the kinds of object -- planet, comet,
    asteroid, galaxy, meteor -- moved from 135, 1050 and 1056.
  - 1066 Greek and Roman Mythology (B2).
  - 1067 World Deities and Mythology (C1): Norse, Egyptian and Hindu gods.
    Founders and figures of living religions (Buddha, Allah, Satan) are
    left out.
  N56_035 "mercury" (lowercase, geographic_place, 1050) also defines the
  planet; it is a misfiled duplicate of "Mercury (planet)" here, to be retired
  after this run.  The element (N15_119) is separate.
* Titles.  Token linking is case-sensitive first, so "Pope", "General" and
  "Lady" stay unlinked although pope, general and lady exist: a capitalized
  token is claimed only by a capitalized form row.  The precedent is
  president (N48_012), whose "President" is a ``spelling`` variant.  An
  ``--execute`` run adds that title-case variant to every title sense, new and
  existing (TITLE_CASE_EXISTING), except the few in NOT_TITLE_CASED that are
  never written before a name.
  - 316 Titles and Ranks (B1): military ranks, clergy, peers, styles of
    address -- beside Names and Forms of Address (315).
  - 1035 Nobility, Clergy and Foreign Titles (C1).
* Drugs.  Recreational drugs were filed with medicines (cocaine at 1140,
  ecstasy at 1160) or law (marijuana at 1070).  They move to two levels that
  carry the ``drugs`` content flag; prescription opioids (morphine, codeine,
  fentanyl) stay with the medicines.
  - 451 Drugs and Addiction (B2): the drugs themselves only, beside
    Illnesses and Medicines (450).
  - 1171 Narcotics and the Drug Trade (C1): use and addiction (overdose,
    addict, rehab), the trade (dealer, cartel), and the rarer drugs.

An ``--execute`` run then writes ``curriculum_levels`` and the variants
directly, as Barsukas has no API for either: each level that has words and no
row is named, with its CEFR, themes and content flags; a level somebody
already named keeps its name, but the drug levels get their flag regardless.
A title sense that cannot be found by its tag is reported, not guessed, so a
re-run after a partial import picks it up.

Running without ``--execute`` only prints the plan and makes no HTTP requests
or database writes.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import List, Mapping, NamedTuple, Optional, Sequence

ROOT = Path(__file__).resolve().parent.parent.parent
for import_path in (ROOT, ROOT / "src"):
    if str(import_path) not in sys.path:
        sys.path.insert(0, str(import_path))

from sqlalchemy.orm import Session

from scripts.wordlists.wordlist_import_helper import LevelMove
from scripts.wordlists.wordlist_import_helper import SenseEntry as S
from scripts.wordlists.wordlist_import_helper import SenseList, run_sense_import
from storage.backend import create_session
from storage.backend.config import DataSourceConfig
from storage.crud.curriculum_level import (
    get_curriculum_level,
    patch_curriculum_level,
    set_curriculum_level,
)
from storage.crud.variant_form import add_variant_form
from storage.models.schema import Lemma
from storage.models.variant_form import VARIANT_KIND_EQUIVALENT, VARIANT_KIND_SPELLING

SOURCE = "scripts/import_cities_space_titles_drugs"

CITY_TAG = "cities"
TITLE_TAG = "titles"
DRUG_FLAG = "drugs"


class LevelSpec(NamedTuple):
    name: str
    cefr: str
    themes: Sequence[str] = ()
    content_flags: Sequence[str] = ()


LEVELS: Mapping[int, LevelSpec] = {
    236: LevelSpec("World Cities 2", "A2", ("travel", "school")),
    237: LevelSpec("North American Cities", "A2", ("travel", "school")),
    1022: LevelSpec("Historic and Ancient Cities", "C1", ("school",)),
    382: LevelSpec("The Planets", "B1", ("school",)),
    384: LevelSpec("Objects in Space", "B1", ("school",)),
    1066: LevelSpec("Greek and Roman Mythology", "B2", ("school",)),
    1067: LevelSpec("World Deities and Mythology", "C1"),
    316: LevelSpec("Titles and Ranks", "B1", ("heritage", "school")),
    1035: LevelSpec("Nobility, Clergy and Foreign Titles", "C1"),
    451: LevelSpec("Drugs and Addiction", "B2", content_flags=(DRUG_FLAG,)),
    1171: LevelSpec("Narcotics and the Drug Trade", "C1", content_flags=(DRUG_FLAG,)),
}


def U(term: str, hint: str, pos: str = "noun") -> S:
    """A headword with no other meaning in English, stored without a label."""
    return S(term, hint, unique=True, pos=pos)


# --- Cities -----------------------------------------------------------------

WORLD_CITIES_2 = SenseList(
    level=236,
    domain="cities of the world",
    label="city",
    tags=("geography", CITY_TAG),
    pos_subtype="city",
    entries=(
        # Middle East and South Asia
        U("Jerusalem", "the city in the Middle East holy to Jews, Christians and Muslims"),
        S("Mecca", "the city in Saudi Arabia that is the holiest city of Islam"),
        U("Delhi", "the city in northern India that contains the capital, New Delhi"),
        U("Kolkata", "the large city in eastern India, formerly Calcutta"),
        U("Bangalore", "the city in southern India known for its technology industry"),
        U("Karachi", "the largest city of Pakistan"),
        U("Tehran", "the capital city of Iran"),
        U("Baghdad", "the capital city of Iraq"),
        U("Damascus", "the capital city of Syria"),
        U("Beirut", "the capital city of Lebanon"),
        U("Riyadh", "the capital city of Saudi Arabia"),
        U("Tel Aviv", "the large city on the Mediterranean coast of Israel"),
        U("Ankara", "the capital city of Turkey"),
        # East and Southeast Asia
        U("Hanoi", "the capital city of Vietnam"),
        U("Ho Chi Minh City", "the largest city of Vietnam, formerly Saigon"),
        U("Kuala Lumpur", "the capital city of Malaysia"),
        U("Manila", "the capital city of the Philippines"),
        U("Osaka", "the large port city in western Japan"),
        U("Kyoto", "the city in Japan that was the imperial capital for over 1,000 years"),
        U("Guangzhou", "the large port city in southern China"),
        U("Shenzhen", "the city in southern China beside Hong Kong"),
        # Africa
        U("Casablanca", "the largest city of Morocco"),
        U("Johannesburg", "the largest city of South Africa"),
        # Latin America
        U("Rio de Janeiro", "the large city on the coast of Brazil"),
        U("Buenos Aires", "the capital city of Argentina"),
        S("Lima", "the capital city of Peru", disambiguation="Peru"),
        U("Bogotá", "the capital city of Colombia"),
        S("Santiago", "the capital city of Chile", disambiguation="Chile"),
        U("Havana", "the capital city of Cuba"),
        # The Baltic and Eastern Europe
        U("Vilnius", "the capital city of Lithuania"),
        U("Kaunas", "the second-largest city of Lithuania"),
        U("Riga", "the capital city of Latvia"),
        U("Tallinn", "the capital city of Estonia"),
        U("Kyiv", "the capital city of Ukraine"),
        U("Budapest", "the capital city of Hungary"),
        U("Bucharest", "the capital city of Romania"),
        U("Kraków", "the historic city in southern Poland"),
        U("St. Petersburg", "the large city in northwestern Russia"),
        # Western Europe
        U("Munich", "the capital city of Bavaria, in southern Germany"),
        U("Frankfurt", "the financial centre of Germany"),
        U("Hamburg", "the large port city in northern Germany"),
        U("Zurich", "the largest city of Switzerland"),
        U("Geneva", "the city in Switzerland that is home to many international organizations"),
        U("Milan", "the city in northern Italy known for fashion and finance"),
        U("Venice", "the city in northern Italy built on canals"),
        S("Florence", "the city in central Italy known for Renaissance art"),
        U("Naples", "the large port city in southern Italy"),
        U("Marseille", "the large port city in southern France"),
        U("Lyon", "the large city in east-central France"),
        U("Edinburgh", "the capital city of Scotland"),
        U("Manchester", "the large city in northwestern England"),
        U("Liverpool", "the port city in northwestern England"),
        U("Birmingham", "the large city in central England"),
        U("Oxford", "the English city known for its ancient university"),
        U("Cambridge", "the English city known for its ancient university"),
    ),
)

NORTH_AMERICAN_CITIES = SenseList(
    level=237,
    domain="cities of North America",
    label="city",
    tags=("geography", CITY_TAG),
    pos_subtype="city",
    entries=(
        S("Washington", "the capital city of the United States", disambiguation="U.S. capital"),
        U("Boston", "the capital city of Massachusetts"),
        U(
            "Philadelphia",
            "the large city in Pennsylvania where the Declaration of Independence was signed",
        ),
        U("San Francisco", "the city in northern California on a large bay"),
        U("Seattle", "the largest city in the state of Washington"),
        U("Atlanta", "the capital city of Georgia, in the southern United States"),
        U("Baltimore", "the largest city of Maryland"),
        U("Cleveland", "the large city in Ohio on Lake Erie"),
        U("Detroit", "the city in Michigan known for making cars"),
        U("Dallas", "the large city in northern Texas"),
        U("Houston", "the largest city of Texas"),
        U("Miami", "the large city in southern Florida"),
        U("Denver", "the capital city of Colorado"),
        U("Pittsburgh", "the city in western Pennsylvania"),
        U("Portland", "the largest city of Oregon"),
        U("Las Vegas", "the city in Nevada known for casinos"),
        U("New Orleans", "the city in Louisiana known for jazz"),
        U("San Diego", "the city in southern California near Mexico"),
        S("Phoenix", "the capital city of Arizona"),
        U("Minneapolis", "the largest city of Minnesota"),
        U("St. Louis", "the city in Missouri on the Mississippi River"),
        U("Nashville", "the capital city of Tennessee, known for country music"),
        U("Honolulu", "the capital city of Hawaii"),
        S("Austin", "the capital city of Texas"),
        U("Salt Lake City", "the capital city of Utah"),
        U("Orlando", "the city in Florida known for theme parks"),
        U("Kansas City", "the city on the border of Missouri and Kansas"),
        U(
            "Hollywood",
            "the district of Los Angeles that is the centre of the American film industry",
        ),
        U("Brooklyn", "one of the five boroughs of New York City"),
        U("Manhattan", "the central borough of New York City"),
        U("Montreal", "the largest city of the province of Quebec, Canada"),
        U("Vancouver", "the large port city in western Canada"),
        U("Ottawa", "the capital city of Canada"),
        U("Quebec City", "the capital city of the province of Quebec, Canada"),
        U("Calgary", "the large city in Alberta, Canada"),
        U("Guadalajara", "the second-largest city of Mexico"),
        U("Monterrey", "the large industrial city in northern Mexico"),
    ),
)

HISTORIC_CITIES = SenseList(
    level=1022,
    domain="historic and ancient cities",
    label="ancient city",
    tags=("geography", CITY_TAG, "history"),
    pos_subtype="city",
    entries=(
        U("Babylon", "the ancient city in Mesopotamia, capital of the Babylonian empire"),
        U("Constantinople", "the former name of Istanbul, capital of the Byzantine Empire"),
        U("Byzantium", "the ancient Greek city that became Constantinople"),
        S("Troy", "the ancient city in Asia Minor besieged by the Greeks in legend"),
        U("Carthage", "the ancient city in North Africa that fought Rome"),
        U("Sparta", "the ancient Greek city-state known for its soldiers"),
        U("Alexandria", "the city in Egypt founded by Alexander the Great"),
        U("Pompeii", "the Roman city buried by the eruption of Vesuvius"),
        U("Nineveh", "the ancient capital of Assyria"),
        S("Thebes", "the ancient capital of Egypt on the Nile", disambiguation="Egypt"),
        U("Persepolis", "the ceremonial capital of the ancient Persian Empire"),
        U("Jericho", "the ancient city in the Jordan valley"),
        U("Bethlehem", "the town near Jerusalem where Jesus was born"),
        U("Nazareth", "the town in Galilee where Jesus grew up"),
        U("Medina", "the city in Saudi Arabia where Muhammad is buried"),
        U("Timbuktu", "the historic trading city in Mali"),
        U("Samarkand", "the historic city on the Silk Road, in Uzbekistan"),
        U("Tenochtitlan", "the capital of the Aztec Empire, on the site of Mexico City"),
        U("Versailles", "the town near Paris with the palace of the French kings"),
    ),
)


class FormerName(NamedTuple):
    """An older name of a city, recorded as a variant of the modern lemma."""

    headword: str
    former: str
    #: The modern city's GUID when it already exists; None to find it by tag.
    guid: Optional[str] = None


FORMER_NAMES = (
    FormerName("Mumbai", "Bombay", "N46_035"),
    FormerName("Beijing", "Peking", "N46_012"),
    FormerName("Kolkata", "Calcutta"),
    FormerName("Ho Chi Minh City", "Saigon"),
)

# --- Planets and gods -------------------------------------------------------

PLANETS = SenseList(
    level=382,
    domain="astronomy",
    label="planet",
    tags=("space", "planet"),
    pos_subtype="celestial_object",
    entries=(
        S("Mercury", "the planet closest to the Sun"),
        S("Venus", "the second planet from the Sun"),
        S("Mars", "the fourth planet from the Sun, the red planet"),
        S("Jupiter", "the fifth and largest planet in the solar system"),
        S("Saturn", "the sixth planet from the Sun, known for its rings"),
        S("Uranus", "the seventh planet from the Sun"),
        S("Neptune", "the eighth planet from the Sun"),
        S("Pluto", "the dwarf planet beyond Neptune"),
    ),
)

SPACE_OBJECTS = SenseList(
    level=384,
    domain="astronomy",
    label="astronomy",
    tags=("space", "space_objects"),
    pos_subtype="celestial_object",
    entries=(
        U("meteor", "a small body from space that glows as it burns up in the atmosphere"),
        U("dwarf planet", "a body that orbits the Sun but is too small to count as a planet"),
    ),
)

GREEK_ROMAN = SenseList(
    level=1066,
    domain="Greek and Roman mythology",
    label="Greek god",
    tags=("mythology", "greek_roman_mythology"),
    pos_subtype="spiritual_being",
    entries=(
        # Greek
        U("Zeus", "the king of the Greek gods, god of the sky and thunder"),
        U("Hera", "the Greek queen of the gods, goddess of marriage"),
        U("Poseidon", "the Greek god of the sea"),
        U("Hades", "the Greek god of the underworld, or the underworld itself"),
        U("Athena", "the Greek goddess of wisdom and war"),
        S("Apollo", "the Greek god of the sun, music and poetry"),
        S("Artemis", "the Greek goddess of hunting and the moon", disambiguation="Greek goddess"),
        U("Aphrodite", "the Greek goddess of love and beauty"),
        U("Ares", "the Greek god of war"),
        S("Hermes", "the Greek messenger god"),
        U("Dionysus", "the Greek god of wine"),
        U("Hephaestus", "the Greek god of fire and metalworking"),
        U("Demeter", "the Greek goddess of the harvest"),
        U("Persephone", "the Greek goddess of spring, queen of the underworld"),
        S("Eros", "the Greek god of love"),
        S("Gaia", "the Greek goddess of the Earth", disambiguation="Greek goddess"),
        U("Prometheus", "the Titan who stole fire from the gods and gave it to people"),
        S("Atlas", "the Titan made to hold up the sky", disambiguation="Titan"),
        S("Hercules", "the Greek and Roman hero of great strength", disambiguation="hero"),
        S("Achilles", "the Greek hero of the Trojan War", disambiguation="hero"),
        U("Odysseus", "the Greek hero who wandered for ten years after the Trojan War"),
        S(
            "Medusa",
            "the monster with snakes for hair, whose look turned people to stone",
            disambiguation="Greek myth",
        ),
        # Roman
        S("Jupiter", "the king of the Roman gods", disambiguation="Roman god"),
        U("Juno", "the Roman queen of the gods"),
        S("Mars", "the Roman god of war", disambiguation="Roman god"),
        S("Venus", "the Roman goddess of love and beauty", disambiguation="Roman goddess"),
        S("Mercury", "the Roman messenger god", disambiguation="Roman god"),
        S("Neptune", "the Roman god of the sea", disambiguation="Roman god"),
        S("Saturn", "the Roman god of agriculture and time", disambiguation="Roman god"),
        S("Pluto", "the Roman god of the underworld", disambiguation="Roman god"),
        U("Minerva", "the Roman goddess of wisdom"),
        S("Diana", "the Roman goddess of hunting", disambiguation="Roman goddess"),
        S(
            "Cupid",
            "the Roman god of love, shown as a winged boy with a bow",
            disambiguation="Roman god",
        ),
        U("Bacchus", "the Roman god of wine"),
        S("Vulcan", "the Roman god of fire", disambiguation="Roman god"),
        U("Janus", "the two-faced Roman god of beginnings and doorways"),
    ),
)

WORLD_DEITIES = SenseList(
    level=1067,
    domain="world mythology and religion",
    label="deity",
    tags=("mythology", "world_deities"),
    pos_subtype="spiritual_being",
    entries=(
        # Norse
        U("Odin", "the chief god of Norse mythology"),
        S("Thor", "the Norse god of thunder", disambiguation="Norse god"),
        U("Loki", "the Norse trickster god"),
        U("Freya", "the Norse goddess of love and fertility"),
        U("Valhalla", "the hall in Norse mythology where slain warriors go"),
        # Egyptian
        S("Ra", "the Egyptian sun god", disambiguation="Egyptian god"),
        U("Osiris", "the Egyptian god of the dead and the afterlife"),
        S(
            "Isis",
            "the Egyptian goddess of motherhood and magic",
            disambiguation="Egyptian goddess",
        ),
        U("Horus", "the falcon-headed Egyptian sky god"),
        U("Anubis", "the jackal-headed Egyptian god of the dead"),
        # Hindu
        U("Brahma", "the Hindu god of creation"),
        U("Vishnu", "the Hindu god who preserves the universe"),
        U("Shiva", "the Hindu god of destruction and transformation"),
        U("Krishna", "a Hindu god, an incarnation of Vishnu"),
        S("Rama", "a Hindu god, the hero of the Ramayana", disambiguation="Hindu god"),
        U("Indra", "the Hindu king of the gods, god of rain and thunder"),
        U("Ganesha", "the elephant-headed Hindu god of beginnings"),
        U("Lakshmi", "the Hindu goddess of wealth and good fortune"),
        S("Kali", "the Hindu goddess of time and destruction", disambiguation="Hindu goddess"),
        U("Hanuman", "the monkey god of Hindu mythology"),
    ),
)

# --- Titles -----------------------------------------------------------------

TITLES = SenseList(
    level=316,
    domain="titles, ranks and forms of address",
    label="title",
    tags=(TITLE_TAG,),
    entries=(
        # Military
        S(
            "captain",
            "an army officer, or the person in command of a ship or aircraft",
            disambiguation="rank",
            pos="noun",
        ),
        S("major", "an army officer ranking above a captain", disambiguation="rank", pos="noun"),
        U("sergeant", "a non-commissioned officer in the army or police"),
        U("corporal", "a low-ranking non-commissioned officer in the army"),
        S("private", "a soldier of the lowest rank", disambiguation="soldier", pos="noun"),
        U("admiral", "a naval officer of the highest rank"),
        S(
            "knight",
            "a man given a title of honour, or an armoured soldier of the Middle Ages",
            disambiguation="title",
            pos="noun",
        ),
        # Clergy
        S(
            "bishop",
            "a senior member of the clergy in charge of a diocese",
            disambiguation="church",
            pos="noun",
        ),
        S(
            "father",
            "a title for a Catholic or Orthodox priest",
            disambiguation="priest",
            pos="noun",
        ),
        S("sister", "a title for a nun", disambiguation="nun", pos="noun"),
        S(
            "brother",
            "a title for a monk or member of a religious order",
            disambiguation="monk",
            pos="noun",
        ),
        U("nun", "a woman who belongs to a religious community and has taken vows"),
        U("reverend", "a title for a member of the Christian clergy"),
        # Government
        U("senator", "a member of a senate"),
        U("prime minister", "the head of the government in many countries"),
        U("vice president", "the official ranking just below a president"),
        U("commissioner", "the head of a police force, or an official in charge of a commission"),
        # Peers and royalty
        U("duchess", "the wife of a duke, or a woman with the rank of duke"),
        S(
            "count",
            "a European nobleman, equal in rank to a British earl",
            disambiguation="nobleman",
            pos="noun",
        ),
        U("countess", "the wife of a count or earl, or a woman with that rank"),
        U("baron", "a nobleman of the lowest rank in the British peerage"),
        U("empress", "a woman who rules an empire, or the wife of an emperor"),
        # Styles of address
        U("majesty", "the title used for a king or queen, as in Your Majesty"),
        U("highness", "the title used for a prince or princess, as in Your Highness"),
        U("excellency", "the title used for an ambassador or governor, as in Your Excellency"),
        U("monsieur", "the French title for a man, equal to Mr."),
        U("mademoiselle", "the French title for an unmarried woman, equal to Miss"),
    ),
)

FOREIGN_TITLES = SenseList(
    level=1035,
    domain="nobility, clergy and historical titles",
    label="title",
    tags=(TITLE_TAG, "historical_titles"),
    entries=(
        # European nobility
        U("archduke", "a prince of the former ruling family of Austria"),
        U("earl", "a British nobleman ranking above a viscount and below a marquess"),
        U("marquis", "a nobleman ranking above an earl or count and below a duke"),
        U("viscount", "a nobleman ranking above a baron and below an earl"),
        U("baroness", "the wife of a baron, or a woman with the rank of baron"),
        S("squire", "a country landowner in England, or a young attendant to a knight"),
        # Rulers
        U("tsar", "the emperor of Russia before 1917"),
        U("kaiser", "the emperor of Germany or Austria"),
        U("pharaoh", "a ruler of ancient Egypt"),
        S("caesar", "the title of the Roman emperors", disambiguation="title"),
        U("sheikh", "an Arab leader, ruler or religious scholar"),
        U("emir", "a ruler of a Muslim country or state"),
        U("shah", "the title of the former kings of Iran"),
        S("khan", "the title of a Mongol or Central Asian ruler", disambiguation="title"),
        U("rajah", "an Indian king or prince"),
        U("maharaja", "an Indian prince of high rank"),
        # Clergy and religious teachers
        U("archbishop", "a bishop of the highest rank"),
        U("monsignor", "a title of honour for some Catholic priests"),
        U("deacon", "a member of the clergy ranking below a priest"),
        U("abbot", "the head of a monastery"),
        U("friar", "a member of a Catholic religious order who lives by begging"),
        U("pontiff", "the Pope"),
        S("patriarch", "the head of one of the Eastern Orthodox churches", disambiguation="church"),
        U("imam", "the leader of prayers in a mosque"),
        U("mullah", "a Muslim religious teacher"),
        U("ayatollah", "a senior Shia religious leader in Iran"),
        U("mufti", "a Muslim scholar who gives rulings on religious law"),
        S("lama", "a Tibetan Buddhist teacher", disambiguation="Buddhist teacher"),
        U("Dalai Lama", "the spiritual leader of Tibetan Buddhism"),
        U("guru", "a Hindu or Sikh spiritual teacher"),
        U("sahib", "a polite title for a man, formerly used in India"),
    ),
)


class TitleCase(NamedTuple):
    """An existing title sense, by GUID, that gets a capitalized variant."""

    guid: str
    headword: str


# Existing senses written before names ("Pope Francis", "General Lee").
TITLE_CASE_EXISTING = (
    TitleCase("N48_001", "sir"),
    TitleCase("N48_002", "lady"),
    TitleCase("N48_009", "madam"),
    TitleCase("N48_010", "master"),
    TitleCase("N48_013", "emperor"),
    TitleCase("N48_019", "princess"),
    TitleCase("N48_020", "duke"),
    TitleCase("N48_021", "madame"),
    TitleCase("N48_022", "dame"),
    TitleCase("N48_016", "sultan"),
    TitleCase("N48_017", "caliph"),
    TitleCase("N48_026", "doctor"),
    TitleCase("N36_257", "general"),
    TitleCase("N36_246", "colonel"),
    TitleCase("N36_250", "lieutenant"),
    TitleCase("N36_099", "commander"),
    TitleCase("N01_089", "chief"),
    TitleCase("N01_435", "pope"),
    TitleCase("N36_188", "cardinal"),
    TitleCase("N01_162", "rabbi"),
    TitleCase("N01_255", "saint"),
    TitleCase("N01_087", "king"),
    TitleCase("N01_171", "queen"),
    TitleCase("N01_088", "prince"),
    TitleCase("N36_063", "professor"),
    TitleCase("N36_048", "judge"),
    TitleCase("N36_233", "governor"),
    TitleCase("N36_089", "mayor"),
    TitleCase("N36_194", "inspector"),
    TitleCase("N36_116", "chancellor"),
    TitleCase("N36_240", "minister"),
)

# Title-list headwords never written before a name, so given no capitalized form.
NOT_TITLE_CASED = frozenset({"nun", "knight", "guru", "pontiff"})

# --- Drugs ------------------------------------------------------------------

DRUGS = SenseList(
    level=451,
    domain="illegal drugs and addiction",
    label="drugs",
    tags=(DRUG_FLAG,),
    entries=(
        U("cannabis", "the hemp plant, or the drug made from it"),
        U("heroin", "a highly addictive drug made from morphine"),
        U("opium", "an addictive drug made from the juice of poppies"),
        S("crack", "a very pure, smokable form of cocaine", disambiguation="drug", pos="noun"),
        U("methamphetamine", "a highly addictive stimulant drug, often called meth"),
        U("LSD", "a powerful hallucinogenic drug"),
        U("hashish", "a drug made from the resin of the cannabis plant"),
        S("weed", "marijuana", disambiguation="marijuana", pos="noun"),
        S("pot", "marijuana", disambiguation="marijuana", pos="noun"),
        S(
            "joint",
            "a cigarette containing cannabis",
            disambiguation="cannabis cigarette",
            pos="noun",
        ),
        U(
            "narcotic",
            "an addictive drug that affects mood or behaviour, especially an illegal one",
        ),
        U("opioid", "a drug such as heroin or morphine that acts like opium"),
    ),
)

DRUG_TRADE = SenseList(
    level=1171,
    domain="narcotics and the drug trade",
    label="drugs",
    tags=(DRUG_FLAG, "drug_trade"),
    entries=(
        # Use and addiction
        S("overdose", "too large a dose of a drug, which may kill", pos="noun"),
        S("overdose", "to take too much of a drug", pos="verb"),
        U("addict", "a person who cannot stop taking a drug"),
        U("addiction", "the condition of being unable to stop taking a drug"),
        U("addictive", "causing a person to be unable to stop using it", "adjective"),
        S("high", "under the influence of a drug", disambiguation="intoxicated", pos="adjective"),
        U("stoned", "strongly affected by marijuana or another drug", "adjective"),
        U("rehab", "treatment for drug or alcohol addiction"),
        # The trade
        U("drug dealer", "a person who sells illegal drugs"),
        S("dealer", "a person who sells illegal drugs", disambiguation="drugs", pos="noun"),
        U("smuggle", "to move goods or people secretly and illegally across a border", "verb"),
        U("smuggler", "a person who smuggles goods, especially drugs"),
        U("cartel", "a criminal organization that controls the trade in illegal drugs"),
        # Drugs
        U("crystal meth", "methamphetamine in the form of clear crystals"),
        U("opiate", "a drug derived from opium"),
        U("hallucinogen", "a drug that makes people see or hear things that are not there"),
        S(
            "psychedelic",
            "of a drug, causing hallucinations and altered perception",
            pos="adjective",
        ),
        U("mescaline", "a hallucinogenic drug from the peyote cactus"),
        U("peyote", "a small cactus that contains mescaline"),
        U("psilocybin", "the hallucinogenic compound in magic mushrooms"),
        U("magic mushroom", "a mushroom containing psilocybin, eaten as a drug"),
        U("MDMA", "the chemical name of the drug ecstasy"),
        U("coca", "the South American shrub whose leaves are the source of cocaine"),
        U("dope", "an illegal drug, especially marijuana or heroin"),
        U("junkie", "an informal, often offensive word for a drug addict"),
        U("pusher", "a person who sells illegal drugs"),
        U("kingpin", "the leader of a criminal drug organization"),
        U("drug lord", "the head of a large drug-trafficking organization"),
        U("trafficker", "a person who trades illegally in drugs"),
        U("paraphernalia", "the equipment used for taking illegal drugs"),
        U("bong", "a water pipe used for smoking cannabis"),
        U("stash", "a hidden supply of drugs"),
        U("snort", "to take a powdered drug by breathing it in through the nose", "verb"),
        S("shoot up", "to inject an illegal drug", pos="verb"),
        S("fix", "a dose of an addictive drug", disambiguation="drug dose", pos="noun"),
        S(
            "trip",
            "the experience of taking a hallucinogenic drug",
            disambiguation="drug experience",
            pos="noun",
        ),
        S(
            "bust",
            "a police raid or arrest, especially for drugs",
            disambiguation="police raid",
            pos="noun",
        ),
        U("detox", "treatment to remove a drug from a person's body"),
        U("intoxicated", "affected by alcohol or a drug", "adjective"),
        U("intoxication", "the state of being affected by alcohol or a drug"),
        U("substance abuse", "harmful use of alcohol or drugs"),
        U("contraband", "goods brought into or out of a country illegally"),
        U("decriminalize", "to stop treating something, such as drug use, as a crime", "verb"),
        U("sniffer dog", "a dog trained to find drugs or explosives by smell"),
        U("drug test", "a test of a person's blood or urine for drugs"),
    ),
)

SENSE_LISTS = (
    WORLD_CITIES_2,
    NORTH_AMERICAN_CITIES,
    HISTORIC_CITIES,
    PLANETS,
    SPACE_OBJECTS,
    GREEK_ROMAN,
    WORLD_DEITIES,
    TITLES,
    FOREIGN_TITLES,
    DRUGS,
    DRUG_TRADE,
)

MOVES = (
    # To 384: the kinds of object in space, from 135, 1050 and 1056.
    LevelMove("N64_003", "planet", 384),
    LevelMove("N64_102", "comet", 384),
    LevelMove("N64_007", "asteroid", 384),
    LevelMove("N64_005", "galaxy", 384),
    # To 316: ranks and titles from War and Diplomacy, Religion and History.
    LevelMove("N36_257", "general", 316),
    LevelMove("N36_246", "colonel", 316),
    LevelMove("N36_250", "lieutenant", 316),
    LevelMove("N01_435", "pope", 316),
    LevelMove("N48_020", "duke", 316),
    # To 1035: the cardinal of the Catholic Church, beside the other clergy.
    LevelMove("N36_188", "cardinal", 1035),
    # To 451: recreational drugs filed with medicines and law.
    LevelMove("N16_776", "cocaine", 451),
    LevelMove("N15_053", "marijuana", 451),
    LevelMove("N16_775", "ecstasy", 451),
    LevelMove("N15_179", "drug", 451),
    # To 1171: the drug courier.
    LevelMove("N01_388", "mule", 1171),
)


def _title_case(headword: str) -> Optional[str]:
    """The capitalized form of a one-word title; None for phrases and non-titles."""
    if " " in headword or headword in NOT_TITLE_CASED or headword[:1].isupper():
        return None
    return headword[:1].upper() + headword[1:]


def print_extra_plan() -> None:
    print("Levels (named after an --execute run, where unnamed and holding words):")
    for level, spec in LEVELS.items():
        extras = [*spec.themes, *(f"flag:{flag}" for flag in spec.content_flags)]
        print(f"  {level}: {spec.name} ({spec.cefr})  {', '.join(extras)}")
    print("Former city names (equivalent variants):")
    for former in FORMER_NAMES:
        print(f"  {former.former} -> {former.headword} {former.guid or '(new)'}")
    titled = [
        f"{form}"
        for sense_list in (TITLES, FOREIGN_TITLES)
        for entry in sense_list.entries
        if (form := _title_case(entry.term))
    ]
    existing = [form for item in TITLE_CASE_EXISTING if (form := _title_case(item.headword))]
    print(f"Title-case spelling variants ({len(titled) + len(existing)}):")
    print(f"  new senses: {', '.join(titled)}")
    print(f"  existing: {', '.join(existing)}")
    print()


def _tagged_lemma(session: Session, headword: str, tag: str) -> Optional[Lemma]:
    """The one noun sense of ``headword`` carrying ``tag``, or None if not exactly one."""
    candidates = (
        session.query(Lemma).filter(Lemma.lemma_text == headword, Lemma.pos_type == "noun").all()
    )
    tagged = [lemma for lemma in candidates if tag in json.loads(lemma.tags or "[]")]
    return tagged[0] if len(tagged) == 1 else None


def _lemma_by_guid(session: Session, guid: str, headword: str) -> Lemma:
    lemma = session.query(Lemma).filter(Lemma.guid == guid).one_or_none()
    if lemma is None or lemma.lemma_text != headword:
        found = lemma.lemma_text if lemma is not None else "missing"
        raise RuntimeError(f"{guid} is {found!r}, not {headword!r}")
    return lemma


def _add_base_variant(session: Session, lemma: Lemma, form: str, kind: str) -> None:
    add_variant_form(
        session,
        lemma,
        form,
        "en",
        form,
        "noun/en_singular",
        variant_kind=kind,
        is_base_form=True,
        source=SOURCE,
    )
    print(f"  {lemma.guid} {lemma.lemma_text}: {form} [{kind}]")


def add_former_names(session: Session) -> List[str]:
    """Record each former city name as an equivalent variant; returns misses."""
    missing: List[str] = []
    for former in FORMER_NAMES:
        if former.guid:
            city: Optional[Lemma] = _lemma_by_guid(session, former.guid, former.headword)
        else:
            city = _tagged_lemma(session, former.headword, CITY_TAG)
        if city is None:
            missing.append(f"{former.headword} (for {former.former})")
            continue
        _add_base_variant(session, city, former.former, VARIANT_KIND_EQUIVALENT)
    return missing


def add_title_case_variants(session: Session) -> List[str]:
    """Give every title sense its capitalized spelling; returns the ones not found."""
    missing: List[str] = []
    for sense_list in (TITLES, FOREIGN_TITLES):
        for entry in sense_list.entries:
            form = _title_case(entry.term)
            if form is None:
                continue
            title_lemma = _tagged_lemma(session, entry.term, TITLE_TAG)
            if title_lemma is None:
                missing.append(entry.term)
                continue
            _add_base_variant(session, title_lemma, form, VARIANT_KIND_SPELLING)
    for item in TITLE_CASE_EXISTING:
        form = _title_case(item.headword)
        if form is not None:
            lemma = _lemma_by_guid(session, item.guid, item.headword)
            _add_base_variant(session, lemma, form, VARIANT_KIND_SPELLING)
    return missing


def name_levels(session: Session) -> None:
    """Name each new level that has words; the drug levels get their flag regardless."""
    for level, spec in LEVELS.items():
        existing = get_curriculum_level(session, level)
        if existing is not None and (existing.name or "").strip():
            print(f"  {level}: keeps its name {existing.name!r}")
            flags = existing.get_content_flags()
            missing_flags = [flag for flag in spec.content_flags if flag not in flags]
            if missing_flags:
                patch_curriculum_level(
                    session, level, source=SOURCE, content_flags=[*flags, *missing_flags]
                )
                print(f"  {level}: flagged {missing_flags}")
            continue
        word_count = session.query(Lemma).filter(Lemma.difficulty_level == level).count()
        if not word_count:
            print(f"  {level}: no words, left unnamed")
            continue
        set_curriculum_level(
            session,
            level,
            spec.name,
            cefr=spec.cefr,
            source=SOURCE,
            themes=list(spec.themes),
            content_flags=list(spec.content_flags),
        )
        print(f"  {level}: named {spec.name!r}")


def finish(config: DataSourceConfig) -> int:
    """The direct database steps, committed together.  Returns an exit status."""
    session = create_session(config)
    try:
        print("Naming levels:")
        name_levels(session)
        print("Adding former city names:")
        missing = add_former_names(session)
        print("Adding title-case variants:")
        missing.extend(add_title_case_variants(session))
        session.commit()
    finally:
        session.close()
    if missing:
        print(f"Not found by tag ({len(missing)}); re-run after they import:", file=sys.stderr)
        for headword in missing:
            print(f"  {headword}", file=sys.stderr)
        return 1
    return 0


def main() -> int:
    print_extra_plan()
    status = run_sense_import(SENSE_LISTS, __doc__ or "", moves=MOVES)
    if "--execute" in sys.argv[1:]:
        status = max(status, finish(DataSourceConfig()))
    return status


if __name__ == "__main__":
    raise SystemExit(main())

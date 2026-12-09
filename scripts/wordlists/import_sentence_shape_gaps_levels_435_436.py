#!/usr/bin/env python3
"""Import the verbs stored only as nouns (435) and the nouns stored only as verbs (436).

Found by ``src/reports/sentence_shape.py`` (2026-12-09), which tags each word of
the database's English sentences with the parts of speech Greenland can give
it and flags sentences with no finite verb or no subject.  Of 31293 sentences,
299 had no verb and 252 no subject, nearly all because one word lacks a part
of speech it plainly has in the sentence:

* "The museum *displays* a locomotive" -- display is only a noun, and
  "damaged", "packed", "shocked" are only adjectives.  Those verbs go to 435.
* "The *study* examined the data" -- study is only a verb, so the sentence has
  no subject.  Those nouns go to 436.  award, devotee and tint have no lemma
  at all and are imported here too.

Each list is in order of flagged sentences (the number in the comment, with
the forms that were seen).  The candidates were picked by hand from the
report's suspects:

* Dropped as report noise: words a sentence happened to place next to the
  missing verb (oxygen, museum, various), nationality and era adjectives
  (Flemish, colonial, nineteenth-century), and -ed adjectives on the noun side
  (closed, adapted).  "structured information" was a false lead -- "stores"
  is the verb there.
* Left out on purpose: oil, water, cream, step and suit can be verbs but are
  not needed now.
* trail is kept by hand.  "The tail feathers trail behind it" is close to a
  garden path; the report names "feathers" instead, so trail shows 0.

Verbs whose lemma is missing altogether ("displayed", "landed", "tested" with
no verb of any kind -- the report's ``verb_not_in_db`` group) are left for a
later pass.

435 and 436 are new stand-alone levels in the 400s staging range, verbs one
below their nouns as in the past-verb import (415/416 ...).  Each word is
added with its part of speech, so the existing noun "store" does not stop the
verb "store".  After the verb import, link the inflections without an LLM:

    GREENLAND_DISABLE_LLM=1 PYTHONPATH=src python src/agents/vilkas.py \\
        --task en-verb-conjugations --populate

Running without ``--execute`` only prints the plan and makes no HTTP requests.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.wordlists.wordlist_import_helper import run_import

VERB_LEVEL = 435
NOUN_LEVEL = 436

VERBS = (
    "display",  # displays, display (36)
    "store",  # stored, stores, store (32)
    "damage",  # damaged (9)
    "pack",  # packed (9)
    "supply",  # supplies, supply (8)
    "house",  # houses (6)
    "bound",  # bounded (6)
    "shock",  # shocked (6)
    "bear",  # bears (5)
    "process",  # processes (5)
    "dress",  # dressed (5)
    "shade",  # shaded (5)
    "date",  # dates (4)
    "flow",  # flows, flow (4)
    "sound",  # sounds, sound (4)
    "value",  # values, value (4)
    "wind",  # winds, wound (4)
    "host",  # hosts (3)
    "shift",  # shifts (3)
    "stretch",  # stretches (3)
    "track",  # tracks (3)
    "power",  # powers, power, powered (3)
    "line",  # lines, line (3)
    "shut",  # shut (3)
    "frustrate",  # frustrated (3)
    "influence",  # influenced (3)
    "weaken",  # weakened (3)
    "bid",  # bid (2)
    "dive",  # dives (2)
    "balance",  # balances, balanced (2)
    "bite",  # bit, bite (2)
    "honor",  # honor, honors (2)
    "trace",  # trace, traces (2)
    "upset",  # upset (2)
    "delight",  # delighted (2)
    "account",  # accounts (1)
    "advocate",  # advocates (1)
    "aid",  # aids (1)
    "burst",  # burst (1)
    "comb",  # comb (1)
    "curve",  # curves (1)
    "frame",  # frames (1)
    "guarantee",  # guarantees (1)
    "matter",  # matters (1)
    "model",  # models (1)
    "project",  # projects (1)
    "pump",  # pumps (1)
    "range",  # ranges (1)
    "rent",  # rent (1)
    "ship",  # ships (1)
    "slope",  # slopes (1)
    "target",  # targets (1)
    "test",  # tests (1)
    "transfer",  # transfers (1)
    "trick",  # tricks (1)
    "waste",  # wastes (1)
    "cup",  # cups (1)
    "forge",  # forged (1)
    "aggravate",  # aggravated (1)
    "amaze",  # amazed (1)
    "astonish",  # astonished (1)
    "brown",  # browned (1)
    "confuse",  # confused (1)
    "embarrass",  # embarrassed (1)
    "irritate",  # irritated (1)
    "salt",  # salted (1)
    "stuff",  # stuffed (1)
    "re-elect",  # re-elected (1)
    "trail",  # kept by hand; see the docstring
)

NOUNS = (
    "study",  # study, studies (55)
    "design",  # (22)
    "scan",  # (22)
    "work",  # (17)
    "issue",  # (13)
    "award",  # no lemma at all (11)
    "function",  # function, functions (7)
    "suspect",  # (5)
    "brand",  # (4)
    "play",  # (4)
    "lighting",  # (3)
    "recording",  # (3)
    "ruling",  # (3)
    "archive",  # (2)
    "drink",  # (2)
    "look",  # (2)
    "repair",  # (2)
    "reply",  # (2)
    "reserve",  # (2)
    "serve",  # (2)
    "visit",  # (2)
    "win",  # (2)
    "challenge",  # challenge, challenges (2)
    "concern",  # concern, concerns (2)
    "fold",  # fold, folded (2)
    "bleeding",  # (1)
    "broadcast",  # (1)
    "climb",  # (1)
    "cut",  # (1)
    "defeat",  # (1)
    "devotee",  # devotees; no lemma at all (1)
    "ending",  # (1)
    "fight",  # (1)
    "funding",  # (1)
    "glance",  # (1)
    "help",  # (1)
    "increase",  # (1)
    "mail",  # (1)
    "measure",  # (1)
    "need",  # (1)
    "notice",  # (1)
    "pass",  # (1)
    "ruin",  # ruins (1)
    "share",  # (1)
    "shout",  # (1)
    "spending",  # (1)
    "spill",  # (1)
    "start",  # (1)
    "talk",  # talks (1)
    "tint",  # no lemma at all (1)
    "understanding",  # (1)
)


def main() -> int:
    status = run_import(VERBS, VERB_LEVEL, __doc__ or "", pos_type="verb")
    if status:
        return status
    return run_import(NOUNS, NOUN_LEVEL, __doc__ or "", pos_type="noun")


if __name__ == "__main__":
    raise SystemExit(main())

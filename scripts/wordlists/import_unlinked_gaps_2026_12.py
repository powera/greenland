#!/usr/bin/env python3
"""Add the dictionary gaps among the top unlinked English tokens (Dec 2026).

The source is the first 300 rows of ``/word-tokens/unlinked`` (en, function
words filtered) on 2026-12-14, ranks 388-5407, which were sorted by hand into:

* Capitalized spellings of words already linked in lower case (Union, Church,
  Middle, Royal) -- 131 rows.  Left alone on purpose: they are title and
  proper-noun uses, and an unlinked "Middle" is the correct outcome.
* Names, abbreviations and fragments (America, Lincoln, BC, UK, San, Indo) --
  60 rows.  Not added here.  Roman and Soviet may later be added as historical
  polities, and Mediterranean and Ottoman are skipped for now.
* Inflections whose base word is held only in another part of speech: the
  noun "attempt" but no verb, so "attempted" has nowhere to link.  The second
  list below adds the missing part of speech.
* Real missing words -- the first list below.  "symbolic" and "media" are
  polysemous, abstract concepts, which is where the dictionary is weakest.

Not handled here:

* founded / testing / struck.  Their verbs exist; the forms are an English
  form-generation gap, not a missing lemma.
* distant / pole / lord.  The lemma exists but its own token is unlinked, so
  this is a form-to-token linking miss.

Levels are provisional, placed beside a related lemma already in the
database (dollar with cent at 176, politics with government at 299, the verb
"head" with the verb "lead" at 145).  Each part-of-speech gap goes in with
``pos_type``, so the stored sense of the other part of speech does not stop
the add.

Running without ``--execute`` only prints the plan and makes no HTTP requests.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Sequence

import requests

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from api import BarsukasAPIError
from scripts.wordlists.wordlist_import_helper import (
    execute_assignments,
    parse_args,
    pending_queue_words,
)

# (word, level): headwords with no lemma, form or variant.
MISSING_WORDS: Sequence[tuple[str, int]] = (
    ("dollar", 176),  # Money, Payments and Agreements (cent)
    ("regardless", 227),  # Linking, Time and Degree Adverbs (whereas)
    ("whereby", 227),
    ("cognitive", 265),  # beside memory
    ("politics", 299),  # beside government, politician
    ("specialized", 310),  # beside expert
    ("oriented", 310),
    ("mutual", 312),  # Relationships and Social Interaction
    ("dedicated", 359),  # beside loyal
    ("media", 400),  # beside newspaper (communication)
    ("symbolic", 460),  # beside symbol
    ("midst", 1301),  # beside amid
)

# pos_type -> (word, level): a part of speech missing beside a stored one.
MISSING_POS: dict[str, Sequence[tuple[str, int]]] = {
    "verb": (
        ("head", 145),  # noun only (body part); verb beside "lead"
        ("decline", 151),  # noun only; verb beside "refuse"
        ("award", 223),  # noun only; verb beside "prize"
        ("attempt", 319),  # noun only; verb beside "try"
    ),
    "noun": (
        ("kind", 221),  # adjective only; noun beside "type"
        ("male", 318),  # adjective only; noun beside "female"
    ),
}


def print_assignments(title: str, assignments: Sequence[tuple[str, int]]) -> None:
    print(title)
    for word, level in assignments:
        print(f"  {level:5}  {word}")
    print()


def main() -> int:
    args = parse_args(__doc__ or "")
    print_assignments("Missing words:", MISSING_WORDS)
    for pos_type, assignments in MISSING_POS.items():
        print_assignments(f"Missing {pos_type} senses:", assignments)
    if not args.execute:
        print("No API calls made. Re-run with --execute only after approval.")
        return 0

    print(f"LIVE MODE: Barsukas will use {args.model!r} for paid calls.")
    try:
        queued = pending_queue_words()
        execute_assignments(MISSING_WORDS, args.model, args.limit, queued=queued)
        for pos_type, assignments in MISSING_POS.items():
            execute_assignments(
                assignments, args.model, args.limit, queued=queued, pos_type=pos_type
            )
    except (BarsukasAPIError, RuntimeError, requests.exceptions.RequestException) as error:
        print(f"Import stopped: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

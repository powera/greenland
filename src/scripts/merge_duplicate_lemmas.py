#!/usr/bin/env python3
"""Merge duplicate lemmas listed in a reviewed TSV.

Each row keeps one lemma and folds another into it.  Without ``--execute`` the
script only prints each pair side by side, with what the merge would do, so the
list can be reviewed:

    GREENLAND_TEST_MODE=1 PYTHONPATH=src python src/scripts/merge_duplicate_lemmas.py PAIRS.tsv

    # Back up once, then merge the rows marked ``yes``, through a running Barsukas
    GREENLAND_DISABLE_LLM=1 PYTHONPATH=src python src/scripts/merge_duplicate_lemmas.py \\
        PAIRS.tsv --execute

Columns: apply, keep_guid, remove_guid, and english / note for the reader.

The merge is the Barsukas API's (``merge-synonym``): the removed lemma's GUID is
tombstoned, its sentences and audio move to the kept one, and its translations
become synonyms where they differ.  It refuses a pair with fewer than three
translations in common.  The kept lemma keeps its own definition and level, so
choose the direction accordingly.

``--execute`` refuses to start unless the server uses the database this script
reads and backs up; otherwise the backup could not undo the merges.
"""

import argparse
import csv
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence
from urllib.parse import urlsplit

if str(Path(__file__).parent.parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).parent.parent))

import requests
from sqlalchemy.orm import Session

from storage.backend import DataSourceConfig, create_session
from storage.backup import create_backup, database_path
from storage.crud.lemma import get_lemma_by_guid
from storage.models.schema import Lemma
from storage.translation_helpers import get_all_translations

DEFAULT_URL = "http://localhost:5555"
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
MIN_MATCHING_TRANSLATIONS = 3
REQUIRED_COLUMNS = {"apply", "keep_guid", "remove_guid"}


def read_pairs(path: Path) -> List[Dict[str, str]]:
    with path.open(encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle, delimiter="\t")
        missing = REQUIRED_COLUMNS - set(reader.fieldnames or ())
        if missing:
            raise ValueError(f"{path} lacks columns: {', '.join(sorted(missing))}")
        return [{key: (value or "").strip() for key, value in row.items() if key} for row in reader]


def is_approved(row: Dict[str, str]) -> bool:
    return row["apply"].lower() == "yes"


def find_problem(session: Session, keep: Optional[Lemma], remove: Optional[Lemma]) -> Optional[str]:
    """Why the merge would be refused, or None."""
    if keep is None or remove is None:
        return "lemma not found (already merged?)"
    if keep.id == remove.id:
        return "both sides are the same lemma"
    if keep.pos_type != remove.pos_type:
        return f"different parts of speech: {keep.pos_type}, {remove.pos_type}"
    matching = len(matching_languages(session, keep, remove))
    if matching < MIN_MATCHING_TRANSLATIONS:
        return f"only {matching} translations in common"
    return None


def matching_languages(session: Session, keep: Lemma, remove: Lemma) -> List[str]:
    kept, removed = get_all_translations(session, keep), get_all_translations(session, remove)
    return [
        code
        for code, text in kept.items()
        if text and text.casefold() == (removed.get(code) or "").casefold()
    ]


def describe(session: Session, row: Dict[str, str]) -> None:
    """Print one pair for a reviewer."""
    keep = get_lemma_by_guid(session, row["keep_guid"])
    remove = get_lemma_by_guid(session, row["remove_guid"])
    print(f"\n[{'yes' if is_approved(row) else '   '}] {row.get('note', '')}".rstrip())
    for label, lemma in (("keep  ", keep), ("remove", remove)):
        if lemma is not None:
            print(
                f"  {label} {lemma.guid} L{lemma.difficulty_level} {lemma.lemma_text}: "
                f"{lemma.definition_text}"
            )
    problem = find_problem(session, keep, remove)
    if problem:
        print(f"  CANNOT MERGE: {problem}")
    if keep is None or remove is None:
        return
    matching = matching_languages(session, keep, remove)
    print(f"  same word in: {', '.join(matching) or 'no language'}")
    kept = get_all_translations(session, keep)
    synonyms = [
        f"{code} {text} (beside {kept.get(code) or 'nothing'})"
        for code, text in get_all_translations(session, remove).items()
        if text and code != "en" and code not in matching
    ]
    if synonyms:
        print(f"  new synonyms: {'; '.join(synonyms)}")


def find_server_problem(base_url: str, database: Path) -> Optional[str]:
    """Why a backup of *database* would not cover the server's merges, or None."""
    if urlsplit(base_url).hostname not in LOCAL_HOSTS:
        return f"{base_url} is not on this machine, so its database cannot be backed up here"
    try:
        response = requests.get(f"{base_url}/settings/backend/info", timeout=10)
        response.raise_for_status()
        served = response.json().get("sqlite_path")
    except (requests.RequestException, ValueError) as error:
        return f"cannot tell which database {base_url} uses: {error}"
    if not served:
        return f"{base_url} does not use a SQLite database"
    # A relative path depends on the server's working directory, which is unknown.
    if not Path(served).is_absolute() or Path(served).resolve() != database:
        return f"{base_url} uses {served}, but the backup would be of {database}"
    return None


def merge(base_url: str, row: Dict[str, str]) -> bool:
    response = requests.post(
        f"{base_url}/api/v1/lemma/{row['keep_guid']}/merge-synonym/{row['remove_guid']}",
        json={"changed_by": "merge_duplicate_lemmas", "notes": row.get("note") or "Duplicate"},
        timeout=60,
    )
    if response.ok:
        print(f"merged {row['remove_guid']} into {row['keep_guid']}")
        return True
    print(f"NOT merged {row['remove_guid']}: {response.status_code} {response.text[:200]}")
    return False


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("tsv", type=Path, help="Pairs to merge")
    parser.add_argument("--execute", action="store_true", help="Merge the rows marked yes")
    parser.add_argument("--url", default=DEFAULT_URL, help="Barsukas server (default: %(default)s)")
    args = parser.parse_args(argv)

    rows = read_pairs(args.tsv)
    approved = [row for row in rows if is_approved(row)]
    if not args.execute:
        session = create_session(DataSourceConfig())
        try:
            for row in rows:
                describe(session, row)
        finally:
            session.rollback()
            session.close()
        print(f"\n{len(rows)} pairs, {len(approved)} marked yes. Nothing was changed.")
        return 0
    if not approved:
        print("No row is marked yes.")
        return 0
    config = DataSourceConfig()
    base_url = args.url.rstrip("/")
    problem = find_server_problem(base_url, database_path(config))
    if problem:
        print(f"Nothing was changed: {problem}")
        return 1
    print("Backup:", create_backup(config, "merge-duplicates"))
    merged = sum([merge(base_url, row) for row in approved])
    print(f"{merged} of {len(approved)} merged.")
    return 0 if merged == len(approved) else 1


if __name__ == "__main__":
    sys.exit(main())

"""Preview or apply the reviewed curriculum moves by GUID."""

import argparse
import csv
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from reports.curriculum_bands import PlannedMove, apply_moves
from storage.backend import BackendType, DataSourceConfig, create_session
from storage.backup import create_backup
from storage.crud.curriculum_level import get_curriculum_level
from storage.models.schema import Lemma

DEFAULT_MANIFEST = ROOT / "wordlist_expansion/release_review_20261117/overcrowded_level_moves.tsv"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--db-path")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    config = DataSourceConfig(backend_type=BackendType.SQLITE, sqlite_path=args.db_path)

    with args.manifest.open(newline="", encoding="utf-8") as manifest:
        rows = list(csv.DictReader(manifest, delimiter="\t"))

    with create_session(config) as session:
        moves: list[PlannedMove] = []
        destinations: set[int] = set()
        seen: set[str] = set()
        already_applied = 0
        for row in rows:
            guid = row["guid"]
            old_level, new_level = int(row["old_level"]), int(row["new_level"])
            if guid in seen or old_level == new_level:
                raise ValueError(f"Duplicate or no-op move: {guid}")
            seen.add(guid)
            destinations.add(new_level)
            lemma = session.query(Lemma).filter_by(guid=guid).one_or_none()
            if (
                lemma is None
                or lemma.lemma_text != row["word"]
                or lemma.definition_text != row["definition"]
            ):
                raise ValueError(f"Missing or changed sense: {guid}")
            if lemma.difficulty_level == new_level:
                already_applied += 1
                continue
            if lemma.difficulty_level != old_level:
                raise ValueError(f"Unexpected current level for {guid}: {lemma.difficulty_level}")
            moves.append(
                PlannedMove(lemma.id, guid, old_level, new_level, "Reviewed curriculum split")
            )
        for destination in destinations:
            if get_curriculum_level(session, destination) is None:
                raise ValueError(f"Unknown destination: {destination}")

        counts = Counter((move.old_level, move.new_level) for move in moves)
        for (original, target), count in sorted(counts.items()):
            print(f"{original} -> {target}: {count}")
        print(f"{len(moves)} planned, {already_applied} already at destination")
        if args.apply and moves:
            print("Minor backup:", create_backup(config, "move-split-senses", tier="minor"))
            apply_moves(session, moves, source="curriculum_split")
            session.commit()
            print(f"Applied {len(moves)} moves")


if __name__ == "__main__":
    main()

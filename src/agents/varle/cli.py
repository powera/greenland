"""Varle CLI: report derivational-family coverage, or scan senses for it.

Two commands:

* ``coverage`` (default) -- read-only, no model.  How many senses are scanned
  or in a family, and for the commonest unscanned senses, what the suffix
  rules find: existing senses to link and corpus words with no lemma.
* ``populate`` -- scan unscanned senses, commonest first.  By default each
  sense runs locally through ``do_scan_derivations``, ``--throttle`` seconds
  apart; ``--use-workqueue`` enqueues ``words.derivations`` tasks for the
  Barsukas worker instead, and ``--batch`` sends OpenAI batches.
  ``--dry-run`` shows the plan (and, locally, the first request) and stops.

The work itself is :mod:`words.derivations.scan`, run as
``workqueue.handlers.words.derivations.VARLE_JOB``.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Sequence

from sqlalchemy.orm import Session

from agents.common.batch_run import add_batch_args, check_batch_args, run_batch_populate
from agents.common.common_args import (
    add_backend_args,
    add_level_args,
    add_llm_args,
    add_pos_type_args,
    get_data_source_config,
)
from storage.backend import create_session
from storage.backend.config import BackendType
from storage.crud.operation_log import get_derivation_scanned_lemma_ids
from storage.models.lemma_relation import (
    RELATION_TYPE_DERIVATIONAL,
    LemmaRelationGroup,
    LemmaRelationMember,
)
from storage.models.schema import Lemma
from words.derivations.scan import build_family_call, find_candidates, is_scannable
from words.lemma_selection import get_lemmas_for_agent
from workqueue.handlers.words.derivations import (
    DEFAULT_MIN_CONFIDENCE,
    VARLE_JOB,
    derivation_state,
    do_scan_derivations,
)
from workqueue.task_queue import EnqueueSummary, TaskRequest, TaskType, enqueue_tasks

DEFAULT_COVERAGE_ROWS = 25


def get_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Varle - derivational word families per lemma sense",
        allow_abbrev=False,
    )
    parser.add_argument("command", nargs="?", choices=("coverage", "populate"), default="coverage")
    parser.add_argument("--guid", help="Select one lemma sense by GUID")
    parser.add_argument(
        "--limit",
        type=int,
        help=(
            "populate: senses to scan; coverage: unscanned senses to detail "
            f"(default {DEFAULT_COVERAGE_ROWS})"
        ),
    )
    add_level_args(parser)
    add_pos_type_args(parser)
    add_backend_args(parser)
    parser.add_argument("--db-path", help="SQLite database override")
    add_llm_args(parser)
    parser.add_argument(
        "--min-confidence",
        type=float,
        default=DEFAULT_MIN_CONFIDENCE,
        help="Links and new words below this confidence are recorded, not applied",
    )
    parser.add_argument(
        "--max-new-rank",
        type=int,
        help="Stage missing relatives only up to this corpus rank (default: no limit)",
    )
    parser.add_argument(
        "--rescan", action="store_true", help="Include senses that already have a scan record"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="populate: show the plan and the first request; never call a model or write",
    )
    parser.add_argument("--yes", "-y", action="store_true", help="Confirm batch submission")
    parser.add_argument("--debug", action="store_true")
    parser.add_argument(
        "--use-workqueue",
        action="store_true",
        help="populate: enqueue words.derivations tasks for the barsukas worker",
    )
    add_batch_args(parser)
    return parser


def enqueue_derivation_work(
    session: Session,
    lemmas: Sequence[Lemma],
    min_confidence: float = DEFAULT_MIN_CONFIDENCE,
    max_new_rank: int | None = None,
    rescan: bool = False,
    dry_run: bool = False,
) -> EnqueueSummary:
    """Enqueue one ``words.derivations`` task per lemma sense."""
    requests = [
        TaskRequest(
            task_type=TaskType.WORDS_DERIVATIONS,
            target_type="lemma",
            target_id=lemma.id,
            payload={
                "schema_version": 1,
                "lemma_id": lemma.id,
                "min_confidence": min_confidence,
                "max_new_rank": max_new_rank,
                "rescan": rescan,
                "source_component": "agents.varle",
            },
            dedup_key=f"{TaskType.WORDS_DERIVATIONS}:{lemma.id}",
        )
        for lemma in lemmas
    ]
    return enqueue_tasks(session, requests, dry_run=dry_run)


def select_senses(session: Session, args: argparse.Namespace, scanned: set[int]) -> List[Lemma]:
    """Scannable senses matching the filters, commonest first; unscanned unless --rescan."""
    selection_args = argparse.Namespace(**{**vars(args), "limit": None})
    lemmas = [
        lemma
        for lemma in get_lemmas_for_agent(session, selection_args)
        if is_scannable(lemma) and (args.rescan or lemma.id not in scanned)
    ]
    lemmas.sort(
        key=lambda lemma: (lemma.frequency_rank is None, lemma.frequency_rank or 0, lemma.id)
    )
    return lemmas


def _grouped_lemma_ids(session: Session) -> set[int]:
    rows = (
        session.query(LemmaRelationMember.lemma_id)
        .join(LemmaRelationGroup, LemmaRelationMember.group_id == LemmaRelationGroup.id)
        .filter(LemmaRelationGroup.relation_type == RELATION_TYPE_DERIVATIONAL)
        .all()
    )
    return {int(row[0]) for row in rows}


def run_coverage(session: Session, args: argparse.Namespace) -> None:
    """Print family coverage and the rule candidates of the commonest unscanned senses."""
    scanned = get_derivation_scanned_lemma_ids(session)
    selection_args = argparse.Namespace(**{**vars(args), "limit": None})
    scannable = [
        lemma for lemma in get_lemmas_for_agent(session, selection_args) if is_scannable(lemma)
    ]
    grouped = _grouped_lemma_ids(session)
    scannable_ids = {lemma.id for lemma in scannable}
    print(f"Scannable senses: {len(scannable)}")
    print(f"  scanned:            {len(scannable_ids & scanned)}")
    print(f"  in a family group:  {len(scannable_ids & grouped)}")
    print(f"  unscanned:          {len(scannable_ids - scanned)}")

    unscanned = select_senses(
        session, argparse.Namespace(**{**vars(args), "rescan": False}), scanned
    )
    rows = args.limit if args.limit is not None else DEFAULT_COVERAGE_ROWS
    if not unscanned or rows == 0:
        return
    print(f"\nCommonest unscanned senses ({min(rows, len(unscanned))} of {len(unscanned)}):")
    for lemma in unscanned[:rows]:
        candidates = find_candidates(session, lemma)
        to_link = [
            f"{sense.text}/{sense.pos_type}"
            for sense in candidates.existing
            if not sense.already_linked
        ]
        missing = [f"{word.text}({word.frequency_rank})" for word in candidates.missing]
        print(
            f"  {lemma.lemma_text} ({lemma.pos_type}, rank {lemma.frequency_rank}, "
            f"level {lemma.difficulty_level}) {lemma.guid}"
        )
        print(f"      link?    {', '.join(to_link) or '-'}")
        print(f"      missing? {', '.join(missing) or '-'}")


def run_populate(session: Session, config: Any, args: argparse.Namespace) -> int:
    """Scan the selected senses; returns the exit status."""
    from clients.unified_client import UnifiedLLMClient

    scanned = get_derivation_scanned_lemma_ids(session)
    lemmas = select_senses(session, args, scanned)
    if args.limit is not None:
        lemmas = lemmas[: args.limit]
    print(f"Senses to scan: {len(lemmas)} (model {args.model})")
    if not lemmas:
        return 0

    if args.use_workqueue:
        summary = enqueue_derivation_work(
            session,
            lemmas,
            args.min_confidence,
            args.max_new_rank,
            args.rescan,
            dry_run=args.dry_run,
        )
        print(f"Enqueued: {summary['enqueued']}")
        print(f"Skipped (already queued): {summary['skipped']}")
        if summary["dry_run"]:
            print("DRY RUN - no work items were enqueued")
        return 0

    if args.dry_run and not args.batch:
        first = lemmas[0]
        call = build_family_call(first, find_candidates(session, first))
        print(f"\nFirst request ({first.lemma_text}, {first.pos_type}, {first.guid}):\n")
        print(call.context)
        print("-" * 80)
        print(call.prompt)
        print("\nDRY RUN - no model call, nothing written")
        return 0

    if args.batch:
        states: List[Dict[str, Any]] = [
            derivation_state(lemma.id, args.min_confidence, args.max_new_rank, args.rescan)
            for lemma in lemmas
        ]
        run_batch_populate(VARLE_JOB, states, args, session, "VARLE - DERIVATIONAL FAMILIES")
        return 0

    client = UnifiedLLMClient.from_config(config)
    failed = 0
    for index, lemma in enumerate(lemmas):
        if index and args.throttle > 0:
            time.sleep(args.throttle)
        label = f"{lemma.lemma_text} ({lemma.pos_type}) {lemma.guid}"
        try:
            result = do_scan_derivations(
                session,
                lemma.id,
                min_confidence=args.min_confidence,
                max_new_rank=args.max_new_rank,
                rescan=args.rescan,
                model=args.model,
                client=client,
            )
        except RuntimeError as exc:
            print(f"{label}: failed: {exc}")
            failed += 1
            continue
        print(f"{label}: {result}")
    return 1 if failed else 0


def main() -> int:
    """Run Varle; returns the process exit status (1 if any inline scan failed)."""
    parser = get_argument_parser()
    args = parser.parse_args()
    if args.limit is not None and args.limit < 0:
        parser.error("--limit must not be negative")
    if not 0 <= args.min_confidence <= 1:
        parser.error("--min-confidence must be between 0 and 1")
    if args.throttle < 0:
        parser.error("--throttle must not be negative")
    args.populate = args.command == "populate"
    if args.use_workqueue and not args.populate:
        parser.error("--use-workqueue only applies to populate")
    check_batch_args(parser, args)
    config = get_data_source_config(args)
    if config.backend_type == BackendType.JSONL:
        parser.error("Varle requires a SQLite or PostgreSQL database")
    if config.backend_type == BackendType.SQLITE and not Path(str(config.sqlite_path)).is_file():
        parser.error("SQLite database does not exist")
    logging.basicConfig(level=logging.DEBUG if args.debug else logging.INFO)

    readonly = args.command == "coverage" or args.dry_run
    session = create_session(config, readonly=readonly)
    try:
        if args.command == "coverage":
            run_coverage(session, args)
            return 0
        return run_populate(session, config, args)
    finally:
        session.close()


if __name__ == "__main__":
    sys.exit(main())

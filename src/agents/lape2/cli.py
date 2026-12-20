"""Coverage, exact request previews, and population without task presets.

``populate`` asks each actionable lemma's missing facts in one request.  By
default each lemma runs locally through ``do_populate_grammar_facts``,
``--throttle`` seconds apart; ``--use-workqueue`` enqueues
``words.grammar_facts`` tasks for the Barsukas worker instead, and ``--batch``
sends OpenAI batches.  All three run ``LAPE2_JOB``.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any, Sequence

from sqlalchemy.orm import Session

from agents.common.batch_run import check_batch_args, run_batch_populate
from agents.common.common_args import (
    add_backend_args,
    add_level_args,
    add_pos_type_args,
    get_data_source_config,
)
from agents.lape2.catalog import CATALOG, supported_languages
from agents.lape2.planner import RequestPlan, plan_request
from agents.lape2.query import build_query
from clients.unified_client import UnifiedLLMClient
from clients.lib import to_openai_schema
from constants import DEFAULT_MODEL
from storage.backend import create_session
from storage.backend.config import BackendType
from words.lemma_selection import get_lemmas_for_agent
from workqueue.handlers.words.lape2 import (
    LAPE2_JOB,
    do_populate_grammar_facts,
    grammar_facts_state,
)
from workqueue.llm_batch import DEFAULT_ITEMS_PER_BATCH
from workqueue.task_queue import EnqueueSummary, TaskRequest, TaskType, enqueue_tasks


def get_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Lape2 — one request per sense for its missing grammar across languages",
        allow_abbrev=False,
    )
    parser.add_argument(
        "command", nargs="?", choices=("coverage", "preview", "populate"), default="coverage"
    )
    parser.add_argument(
        "--languages",
        nargs="+",
        choices=supported_languages(),
        help="Default: all supported languages with existing translations",
    )
    parser.add_argument(
        "--facts",
        nargs="+",
        choices=sorted(CATALOG),
        help="Default: all applicable facts; missing prerequisites are included",
    )
    parser.add_argument("--guid", help="Select one lemma sense by GUID")
    parser.add_argument(
        "--limit",
        type=int,
        help="Limit actionable lemmas, after finding missing facts (preview defaults to 1)",
    )
    add_level_args(parser)
    add_pos_type_args(parser)
    add_backend_args(parser)
    parser.add_argument("--db-path", help="SQLite database override")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument(
        "--throttle",
        type=float,
        default=1.0,
        help="Seconds between LLM calls for a local populate (default: 1.0)",
    )
    parser.add_argument("--min-confidence", type=float, default=0.7)
    parser.add_argument(
        "--retry-uncertain", action="store_true", help="Include previously low-confidence questions"
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="Plan only; never call a model or write"
    )
    parser.add_argument("--yes", "-y", action="store_true", help="Confirm batch submission")
    parser.add_argument("--debug", action="store_true")
    parser.add_argument(
        "--use-workqueue",
        action="store_true",
        help="With populate: enqueue words.grammar_facts tasks for the barsukas worker",
    )
    parser.add_argument(
        "--batch",
        action="store_true",
        help="With populate: submit bundled requests as OpenAI batches",
    )
    parser.add_argument(
        "--items-per-batch",
        type=int,
        default=DEFAULT_ITEMS_PER_BATCH,
        help="Requests per OpenAI batch",
    )
    return parser


def enqueue_grammar_fact_work(
    session: Session,
    states: Sequence[dict[str, Any]],
    dry_run: bool = False,
) -> EnqueueSummary:
    """Enqueue one ``words.grammar_facts`` task per lemma state."""
    requests = [
        TaskRequest(
            task_type=TaskType.WORDS_GRAMMAR_FACTS,
            target_type="lemma",
            target_id=state["lemma_id"],
            payload={
                "schema_version": 1,
                **state,
                "source_component": "agents.lape2",
            },
            # One task per lemma, like LAPE2_JOB's item key: overlapping
            # language/fact filters must not spend twice on the same questions.
            dedup_key=f"{TaskType.WORDS_GRAMMAR_FACTS}:{state['lemma_id']}",
        )
        for state in states
    ]
    return enqueue_tasks(session, requests, dry_run=dry_run)


def select_plans(session: Session, args: argparse.Namespace) -> list[RequestPlan]:
    """Apply the limit to actionable lemmas, rather than the initial candidate pool."""
    selection_args = argparse.Namespace(**{**vars(args), "limit": None})
    languages = args.languages or supported_languages()
    limit = args.limit if args.limit is not None else (1 if args.command == "preview" else None)
    plans: list[RequestPlan] = []
    for lemma in get_lemmas_for_agent(session, selection_args):
        plan = plan_request(
            session, lemma, languages, facts=args.facts, retry_uncertain=args.retry_uncertain
        )
        if not plan.questions and not plan.uncertain and not plan.copies:
            continue
        plans.append(plan)
        if limit is not None and sum(is_actionable(item) for item in plans) >= limit:
            break
    return plans


def is_actionable(plan: RequestPlan) -> bool:
    """A plan with a question to ask or a main-variety value to copy."""
    return bool(plan.questions or plan.copies)


def main() -> int:
    """Run Lape2; returns the process exit status (1 if any inline item failed)."""
    parser = get_argument_parser()
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive")
    if not math.isfinite(args.min_confidence) or not 0 <= args.min_confidence <= 1:
        parser.error("--min-confidence must be between 0 and 1")
    args.populate = args.command == "populate"
    if args.batch and not args.populate:
        parser.error("--batch requires the populate command")
    if args.use_workqueue and not args.populate:
        parser.error("--use-workqueue requires the populate command")
    if args.use_workqueue and args.batch:
        parser.error("--use-workqueue and --batch are mutually exclusive")
    if not math.isfinite(args.throttle) or args.throttle < 0:
        parser.error("--throttle must not be negative")
    check_batch_args(parser, args)
    config = get_data_source_config(args)
    if config.backend_type == BackendType.JSONL:
        parser.error("Lape2 requires a SQLite or PostgreSQL database")
    if config.backend_type == BackendType.SQLITE and not Path(str(config.sqlite_path)).is_file():
        parser.error("SQLite database does not exist; Lape2 only backfills an existing database")
    logging.basicConfig(level=logging.DEBUG if args.debug else logging.INFO)
    # Skip schema initialization during every planning/read-only path. Open a
    # writable session only for actual population. This additive workflow does
    # not back up on every invocation; back up once before a risky bulk run.
    session = create_session(config, readonly=True)
    try:
        plans = select_plans(session, args)
        counts = Counter(question.key for plan in plans for question in plan.questions)
        copy_counts = Counter(key for plan in plans for key in plan.copies)
        print(
            f"Actionable lemmas: {sum(is_actionable(plan) for plan in plans)}; questions: {sum(counts.values())}; copies: {sum(copy_counts.values())}; previously uncertain: {sum(len(plan.uncertain) for plan in plans)}"
        )
        for identifier, count in sorted(counts.items()):
            print(f"  {identifier}: {count} pending")
        for identifier, count in sorted(copy_counts.items()):
            print(f"  {identifier}: {count} to copy (same word as the main variety)")
        if args.command == "preview":
            for plan in plans:
                if plan.questions:
                    query = build_query(plan)
                    print(
                        json.dumps(
                            {
                                "manifest": plan.to_dict(),
                                "context": query.context,
                                "prompt": query.prompt,
                                "schema": to_openai_schema(query.schema),
                            },
                            ensure_ascii=False,
                            indent=2,
                        )
                    )
            return 0
        actionable = [plan for plan in plans if is_actionable(plan)]
        if args.command == "coverage" or not actionable:
            return 0
        # The requested languages, not the plan's: a plan also carries a main
        # variety added only to serve a copy, which must not widen the request.
        languages = args.languages or supported_languages()
        states: list[dict[str, Any]] = [
            grammar_facts_state(
                plan.lemma_id, languages, args.facts, args.retry_uncertain, args.min_confidence
            )
            for plan in actionable
        ]
        if args.dry_run and not args.use_workqueue:
            return 0
        session.close()
        session = create_session(config)
        if args.use_workqueue:
            summary = enqueue_grammar_fact_work(session, states, dry_run=args.dry_run)
            print(f"Enqueued: {summary['enqueued']}")
            print(f"Skipped (already queued): {summary['skipped']}")
            if summary["dry_run"]:
                print("DRY RUN - no work items were enqueued")
            return 0
        if args.batch:
            run_batch_populate(LAPE2_JOB, states, args, session, "LAPE2 — BUNDLED GRAMMAR")
            return 0
        client = UnifiedLLMClient.from_config(config)
        failed = 0
        for index, state in enumerate(states):
            if index and args.throttle > 0:
                time.sleep(args.throttle)
            try:
                result = do_populate_grammar_facts(
                    session,
                    state["lemma_id"],
                    languages=state["languages"],
                    facts=state["facts"],
                    retry_uncertain=state["retry_uncertain"],
                    min_confidence=state["min_confidence"],
                    model=args.model,
                    client=client,
                )
            except RuntimeError as exc:
                print(f"{state['lemma_id']}: failed: {exc}")
                failed += 1
                continue
            print(f"{state['lemma_id']}: {result}")
        return 1 if failed else 0
    finally:
        session.close()


if __name__ == "__main__":
    sys.exit(main())

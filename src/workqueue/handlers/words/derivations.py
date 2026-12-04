"""Varle's staged job: scan a lemma sense for its derivational family.

Stage one asks for the family (link existing senses, stage missing words);
stage two runs only for relatives the model named that exist under several
senses it was not shown.  See :mod:`words.derivations.scan`.

:func:`do_scan_derivations` is the work function for one sense.  The CLI
calls it locally (``varle populate``); :func:`handle_words_derivations` runs
it for ``words.derivations`` workqueue tasks (``varle populate
--use-workqueue``).  ``VARLE_JOB`` is also in ``LLM_JOBS`` for OpenAI
batches (``varle populate --batch``).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Dict, Optional, Union

from sqlalchemy.orm import Session

from clients.types import LLMCall
from storage.crud.operation_log import has_derivation_scan_record
from storage.models.schema import Lemma
from words.derivations.scan import (
    apply_family_answer,
    apply_resolve_answer,
    build_family_call,
    build_resolve_call,
    find_candidates,
    finish_scan,
    is_scannable,
    new_scan_report,
)
from workqueue.llm_batch import Done, Job, Next, Stage, StageContext
from workqueue.tools import workqueue_payload_handler

if TYPE_CHECKING:
    from clients.unified_client import UnifiedLLMClient

VARLE_JOB_NAME = "varle"
DEFAULT_MIN_CONFIDENCE = 0.7


def derivation_state(
    lemma_id: int,
    min_confidence: float = DEFAULT_MIN_CONFIDENCE,
    max_new_rank: Optional[int] = None,
    rescan: bool = False,
) -> Dict[str, Any]:
    """The item state the varle job works on.

    ``max_new_rank`` stops missing relatives rarer than this corpus rank (or
    with no rank) from being staged; they are still recorded in the scan.
    ``rescan`` scans a sense that already has a scan record.
    """
    return {
        "lemma_id": lemma_id,
        "min_confidence": min_confidence,
        "max_new_rank": max_new_rank,
        "rescan": rescan,
    }


def _prepare_family(
    session: Session, state: Dict[str, Any], ctx: StageContext
) -> Union[LLMCall, Done]:
    lemma = session.get(Lemma, state["lemma_id"])
    if lemma is None:
        return Done("failed", f"Lemma {state['lemma_id']} not found")
    if not is_scannable(lemma):
        return Done("skipped", "not a curated single-word noun, verb, adjective or adverb")
    if not state.get("rescan") and has_derivation_scan_record(session, lemma.id):
        return Done("skipped", "already scanned")
    candidates = find_candidates(session, lemma)
    state["report"] = new_scan_report(candidates)
    return build_family_call(lemma, candidates)


def _apply_family(
    session: Session, state: Dict[str, Any], data: Dict[str, Any], ctx: StageContext
) -> Union[Done, Next]:
    lemma = session.get(Lemma, state["lemma_id"])
    if lemma is None:
        return Done("failed", f"Lemma {state['lemma_id']} not found")
    report = state["report"]
    unresolved = apply_family_answer(
        session,
        lemma,
        data,
        report,
        float(state.get("min_confidence", DEFAULT_MIN_CONFIDENCE)),
        state.get("max_new_rank"),
    )
    if unresolved:
        return Next(state)
    return _done(session, lemma, report, ctx)


def _prepare_resolve(
    session: Session, state: Dict[str, Any], ctx: StageContext
) -> Union[LLMCall, Done]:
    lemma = session.get(Lemma, state["lemma_id"])
    if lemma is None:
        return Done("failed", f"Lemma {state['lemma_id']} not found")
    call, keyed = build_resolve_call(session, lemma, state["report"]["unresolved"])
    state["resolve_keys"] = keyed
    return call


def _apply_resolve(
    session: Session, state: Dict[str, Any], data: Dict[str, Any], ctx: StageContext
) -> Done:
    lemma = session.get(Lemma, state["lemma_id"])
    if lemma is None:
        return Done("failed", f"Lemma {state['lemma_id']} not found")
    report = state["report"]
    apply_resolve_answer(
        session,
        lemma,
        data,
        state["resolve_keys"],
        report,
        float(state.get("min_confidence", DEFAULT_MIN_CONFIDENCE)),
    )
    return _done(session, lemma, report, ctx)


def _done(session: Session, lemma: Lemma, report: Dict[str, Any], ctx: StageContext) -> Done:
    summary = finish_scan(session, lemma, report, ctx.model, ctx.via)
    changed = report["linked"] or report["staged"]
    return Done("written" if changed else "skipped", summary)


VARLE_JOB = Job(
    name=VARLE_JOB_NAME,
    stages=(
        Stage("varle.family", _prepare_family, _apply_family),
        Stage("varle.resolve", _prepare_resolve, _apply_resolve),
    ),
    item_key=lambda state: str(state["lemma_id"]),
)


def do_scan_derivations(
    session: Session,
    lemma_id: int,
    min_confidence: float = DEFAULT_MIN_CONFIDENCE,
    max_new_rank: Optional[int] = None,
    rescan: bool = False,
    model: Optional[str] = None,
    client: Optional["UnifiedLLMClient"] = None,
    **_: Any,
) -> str:
    """Scan one lemma sense live, committing its result.

    The one work function behind ``varle populate`` (called locally) and the
    ``words.derivations`` workqueue task.  ``client`` lets a caller scanning
    many senses reuse one client; without it, one is built from the default
    config.  An already-scanned sense finishes as skipped, not failed.

    Raises:
        RuntimeError: The scan failed, so a queued task is marked failed.
    """
    from clients.unified_client import UnifiedLLMClient
    from workqueue.llm_batch import run_inline
    from workqueue.tools import build_default_config

    if client is None or model is None:
        config = build_default_config()
        model = model or config.model
        client = client or UnifiedLLMClient.from_config(config)
    state = derivation_state(lemma_id, float(min_confidence), max_new_rank, bool(rescan))
    outcome = run_inline(session, VARLE_JOB, [state], client, str(model))[0]
    if outcome.status == "failed":
        raise RuntimeError(outcome.detail)
    return f"{outcome.status}: {outcome.detail}"


@workqueue_payload_handler()
def handle_words_derivations(
    session: Session,
    lemma_id: int,
    min_confidence: float = DEFAULT_MIN_CONFIDENCE,
    max_new_rank: Optional[int] = None,
    rescan: bool = False,
    model: Optional[str] = None,
    **_: Any,
) -> str:
    """Workqueue wrapper for :func:`do_scan_derivations`.

    Accepts and ignores extra payload keys (``schema_version``,
    ``source_component``) so it tolerates payload changes.
    """
    return do_scan_derivations(
        session=session,
        lemma_id=lemma_id,
        min_confidence=min_confidence,
        max_new_rank=max_new_rank,
        rescan=rescan,
        model=model,
    )

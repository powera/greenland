"""Lape2's staged job: every missing grammar fact for one lemma sense, in one request.

:func:`do_populate_grammar_facts` is the work function for one lemma.  The CLI
calls it locally (``lape2 populate``); :func:`handle_words_grammar_facts` runs
it for ``words.grammar_facts`` workqueue tasks (``lape2 populate
--use-workqueue``, and the Barsukas lemma and workflow pages).  ``LAPE2_JOB``
is also in ``LLM_JOBS`` for OpenAI batches (``lape2 populate --batch``).

Defined here rather than in ``agents.lape2`` like every other agent's job, so
the registry never imports an agent module: ``workqueue/__init__`` loads the
registry, and an agent module that imports ``workqueue`` while the registry
imports it back is a circular import whenever the agent module loads first.
"""

from typing import TYPE_CHECKING, Any, Dict, Optional, Sequence

from sqlalchemy.orm import Session

from agents.lape2.catalog import supported_languages
from agents.lape2.planner import RequestPlan, plan_request
from agents.lape2.query import build_query
from agents.lape2.results import apply_answers
from clients.types import LLMCall
from storage.models.schema import Lemma
from words.mechanical_forms import generate_lemma_forms
from workqueue.llm_batch import Done, Job, Ready, Stage, StageContext
from workqueue.tools import workqueue_payload_handler

if TYPE_CHECKING:
    from clients.unified_client import UnifiedLLMClient

DEFAULT_MIN_CONFIDENCE = 0.7


def grammar_facts_state(
    lemma_id: int,
    languages: Optional[Sequence[str]] = None,
    facts: Optional[Sequence[str]] = None,
    retry_uncertain: bool = False,
    min_confidence: float = DEFAULT_MIN_CONFIDENCE,
) -> Dict[str, Any]:
    """The item state the lape2 job works on.

    ``languages`` defaults to every supported language; the planner drops any
    the lemma has no translation in.  ``facts`` defaults to every applicable
    fact.  ``retry_uncertain`` asks again where a model was uncertain before.
    """
    return {
        "lemma_id": lemma_id,
        "languages": list(languages) if languages else supported_languages(),
        "facts": list(facts) if facts else None,
        "retry_uncertain": retry_uncertain,
        "min_confidence": min_confidence,
    }


def prepare(session: Session, state: dict[str, Any], ctx: StageContext) -> LLMCall | Ready | Done:
    lemma = session.get(Lemma, state["lemma_id"])
    if lemma is None:
        return Done("failed", "Lemma no longer exists")
    plan = plan_request(
        session,
        lemma,
        state["languages"],
        facts=state.get("facts"),
        retry_uncertain=state.get("retry_uncertain", False),
    )
    if not plan.questions and not plan.copies:
        return Done("skipped", "No actionable missing facts")
    state["plan"] = plan.to_dict()
    if not plan.questions:
        # Only copies from a main variety's stored values: no model needed.
        return Ready({})
    return build_query(plan)


def apply(session: Session, state: dict[str, Any], data: dict[str, Any], ctx: StageContext) -> Done:
    plan = RequestPlan.from_dict(state["plan"])
    report = apply_answers(
        session,
        plan,
        data,
        min_confidence=state["min_confidence"],
        model=ctx.model,
    )
    forms_added = 0
    lemma = session.get(Lemma, state["lemma_id"])
    if (report.written or report.copied) and lemma is not None:
        session.flush()
        blocked_questions = set(report.errors) | set(plan.uncertain)
        # The plan's languages: the requested ones plus any main variety
        # asked so its value could be copied (COPY_FROM).
        for language in plan.source["translations"]:
            # Do not derive a paradigm using assumed defaults after rejecting
            # an uncertain classification in this language.
            if any(identifier.startswith(f"{language}__") for identifier in blocked_questions):
                continue
            forms_added += generate_lemma_forms(session, lemma, language)["forms_added"]
    detail = f"{report.written} written, {report.copied} copied, {report.rejected} rejected"
    detail += f", {report.skipped} preserved; {forms_added} mechanical forms added"
    if report.errors:
        detail += f"; {report.errors}"
    state["report"] = {
        "written": report.written,
        "copied": report.copied,
        "rejected": report.rejected,
        "skipped": report.skipped,
        "errors": report.errors,
        "forms_added": forms_added,
    }
    return Done(
        (
            "written"
            if report.written or report.copied
            else "rejected" if report.rejected else "skipped"
        ),
        detail,
    )


def item_key(state: dict[str, Any]) -> str:
    # One in-flight request per lemma: overlapping language/fact filters must
    # not spend twice on the same questions.
    return str(state["lemma_id"])


LAPE2_JOB = Job("lape2", (Stage("lape2.grammar", prepare, apply),), item_key)


def do_populate_grammar_facts(
    session: Session,
    lemma_id: int,
    languages: Optional[Sequence[str]] = None,
    facts: Optional[Sequence[str]] = None,
    retry_uncertain: bool = False,
    min_confidence: float = DEFAULT_MIN_CONFIDENCE,
    model: Optional[str] = None,
    client: Optional["UnifiedLLMClient"] = None,
    **_: Any,
) -> str:
    """Ask one lemma's missing grammar facts live, committing the answers.

    The one work function behind ``lape2 populate`` (called locally) and the
    ``words.grammar_facts`` workqueue task.  ``client`` lets a caller working
    through many lemmas reuse one client; without it, one is built from the
    default config.  A lemma with nothing missing finishes as skipped.

    Raises:
        RuntimeError: The request failed, so a queued task is marked failed.
    """
    from clients.unified_client import UnifiedLLMClient
    from workqueue.llm_batch import run_inline
    from workqueue.tools import build_default_config

    if client is None or model is None:
        config = build_default_config()
        model = model or config.model
        client = client or UnifiedLLMClient.from_config(config)
    state = grammar_facts_state(
        lemma_id, languages, facts, bool(retry_uncertain), float(min_confidence)
    )
    outcome = run_inline(session, LAPE2_JOB, [state], client, str(model))[0]
    if outcome.status == "failed":
        raise RuntimeError(outcome.detail)
    return f"{outcome.status}: {outcome.detail}"


@workqueue_payload_handler()
def handle_words_grammar_facts(
    session: Session,
    lemma_id: int,
    languages: Optional[Sequence[str]] = None,
    facts: Optional[Sequence[str]] = None,
    retry_uncertain: bool = False,
    min_confidence: float = DEFAULT_MIN_CONFIDENCE,
    model: Optional[str] = None,
    **_: Any,
) -> str:
    """Workqueue wrapper for :func:`do_populate_grammar_facts`.

    Accepts and ignores extra payload keys (``schema_version``,
    ``source_component``, and the old single-fact ``fact_type`` /
    ``language_code`` of tasks queued before lape was retired), so it
    tolerates payload changes.
    """
    return do_populate_grammar_facts(
        session=session,
        lemma_id=lemma_id,
        languages=languages,
        facts=facts,
        retry_uncertain=retry_uncertain,
        min_confidence=min_confidence,
        model=model,
    )

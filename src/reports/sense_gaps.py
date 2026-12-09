"""Report English words whose everyday sense is probably missing.

The signal is a contradiction between two per-(spelling, POS) facts.  CEFR
rates the spelling as a part of speech (``check`` the noun is A1), and
``Lemma.sense_prominence`` says how common each of our senses is.  When CEFR
calls a spelling/POS elementary but every sense we hold for it is rated
``rare`` or ``uncommon``, the common sense was most likely never added: our
only ``check`` nouns are the chess and ice-hockey senses.

Three sections:

* niche_only -- two or more senses of the POS, all rated rare/uncommon.  The
  most reliable section.
* single_niche -- the one sense of the POS is rated rare/uncommon.  Either the
  everyday sense is missing or a lone sense was misrated.
* missing_pos -- we hold the spelling as some other POS, but not the one CEFR
  lists (``call`` is only a verb).  Spellings with no lemma at all are left to
  ``reports/missing_words.py``.

CEFR and wordfreq both count spellings, not senses, so nothing here catches a
spelling with one common sense present and another common sense missing (the
river ``bank`` without the money one).  That needs an LLM or a curated list.
Per-lemma frequency ranks are no help either: they are the token rank split
by the prominence ratings, so they restate the ratings rather than test them.
"""

import argparse
import json
import logging
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Set, Tuple

from sqlalchemy import func
from sqlalchemy.orm import Session

from agents.common.common_args import add_backend_args, add_common_args, get_data_source_config
from storage.backend import create_session
from storage.models.schema import (
    SENSE_PROMINENCE_RARE,
    SENSE_PROMINENCE_UNCOMMON,
    ExternalLexemeAnnotation,
    Lemma,
    WordToken,
)
from storage.models.variant_form import VariantForm
from wordfreq.tiers.cefr import CEFR_POS_TO_LEMMA_POS
from wordfreq.tiers.cefr import SOURCE as CEFR_SOURCE

logger = logging.getLogger(__name__)

CEFR_LEVELS: Tuple[str, ...] = ("A1", "A2", "B1", "B2", "C1", "C2")

# Function words are deliberately not lemmas, so only content POS are checked.
CONTENT_POS: frozenset[str] = frozenset({"noun", "verb", "adjective", "adverb"})

NICHE_PROMINENCE: frozenset[str] = frozenset({SENSE_PROMINENCE_RARE, SENSE_PROMINENCE_UNCOMMON})

_CHUNK: int = 500

SECTION_TITLES: Dict[str, str] = {
    "niche_only": "Every sense of the POS rated rare/uncommon",
    "single_niche": "Only sense of the POS rated rare/uncommon",
    "missing_pos": "Spelling held, but not as the CEFR POS",
}


@dataclass(frozen=True)
class CefrEntry:
    """One CEFR (spelling, lemma POS) pair, at its easiest listed level."""

    word: str
    pos: str
    cefr: str
    token_rank: Optional[int]


@dataclass(frozen=True)
class SenseInfo:
    """The parts of a lemma the report shows."""

    guid: Optional[str]
    pos_type: str
    pos_subtype: Optional[str]
    level: Optional[int]
    prominence: Optional[str]
    definition: str


@dataclass(frozen=True)
class SenseGap:
    """A flagged CEFR entry and the senses we hold for its spelling."""

    word: str
    pos: str
    cefr: str
    token_rank: Optional[int]
    senses: List[SenseInfo]


@dataclass
class SenseGapReport:
    """All three sections, plus how many entries were checked."""

    checked: int = 0
    no_lemma: int = 0
    niche_only: List[SenseGap] = field(default_factory=list)
    single_niche: List[SenseGap] = field(default_factory=list)
    missing_pos: List[SenseGap] = field(default_factory=list)


def _levels_up_to(max_cefr: str) -> List[str]:
    if max_cefr not in CEFR_LEVELS:
        raise ValueError(f"Unknown CEFR level {max_cefr!r}; expected one of {CEFR_LEVELS}")
    return list(CEFR_LEVELS[: CEFR_LEVELS.index(max_cefr) + 1])


def load_cefr_entries(session: Session, max_cefr: str) -> List[CefrEntry]:
    """Return content-POS CEFR entries up to ``max_cefr``, one per (word, POS).

    Several CEFR POS strings fold into one lemma POS (``vern`` is ``verb``), so
    a (word, POS) pair can appear twice; the easier level wins.
    """
    levels = _levels_up_to(max_cefr)
    rows = (
        session.query(
            WordToken.token,
            WordToken.frequency_rank,
            ExternalLexemeAnnotation.pos_hint,
            ExternalLexemeAnnotation.tier_name,
        )
        .join(ExternalLexemeAnnotation, ExternalLexemeAnnotation.word_token_id == WordToken.id)
        .filter(
            ExternalLexemeAnnotation.source == CEFR_SOURCE,
            WordToken.language_code == "en",
            ExternalLexemeAnnotation.tier_name.in_(levels),
        )
        .all()
    )
    best: Dict[Tuple[str, str], CefrEntry] = {}
    for token, token_rank, pos_hint, tier_name in rows:
        for lemma_pos in CEFR_POS_TO_LEMMA_POS.get(pos_hint or "", ()):
            if lemma_pos not in CONTENT_POS:
                continue
            entry_key = (token, lemma_pos)
            existing = best.get(entry_key)
            if existing is None or levels.index(tier_name) < levels.index(existing.cefr):
                best[entry_key] = CefrEntry(token, lemma_pos, tier_name, token_rank)
    return sorted(
        best.values(),
        key=lambda entry: (levels.index(entry.cefr), entry.token_rank or 10**9, entry.word),
    )


def _lemmas_by_text(session: Session, words: Sequence[str]) -> Dict[str, List[Lemma]]:
    found: Dict[str, List[Lemma]] = {}
    unique_words = sorted(set(words))
    for start in range(0, len(unique_words), _CHUNK):
        chunk = unique_words[start : start + _CHUNK]
        for lemma in session.query(Lemma).filter(Lemma.lemma_text.in_(chunk)).all():
            found.setdefault(lemma.lemma_text, []).append(lemma)
    return found


def _variant_pos_pairs(session: Session, words: Sequence[str]) -> Set[Tuple[str, str]]:
    """Return (lowercased text, POS) pairs covered by an English variant row.

    Synonym and variant rows count as coverage, so ``little`` held as a slot on
    ``small`` is not a missing adjective.
    """
    pairs: Set[Tuple[str, str]] = set()
    lowered = sorted({word.lower() for word in words})
    for start in range(0, len(lowered), _CHUNK):
        chunk = lowered[start : start + _CHUNK]
        rows = (
            session.query(func.lower(VariantForm.variant_form_text), Lemma.pos_type)
            .join(Lemma, Lemma.id == VariantForm.lemma_id)
            .filter(
                VariantForm.language_code == "en",
                func.lower(VariantForm.variant_form_text).in_(chunk),
            )
            .all()
        )
        for variant_text, pos_type in rows:
            pairs.add((variant_text, pos_type))
    return pairs


def _sense_info(lemma: Lemma) -> SenseInfo:
    return SenseInfo(
        guid=lemma.guid,
        pos_type=lemma.pos_type,
        pos_subtype=lemma.pos_subtype,
        level=lemma.difficulty_level,
        prominence=lemma.sense_prominence,
        definition=lemma.definition_text,
    )


def find_sense_gaps(session: Session, *, max_cefr: str = "B1") -> SenseGapReport:
    """Classify each CEFR entry up to ``max_cefr`` against the senses we hold."""
    entries = load_cefr_entries(session, max_cefr)
    words = [entry.word for entry in entries]
    lemmas_by_text = _lemmas_by_text(session, words)
    variant_pairs = _variant_pos_pairs(session, words)

    report = SenseGapReport(checked=len(entries))
    for entry in entries:
        all_senses = lemmas_by_text.get(entry.word, [])
        if not all_senses:
            report.no_lemma += 1
            continue
        pos_senses = [lemma for lemma in all_senses if lemma.pos_type == entry.pos]
        if not pos_senses:
            if (entry.word.lower(), entry.pos) in variant_pairs:
                continue
            report.missing_pos.append(
                SenseGap(
                    entry.word,
                    entry.pos,
                    entry.cefr,
                    entry.token_rank,
                    [_sense_info(lemma) for lemma in all_senses],
                )
            )
            continue
        # NULL prominence means unrated, which every reader treats as common.
        if not all(lemma.sense_prominence in NICHE_PROMINENCE for lemma in pos_senses):
            continue
        gap = SenseGap(
            entry.word,
            entry.pos,
            entry.cefr,
            entry.token_rank,
            [_sense_info(lemma) for lemma in pos_senses],
        )
        if len(pos_senses) >= 2:
            report.niche_only.append(gap)
        else:
            report.single_niche.append(gap)
    return report


def _format_sense(sense: SenseInfo) -> str:
    definition = sense.definition if len(sense.definition) <= 70 else sense.definition[:67] + "..."
    return (
        f"      {sense.guid or '-'} {sense.pos_type}/{sense.pos_subtype or '-'} "
        f"L{sense.level if sense.level is not None else '-'} "
        f"{sense.prominence or 'unrated'}: {definition}"
    )


def _print_section(title: str, gaps: Sequence[SenseGap]) -> None:
    print(f"\n== {title} ({len(gaps)}) ==")
    for gap in gaps:
        rank = gap.token_rank if gap.token_rank is not None else "-"
        print(f"  {gap.cefr} {gap.word} ({gap.pos}, token rank {rank})")
        for sense in gap.senses:
            print(_format_sense(sense))


def print_report(report: SenseGapReport, sections: Optional[Sequence[str]] = None) -> None:
    """Print the report for a human reader, optionally only some sections."""
    print(f"CEFR content entries checked: {report.checked}")
    print(f"No lemma for the spelling at all (see missing_words.py): {report.no_lemma}")
    for section in sections or SECTION_TITLES:
        _print_section(SECTION_TITLES[section], getattr(report, section))


def main() -> None:
    """Run the sense-gap report from the command line."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    add_common_args(parser)
    add_backend_args(parser)
    parser.add_argument(
        "--max-cefr",
        choices=CEFR_LEVELS,
        default="B1",
        help="Check CEFR entries at this level and easier (default B1).",
    )
    parser.add_argument(
        "--section",
        choices=tuple(SECTION_TITLES),
        action="append",
        help="Print only these sections (repeatable). JSON output always has all three.",
    )
    parser.add_argument("--output", type=Path, help="Also write the report as JSON here.")
    args = parser.parse_args()

    config = get_data_source_config(args)
    session = create_session(config)
    try:
        report = find_sense_gaps(session, max_cefr=args.max_cefr)
    finally:
        session.close()

    print_report(report, args.section)
    if args.output is not None:
        args.output.write_text(
            json.dumps(asdict(report), indent=2, ensure_ascii=False), encoding="utf-8"
        )


if __name__ == "__main__":
    main()

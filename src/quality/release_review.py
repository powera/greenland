#!/usr/bin/env python3
"""Sharded accuracy review of definitions, translations, grammar facts and forms.

The data is too large for one reviewer, so it is cut into shards: about 230
lemma senses in one language, sorted by subtype so that similar words sit
together.  This script makes no LLM calls.  It prepares the files, and the
reviewers -- Claude Code subagents so far, one per shard -- read a shard and
write findings beside it.  See README.md in this directory for the whole
procedure.

    # 1. Cut shards from the current database
    GREENLAND_TEST_MODE=1 PYTHONPATH=src python src/quality/release_review.py \\
        build DIR --min-level 100 --max-level 199

    # 2. After the reviewers finish: score them, prepare the second opinions
    GREENLAND_TEST_MODE=1 PYTHONPATH=src python src/quality/release_review.py second-opinion DIR

    # 3. After the second reviewers finish: write the TSVs
    GREENLAND_TEST_MODE=1 PYTHONPATH=src python src/quality/release_review.py \\
        merge DIR --output release_review/L100_199

Step 3 writes ``<output>_findings.tsv``, every finding with both reviewers'
answers, and ``<output>_fixes.tsv``, the input of
``src/scripts/apply_review_fixes.py``.  Only a fix that both reviewers worded
identically, over a value the database still holds, is pre-filled ``apply`` =
``yes``.  Nothing here writes to the database.

Two controls measure the reviewers.  ``build`` plants known errors in the shard
files, and ``second-opinion`` mixes false findings in with the real ones.  The
answers go to ``DIR-key``, outside the folder the reviewers are given, and
neither kind reaches the TSVs.

Pronunciation (IPA, respelling) is left out by design.  A third of the words in
levels 1-30 had an error, so it needs regenerating, not reviewing.
"""

import argparse
import csv
import json
import logging
import random
import re
import sys
import tempfile
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

if str(Path(__file__).parent.parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).parent.parent))

from sqlalchemy.orm import Session

import util.prompt_loader
from storage.backend import DataSourceConfig, create_session
from storage.crud.grammar_fact import get_grammar_fact_value
from storage.crud.lemma import get_lemma_by_guid
from storage.crud.lemma_fact import get_lemma_fact_value
from storage.models.schema import DerivativeForm, Lemma
from storage.models.variant_form import VariantForm
from storage.release.lemma import export_to_release
from storage.translation_helpers import TIER_1_LANGUAGES, TIER_2_LANGUAGES, get_translation
from words.mechanical_forms import SUPPORTED, build_for_lemma, resolve_grammatical_form

Row = Dict[str, Any]

ENGLISH = "en"
# Reviewed by one person together: the question is often whether they should differ.
LANGUAGE_GROUPS: Dict[str, Tuple[str, ...]] = {"es": ("es", "es-419")}
REVIEW_LANGUAGES = [
    code for code in [ENGLISH, *TIER_1_LANGUAGES, *TIER_2_LANGUAGES] if code != "es-419"
]
DEFAULT_LANGUAGES = [ENGLISH, *(code for code in TIER_1_LANGUAGES if code != "es-419")]
DEFAULT_SHARD_SIZE = 230
MAX_FORMS_SHOWN = 20
FALSE_FINDINGS_PER_LANGUAGE = 6

# What a reviewer writes as the fix for a value that should not exist at all.
DELETE = "(delete)"
NOT_APPLICABLE = "not_applicable"
PRONUNCIATION_FIELDS = ("ipa", "phonetic", "pronunc")
COMPARISON_FIELDS = ("comparative", "superlative", "comparative_status", "superlative_status")
SEVERITY_ORDER = {"high": 0, "medium": 1, "low": 2}
VERDICT_ORDER = {"agree": 0, "unsure": 1, "keep": 2}

FINDING_FIELDS = (
    "guid",
    "language",
    "field",
    "current_value",
    "problem_type",
    "severity",
    "suggested_value",
    "reason",
)
FINDINGS_COLUMNS = (
    "verdict",
    "severity",
    "language",
    "guid",
    "level",
    "english",
    "field",
    "current_value",
    "fix_reviewer_1",
    "fix_reviewer_2",
    "in_database_now",
    "reason",
    "second_note",
)
FIX_COLUMNS = (
    "apply",
    "action",
    "guid",
    "language",
    "field",
    "old_value",
    "new_value",
    "level",
    "english",
    "note",
)

FALSE_DEFINITION_REASONS = (
    "The definition is too narrow and leaves out common uses.",
    "This wording fits a related word better.",
    "The definition would mislead a learner about ordinary usage.",
)
FALSE_TRANSLATION_REASONS = (
    '"{word}" is closer to a neighbouring concept than to this definition.',
    'Native speakers would normally choose a different word than "{word}" here.',
    '"{word}" is mainly used in another sense and would confuse a learner.',
    'The register of "{word}" does not match this everyday sense.',
)


# -- files --------------------------------------------------------------------


def key_dir(work_dir: Path) -> Path:
    """The folder for control answers, beside the one the reviewers are given."""
    return work_dir.with_name(work_dir.name + "-key")


def read_jsonl(path: Path) -> List[Row]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def write_jsonl(path: Path, rows: Iterable[Row]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = "".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows)
    path.write_text(text, encoding="utf-8")


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=1), encoding="utf-8")


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_tsv(path: Path, columns: Sequence[str], rows: Iterable[Row]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, columns, delimiter="\t")
        writer.writeheader()
        writer.writerows(rows)


def as_text(value: Any) -> str:
    """A finding's value as one line; reviewers sometimes answer with JSON."""
    if not value:
        return ""
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    return re.sub(r"\s+", " ", text).strip()


# -- step 1: shards -----------------------------------------------------------


def group_languages(group: str) -> Tuple[str, ...]:
    return LANGUAGE_GROUPS.get(group, (group,))


class ReleaseTree:
    """The lemma release files of the current database, indexed for sharding."""

    def __init__(self, lemma_dir: Path, languages: Iterable[str]) -> None:
        self.records: List[Row] = []
        self.by_english: Dict[str, List[Row]] = defaultdict(list)
        self.side: Dict[Tuple[str, str], Row] = {}
        codes = list(languages)
        for base in sorted(lemma_dir.glob("*/*/base.jsonl")):
            subtype = "/".join(base.parts[-3:-1])
            for record in read_jsonl(base):
                if "guid" not in record:
                    continue
                record["subtype_path"] = subtype
                self.records.append(record)
                self.by_english[record["translations"].get("en", "").lower()].append(record)
            for code in codes:
                for side_record in read_jsonl(base.with_name(f"{code}.jsonl")):
                    self.side[(code, side_record["guid"])] = side_record

    def context(self, record: Row) -> Row:
        """The fields that fix which sense a row is about."""
        english = record["translations"].get("en", "")
        row: Row = {
            "guid": record["guid"],
            "level": record["difficulty_level"],
            "en": english,
            "definition": record["concept_definition"],
            "subtype": record["subtype_path"],
        }
        sense = record.get("disambiguation", {}).get("en")
        if sense:
            row["sense"] = sense
        others = [
            f"{other['guid']} {other['pos_type']}: {other['concept_definition']}"
            for other in self.by_english[english.lower()]
            if other["guid"] != record["guid"]
        ]
        if others:
            row["other_senses_of_same_word"] = others
        return row

    def entry(self, record: Row, language: str, generated: Dict[str, str]) -> Row:
        """What we store, and what the rules build, for one language of a lemma."""
        side = self.side.get((language, record["guid"]), {})
        entry: Row = {}
        if language != ENGLISH:
            entry["translation"] = record["translations"][language]
            note = record.get("disambiguation", {}).get(language)
            if note:
                entry["sense_note"] = note
        facts = {fact["fact_type"]: fact["fact_value"] for fact in side.get("grammar_facts", [])}
        if facts:
            entry["facts"] = facts
        if side.get("forms"):
            entry["forms"] = [
                {"grammatical_form": form["grammatical_form"], "text": form["text"]}
                for form in side["forms"]
            ][:MAX_FORMS_SHOWN]
        for field in ("variants", "synonyms"):
            if side.get(field):
                entry[field] = side[field]
        if generated:
            entry["generated_forms"] = dict(list(generated.items())[:MAX_FORMS_SHOWN])
        return entry


def without_pronunciation(value: Any) -> Any:
    """*value* minus any pronunciation key, at any depth."""
    if isinstance(value, dict):
        return {
            key: without_pronunciation(item)
            for key, item in value.items()
            if not any(part in key.lower() for part in PRONUNCIATION_FIELDS)
        }
    if isinstance(value, list):
        return [without_pronunciation(item) for item in value]
    return value


def split_evenly(rows: List[Row], size: int) -> List[List[Row]]:
    """Consecutive parts of at most *size* rows, none much smaller than the rest."""
    if not rows:
        return []
    parts = -(-len(rows) // size)
    return [rows[len(rows) * i // parts : len(rows) * (i + 1) // parts] for i in range(parts)]


def strip_accents(text: str) -> str:
    return "".join(
        char for char in unicodedata.normalize("NFD", text) if not unicodedata.combining(char)
    )


class Planter:
    """Plants known errors in one shard's rows, at most one per row."""

    def __init__(self, shard: str, rows: List[Row], rng: random.Random) -> None:
        self.shard = shard
        self.rows = rows
        self.rng = rng
        self.used: Set[str] = set()
        self.planted: List[Row] = []

    def _pick(self, candidates: List[Row]) -> Optional[Row]:
        free = [row for row in candidates if row["guid"] not in self.used]
        return self.rng.choice(free) if free else None

    def _record(self, row: Row, language: str, field: str, old: str, new: str) -> None:
        self.used.add(row["guid"])
        self.planted.append(
            {
                "shard": self.shard,
                "guid": row["guid"],
                "language": language,
                "field": field,
                "original": old,
                "planted": new,
            }
        )

    def plant_english(self) -> None:
        """Another sense's definition, and one wrong countability."""
        row = self._pick([r for r in self.rows if r.get("other_senses_of_same_word")])
        if row:
            old = row["definition"]
            row["definition"] = self.rng.choice(row["other_senses_of_same_word"]).split(": ", 1)[1]
            self._record(row, ENGLISH, "definition", old, row["definition"])
        row = self._pick(
            [r for r in self.rows if r.get("facts", {}).get("countability") == "countable"]
        )
        if row:
            row["facts"]["countability"] = "uncountable"
            self._record(row, ENGLISH, "countability", "countable", "uncountable")

    def plant_translation(self, language: str) -> None:
        """A neighbour's translation, lost accents, and two wrong noun facts."""
        rows = [row for row in self.rows if language in row]
        target = self._pick(rows)
        if target:
            old = target[language]["translation"]
            neighbours = [
                row
                for row in rows
                if row["subtype"] == target["subtype"]
                and row["en"] != target["en"]
                and row[language]["translation"] != old
            ]
            if neighbours:
                target[language] = json.loads(json.dumps(self.rng.choice(neighbours)[language]))
                new = target[language]["translation"]
                self._record(target, language, "translation", old, new)

        if language != "zh":
            accented = [
                row
                for row in rows
                if strip_accents(row[language]["translation"])
                != unicodedata.normalize("NFD", row[language]["translation"])
            ]
            row = self._pick(accented)
            if row:
                old = row[language]["translation"]
                row[language]["translation"] = strip_accents(old)
                self._record(row, language, "translation", old, row[language]["translation"])

        fact = "measure_words" if language == "zh" else "grammatical_gender"
        wrong_values = ("条", "本") if language == "zh" else ("feminine", "masculine")
        for _ in range(2):
            row = self._pick([r for r in rows if fact in r[language].get("facts", {})])
            if row:
                old = row[language]["facts"][fact]
                new = next(value for value in wrong_values if value != old)
                row[language]["facts"][fact] = new
                self._record(row, language, fact, old, new)


def generated_and_mismatched(
    session: Session, lemma: Lemma, language: str
) -> Tuple[Dict[str, str], List[Row]]:
    """The paradigm the rules build, and the stored forms that differ from it."""
    pos_type = lemma.pos_type.lower()
    if pos_type not in SUPPORTED.get(language, ()):
        return {}, []
    generated = build_for_lemma(session, lemma, language) or {}
    stored = {
        form.grammatical_form: form.derivative_form_text
        for form in session.query(DerivativeForm).filter_by(
            lemma_id=lemma.id, language_code=language
        )
    }
    mismatches: List[Row] = []
    for form_key, text in generated.items():
        slot = resolve_grammatical_form(language, pos_type, form_key)
        if text and slot in stored and stored[slot].strip() != text.strip():
            mismatches.append(
                {
                    "language": language,
                    "guid": lemma.guid,
                    "english": lemma.lemma_text,
                    "form": slot,
                    "stored": stored[slot],
                    "rules": text,
                }
            )
    return generated, mismatches


def build(
    session: Session,
    work_dir: Path,
    *,
    min_level: int,
    max_level: int,
    groups: Sequence[str],
    shard_size: int = DEFAULT_SHARD_SIZE,
    exclude_subtypes: Sequence[str] = (),
) -> Dict[str, Row]:
    """Write the shards, the instructions and the control answers for one run."""
    if (work_dir / "shards").exists():
        raise ValueError(f"{work_dir} already holds a review; use a new directory")
    languages = sorted({code for group in groups for code in group_languages(group)})
    with tempfile.TemporaryDirectory() as export_dir:
        export_to_release(session, Path(export_dir))
        tree = ReleaseTree(Path(export_dir), languages)
    selected = sorted(
        (
            record
            for record in tree.records
            if min_level <= (record["difficulty_level"] or 0) <= max_level
            and record["subtype_path"] not in exclude_subtypes
        ),
        key=lambda record: (record["subtype_path"], record["guid"]),
    )

    mismatches: List[Row] = []

    def entry(record: Row, language: str) -> Row:
        lemma = get_lemma_by_guid(session, record["guid"])
        if lemma is None:
            raise ValueError(f"{record['guid']} was exported but is not in the database")
        generated, differing = generated_and_mismatched(session, lemma, language)
        mismatches.extend(differing)
        built: Row = without_pronunciation(tree.entry(record, language, generated))
        return built

    rng = random.Random(f"release-review-{min_level}-{max_level}")
    manifest: Dict[str, Row] = {}
    planted: List[Row] = []
    for number, part in enumerate(split_evenly(selected, shard_size), 1):
        for group in groups:
            rows: List[Row] = []
            for record in part:
                row = tree.context(record)
                if group == ENGLISH:
                    row.update(entry(record, ENGLISH))
                    if record.get("facts"):
                        row["concept_facts"] = record["facts"]
                else:
                    stored = [
                        code for code in group_languages(group) if record["translations"].get(code)
                    ]
                    if not stored:
                        continue
                    row.update({code: entry(record, code) for code in stored})
                rows.append(row)
            if not rows:
                continue
            shard = f"{group}{number:02d}"
            planter = Planter(shard, rows, rng)
            if group == ENGLISH:
                planter.plant_english()
            else:
                planter.plant_translation(group)
            planted.extend(planter.planted)
            write_jsonl(work_dir / "shards" / f"{shard}.jsonl", rows)
            manifest[shard] = {"group": group, "rows": len(rows)}

    for name, subtype in (("INSTRUCTIONS.md", "reviewer"), ("SECOND_OPINION.md", "second_opinion")):
        text = util.prompt_loader.get_context("quality", "release_review", subtype)
        (work_dir / name).write_text(text, encoding="utf-8")
    (work_dir / "findings").mkdir()
    write_json(work_dir / "manifest.json", manifest)
    write_json(key_dir(work_dir) / "planted.json", planted)
    write_tsv(
        key_dir(work_dir) / "form_mismatches.tsv",
        ("language", "guid", "english", "form", "stored", "rules"),
        mismatches,
    )
    print(f"{len(selected)} lemmas, {len(manifest)} shards, {len(planted)} planted errors")
    print(f"{len(mismatches)} stored forms differ from the rules (form_mismatches.tsv)")
    return manifest


# -- step 2: scoring and second opinions --------------------------------------


def is_pronunciation(finding: Row) -> bool:
    return any(part in finding["field"].lower() for part in PRONUNCIATION_FIELDS)


def split_planted(findings: List[Row], planted: List[Row]) -> Tuple[List[Row], List[Row]]:
    """The findings about real data, and the planted errors nobody reported.

    A planted translation can bring a whole entry with it, so every finding on
    that row and language is put down to the plant.
    """
    from_plant: Set[int] = set()
    missed: List[Row] = []
    for plant in planted:
        same_row = [
            index
            for index, finding in enumerate(findings)
            if all(finding.get(name) == plant[name] for name in ("shard", "guid", "language"))
        ]
        caught = [
            index
            for index in same_row
            if plant["field"] in findings[index]["field"]
            or as_text(findings[index].get("current_value")) == as_text(plant["planted"])
        ]
        if not caught:
            missed.append(plant)
        from_plant.update(same_row if plant["field"] == "translation" else caught)
    real = [finding for index, finding in enumerate(findings) if index not in from_plant]
    return real, missed


def read_findings(work_dir: Path, manifest: Dict[str, Row]) -> List[Row]:
    """Every reviewer's findings; raises unless each shard was fully reviewed."""
    problems: List[str] = []
    findings: List[Row] = []
    for shard, info in manifest.items():
        coverage_path = work_dir / "findings" / f"{shard}.coverage.json"
        reviewed = read_json(coverage_path)["rows_reviewed"] if coverage_path.exists() else 0
        if reviewed != info["rows"]:
            problems.append(f"{shard}: {reviewed} of {info['rows']} rows reviewed")
        guids = {row["guid"] for row in read_jsonl(work_dir / "shards" / f"{shard}.jsonl")}
        for finding in read_jsonl(work_dir / "findings" / f"{shard}.jsonl"):
            if finding["guid"] not in guids:
                problems.append(f"{shard}: finding on {finding['guid']}, which it does not hold")
            findings.append({**finding, "shard": shard})
    if problems:
        raise ValueError("Review incomplete:\n  " + "\n  ".join(problems))
    return findings


def false_finding(row: Row, language: str, rng: random.Random) -> Row:
    """A plausible-sounding complaint about a row nobody complained about."""
    if language == ENGLISH:
        field, value, problem = "definition", row["definition"], "bad_definition"
        reason = rng.choice(FALSE_DEFINITION_REASONS)
    else:
        field, value = "translation", row[language]["translation"]
        problem = rng.choice(("wrong_word", "unnatural"))
        reason = rng.choice(FALSE_TRANSLATION_REASONS).format(word=value)
    return {
        "guid": row["guid"],
        "language": language,
        "field": field,
        "current_value": value,
        "problem_type": problem,
        "severity": rng.choice(("medium", "low")),
        "suggested_value": "",
        "reason": reason,
    }


def second_opinion(work_dir: Path) -> None:
    """Score the first pass and write one second-opinion file per language group."""
    manifest: Dict[str, Row] = read_json(work_dir / "manifest.json")
    planted: List[Row] = read_json(key_dir(work_dir) / "planted.json")
    findings = [f for f in read_findings(work_dir, manifest) if not is_pronunciation(f)]
    real, missed = split_planted(findings, planted)
    print(f"Planted errors caught: {len(planted) - len(missed)} of {len(planted)}")
    for plant in missed:
        print(f"  missed {plant['shard']} {plant['guid']} {plant['field']}: {plant['planted']!r}")

    rng = random.Random(f"second-{len(real)}")
    touched = {(item["shard"], item["guid"]) for item in [*findings, *planted]}
    controls: List[str] = []
    for group in dict.fromkeys(info["group"] for info in manifest.values()):
        rows = {
            (shard, row["guid"]): row
            for shard, info in manifest.items()
            if info["group"] == group
            for row in read_jsonl(work_dir / "shards" / f"{shard}.jsonl")
        }
        items = [
            (finding, rows[(finding["shard"], finding["guid"])], False)
            for finding in real
            if manifest[finding["shard"]]["group"] == group
        ]
        clean = [
            row
            for row_key, row in rows.items()
            if row_key not in touched and (group == ENGLISH or group in row)
        ]
        for row in rng.sample(clean, min(FALSE_FINDINGS_PER_LANGUAGE, len(clean))):
            items.append((false_finding(row, group, rng), row, True))
        rng.shuffle(items)
        output: List[Row] = []
        for index, (finding, row, is_control) in enumerate(items):
            item_id = f"{group}-{index:03d}"
            if is_control:
                controls.append(item_id)
            output.append(
                {
                    "id": item_id,
                    "finding": {name: finding.get(name) for name in FINDING_FIELDS},
                    "row": row,
                }
            )
        write_jsonl(work_dir / "second" / f"{group}.jsonl", output)
        print(f"second/{group}.jsonl: {len(output)} findings to check")
    write_json(key_dir(work_dir) / "controls.json", controls)


# -- step 3: merging ----------------------------------------------------------


def stored_value(session: Session, lemma: Lemma, language: str, field: str) -> Optional[str]:
    """What the database holds now, or None for a field with no single value."""
    if field == "definition":
        return lemma.definition_text
    if field == "translation":
        return get_translation(session, lemma, language)
    fact = get_grammar_fact_value(session, lemma.id, language, field)
    if fact is None and language == ENGLISH:
        return get_lemma_fact_value(session, lemma.id, field)
    return fact


def _letters(text: str) -> str:
    """*text* without accents, spaces or case, to tell a typo from another word."""
    return strip_accents(text).replace(" ", "").lower()


def is_respelling(old: str, new: str) -> bool:
    """Whether *new* is the same word, so that its facts stay as they were."""
    return _letters(old) == _letters(new)


class FixBuilder:
    """Turns confirmed findings into rows for ``apply_review_fixes.py``."""

    def __init__(self, session: Session) -> None:
        self.session = session
        self.rows: List[Row] = []
        self._seen: Set[Tuple[str, str, str, str, str]] = set()

    def _add(
        self,
        merged: Row,
        action: str,
        *,
        ready: bool,
        field: str = "",
        old: str = "",
        new: str = "",
        note: str = "",
    ) -> None:
        distinct = old if action.startswith("delete") else ""
        identity = (action, merged["guid"], merged["language"], field, distinct)
        if identity in self._seen:
            return
        self._seen.add(identity)
        self.rows.append(
            {
                "apply": "yes" if ready else "",
                "action": action,
                "guid": merged["guid"],
                "language": "" if action == "set_concept_fact" else merged["language"],
                "field": field,
                "old_value": old,
                "new_value": new,
                "level": merged["level"],
                "english": merged["english"],
                "note": note or merged["second_note"] or merged["reason"],
            }
        )

    def _fact(self, lemma: Lemma, language: str, field: str) -> str:
        return get_grammar_fact_value(self.session, lemma.id, language, field) or ""

    def _add_fact(self, merged: Row, lemma: Lemma, *, ready: bool, new: str) -> None:
        language, field, old = merged["language"], merged["field"], merged["current_value"]
        if self._fact(lemma, language, field) != old:
            self._add(merged, "set_concept_fact", ready=ready, field=field, old=old, new=new)
            return
        self._add(merged, "set_fact", ready=ready, field=field, old=old, new=new)
        if field == "gradability" and new == "non_gradable":
            self._add(merged, "not_comparable", ready=ready, note="follows from non_gradable")
        if field == "number_type" and new in ("singulare_tantum", "plurale_tantum"):
            follows = "follows from number_type"
            plural = self._fact(lemma, language, "plural")
            status = self._fact(lemma, language, "plural_status")
            if plural:
                self._add(merged, "set_fact", ready=ready, field="plural", old=plural, note=follows)
            if status and status != NOT_APPLICABLE:
                self._add(
                    merged,
                    "set_fact",
                    ready=ready,
                    field="plural_status",
                    old=status,
                    new=NOT_APPLICABLE,
                    note=follows,
                )

    def add(self, merged: Row, translation_replaced: bool) -> None:
        """Add the row(s) for one confirmed finding, if it is a data fix.

        ``translation_replaced`` says that another word takes this one's place.
        """
        lemma = get_lemma_by_guid(self.session, merged["guid"])
        if lemma is None:
            return
        field, old = merged["field"], merged["current_value"]
        first, second = merged["fix_reviewer_1"], merged["fix_reviewer_2"]
        current = merged["in_database_now"] == "yes"
        ready = current and bool(second) and first == second
        new = second or first

        if field == "definition":
            if current and new and new != DELETE:
                self._add(merged, "set_definition", ready=ready, old=old, new=new)
        elif field == "translation":
            if current and new and new != DELETE:
                action = "respell_translation" if is_respelling(old, new) else "set_translation"
                self._add(merged, action, ready=ready, old=old, new=new)
        elif translation_replaced:
            return  # Replacing the translation clears the old word's facts and forms.
        elif field in COMPARISON_FIELDS and new in (DELETE, NOT_APPLICABLE):
            if merged["language"] == ENGLISH:
                # English builds its degrees from gradability, so nothing is
                # stored under the reported field and it has no current value.
                ready = first in (DELETE, NOT_APPLICABLE) and second in (DELETE, NOT_APPLICABLE)
                gradability = self._fact(lemma, ENGLISH, "gradability")
                if gradability != "non_gradable":
                    self._add(
                        merged,
                        "set_fact",
                        ready=ready,
                        field="gradability",
                        old=gradability,
                        new="non_gradable",
                    )
            self._add(merged, "not_comparable", ready=ready, note="cannot be compared")
            if merged["language"] == ENGLISH:
                self._add(merged, "sync_forms", ready=ready, note="cannot be compared")
        elif "variant" in field:
            for variant_kind in self._variant_kinds(lemma, merged["language"], old):
                self._add(
                    merged,
                    "delete_variant",
                    ready=first == second == DELETE,
                    field=variant_kind,
                    old=old,
                )
        elif field == "forms":
            # Only right once someone has checked that the rules build the word correctly.
            self._add(merged, "sync_forms", ready=False)
        elif current and new:
            self._add_fact(merged, lemma, ready=ready, new="" if new == DELETE else new)

    def _variant_kinds(self, lemma: Lemma, language: str, variant_key: str) -> List[str]:
        variants = self.session.query(VariantForm).filter_by(
            lemma_id=lemma.id, language_code=language, variant_key=variant_key
        )
        return sorted({variant.variant_kind for variant in variants})

    def finish(self) -> List[Row]:
        """The rows, with a new measure word taken out of its own alternates."""
        alternates = {
            row["guid"]: row for row in self.rows if row["field"] == "measure_words_alternates"
        }
        for row in [r for r in self.rows if r["field"] == "measure_words"]:
            lemma = get_lemma_by_guid(self.session, row["guid"])
            existing = alternates.get(row["guid"])
            if lemma is None:
                continue
            stored = self._fact(lemma, "zh", "measure_words_alternates")
            listed = existing["new_value"] if existing else stored
            words = [word.strip() for word in listed.split(",") if word.strip()]
            if row["new_value"] not in words:
                continue
            kept = ", ".join(word for word in words if word != row["new_value"]) or "none"
            if existing:
                existing["new_value"] = kept
            else:
                self.rows.append(
                    {
                        **row,
                        "field": "measure_words_alternates",
                        "old_value": stored,
                        "new_value": kept,
                        "note": "follows from measure_words",
                    }
                )
        return self.rows


def merge_findings(session: Session, items: List[Row], verdicts: Dict[str, Row]) -> List[Row]:
    """One row per finding with both answers, confirmed and severe ones first."""
    merged: List[Row] = []
    for item in items:
        finding, row, verdict = item["finding"], item["row"], verdicts[item["id"]]
        field = finding["field"]
        language = ENGLISH if field == "definition" else finding["language"]
        current = as_text(finding["current_value"])
        lemma = get_lemma_by_guid(session, finding["guid"])
        stored = stored_value(session, lemma, language, field) if lemma else None
        merged.append(
            {
                "verdict": verdict["verdict"],
                "severity": verdict.get("severity") or finding["severity"],
                "language": language,
                "guid": finding["guid"],
                "level": row["level"],
                "english": row["en"],
                "field": field,
                "current_value": current,
                "fix_reviewer_1": as_text(finding["suggested_value"]),
                "fix_reviewer_2": as_text(verdict.get("suggested_value")),
                "in_database_now": (
                    "not checked"
                    if stored is None
                    else "yes" if as_text(stored) == current else "NO"
                ),
                "reason": as_text(finding["reason"]),
                "second_note": as_text(verdict.get("note")),
            }
        )
    merged.sort(
        key=lambda row: (
            VERDICT_ORDER.get(row["verdict"], 1),
            row["language"],
            row["field"],
            SEVERITY_ORDER.get(row["severity"], 1),
            row["guid"],
        )
    )
    return merged


def merge(session: Session, work_dir: Path, output: Path) -> Tuple[List[Row], List[Row]]:
    """Write the findings and fixes TSVs; returns the rows of each."""
    items: List[Row] = []
    verdicts: Dict[str, Row] = {}
    for path in sorted((work_dir / "second").glob("*.jsonl")):
        if path.name.endswith(".verdicts.jsonl"):
            verdicts.update({verdict["id"]: verdict for verdict in read_jsonl(path)})
        else:
            items.extend(read_jsonl(path))
    unanswered = [item["id"] for item in items if item["id"] not in verdicts]
    if unanswered:
        raise ValueError(f"{len(unanswered)} findings have no verdict: {unanswered[:10]}")

    controls = set(read_json(key_dir(work_dir) / "controls.json"))
    accepted = [control for control in sorted(controls) if verdicts[control]["verdict"] == "agree"]
    print(f"False findings accepted: {len(accepted)} of {len(controls)} {accepted or ''}")

    merged = merge_findings(
        session, [item for item in items if item["id"] not in controls], verdicts
    )
    confirmed = [row for row in merged if row["verdict"] == "agree"]
    # A respelling keeps the word's facts, and an agreed deletion writes no row,
    # so neither makes the other findings about the word redundant.
    replaced = {
        (row["guid"], row["language"])
        for row in confirmed
        if row["field"] == "translation"
        and row["in_database_now"] == "yes"
        and row["fix_reviewer_1"] == row["fix_reviewer_2"]
        and row["fix_reviewer_2"] not in ("", DELETE)
        and not is_respelling(row["current_value"], row["fix_reviewer_2"])
    }
    builder = FixBuilder(session)
    for row in confirmed:
        builder.add(row, (row["guid"], row["language"]) in replaced)
    fixes = builder.finish()

    findings_path = output.with_name(output.name + "_findings.tsv")
    fixes_path = output.with_name(output.name + "_fixes.tsv")
    write_tsv(findings_path, FINDINGS_COLUMNS, merged)
    write_tsv(fixes_path, FIX_COLUMNS, fixes)

    print(f"Verdicts: {dict(Counter(row['verdict'] for row in merged))}")
    for language in sorted({row["language"] for row in confirmed}):
        lemmas = {
            row["guid"]
            for row in confirmed
            if row["language"] == language and row["severity"] != "low"
        }
        print(f"  {language}: {len(lemmas)} lemmas with a confirmed high or medium problem")
    rules = [row for row in confirmed if row["field"] == "generated_forms"]
    if rules:
        print(f"{len(rules)} confirmed problems are in generated forms: fix the code or the facts")
    print(f"{findings_path}: {len(merged)} findings")
    print(f"{fixes_path}: {len(fixes)} fixes, {sum(r['apply'] == 'yes' for r in fixes)} ready")
    return merged, fixes


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    steps = parser.add_subparsers(dest="step", required=True)

    build_parser = steps.add_parser("build", help="Cut shards from the current database")
    build_parser.add_argument("--min-level", type=int, required=True)
    build_parser.add_argument("--max-level", type=int, required=True)
    build_parser.add_argument(
        "--language",
        action="append",
        choices=REVIEW_LANGUAGES,
        help="Repeatable; es includes es-419 (default: English and tier 1)",
    )
    build_parser.add_argument("--shard-size", type=int, default=DEFAULT_SHARD_SIZE)
    build_parser.add_argument(
        "--exclude-subtype",
        action="append",
        default=[],
        help="Leave out a subtype already reviewed, e.g. adjectives/color (repeatable)",
    )
    second_parser = steps.add_parser("second-opinion", help="Score, and prepare the second pass")
    merge_parser = steps.add_parser("merge", help="Write the findings and fixes TSVs")
    merge_parser.add_argument(
        "--output", type=Path, required=True, help="Path prefix, e.g. release_review/L100_199"
    )
    for step_parser in (build_parser, second_parser, merge_parser):
        step_parser.add_argument("work_dir", type=Path, help="Folder for this review")
    args = parser.parse_args(argv)
    logging.getLogger().setLevel(logging.WARNING)

    work_dir: Path = args.work_dir.resolve()
    if args.step == "second-opinion":
        second_opinion(work_dir)
        return 0
    if args.step == "build" and args.shard_size < 1:
        parser.error("--shard-size must be at least 1")

    session = create_session(DataSourceConfig())
    try:
        if args.step == "build":
            build(
                session,
                work_dir,
                min_level=args.min_level,
                max_level=args.max_level,
                groups=list(dict.fromkeys(args.language or DEFAULT_LANGUAGES)),
                shard_size=args.shard_size,
                exclude_subtypes=args.exclude_subtype,
            )
        else:
            merge(session, work_dir, args.output)
    finally:
        session.rollback()
        session.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())

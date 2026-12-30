"""A sharded review round-trips: shards out, findings in, only real fixes in the TSV."""

import csv
import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any, Dict, List, Set

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from quality import release_review
from scripts.apply_review_fixes import REQUIRED_COLUMNS, read_rows
from storage.crud.grammar_fact import add_grammar_fact
from storage.models.schema import Base, DerivativeForm, Lemma, LemmaTranslation

WORDS = ["maison", "école", "église", "forêt", "hôtel", "marché", "musée", "théâtre"]
WORDS += [f"mot{number}" for number in range(12)]


@pytest.fixture
def session() -> Iterator[Session]:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    with Session(engine) as open_session:
        for number, word in enumerate(WORDS, 1):
            lemma = Lemma(
                lemma_text=f"word{number}",
                definition_text=f"Definition {number}.",
                pos_type="noun",
                pos_subtype="building_structure",
                guid=f"N07_{number:03d}",
                difficulty_level=5,
            )
            open_session.add(lemma)
            open_session.flush()
            open_session.add(
                LemmaTranslation(lemma_id=lemma.id, language_code="fr", translation=word)
            )
            add_grammar_fact(open_session, lemma.id, "fr", "grammatical_gender", "masculine")
            open_session.add(
                DerivativeForm(
                    lemma_id=lemma.id,
                    language_code="en",
                    grammatical_form="noun/en_singular",
                    derivative_form_text=f"word{number}",
                    is_base_form=True,
                    ipa_pronunciation="/wɜrd/",
                )
            )
        open_session.flush()
        yield open_session
    engine.dispose()


def _build(session: Session, work_dir: Path) -> Dict[str, Dict[str, Any]]:
    return release_review.build(
        session, work_dir, min_level=1, max_level=30, groups=["en", "fr"], shard_size=50
    )


def _finding(guid: str, field: str, current: str, suggested: str) -> Dict[str, str]:
    return {
        "guid": guid,
        "language": "fr",
        "field": field,
        "current_value": current,
        "problem_type": "wrong_fact",
        "severity": "high",
        "suggested_value": suggested,
        "reason": "Wrong.",
    }


def _review(work_dir: Path, findings: List[Dict[str, str]]) -> None:
    """Answer as a reviewer who read every row and found *findings* in French."""
    for shard, info in json.loads((work_dir / "manifest.json").read_text()).items():
        folder = work_dir / "findings"
        release_review.write_jsonl(
            folder / f"{shard}.jsonl", findings if info["group"] == "fr" else []
        )
        release_review.write_json(
            folder / f"{shard}.coverage.json", {"rows_reviewed": info["rows"]}
        )


def test_shards_leave_out_pronunciation(session: Session, tmp_path: Path) -> None:
    work_dir = tmp_path / "review"
    manifest = _build(session, work_dir)
    assert {info["group"] for info in manifest.values()} == {"en", "fr"}
    for path in (work_dir / "shards").iterdir():
        assert "ipa" not in path.read_text(encoding="utf-8")


def test_planted_errors_are_kept_away_from_the_reviewers(session: Session, tmp_path: Path) -> None:
    work_dir = tmp_path / "review"
    _build(session, work_dir)
    planted = json.loads((tmp_path / "review-key" / "planted.json").read_text(encoding="utf-8"))
    assert {plant["field"] for plant in planted} == {"translation", "grammatical_gender"}
    assert not list(work_dir.rglob("planted*"))
    with pytest.raises(ValueError, match="already holds a review"):
        _build(session, work_dir)


def test_unreviewed_shard_stops_the_second_pass(session: Session, tmp_path: Path) -> None:
    work_dir = tmp_path / "review"
    _build(session, work_dir)
    with pytest.raises(ValueError, match="Review incomplete"):
        release_review.second_opinion(work_dir)


def test_only_agreed_findings_on_real_data_become_fixes(
    session: Session, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    work_dir = tmp_path / "review"
    _build(session, work_dir)
    planted = json.loads((tmp_path / "review-key" / "planted.json").read_text(encoding="utf-8"))
    altered = {plant["guid"] for plant in planted}
    agreed, reworded, rejected, spoken = [
        f"N07_{number:03d}"
        for number in range(1, len(WORDS) + 1)
        if f"N07_{number:03d}" not in altered
    ][:4]
    reworded_word = WORDS[int(reworded[-3:]) - 1]
    findings = [
        _finding(agreed, "grammatical_gender", "masculine", "feminine"),
        _finding(reworded, "translation", reworded_word, "bâtiment"),
        _finding(rejected, "grammatical_gender", "masculine", "feminine"),
        _finding(spoken, "ipa", "/x/", "/y/"),
        *(_finding(p["guid"], p["field"], p["planted"], p["original"]) for p in planted),
    ]
    _review(work_dir, findings)
    release_review.second_opinion(work_dir)
    assert f"caught: {len(planted)} of {len(planted)}" in capsys.readouterr().out

    answers = {agreed: ("agree", "feminine"), reworded: ("agree", "édifice")}
    for path in list((work_dir / "second").glob("*.jsonl")):
        verdicts = []
        for item in release_review.read_jsonl(path):
            verdict, fix = answers.get(item["finding"]["guid"], ("keep", ""))
            verdicts.append({"id": item["id"], "verdict": verdict, "suggested_value": fix})
        release_review.write_jsonl(path.with_suffix(".verdicts.jsonl"), verdicts)
    merged, fixes = release_review.merge(session, work_dir, tmp_path / "out" / "L1_30")

    assert {row["guid"] for row in merged} == {agreed, reworded, rejected}
    assert {(row["guid"], row["action"], row["apply"]) for row in fixes} == {
        (agreed, "set_fact", "yes"),
        (reworded, "set_translation", ""),
    }
    fixes_path = tmp_path / "out" / "L1_30_fixes.tsv"
    with fixes_path.open(encoding="utf-8") as handle:
        assert REQUIRED_COLUMNS <= set(csv.DictReader(handle, delimiter="\t").fieldnames or ())
    assert [row["guid"] for row in read_rows(fixes_path)] == [agreed]


@pytest.mark.parametrize(
    ("translation_fix", "expected"),
    [
        ("Maison", {"respell_translation", "set_fact"}),
        ("bâtiment", {"set_translation"}),
        (release_review.DELETE, {"set_fact"}),
    ],
)
def test_fact_fix_is_dropped_only_when_the_word_is_replaced(
    session: Session, tmp_path: Path, translation_fix: str, expected: Set[str]
) -> None:
    second = tmp_path / "second"
    row = {"level": 5, "en": "word1"}
    findings = [
        _finding("N07_001", "translation", "maison", translation_fix),
        _finding("N07_001", "grammatical_gender", "masculine", "feminine"),
    ]
    items = [{"id": f"fr-{n}", "finding": f, "row": row} for n, f in enumerate(findings)]
    verdicts = [
        {"id": f"fr-{n}", "verdict": "agree", "suggested_value": f["suggested_value"]}
        for n, f in enumerate(findings)
    ]
    release_review.write_jsonl(second / "fr.jsonl", items)
    release_review.write_jsonl(second / "fr.verdicts.jsonl", verdicts)
    release_review.write_json(release_review.key_dir(tmp_path) / "controls.json", [])

    _, fixes = release_review.merge(session, tmp_path, tmp_path / "out" / "L1")
    assert {fix["action"] for fix in fixes} == expected
    assert all(fix["apply"] == "yes" for fix in fixes)

"""Merges start only when the backup covers the server's database."""

from pathlib import Path
from typing import Any, Dict, Optional

import pytest
import requests

from scripts import merge_duplicate_lemmas


class _Response:
    def __init__(self, info: Dict[str, Any]) -> None:
        self.info = info

    def raise_for_status(self) -> None:
        pass

    def json(self) -> Dict[str, Any]:
        return self.info


def _problem(
    monkeypatch: pytest.MonkeyPatch, database: Path, info: Dict[str, Any], url: str
) -> Optional[str]:
    monkeypatch.setattr(requests, "get", lambda *args, **kwargs: _Response(info))
    return merge_duplicate_lemmas.find_server_problem(url, database)


def test_only_a_local_server_on_the_same_database_is_accepted(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    database = (tmp_path / "words.sqlite").resolve()
    local = "http://localhost:5555"
    same = {"sqlite_path": str(database)}
    other = {"sqlite_path": str(tmp_path / "other.sqlite")}
    assert _problem(monkeypatch, database, same, local) is None
    assert "but the backup" in (_problem(monkeypatch, database, other, local) or "")
    assert "SQLite" in (_problem(monkeypatch, database, {"backend_type": "postgres"}, local) or "")
    remote = _problem(monkeypatch, database, same, "http://words.example:5555")
    assert "not on this machine" in (remote or "")


def test_mismatch_stops_before_the_backup_and_the_merges(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    pairs = tmp_path / "pairs.tsv"
    pairs.write_text("apply\tkeep_guid\tremove_guid\nyes\tN01_001\tN01_002\n", encoding="utf-8")

    def fail(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("must not run")

    monkeypatch.setattr(merge_duplicate_lemmas, "find_server_problem", lambda *args: "mismatch")
    monkeypatch.setattr(merge_duplicate_lemmas, "create_backup", fail)
    monkeypatch.setattr(merge_duplicate_lemmas, "merge", fail)
    assert merge_duplicate_lemmas.main([str(pairs), "--execute"]) == 1

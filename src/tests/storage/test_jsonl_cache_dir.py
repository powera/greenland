"""Tests for the JSONL backend's temporary query-cache directories."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

from storage.backend.jsonl import JSONLStorage
from storage.backend.jsonl.cache_dir import (
    CACHE_DIR_PREFIX,
    _owner_pid,
    create_cache_dir,
    sweep_stale_cache_dirs,
)


def _dead_pid() -> int:
    """Return the PID of a process that has already exited."""
    proc = subprocess.Popen([sys.executable, "-c", "pass"])
    proc.wait()
    return proc.pid


def test_owner_pid_parses_new_names_only() -> None:
    assert _owner_pid(f"{CACHE_DIR_PREFIX}1234-abcd") == 1234
    assert _owner_pid(f"{CACHE_DIR_PREFIX}g0uizhyz") is None
    assert _owner_pid(f"{CACHE_DIR_PREFIX}12ab-cd") is None
    assert _owner_pid("other-1234-abcd") is None


def test_sweep_removes_only_dead_owner_dirs(tmp_path: Path) -> None:
    dead = tmp_path / f"{CACHE_DIR_PREFIX}{_dead_pid()}-dead"
    mine = tmp_path / f"{CACHE_DIR_PREFIX}{os.getpid()}-mine"
    legacy = tmp_path / f"{CACHE_DIR_PREFIX}g0uizhyz"
    unrelated = tmp_path / "something-else-1-x"
    for directory in (dead, mine, legacy, unrelated):
        directory.mkdir()
    (dead / "cache.sqlite").write_bytes(b"x")

    removed = sweep_stale_cache_dirs(tmp_path)

    assert removed == [dead]
    assert not dead.exists()
    assert mine.exists()
    assert legacy.exists()
    assert unrelated.exists()


def test_create_cache_dir_names_owner_pid(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    stale = tmp_path / f"{CACHE_DIR_PREFIX}{_dead_pid()}-old"
    stale.mkdir()

    cache_dir = create_cache_dir()
    try:
        assert _owner_pid(Path(cache_dir.name).name) == os.getpid()
        assert not stale.exists()
    finally:
        cache_dir.cleanup()


def test_storage_close_deletes_cache_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    temp_root = tmp_path / "tmp"
    temp_root.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(temp_root))
    storage = JSONLStorage(str(tmp_path / "release"))
    storage.ensure_initialized()

    session = storage.create_session()
    session._get_sqlite_session()  # type: ignore[attr-defined]
    session.close()
    assert storage._sqlite_cache_dir is not None
    cache_path = Path(storage._sqlite_cache_dir.name)
    assert cache_path.exists()

    storage.close()

    assert not cache_path.exists()
    assert storage._sqlite_cache_dir is None
    assert storage._cached_sqlite_engine is None

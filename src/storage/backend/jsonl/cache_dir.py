"""Scratch directories for the JSONL backend's SQLite query cache.

Each JSONLStorage loads the release into a disposable SQLite file in the
system temporary directory. TemporaryDirectory removes it on a normal
interpreter exit, but not on os._exit (the Barsukas restart path), SIGKILL or a
crash, and long-running servers leaked one directory per restart.

The owning PID is therefore part of the directory name, and creating a new
cache first removes any cache directory whose owner is no longer running.
"""

import logging
import os
import shutil
import tempfile
from pathlib import Path
from typing import List, Optional

logger = logging.getLogger(__name__)

CACHE_DIR_PREFIX = "greenland-jsonl-"


def _pid_is_alive(pid: int) -> bool:
    """Return whether a process with this PID exists on this host."""
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        # Exists, but belongs to another user.
        return True
    return True


def _owner_pid(dir_name: str) -> Optional[int]:
    """Parse the owner PID from a cache directory name, or None if absent.

    Directories from before the PID was added (greenland-jsonl-<random>) have
    no PID and return None.
    """
    if not dir_name.startswith(CACHE_DIR_PREFIX):
        return None
    pid_text, sep, _random_part = dir_name[len(CACHE_DIR_PREFIX) :].partition("-")
    if not sep or not pid_text.isdigit():
        return None
    return int(pid_text)


def sweep_stale_cache_dirs(temp_root: Optional[Path] = None) -> List[Path]:
    """Delete cache directories whose owning process has exited.

    Only directories owned by the current user and named with a PID are
    considered. Directories without a PID (the old naming) are left alone,
    since a live process may still be using one.

    Args:
        temp_root: Directory to sweep; defaults to tempfile.gettempdir().

    Returns:
        The directories that were removed.
    """
    root = temp_root if temp_root is not None else Path(tempfile.gettempdir())
    removed: List[Path] = []
    my_pid = os.getpid()
    my_uid = os.getuid()
    try:
        candidates = list(root.glob(f"{CACHE_DIR_PREFIX}*"))
    except OSError as exc:
        logger.warning("Could not list %s for stale JSONL caches: %s", root, exc)
        return removed

    for candidate in candidates:
        owner_pid = _owner_pid(candidate.name)
        if owner_pid is None or owner_pid == my_pid:
            continue
        try:
            if not candidate.is_dir() or candidate.is_symlink():
                continue
            if candidate.stat().st_uid != my_uid:
                continue
        except OSError:
            continue
        if _pid_is_alive(owner_pid):
            continue
        try:
            shutil.rmtree(candidate)
        except OSError as exc:
            logger.warning("Could not remove stale JSONL cache %s: %s", candidate, exc)
            continue
        removed.append(candidate)

    if removed:
        logger.info("Removed %d stale JSONL cache directories from %s", len(removed), root)
    return removed


def create_cache_dir() -> "tempfile.TemporaryDirectory[str]":
    """Sweep stale caches, then create this process's cache directory."""
    sweep_stale_cache_dirs()
    return tempfile.TemporaryDirectory(prefix=f"{CACHE_DIR_PREFIX}{os.getpid()}-")

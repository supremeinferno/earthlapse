"""A small on-disk cache, so running the same place again downloads nothing twice.

It lives in ~/.cache/earthlapse (or $EARTHLAPSE_CACHE) and is safe to delete at any time.
"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
import time
from collections.abc import Callable
from pathlib import Path
from typing import IO, Any

import numpy as np


def default_root() -> Path:
    custom = os.environ.get("EARTHLAPSE_CACHE")
    if custom:
        return Path(custom).expanduser()
    base = os.environ.get("XDG_CACHE_HOME")
    return (Path(base) if base else Path.home() / ".cache") / "earthlapse"


def make_key(*parts: object) -> str:
    """A short, stable file name for anything we can describe with a few values."""
    return hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:24]


class Cache:
    def __init__(self, enabled: bool = True, root: Path | None = None) -> None:
        self.enabled = enabled
        self.root = root or default_root()

    def _path(self, kind: str, key: str, suffix: str) -> Path:
        return self.root / kind / f"{key}{suffix}"

    @staticmethod
    def _write(path: Path, write: Callable[[IO[bytes]], object]) -> None:
        # Write to a temporary file, then rename: a run killed halfway never leaves a broken entry.
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp-")
        try:
            with os.fdopen(fd, "wb") as f:
                write(f)
            os.replace(tmp, path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise

    def get_json(self, kind: str, key: str, max_age_s: float | None = None) -> Any | None:
        if not self.enabled:
            return None
        path = self._path(kind, key, ".json")
        try:
            if max_age_s is not None and time.time() - path.stat().st_mtime > max_age_s:
                return None
            return json.loads(path.read_text())
        except Exception:  # missing or damaged entry: just fetch again
            return None

    def put_json(self, kind: str, key: str, value: Any) -> None:
        if self.enabled:
            self._write(self._path(kind, key, ".json"), lambda f: f.write(json.dumps(value).encode()))

    def get_array(self, kind: str, key: str) -> np.ndarray | None:
        if not self.enabled:
            return None
        try:
            with np.load(self._path(kind, key, ".npz"), allow_pickle=False) as data:
                return data["a"]
        except Exception:  # missing or damaged entry: just fetch again
            return None

    def put_array(self, kind: str, key: str, array: np.ndarray) -> None:
        if self.enabled:
            self._write(self._path(kind, key, ".npz"), lambda f: np.savez_compressed(f, a=array))

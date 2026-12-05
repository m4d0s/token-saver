"""Хранилище оригиналов: полный вывод сохраняется до любого сокращения (ТЗ, принцип 8)."""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any, Dict, Optional


def originals_dir(state: Path) -> Path:
    d = state / "originals"
    d.mkdir(parents=True, exist_ok=True)
    return d


def save(state: Path, text: str, meta: Dict[str, Any]) -> Path:
    """Сохранить оригинал и метаданные. Возвращает путь к файлу с оригиналом.

    Исключение здесь обязано остановить сокращение: без сохранённого оригинала
    сокращать нельзя.
    """
    digest = hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()[:12]
    oid = time.strftime("%Y%m%d-%H%M%S") + "-" + digest
    d = originals_dir(state)
    path = d / f"{oid}.txt"
    path.write_text(text, encoding="utf-8", errors="replace")
    if path.stat().st_size < len(text.encode("utf-8", "replace")):
        raise OSError("original was not fully written")
    (d / f"{oid}.json").write_text(json.dumps(meta, ensure_ascii=False), encoding="utf-8")
    return path


def find(state: Path, oid: str) -> Optional[Path]:
    d = originals_dir(state)
    exact = d / f"{oid}.txt"
    if exact.exists():
        return exact
    matches = sorted(d.glob(f"*{oid}*.txt"))
    return matches[-1] if len(matches) == 1 else None


def prune(state: Path, retention_days: float, max_mb: float) -> int:
    """Удалить старые оригиналы. Возвращает число удалённых файлов."""
    d = originals_dir(state)
    files = sorted(d.glob("*.txt"), key=lambda p: p.stat().st_mtime)
    cutoff = time.time() - retention_days * 86400
    total = sum(p.stat().st_size for p in files)
    removed = 0
    for p in files:
        if p.stat().st_mtime >= cutoff and total <= max_mb * 1024 * 1024:
            break
        total -= p.stat().st_size
        for f in (p, p.with_suffix(".json")):
            try:
                f.unlink()
            except OSError:
                pass
        removed += 1
    return removed


def clear(state: Path) -> int:
    return prune(state, retention_days=-1, max_mb=0)

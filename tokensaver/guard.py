"""Изоляция ошибок и автоматическое отключение отдельных алгоритмов (ТЗ, раздел 7).

Каждый алгоритм имеет свой «предохранитель»:
  * исключение или провал проверки фиксируется как проблема;
  * PROBLEM_LIMIT проблем за окно WINDOW_S отключают алгоритм на COOLDOWN_S;
  * после паузы алгоритм возвращается в работу сам (пробный режим);
  * критическая ошибка (например, не удалось сохранить оригинал) отключает
    алгоритм до ручного `tokensaver enable <alg>`.
Остальные алгоритмы и плагин в целом продолжают работать.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict

PROBLEM_LIMIT = 3
WINDOW_S = 6 * 3600
COOLDOWN_S = 3600


def _path(state: Path) -> Path:
    return state / "guard.json"


def _load(state: Path) -> Dict[str, Any]:
    try:
        data = json.loads(_path(state).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _save(state: Path, data: Dict[str, Any]) -> None:
    tmp = _path(state).with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(_path(state))


def allowed(state: Path, alg: str) -> bool:
    entry = _load(state).get(alg, {})
    if entry.get("manual_off"):
        return False
    return float(entry.get("disabled_until", 0)) <= time.time()


def problem(state: Path, alg: str, reason: str, critical: bool = False) -> bool:
    """Зафиксировать проблему. Вернуть True, если алгоритм теперь отключён."""
    data = _load(state)
    entry = data.setdefault(alg, {})
    now = time.time()
    recent = [t for t in entry.get("problems", []) if now - t < WINDOW_S] + [now]
    entry["problems"] = recent
    entry["last_reason"] = reason
    disabled = False
    if critical:
        entry["manual_off"] = True
        disabled = True
    elif len(recent) >= PROBLEM_LIMIT:
        entry["disabled_until"] = now + COOLDOWN_S
        entry["problems"] = []
        disabled = True
    _save(state, data)
    return disabled


def set_manual(state: Path, alg: str, off: bool) -> None:
    data = _load(state)
    entry = data.setdefault(alg, {})
    entry["manual_off"] = off
    if not off:
        entry["disabled_until"] = 0
        entry["problems"] = []
    _save(state, data)


def status(state: Path) -> Dict[str, Any]:
    return _load(state)

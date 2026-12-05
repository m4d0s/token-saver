"""Локальная статистика (ТЗ, раздел 8). Ничего не отправляется наружу.

Разделяются два вида данных:
  * estimated — оценка по объёму текста (символы / 4). Это НЕ доказательство экономии;
  * confirmed — фактические токены из журналов платформы (см. usage.py).
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict, Iterable, List

CHARS_PER_TOKEN = 4.0


def est_tokens(chars: int) -> int:
    return int(round(chars / CHARS_PER_TOKEN))


def record(state: Path, event: Dict[str, Any]) -> None:
    event = dict(event)
    event.setdefault("ts", time.time())
    with open(state / "events.jsonl", "a", encoding="utf-8") as fh:
        fh.write(json.dumps(event, ensure_ascii=False) + "\n")


def events(state: Path, since: float = 0.0) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    try:
        with open(state / "events.jsonl", "r", encoding="utf-8") as fh:
            for line in fh:
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if isinstance(ev, dict) and ev.get("ts", 0) >= since:
                    out.append(ev)
    except OSError:
        pass
    return out


def summarize(evs: Iterable[Dict[str, Any]]) -> Dict[str, Any]:
    s: Dict[str, Any] = {
        "condensed": 0, "passthrough": 0, "errors": 0, "original_fetches": 0,
        "chars_before": 0, "chars_after": 0, "potential_chars_saved": 0,
        "overhead_ms": 0.0, "passthrough_reasons": {},
        "sessions": {},
    }
    for ev in evs:
        kind = ev.get("event")
        s["overhead_ms"] += float(ev.get("ms", 0) or 0)
        if kind == "condensed":
            s["condensed"] += 1
            s["chars_before"] += ev.get("chars_before", 0)
            s["chars_after"] += ev.get("chars_after", 0)
        elif kind == "potential":
            s["potential_chars_saved"] += ev.get("chars_before", 0) - ev.get("chars_after", 0)
        elif kind == "passthrough":
            s["passthrough"] += 1
            r = ev.get("reason", "?")
            s["passthrough_reasons"][r] = s["passthrough_reasons"].get(r, 0) + 1
        elif kind == "error":
            s["errors"] += 1
        elif kind == "original_fetch":
            s["original_fetches"] += 1
        elif kind == "session_usage":
            # Последняя запись по сессии содержит её итог.
            s["sessions"][ev.get("session_id", "?")] = ev
    s["est_tokens_saved"] = est_tokens(s["chars_before"] - s["chars_after"])
    s["est_tokens_potential"] = est_tokens(s["potential_chars_saved"])
    s["fetch_rate"] = (s["original_fetches"] / s["condensed"]) if s["condensed"] else 0.0
    usage: Dict[str, int] = {}
    for sess in s["sessions"].values():
        for k, v in (sess.get("usage") or {}).items():
            if isinstance(v, (int, float)):
                usage[k] = usage.get(k, 0) + int(v)
    s["confirmed_usage"] = usage
    return s

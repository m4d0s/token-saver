"""Автоматическая адаптация порога сокращения обычным кодом (ТЗ, 6.2).

Единственный адаптируемый параметр V1 — threshold_chars, только в пределах
[threshold_min, threshold_max] выбранного профиля. Логика:
  * меньше MIN_SAMPLES сокращений — ничего не меняем (мало статистики);
  * модель часто открывает оригинал (fetch_rate > HIGH) — сокращаем реже: порог x1.5;
  * оригинал почти не нужен (fetch_rate < LOW) — порог x0.8;
  * ключи из config["locked"] и режим adaptation=fixed не трогаем;
  * режим recommend только пишет рекомендацию; любое изменение журналируется.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, Dict, Optional

from . import stats

MIN_SAMPLES = 20
HIGH = 0.25
LOW = 0.05
WINDOW_S = 7 * 86400


def _path(state: Path) -> Path:
    return state / "adapt.json"


def load(state: Path) -> Dict[str, Any]:
    try:
        data = json.loads(_path(state).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def apply(cfg: Dict[str, Any], state: Path) -> Dict[str, Any]:
    """Наложить адаптированные значения на конфиг (если разрешено)."""
    if cfg.get("adaptation") != "auto" or "threshold_chars" in cfg.get("locked", []):
        return cfg
    value = load(state).get("threshold_chars")
    if isinstance(value, int):
        cfg = dict(cfg)
        cfg["threshold_chars"] = max(cfg["threshold_min"], min(cfg["threshold_max"], value))
    return cfg


def step(cfg: Dict[str, Any], state: Path) -> Optional[Dict[str, Any]]:
    """Пересчитать порог по статистике. Вернуть запись об изменении или None."""
    mode = cfg.get("adaptation")
    if mode == "fixed" or "threshold_chars" in cfg.get("locked", []):
        return None
    data = load(state)
    since = max(time.time() - WINDOW_S, float(data.get("last_change_ts", 0)))
    s = stats.summarize(stats.events(state, since=since))
    if s["condensed"] < MIN_SAMPLES:
        return None
    current = int(apply(cfg, state)["threshold_chars"]) if mode == "auto" else int(cfg["threshold_chars"])
    if s["fetch_rate"] > HIGH:
        new = int(current * 1.5)
    elif s["fetch_rate"] < LOW:
        new = int(current * 0.8)
    else:
        return None
    new = max(cfg["threshold_min"], min(cfg["threshold_max"], new))
    if new == current:
        return None
    change = {"ts": time.time(), "param": "threshold_chars", "old": current, "new": new,
              "fetch_rate": round(s["fetch_rate"], 3), "samples": s["condensed"], "mode": mode}
    if mode == "auto":
        data["threshold_chars"] = new
        data["last_change_ts"] = change["ts"]
    else:
        data["recommendation"] = change
    data.setdefault("log", []).append(change)
    data["log"] = data["log"][-50:]
    _path(state).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    return change

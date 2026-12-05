"""Настройки TokenSaver: значения по умолчанию, файлы пользователя и проекта.

Порядок приоритета (последний побеждает):
  DEFAULTS -> ~/.tokensaver/config.json -> <проект>/.tokensaver.json -> переменные окружения.
Ключи из `locked` в пользовательском конфиге не меняются автоматической адаптацией.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, Optional

DEFAULTS: Dict[str, Any] = {
    # Общий выключатель. False = все хуки пропускают данные без изменений.
    "enabled": True,
    # Баланс экономии и качества: conservative | balanced | aggressive.
    "profile": "balanced",
    # Обработка результатов команд: off | adaptive | fixed.
    "output_mode": "adaptive",
    # Адаптация: auto | recommend | fixed.
    "adaptation": "auto",
    # Code Optimizer выключен по умолчанию (ТЗ, раздел 9). В V1 не реализован.
    "code_optimizer": False,
    # Codex: заменять ли вывод команд сокращённым. Codex умеет заменить результат
    # только штатным decision=block с текстом (см. docs/RESEARCH.md). Текст явно
    # говорит модели, что команда выполнена. False = только измерение.
    "codex_replace_output": True,
    # Показывать пользователю короткую строку после каждого сокращения
    # (systemMessage хука: видит человек, в контекст модели не попадает).
    "notify": True,
    # Сворачивать в stack trace серии фреймов библиотек (site-packages, node_modules, java.* …).
    # Фреймы кода проекта и последний фрейм трассы не сворачиваются никогда.
    "fold_library_frames": True,
    # Сколько хранить оригиналы (дней) и максимальный объём хранилища на проект (МБ).
    "originals_retention_days": 14,
    "originals_max_mb": 200,
}

# Параметры профилей. Адаптация двигает threshold_chars только внутри [min, max].
PROFILES: Dict[str, Dict[str, int]] = {
    "conservative": {"threshold_chars": 20000, "threshold_min": 12000, "threshold_max": 60000,
                     "context_lines": 5, "head_lines": 30, "tail_lines": 60, "min_saving_pct": 40},
    "balanced": {"threshold_chars": 8000, "threshold_min": 4000, "threshold_max": 40000,
                 "context_lines": 3, "head_lines": 20, "tail_lines": 40, "min_saving_pct": 30},
    "aggressive": {"threshold_chars": 4000, "threshold_min": 2000, "threshold_max": 20000,
                   "context_lines": 2, "head_lines": 10, "tail_lines": 25, "min_saving_pct": 20},
}


def home_dir() -> Path:
    return Path(os.environ.get("TOKENSAVER_HOME") or Path.home() / ".tokensaver")


def _read_json(path: Path) -> Dict[str, Any]:
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def load(project_root: Optional[Path] = None) -> Dict[str, Any]:
    cfg: Dict[str, Any] = dict(DEFAULTS)
    user = _read_json(home_dir() / "config.json")
    cfg.update(user)
    if project_root is not None:
        cfg.update(_read_json(project_root / ".tokensaver.json"))
    if os.environ.get("TOKENSAVER_DISABLE", "").strip() not in ("", "0", "false"):
        cfg["enabled"] = False
    profile = cfg.get("profile")
    if profile not in PROFILES:
        cfg["profile"] = profile = "balanced"
    merged = dict(PROFILES[profile])
    merged.update({k: v for k, v in cfg.items() if k in PROFILES["balanced"]})
    cfg.update(merged)
    cfg.setdefault("locked", [])
    return cfg

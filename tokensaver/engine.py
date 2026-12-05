"""Общее ядро: решение «сокращать или нет» и fail-open обёртка.

Порядок для одного вывода команды:
  выключено? -> алгоритм отключён предохранителем? -> мал размер? -> защищённое содержимое?
  -> сохранить оригинал -> сократить -> независимая проверка -> добавить ссылку на оригинал.
Любое исключение = вернуть None (платформа покажет оригинал).
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from . import adapt, condense, config, guard, project, stats, store

ALG = "output_condense"


def context(cwd: Optional[str]) -> Tuple[Path, Optional[str], Path, Dict[str, Any]]:
    root, branch = project.identify(cwd)
    state = project.state_dir(root)
    cfg = adapt.apply(config.load(root), state)
    return root, branch, state, cfg


def footer(path: Path, before: int, after: int) -> str:
    return (f"\n[TokenSaver: вывод сокращён с {before} до {after} символов; ошибки, предупреждения и итоги сохранены. "
            f"Полный вывод: {path}]")


def process_output(text: str, command: str, cwd: Optional[str], platform: str,
                   dry_run: bool = False, session_id: Optional[str] = None) -> Optional[str]:
    """Вернуть сокращённый текст или None, если нужно отдать оригинал.

    dry_run=True: ничего не подменяем, только считаем потенциальную экономию.
    """
    t0 = time.monotonic()
    state = None
    try:
        root, branch, state, cfg = context(cwd)
        base = {"platform": platform, "alg": ALG, "branch": branch, "chars_before": len(text)}
        if session_id:
            base["session_id"] = str(session_id)

        def passthrough(reason: str) -> None:
            stats.record(state, dict(base, event="passthrough", reason=reason,
                                     ms=round((time.monotonic() - t0) * 1000, 2)))
            return None

        if not cfg.get("enabled", True) or cfg.get("output_mode") == "off":
            return None  # Полностью выключено: даже не пишем статистику.
        if len(text) < int(cfg["threshold_chars"]):
            return None  # Маленький вывод — обычный случай, не засоряем журнал.
        if not guard.allowed(state, ALG):
            return passthrough("algorithm_disabled")
        reason = condense.is_protected(command or "", text)
        if reason:
            return passthrough(reason)

        res = condense.condense(text, cfg)
        if res is None:
            return passthrough("not_condensable")
        bad = condense.verify(text, res.text, int(cfg["min_saving_pct"]),
                             bool(cfg.get("fold_library_frames", True)))
        if bad:
            if bad != "insufficient_saving":
                guard.problem(state, ALG, bad)
            return passthrough(bad)

        if dry_run:
            stats.record(state, dict(base, event="potential", chars_after=len(res.text),
                                     ms=round((time.monotonic() - t0) * 1000, 2)))
            return None

        try:
            path = store.save(state, text, {"command": command, "platform": platform, "branch": branch,
                                            "cwd": cwd, "ts": time.time()})
        except Exception as exc:  # без оригинала сокращать нельзя
            guard.problem(state, ALG, f"store_failed: {exc}", critical=True)
            return passthrough("store_failed")

        out = res.text + footer(path, len(text), len(res.text))
        stats.record(state, dict(base, event="condensed", chars_after=len(out), original=str(path),
                                 lines_before=res.total_lines, lines_after=res.kept_lines,
                                 ms=round((time.monotonic() - t0) * 1000, 2)))
        _maintenance(state, cfg)
        return out
    except Exception as exc:  # fail-open
        try:
            if state is not None:
                stats.record(state, {"event": "error", "alg": ALG, "platform": platform, "error": repr(exc)[:300]})
                guard.problem(state, ALG, repr(exc)[:300])
        except Exception:
            pass
        return None


def _maintenance(state: Path, cfg: Dict[str, Any]) -> None:
    """Не чаще раза в час: чистка старых оригиналов и шаг адаптации."""
    mark = state / "maintenance.ts"
    try:
        if mark.exists() and time.time() - mark.stat().st_mtime < 3600:
            return
        mark.write_text(str(time.time()), encoding="utf-8")
        store.prune(state, cfg["originals_retention_days"], cfg["originals_max_mb"])
        adapt.step(cfg, state)
    except Exception:
        pass


def note_original_fetch(path: str, cwd: Optional[str], platform: str) -> None:
    """Учесть, что модель открыла сохранённый оригинал (сигнал для адаптации)."""
    try:
        _, _, state, _ = context(cwd)
        if str(store.originals_dir(state).resolve()) in str(Path(path).resolve()):
            stats.record(state, {"event": "original_fetch", "platform": platform, "original": path})
    except Exception:
        pass

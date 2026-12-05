"""Подключение TokenSaver к Codex через пользовательский ~/.codex/hooks.json.

Формат файла (developers.openai.com/codex/hooks): {"hooks": {"<Событие>": [группы]}}.
Существующие хуки пользователя сохраняются; прежние записи TokenSaver заменяются,
поэтому повторный запуск (например, после обновления релиза) безопасен.
"""

from __future__ import annotations

import json
import os
import shlex
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

MARK = " hook codex-"  # признак команды TokenSaver в hooks.json


def hooks_path() -> Path:
    base = os.environ.get("CODEX_HOME") or str(Path.home() / ".codex")
    return Path(base) / "hooks.json"


def entry_script() -> Path:
    return Path(__file__).resolve().parents[1] / "hooks" / "tokensaver.py"


def _cmd(script: Path, name: str) -> str:
    return f"{shlex.quote(sys.executable or 'python3')} {shlex.quote(str(script))} hook {name}"


def tokensaver_hooks(script: Optional[Path] = None) -> Dict[str, List[Dict[str, Any]]]:
    script = script or entry_script()
    return {
        "PostToolUse": [{"matcher": "^Bash$", "hooks": [
            {"type": "command", "command": _cmd(script, "codex-post-tool-use"), "timeout": 10}]}],
        "Stop": [{"hooks": [
            {"type": "command", "command": _cmd(script, "codex-stop"), "async": True, "timeout": 30}]}],
    }


def _is_ours(group: Any) -> bool:
    if not isinstance(group, dict):
        return False
    return any(isinstance(h, dict) and MARK in str(h.get("command", "")) and "tokensaver" in str(h.get("command", ""))
               for h in group.get("hooks") or [])


def _load(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8") or "{}")
    if not isinstance(data, dict):
        raise ValueError(f"{path}: ожидается JSON-объект")
    # Старый пример TokenSaver писал события на верхний уровень без ключа "hooks" — переносим.
    for ev in ("PostToolUse", "Stop"):
        if isinstance(data.get(ev), list):
            data.setdefault("hooks", {}).setdefault(ev, []).extend(data.pop(ev))
    return data


def apply(install: bool = True, path: Optional[Path] = None) -> Path:
    path = path or hooks_path()
    data = _load(path)
    hooks = data.setdefault("hooks", {})
    for ev in list(hooks):
        if isinstance(hooks[ev], list):
            hooks[ev] = [g for g in hooks[ev] if not _is_ours(g)]
            if not hooks[ev]:
                del hooks[ev]
    if install:
        for ev, groups in tokensaver_hooks().items():
            hooks.setdefault(ev, []).extend(groups)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, path)
    return path

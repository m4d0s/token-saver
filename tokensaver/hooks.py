"""Тонкие адаптеры платформ: читают JSON хука из stdin, пишут ответ в stdout.

Правило для всех обработчиков: при любой ошибке — пустой ответ и код 0,
то есть платформа продолжает работать с исходными данными.

Claude Code (docs: code.claude.com/docs/en/hooks):
  PostToolUse(Bash)  -> hookSpecificOutput.updatedToolOutput с сокращённым stdout/stderr;
  PostToolUse(Read)  -> учёт обращений к сохранённым оригиналам;
  Stop / SessionEnd  -> фактические токены из transcript_path (async).
Codex (docs: developers.openai.com/codex/hooks):
  PostToolUse(Bash)  -> по умолчанию только измерение потенциальной экономии (dry run).
                        Codex не умеет подменить результат произвольным значением,
                        только decision=block с текстом; это включается
                        настройкой codex_replace_output=true после согласования.
  Stop / SessionEnd  -> фактические токены из rollout-файла (transcript_path).
"""

from __future__ import annotations

import json
import sys
from typing import Any, Dict, Optional

from . import engine, project, stats, usage


def _read_stdin() -> Optional[Dict[str, Any]]:
    try:
        data = json.loads(sys.stdin.read() or "{}")
        return data if isinstance(data, dict) else None
    except ValueError:
        return None


def _emit(obj: Dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(obj, ensure_ascii=False))


def _command(inp: Dict[str, Any]) -> str:
    ti = inp.get("tool_input")
    if isinstance(ti, dict):
        cmd = ti.get("command") or ti.get("cmd") or ""
        if isinstance(cmd, list):
            cmd = " ".join(map(str, cmd))
        return str(cmd)
    return ""


# ---------------------------------------------------------------- Claude Code

def claude_post_tool_use(inp: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    tool = inp.get("tool_name")
    cwd = inp.get("cwd")
    if tool == "Read":
        ti = inp.get("tool_input") or {}
        if isinstance(ti, dict) and ti.get("file_path"):
            engine.note_original_fetch(str(ti["file_path"]), cwd, "claude")
        return None
    if tool != "Bash":
        return None
    resp = inp.get("tool_response")
    if not isinstance(resp, dict) or resp.get("interrupted") or resp.get("isImage"):
        return None
    if not isinstance(resp.get("stdout"), str):
        return None
    cmd = _command(inp)
    changed = False
    new_resp = dict(resp)
    for key in ("stdout", "stderr"):
        text = resp.get(key)
        if isinstance(text, str) and text:
            out = engine.process_output(text, cmd, cwd, "claude")
            if out is not None:
                new_resp[key] = out
                changed = True
    if not changed:
        return None
    return {"hookSpecificOutput": {"hookEventName": "PostToolUse", "updatedToolOutput": new_resp}}


def _record_session(inp: Dict[str, Any], platform: str) -> None:
    path = inp.get("transcript_path")
    if not path:
        return
    totals = usage.claude_transcript(path) if platform == "claude" else usage.codex_rollout(path)
    if not totals:
        return
    root, _ = project.identify(inp.get("cwd"))
    stats.record(project.state_dir(root), {"event": "session_usage", "platform": platform,
                                           "session_id": inp.get("session_id"), "usage": totals,
                                           "confirmed": True})


def claude_stop(inp: Dict[str, Any]) -> None:
    _record_session(inp, "claude")


# ---------------------------------------------------------------------- Codex

def _codex_text(resp: Any) -> Optional[str]:
    if isinstance(resp, str):
        return resp
    if isinstance(resp, dict):
        for key in ("output", "stdout", "aggregated_output", "formatted_output"):
            if isinstance(resp.get(key), str):
                return resp[key]
    return None


def codex_post_tool_use(inp: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if inp.get("tool_name") != "Bash":
        return None
    text = _codex_text(inp.get("tool_response"))
    if not text:
        return None
    _, _, _, cfg = engine.context(inp.get("cwd"))
    replace = bool(cfg.get("codex_replace_output"))
    out = engine.process_output(text, _command(inp), inp.get("cwd"), "codex", dry_run=not replace)
    if out is None or not replace:
        return None
    # Codex заменяет результат текстом reason; команда уже выполнена и не отменяется.
    return {"decision": "block", "reason": out}


def codex_stop(inp: Dict[str, Any]) -> None:
    _record_session(inp, "codex")


HANDLERS = {
    "claude-post-tool-use": claude_post_tool_use,
    "claude-stop": claude_stop,
    "codex-post-tool-use": codex_post_tool_use,
    "codex-stop": codex_stop,
}


def run(name: str) -> int:
    try:
        inp = _read_stdin()
        handler = HANDLERS.get(name)
        if inp is None or handler is None:
            return 0
        out = handler(inp)
        if out:
            _emit(out)
    except Exception:
        pass  # fail-open: платформа получит исходные данные
    return 0

"""Тонкие адаптеры платформ: читают JSON хука из stdin, пишут ответ в stdout.

Правило для всех обработчиков: при любой ошибке — пустой ответ и код 0,
то есть платформа продолжает работать с исходными данными.

Claude Code (docs: code.claude.com/docs/en/hooks):
  PostToolUse(Bash)  -> hookSpecificOutput.updatedToolOutput с сокращённым stdout/stderr
                        и systemMessage — строка для человека «сокращено X → Y»;
  PostToolUse(Read)  -> учёт обращений к сохранённым оригиналам;
  Stop / SessionEnd  -> фактические токены из transcript_path (async).
Codex (docs: developers.openai.com/codex/hooks):
  PostToolUse(Bash)  -> сокращённый вывод через decision=block (единственный штатный
                        способ заменить результат в Codex); текст начинается с пометки,
                        что команда выполнена. codex_replace_output=false — только измерение.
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
    sid = inp.get("session_id")
    before = after = 0
    new_resp = dict(resp)
    for key in ("stdout", "stderr"):
        text = resp.get(key)
        if isinstance(text, str) and text:
            out = engine.process_output(text, cmd, cwd, "claude", session_id=sid)
            if out is not None:
                new_resp[key] = out
                before += len(text)
                after += len(out)
    if not before:
        return None
    result: Dict[str, Any] = {"hookSpecificOutput": {"hookEventName": "PostToolUse",
                                                     "updatedToolOutput": new_resp}}
    _add_notice(result, cwd, sid, before, after)
    return result


def _add_notice(result: Dict[str, Any], cwd: Optional[str], sid: Any, before: int, after: int) -> None:
    """Строка для человека (systemMessage): в контекст модели не попадает, токенов не тратит."""
    try:
        _, _, state, cfg = engine.context(cwd)
        if not cfg.get("notify", True):
            return
        session = stats.summarize(stats.events(state, session_id=str(sid))) if sid else None
        result["systemMessage"] = stats.notice(before, after, session)
    except Exception:
        pass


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


CODEX_PREFIX = ("[TokenSaver: команда ВЫПОЛНЕНА, это не блокировка. "
                "Ниже её вывод, сокращённый без потери ошибок и итогов.]\n")


def codex_post_tool_use(inp: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    if inp.get("tool_name") != "Bash":
        return None
    text = _codex_text(inp.get("tool_response"))
    if not text:
        return None
    _, _, _, cfg = engine.context(inp.get("cwd"))
    replace = bool(cfg.get("codex_replace_output"))
    sid = inp.get("session_id")
    out = engine.process_output(text, _command(inp), inp.get("cwd"), "codex", dry_run=not replace, session_id=sid)
    if out is None or not replace:
        return None
    # Codex заменяет результат текстом reason; команда уже выполнена и не отменяется,
    # поэтому явно сообщаем модели, что это не запрет, а сокращённый вывод.
    result: Dict[str, Any] = {"decision": "block", "reason": CODEX_PREFIX + out}
    _add_notice(result, inp.get("cwd"), sid, len(text), len(out))
    return result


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

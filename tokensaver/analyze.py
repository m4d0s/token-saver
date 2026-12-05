"""Анализ без вмешательства: повторные чтения файлов, повторные команды и дубли инструкций.

Ничего не меняет и не подменяет: только отчёт, чтобы решить, нужен ли кеш Read
и стоит ли чистить инструкции проекта. Объём в токенах — ОЦЕНКА (символы / 4).

Источники:
  * Claude Code transcript: блоки tool_use (assistant) и tool_result (user), связь по id;
  * Codex rollout: payload.type=function_call / function_call_output, связь по call_id
    (формат официально нестабилен: всё, что не распознано, пропускается);
  * файлы инструкций проекта: CLAUDE.md, AGENTS.md, .claude/CLAUDE.md, CLAUDE.local.md и вложенные.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional, Tuple

from .stats import est_tokens

INSTRUCTION_NAMES = {"CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", "AGENTS.override.md"}
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".tox", "target"}
MIN_PARAGRAPH_CHARS = 40


def _h(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()[:16]


def _result_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    return ""


def _claude_calls(path: str) -> Iterator[Tuple[str, Dict[str, Any], str]]:
    """(tool_name, input, result_text) для каждого вызова инструмента."""
    pending: Dict[str, Tuple[str, Dict[str, Any]]] = {}
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            msg = row.get("message") if isinstance(row, dict) else None
            if not isinstance(msg, dict) or not isinstance(msg.get("content"), list):
                continue
            for b in msg["content"]:
                if not isinstance(b, dict):
                    continue
                if b.get("type") == "tool_use" and b.get("id"):
                    pending[b["id"]] = (str(b.get("name")), b.get("input") or {})
                elif b.get("type") == "tool_result" and b.get("tool_use_id") in pending:
                    name, inp = pending.pop(b["tool_use_id"])
                    yield name, inp, _result_text(b.get("content"))


def _codex_calls(path: str) -> Iterator[Tuple[str, Dict[str, Any], str]]:
    pending: Dict[str, Tuple[str, Dict[str, Any]]] = {}
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            p = row.get("payload") if isinstance(row, dict) else None
            if not isinstance(p, dict):
                continue
            if p.get("type") == "function_call" and p.get("call_id"):
                args = p.get("arguments")
                try:
                    args = json.loads(args) if isinstance(args, str) else (args or {})
                except ValueError:
                    args = {"raw": args}
                pending[p["call_id"]] = (str(p.get("name")), args if isinstance(args, dict) else {})
            elif p.get("type") == "function_call_output" and p.get("call_id") in pending:
                name, args = pending.pop(p["call_id"])
                out = p.get("output")
                if isinstance(out, dict):
                    out = out.get("content") or out.get("output") or ""
                yield name, args, out if isinstance(out, str) else _result_text(out)


def _command(inp: Dict[str, Any]) -> str:
    cmd = inp.get("command") or inp.get("cmd") or ""
    return " ".join(map(str, cmd)) if isinstance(cmd, list) else str(cmd)


def transcript(path: str, platform: str) -> Dict[str, Any]:
    """Повторы в одной сессии: одинаковый файл/команда с одинаковым результатом."""
    calls = _claude_calls(path) if platform == "claude" else _codex_calls(path)
    seen: Dict[Tuple[str, str], Dict[str, Any]] = {}
    total_calls = 0
    total_chars = 0
    try:
        for name, inp, text in calls:
            total_calls += 1
            total_chars += len(text)
            if name == "Read" and inp.get("file_path"):
                key = ("read", f"{inp['file_path']}|{inp.get('offset')}|{inp.get('limit')}")
            elif name in ("Bash", "shell", "exec_command", "local_shell") and _command(inp):
                key = ("command", _command(inp))
            else:
                continue
            entry = seen.setdefault(key, {"calls": 0, "same_result_repeats": 0, "repeat_chars": 0, "hashes": set()})
            entry["calls"] += 1
            h = _h(text)
            if h in entry["hashes"]:
                entry["same_result_repeats"] += 1
                entry["repeat_chars"] += len(text)
            entry["hashes"].add(h)
    except OSError:
        return {}
    repeats = []
    for (kind, target), e in seen.items():
        if e["same_result_repeats"]:
            repeats.append({"kind": kind, "target": target, "calls": e["calls"],
                            "same_result_repeats": e["same_result_repeats"],
                            "est_tokens": est_tokens(e["repeat_chars"])})
    repeats.sort(key=lambda r: -r["est_tokens"])
    return {"platform": platform, "tool_calls": total_calls, "est_tool_result_tokens": est_tokens(total_chars),
            "repeats": repeats, "est_repeat_tokens": sum(r["est_tokens"] for r in repeats),
            "note": "оценка: повтор с тем же результатом — кандидат на экономию, не подтверждённая экономия"}


def instruction_files(root: Path, max_depth: int = 4) -> List[Path]:
    found: List[Path] = []
    base_depth = len(root.parts)
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS and (d == ".claude" or not d.startswith("."))]
        if len(Path(dirpath).parts) - base_depth >= max_depth:
            dirnames[:] = []
        for f in filenames:
            if f in INSTRUCTION_NAMES:
                found.append(Path(dirpath) / f)
    return sorted(found)


def _paragraphs(text: str) -> List[str]:
    return [p.strip() for p in re.split(r"\n\s*\n", text) if len(p.strip()) >= MIN_PARAGRAPH_CHARS]


def _norm(p: str) -> str:
    return re.sub(r"\s+", " ", p.lower()).strip()


def instructions(root: Path) -> Dict[str, Any]:
    """Абзацы, повторяющиеся в нескольких файлах инструкций или внутри одного файла."""
    files = instruction_files(root)
    where: Dict[str, List[str]] = {}
    sample: Dict[str, str] = {}
    sizes = {}
    for f in files:
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        rel = str(f.relative_to(root))
        sizes[rel] = est_tokens(len(text))
        for p in _paragraphs(text):
            k = _norm(p)
            where.setdefault(k, []).append(rel)
            sample.setdefault(k, p)
    dups = []
    for k, locs in where.items():
        if len(locs) > 1:
            dups.append({"files": locs, "est_tokens_each": est_tokens(len(sample[k])),
                         "preview": sample[k][:120].replace("\n", " ")})
    dups.sort(key=lambda d: -d["est_tokens_each"] * (len(d["files"]) - 1))
    return {"files": sizes, "duplicates": dups,
            "est_duplicate_tokens": sum(d["est_tokens_each"] * (len(d["files"]) - 1) for d in dups),
            "note": "файлы не изменяются; удалять дубли стоит вручную, проверив смысл"}


def _codex_cwd(path: Path) -> Optional[str]:
    """cwd из первых строк rollout (session_meta)."""
    try:
        with open(path, "r", encoding="utf-8") as fh:
            for _ in range(5):
                line = fh.readline()
                if '"cwd"' not in line:
                    continue
                row = json.loads(line)
                p = row.get("payload") if isinstance(row, dict) else None
                if isinstance(p, dict) and isinstance(p.get("cwd"), str):
                    return str(Path(p["cwd"]).resolve())
    except (OSError, ValueError):
        return None
    return None


def latest_transcript(root: Path, platform: str) -> Optional[str]:
    """Самый свежий журнал сессии для проекта (best effort)."""
    if platform == "claude":
        d = Path.home() / ".claude" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(root))
        files = list(d.glob("*.jsonl")) if d.is_dir() else []
    else:
        d = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "sessions"
        files = [f for f in d.rglob("*.jsonl") if _codex_cwd(f) == str(root)] if d.is_dir() else []
    return str(max(files, key=lambda p: p.stat().st_mtime)) if files else None

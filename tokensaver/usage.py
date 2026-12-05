"""Фактическое использование токенов из локальных журналов платформ.

Claude Code: transcript .jsonl, строки type=assistant с message.usage
  (input_tokens, cache_creation_input_tokens, cache_read_input_tokens, output_tokens).
  Одно сообщение может встречаться в нескольких строках — дедупликация по message.id.
Codex: rollout .jsonl, события payload.type=token_count с info.total_token_usage
  (input_tokens, cached_input_tokens, output_tokens, reasoning_output_tokens).
  Формат Codex официально не стабилен: при любой неожиданности возвращаем {}.
"""

from __future__ import annotations

import json
from typing import Dict

CLAUDE_KEYS = ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens")
CODEX_KEYS = ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_output_tokens")


def claude_transcript(path: str) -> Dict[str, int]:
    totals = {k: 0 for k in CLAUDE_KEYS}
    seen = set()
    requests = 0
    try:
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                if '"usage"' not in line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                msg = row.get("message") if isinstance(row, dict) else None
                if not isinstance(msg, dict) or not isinstance(msg.get("usage"), dict):
                    continue
                mid = msg.get("id")
                if mid in seen:
                    continue
                seen.add(mid)
                requests += 1
                for k in CLAUDE_KEYS:
                    v = msg["usage"].get(k)
                    if isinstance(v, int):
                        totals[k] += v
    except OSError:
        return {}
    if not requests:
        return {}
    totals["requests"] = requests
    return totals


def codex_rollout(path: str) -> Dict[str, int]:
    last = None
    try:
        with open(path, "r", encoding="utf-8") as fh:
            for line in fh:
                if "token_count" not in line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                payload = row.get("payload") if isinstance(row, dict) else None
                if not isinstance(payload, dict) or payload.get("type") != "token_count":
                    continue
                info = payload.get("info")
                if isinstance(info, dict) and isinstance(info.get("total_token_usage"), dict):
                    last = info["total_token_usage"]
    except OSError:
        return {}
    if not last:
        return {}
    return {k: int(last[k]) for k in CODEX_KEYS if isinstance(last.get(k), int)}

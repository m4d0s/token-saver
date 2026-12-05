"""Сокращение больших результатов команд (логи, тесты, сборки).

Принципы (ТЗ 5.3, 7):
  * сохраняются ошибки, предупреждения, stack trace, итоговые строки и контекст вокруг них;
  * удаляется только шум: длинные однотипные участки и повторяющиеся строки;
  * diff, исходный код и вывод команд чтения файлов не сокращаются;
  * результат проходит независимую проверку; при сомнении возвращается None (fail-open).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Set

# Строки, которые нельзя терять.
IMPORTANT_RE = re.compile(
    r"(error|errors|err!|fail|failed|failure|fatal|panic|exception|traceback|warn|warning|"
    r"assert|denied|refused|not found|undefined|cannot|can't|unable|segfault|abort|"
    r"timeout|timed out|critical|severe|deprecat|vulnerab|"
    r"\bpassed\b|\bskipped\b|\bxfail|\btests?\b.*\b(ran|run)\b|summary|total|exit code|"
    r"^\s*(=+|-{3,}|\*{3,}).{0,80}(=+|-{3,}|\*{3,})\s*$|"
    r"\b[EFW]\d{3,4}\b|\bTS\d{4}\b|\bCS\d{4}\b|\bLNK\d{4}\b)",
    re.IGNORECASE,
)
# Начало stack trace: блок сохраняется целиком до первой строки без отступа.
TRACE_START_RE = re.compile(
    r"^(Traceback \(most recent call last\)|\s*at [\w$.<>]+\(|goroutine \d+ \[|thread '.*' panicked|"
    r"Caused by:|Exception in thread|panic:|\s+File \".*\", line \d+)",
)
TRACE_CONT_RE = re.compile(r"^(\s+\S|\S+Error\b|\S+Exception\b|Caused by:|\s*\.\.\. \d+ more)")
# Ссылки вида path/file.ext:12 тоже важны.
LOCATION_RE = re.compile(r"[\w./\\-]+\.\w{1,8}:\d+")

# Команды, вывод которых не сокращаем никогда: это код, diff или явное чтение файла.
PROTECTED_CMD_RE = re.compile(
    r"(^|[;&|]\s*|\s)(git\s+(diff|show|log\s+.*-p|format-patch|blame|stash\s+show)|cat|bat|less|more|head|"
    r"tail|sed\s+-n|awk|nl|xxd|od|hexdump|jq|yq|diff|cmp|patch|tokensaver)\b",
)
DIFF_RE = re.compile(r"^(diff --git |@@ -\d+(,\d+)? \+\d+(,\d+)? @@|\+\+\+ |--- a/)", re.MULTILINE)
CODE_HINT_RE = re.compile(
    r"^\s*(def |class |import |from \S+ import |function |const |let |var |public |private |"
    r"#include|package |fn |impl |func |interface |export )",
)
NUM_RE = re.compile(r"\d+")


@dataclass
class Result:
    text: str
    kept_lines: int
    total_lines: int
    important_lines: int


def is_protected(command: str, text: str) -> Optional[str]:
    """Вернуть причину, по которой вывод нельзя сокращать, или None."""
    if command and PROTECTED_CMD_RE.search(command):
        return "protected_command"
    if DIFF_RE.search(text):
        return "diff"
    lines = text.splitlines()[:400]
    if lines:
        code_like = sum(1 for ln in lines if CODE_HINT_RE.match(ln))
        if code_like >= 8 and code_like / len(lines) > 0.05:
            return "source_code"
    return None


def _important(lines: Sequence[str]) -> Set[int]:
    keep: Set[int] = set()
    in_trace = False
    for i, ln in enumerate(lines):
        if TRACE_START_RE.match(ln):
            in_trace = True
        elif in_trace and not (TRACE_CONT_RE.match(ln) or ln.strip() == ""):
            # Последняя строка трассы (тип исключения) обычно без отступа: сохраняем её.
            keep.add(i)
            in_trace = False
            continue
        if in_trace or IMPORTANT_RE.search(ln) or LOCATION_RE.search(ln):
            keep.add(i)
    return keep


def _norm(line: str) -> str:
    return NUM_RE.sub("#", line.strip())


def condense(text: str, params: Dict[str, int]) -> Optional[Result]:
    """Сократить текст. None означает «отдать оригинал»."""
    if not text:
        return None
    lines = text.splitlines()
    n = len(lines)
    head = int(params.get("head_lines", 20))
    tail = int(params.get("tail_lines", 40))
    ctx = int(params.get("context_lines", 3))
    if n <= head + tail + 10:
        # Мало строк: возможно, очень длинные строки. Не режем содержимое строк.
        return None

    important = _important(lines)
    keep = set(range(min(head, n))) | set(range(max(0, n - tail), n))
    for i in important:
        keep.update(range(max(0, i - ctx), min(n, i + ctx + 1)))

    out: List[str] = []
    i = 0
    while i < n:
        if i not in keep:
            j = i
            while j < n and j not in keep:
                j += 1
            out.append(f"… [TokenSaver: пропущено строк: {j - i}]")
            i = j
            continue
        # Схлопываем подряд идущие однотипные строки (отличаются только числами),
        # кроме важных: их сохраняем все.
        j = i + 1
        if i not in important:
            key = _norm(lines[i])
            while j < n and j in keep and j not in important and _norm(lines[j]) == key:
                j += 1
        out.append(lines[i])
        if j - i > 2:
            out.append(f"… [TokenSaver: похожих строк подряд: {j - i - 1}]")
        elif j - i == 2:
            out.append(lines[i + 1])
        i = j

    result = "\n".join(out)
    return Result(text=result, kept_lines=len(out), total_lines=n, important_lines=len(important))


def verify(original: str, condensed: str, min_saving_pct: int) -> Optional[str]:
    """Независимая проверка результата. Вернуть причину отказа или None, если всё в порядке."""
    if not condensed.strip():
        return "empty_result"
    if len(condensed) > len(original) * (100 - min_saving_pct) / 100:
        return "insufficient_saving"
    orig_lines = original.splitlines()
    present = set(condensed.splitlines())
    for idx in _important(orig_lines):
        if orig_lines[idx] not in present:
            return "lost_important_line"
    # Хвост (итоги) должен совпадать.
    tail = [ln for ln in orig_lines[-5:] if ln.strip()]
    if tail and tail[-1] not in present:
        return "lost_tail"
    return None

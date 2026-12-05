"""Сокращение больших результатов команд (логи, тесты, сборки).

Принципы (ТЗ 5.3, 7):
  * сохраняются ошибки, предупреждения, stack trace, итоговые строки и контекст вокруг них;
  * удаляется только шум: длинные однотипные участки и повторяющиеся строки;
  * в stack trace серии фреймов библиотек (site-packages, node_modules, java.*) сворачиваются,
    фреймы кода проекта, последний фрейм и текст исключения остаются;
  * каждая пометка о пропуске говорит, сколько строк убрано и были ли среди них ошибки;
  * diff, исходный код и вывод команд чтения файлов не сокращаются;
  * результат проходит независимую проверку; при сомнении возвращается None (fail-open).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Dict, List, Optional, Sequence, Set, Tuple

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
# Строки об успешном прохождении отдельного теста (pytest -v, go test -v, cargo test):
# это шум, их схлопываем как обычные. Итоговые строки ("5 passed in 1.2s") остаются важными.
PER_TEST_OK_RE = re.compile(
    r"^(\S+::\S+\s+PASSED\b|\s*--- PASS: |test \S+ \.\.\. ok\s*$|\s*✓ )"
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

# Фреймы stack trace. Python: строка File + строки кода под ней (отступ глубже).
PY_FRAME_RE = re.compile(r'^(\s*)File "([^"]+)", line \d+')
# Node.js / JavaScript и Java/Kotlin: одна строка на фрейм.
JS_FRAME_RE = re.compile(r"^\s+at (?:.*\()?((?:node:|file://)?[^()\s]+):\d+(?::\d+)?\)?\s*$")
JAVA_FRAME_RE = re.compile(
    r"^\s+at (?:[\w.$-]+(?:@[\w.-]+)?/)?([\w$.]+)\.[\w$<>]+"
    r"\((?:[\w$]+\.(?:java|kt|scala|groovy|clj):\d+|Native Method|Unknown Source)\)\s*$"
)
# Пути чужого кода: зависимости, стандартная библиотека, внутренности рантайма.
LIB_PATH_RE = re.compile(
    r"(site-packages|dist-packages|node_modules|[/\\]lib[/\\]python\d|[/\\]Lib[/\\](?!site)|"
    r"<frozen |^node:|^internal/|\.cargo[/\\]registry|[/\\]rustc[/\\]|\.m2[/\\]repository|"
    r"[/\\]usr[/\\]lib[/\\]|[/\\]usr[/\\]local[/\\]lib[/\\]|\.pyenv|[/\\]go[/\\]src[/\\])"
)
JAVA_LIB_RE = re.compile(
    r"^(java|javax|jdk|sun|com\.sun|kotlin|kotlinx|scala|org\.junit|junit|org\.springframework|"
    r"org\.apache|org\.gradle|worker\.org\.gradle|org\.hibernate|io\.netty|reactor|org\.testng|"
    r"org\.mockito|com\.google\.common)\."
)
# Сворачиваем только серии из стольких фреймов библиотек подряд и больше.
MIN_FOLD_FRAMES = 3
# Уровни логов для пометки о пропущенном.
LEVEL_RE = re.compile(r"\b(DEBUG|TRACE|INFO|NOTICE|VERBOSE)\b")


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


def _alarm(line: str) -> bool:
    """Строка с ошибкой, предупреждением или итогом (а не строка «тест прошёл»)."""
    return bool(IMPORTANT_RE.search(line)) and not PER_TEST_OK_RE.match(line)


def _frames(lines: Sequence[str]) -> List[Tuple[int, int, bool]]:
    """Найти фреймы stack trace: (первая строка, строка после фрейма, это код библиотеки)."""
    frames: List[Tuple[int, int, bool]] = []
    n = len(lines)
    i = 0
    while i < n:
        ln = lines[i]
        m = PY_FRAME_RE.match(ln)
        if m:
            indent = len(m.group(1))
            j = i + 1
            # Строка кода и маркеры ^^^^ идут с отступом глубже строки File.
            while j < n and lines[j].strip() and len(lines[j]) - len(lines[j].lstrip()) > indent \
                    and not PY_FRAME_RE.match(lines[j]):
                j += 1
            frames.append((i, j, bool(LIB_PATH_RE.search(m.group(2)))))
            i = j
            continue
        m = JAVA_FRAME_RE.match(ln)
        if m:
            frames.append((i, i + 1, bool(JAVA_LIB_RE.match(m.group(1)))))
        else:
            m = JS_FRAME_RE.match(ln)
            if m:
                frames.append((i, i + 1, bool(LIB_PATH_RE.search(m.group(1)))))
        i += 1
    return frames


def library_frames(lines: Sequence[str]) -> Dict[int, int]:
    """Строки фреймов библиотек, которые можно свернуть: {номер строки: номер серии}.

    Сворачиваются только серии из MIN_FOLD_FRAMES и более фреймов библиотек подряд.
    Фреймы проекта и последний фрейм каждой трассы (место, где возникла ошибка) не трогаем.
    """
    frames = _frames(lines)
    fold: Dict[int, int] = {}
    run: List[Tuple[int, int, bool]] = []

    def flush() -> None:
        if len(run) >= MIN_FOLD_FRAMES:
            sid = run[0][0]
            for a, b, _ in run:
                for k in range(a, b):
                    fold[k] = sid
        run.clear()

    for idx, fr in enumerate(frames):
        nxt = frames[idx + 1] if idx + 1 < len(frames) else None
        last_in_trace = nxt is None or nxt[0] != fr[1]
        if fr[2] and not last_in_trace and (not run or run[-1][1] == fr[0]):
            run.append(fr)
        else:
            flush()
            if fr[2] and not last_in_trace:
                run.append(fr)
    flush()
    return fold


def _important(lines: Sequence[str], fold: Optional[Dict[int, int]] = None) -> Set[int]:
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
        if in_trace or LOCATION_RE.search(ln) or _alarm(ln):
            keep.add(i)
    if fold:
        keep.difference_update(fold)
    return keep


def _skipped_note(lines: Sequence[str]) -> str:
    """Пометка о пропущенном участке: сколько строк, каких уровней, есть ли среди них ошибки."""
    levels: Dict[str, int] = {}
    alarms = 0
    for ln in lines:
        if _alarm(ln):
            alarms += 1
        m = LEVEL_RE.search(ln)
        if m:
            levels[m.group(1)] = levels.get(m.group(1), 0) + 1
    parts = [f"{k} {v}" for k, v in sorted(levels.items(), key=lambda kv: -kv[1])]
    parts.append(f"строк с ошибками/предупреждениями: {alarms}" if alarms
                 else "ошибок и предупреждений среди них нет")
    return f"… [TokenSaver: пропущено строк: {len(lines)} ({'; '.join(parts)})]"


def _fold_note(lines: Sequence[str], start: int, end: int, fold: Dict[int, int]) -> str:
    series = len({fold[k] for k in range(start, end)})
    frames = sum(1 for a, _, _ in _frames(lines[start:end]))
    note = f"… [TokenSaver: свёрнуто фреймов библиотек: {frames}, строк: {end - start}"
    return note + (f", серий: {series}]" if series > 1 else "]")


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

    fold = library_frames(lines) if params.get("fold_library_frames", True) else {}
    important = _important(lines, fold)
    keep = set(range(min(head, n))) | set(range(max(0, n - tail), n))
    for i in important:
        keep.update(range(max(0, i - ctx), min(n, i + ctx + 1)))
    keep.difference_update(fold)

    out: List[str] = []
    i = 0
    while i < n:
        if i in fold:
            j = i
            while j < n and j in fold:
                j += 1
            out.append(_fold_note(lines, i, j, fold))
            i = j
            continue
        if i not in keep:
            j = i
            while j < n and j not in keep and j not in fold:
                j += 1
            out.append(_skipped_note(lines[i:j]))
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


def verify(original: str, condensed: str, min_saving_pct: int, fold_library_frames: bool = True) -> Optional[str]:
    """Независимая проверка результата. Вернуть причину отказа или None, если всё в порядке.

    Свёрнутые фреймы библиотек не считаются потерей: всё остальное важное должно остаться.
    """
    if not condensed.strip():
        return "empty_result"
    if len(condensed) > len(original) * (100 - min_saving_pct) / 100:
        return "insufficient_saving"
    orig_lines = original.splitlines()
    present = set(condensed.splitlines())
    fold = library_frames(orig_lines) if fold_library_frames else {}
    for idx in _important(orig_lines, fold):
        if orig_lines[idx] not in present:
            return "lost_important_line"
    # Хвост (итоги) должен совпадать.
    tail = [ln for ln in orig_lines[-5:] if ln.strip()]
    if tail and tail[-1] not in present:
        return "lost_tail"
    return None

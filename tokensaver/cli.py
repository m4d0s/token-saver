"""Командная строка TokenSaver.

  tokensaver hook <name>        обработчик хука (вызывается платформой)
  tokensaver run -- <команда>   выполнить команду и вывести сокращённый результат
  tokensaver show <id|путь>     показать сохранённый оригинал полностью
  tokensaver stats [--json] [--brief] [--session ID]
                                статистика проекта: оценки и фактические токены раздельно
  tokensaver statusline         одна строка для статус-строки Claude Code (JSON сессии из stdin)
  tokensaver status             настройки, состояние алгоритмов, рекомендации
  tokensaver disable|enable [алгоритм]   выключить/включить (без алгоритма — весь плагин для проекта)
  tokensaver analyze [--platform claude|codex] [--transcript путь] [--json]
                                повторные чтения/команды и дубли инструкций (только отчёт)
  tokensaver clear              удалить сохранённые оригиналы и сбросить статистику проекта
  tokensaver install-codex [--uninstall]   подключить/отключить хуки в ~/.codex/hooks.json
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path
from typing import List, Optional

from . import __version__, adapt, codex_install, analyze, config, engine, guard, hooks, project, stats, store


def _state(cwd: Optional[str] = None):
    root, branch = project.identify(cwd)
    state = project.state_dir(root)
    return root, branch, state


def cmd_run(argv: List[str]) -> int:
    if not argv:
        print("usage: tokensaver run -- <command>", file=sys.stderr)
        return 2
    proc = subprocess.run(argv if len(argv) > 1 else argv[0], shell=len(argv) == 1,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    text = proc.stdout.decode("utf-8", "replace")
    out = engine.process_output(text, " ".join(argv), os.getcwd(), "cli")
    sys.stdout.write(out if out is not None else text)
    if out is not None and not out.endswith("\n"):
        sys.stdout.write("\n")
    return proc.returncode


def cmd_show(ref: str) -> int:
    _, _, state = _state()
    path = Path(ref) if os.path.sep in ref else store.find(state, ref)
    if path is None or not path.exists():
        print(f"оригинал не найден: {ref}", file=sys.stderr)
        return 1
    stats.record(state, {"event": "original_fetch", "platform": "cli", "original": str(path)})
    sys.stdout.write(path.read_text(encoding="utf-8", errors="replace"))
    return 0


def cmd_stats(as_json: bool, brief: bool = False, session: Optional[str] = None) -> int:
    root, _, state = _state()
    s = stats.summarize(stats.events(state, session_id=session))
    if as_json:
        print(json.dumps(s, ensure_ascii=False, indent=1))
        return 0
    if brief:
        print(stats.brief(s, "(сессия)" if session else ""))
        return 0
    print(f"Проект: {root}" + (f", сессия {session}" if session else ""))
    if not s["condensed"] and not s["passthrough"] and not s["potential_chars_saved"]:
        print("TokenSaver пока ничего не сокращал: большие выводы команд (от "
              f"{config.load(root).get('threshold_chars')} символов) ещё не встречались в этом проекте.")
    print("Сокращение вывода команд (ОЦЕНКА по объёму текста, не подтверждено платформой):")
    print(f"  сокращено: {s['condensed']}, пропущено без изменений: {s['passthrough']}, ошибок: {s['errors']}")
    print(f"  символов: {stats.num(s['chars_before'])} -> {stats.num(s['chars_after'])}  "
          f"(~{stats.num(s['est_tokens_saved'])} токенов сэкономлено, оценка)")
    print(f"  обращений к оригиналу: {s['original_fetches']} (доля {s['fetch_rate']:.0%})")
    if s["potential_chars_saved"]:
        print(f"  потенциально (режим измерения, Codex): ~{s['est_tokens_potential']} токенов")
    if s["passthrough_reasons"]:
        print("  причины пропуска: " + ", ".join(f"{k}={v}" for k, v in sorted(s["passthrough_reasons"].items())))
    print(f"  накладные расходы плагина: {s['overhead_ms']:.0f} мс суммарно, 0 AI-вызовов")
    print("Фактическое использование (ПОДТВЕРЖДЕНО журналами платформ):")
    if s["confirmed_usage"]:
        for k, v in sorted(s["confirmed_usage"].items()):
            print(f"  {k}: {v}")
        print(f"  сессий: {len(s['sessions'])}")
    else:
        print("  данных пока нет (появятся после завершения сессии)")
    return 0


def cmd_statusline() -> int:
    """Строка статуса Claude Code: читает JSON сессии из stdin, никогда не падает."""
    try:
        data = json.loads(sys.stdin.read() or "{}")
        data = data if isinstance(data, dict) else {}
        ws = data.get("workspace") if isinstance(data.get("workspace"), dict) else {}
        cwd = ws.get("current_dir") or data.get("cwd")
        sid = data.get("session_id")
        _, _, state = _state(cwd)
        allev = stats.events(state)
        total = stats.summarize(allev)
        line = "TokenSaver: "
        if sid:
            sess = stats.summarize(e for e in allev if e.get("session_id") == sid)
            line += f"сессия ~{stats.short(sess['est_tokens_saved'])} ток. · "
        line += f"проект ~{stats.short(total['est_tokens_saved'])} ток. (оценка)"
        print(line)
    except Exception:
        print("TokenSaver")
    return 0


def cmd_status() -> int:
    root, branch, state = _state()
    cfg = adapt.apply(config.load(root), state)
    print(f"TokenSaver {__version__}; проект {root} (ветка {branch or '-'})")
    print(f"Каталог состояния: {state}")
    print(f"Плагин: {Path(__file__).resolve().parents[1]}")
    keys = ["enabled", "profile", "output_mode", "adaptation", "threshold_chars", "code_optimizer",
            "codex_replace_output"]
    for k in keys:
        print(f"  {k}: {cfg.get(k)}")
    g = guard.status(state)
    print("Алгоритмы: " + (json.dumps(g, ensure_ascii=False) if g else "все активны"))
    a = adapt.load(state)
    if a.get("recommendation"):
        print("Рекомендация: " + json.dumps(a["recommendation"], ensure_ascii=False))
    return 0


def cmd_toggle(enable: bool, alg: Optional[str]) -> int:
    root, _, state = _state()
    if alg:
        guard.set_manual(state, alg, off=not enable)
        print(f"{alg}: {'включён' if enable else 'выключен'}")
        return 0
    path = root / ".tokensaver.json"
    data = {}
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            print(f"{path} повреждён, исправьте вручную", file=sys.stderr)
            return 1
    data["enabled"] = enable
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"TokenSaver для проекта {'включён' if enable else 'выключен'} ({path})")
    return 0


def cmd_analyze(platform: str, transcript: Optional[str], as_json: bool) -> int:
    root, _, _ = _state()
    path = transcript or analyze.latest_transcript(root, platform)
    report = {"project": str(root), "transcript": path,
              "session": analyze.transcript(path, platform) if path else {},
              "instructions": analyze.instructions(root)}
    if as_json:
        print(json.dumps(report, ensure_ascii=False, indent=1))
        return 0
    print(f"Проект: {root}")
    print("Все объёмы ниже — ОЦЕНКА (символы / 4). Ничего не изменено.")
    sess = report["session"]
    if not path:
        print(f"Журнал сессии {platform} для проекта не найден (укажите --transcript).")
    elif not sess:
        print(f"Журнал {path} не удалось разобрать.")
    else:
        print(f"Сессия: {path}")
        print(f"  вызовов инструментов: {sess['tool_calls']}, результаты ~{sess['est_tool_result_tokens']} токенов")
        print(f"  повторы с тем же результатом: ~{sess['est_repeat_tokens']} токенов")
        for r in sess["repeats"][:10]:
            kind = "файл" if r["kind"] == "read" else "команда"
            print(f"    {kind}: {r['target'][:90]}  вызовов {r['calls']}, повторов {r['same_result_repeats']}, ~{r['est_tokens']} ток.")
    ins = report["instructions"]
    print(f"Файлы инструкций: {len(ins['files'])}")
    for f, t in ins["files"].items():
        print(f"  {f}: ~{t} токенов")
    print(f"  повторяющиеся абзацы: {len(ins['duplicates'])}, лишних ~{ins['est_duplicate_tokens']} токенов на загрузку")
    for d in ins["duplicates"][:10]:
        print(f"    [{', '.join(d['files'])}] {d['preview']}")
    return 0


def cmd_clear() -> int:
    _, _, state = _state()
    n = store.clear(state)
    for name in ("events.jsonl", "guard.json", "adapt.json"):
        try:
            (state / name).unlink()
        except OSError:
            pass
    print(f"удалено оригиналов: {n}; статистика и состояние сброшены")
    return 0


def cmd_install_codex(uninstall: bool) -> int:
    try:
        path = codex_install.apply(install=not uninstall)
    except (OSError, ValueError) as exc:
        print(f"не удалось обновить hooks.json: {exc}", file=sys.stderr)
        return 1
    if uninstall:
        print(f"хуки TokenSaver удалены из {path}")
    else:
        print(f"хуки TokenSaver записаны в {path}\nоткройте Codex и одобрите их командой /hooks")
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    for stream in (sys.stdout, sys.stderr):  # Windows: консоль может быть не UTF-8
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass
    if argv[:1] == ["run"]:
        rest = argv[1:]
        if rest[:1] == ["--"]:
            rest = rest[1:]
        return cmd_run(rest)
    p = argparse.ArgumentParser(prog="tokensaver", description="TokenSaver: локальная экономия токенов")
    p.add_argument("--version", action="version", version=__version__)
    sub = p.add_subparsers(dest="cmd")
    h = sub.add_parser("hook")
    h.add_argument("name", choices=sorted(hooks.HANDLERS))
    sh = sub.add_parser("show")
    sh.add_argument("ref")
    st = sub.add_parser("stats")
    st.add_argument("--json", action="store_true")
    st.add_argument("--brief", action="store_true")
    st.add_argument("--session")
    sub.add_parser("statusline")
    sub.add_parser("status")
    for name in ("enable", "disable"):
        t = sub.add_parser(name)
        t.add_argument("alg", nargs="?")
    an = sub.add_parser("analyze")
    an.add_argument("--platform", choices=["claude", "codex"], default="claude")
    an.add_argument("--transcript")
    an.add_argument("--json", action="store_true")
    sub.add_parser("clear")
    ci = sub.add_parser("install-codex")
    ci.add_argument("--uninstall", action="store_true")
    a = p.parse_args(argv)
    if a.cmd == "hook":
        return hooks.run(a.name)
    if a.cmd == "show":
        return cmd_show(a.ref)
    if a.cmd == "stats":
        return cmd_stats(a.json, a.brief, a.session)
    if a.cmd == "statusline":
        return cmd_statusline()
    if a.cmd == "status":
        return cmd_status()
    if a.cmd in ("enable", "disable"):
        return cmd_toggle(a.cmd == "enable", a.alg)
    if a.cmd == "analyze":
        return cmd_analyze(a.platform, a.transcript, a.json)
    if a.cmd == "clear":
        return cmd_clear()
    if a.cmd == "install-codex":
        return cmd_install_codex(a.uninstall)
    p.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())

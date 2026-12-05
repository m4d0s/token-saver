"""Тесты TokenSaver: только unittest из стандартной библиотеки.

Запуск: python3 -m unittest discover -s tests -v
"""

import io
import json
import os
import socket
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tokensaver import codex_install, adapt, analyze, condense, config, engine, guard, hooks, project, stats, store, usage  # noqa: E402

PARAMS = dict(config.PROFILES["balanced"])


def noisy_log(n=2000, with_error=True):
    lines = [f"Collecting package-{i} (from -r requirements.txt (line {i}))" for i in range(n)]
    if with_error:
        lines[n // 2] = "Traceback (most recent call last):"
        lines.insert(n // 2 + 1, '  File "app/main.py", line 42, in run')
        lines.insert(n // 2 + 2, "    do_thing()")
        lines.insert(n // 2 + 3, "ValueError: broken value 17")
    lines.append("===== 3 failed, 120 passed in 4.2s =====")
    return "\n".join(lines)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name) / "home"
        self.proj = Path(self.tmp.name) / "proj"
        self.proj.mkdir()
        self.env = mock.patch.dict(os.environ, {"TOKENSAVER_HOME": str(self.home)})
        self.env.start()
        os.environ.pop("TOKENSAVER_DISABLE", None)

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def state(self, cwd=None):
        root, _ = project.identify(str(cwd or self.proj))
        return project.state_dir(root)


class CondenseTests(unittest.TestCase):
    def test_keeps_errors_trace_and_summary(self):
        text = noisy_log()
        res = condense.condense(text, PARAMS)
        self.assertIsNotNone(res)
        for must in ("Traceback (most recent call last):", '  File "app/main.py", line 42, in run',
                     "ValueError: broken value 17", "===== 3 failed, 120 passed in 4.2s ====="):
            self.assertIn(must, res.text)
        self.assertLess(len(res.text), len(text) / 5)
        self.assertIsNone(condense.verify(text, res.text, PARAMS["min_saving_pct"]))

    def test_all_error_lines_preserved(self):
        lines = [f"step {i} ok" for i in range(3000)]
        for i in range(0, 3000, 97):
            lines[i] = f"src/mod{i}.py:{i}: error: something {i}"
        text = "\n".join(lines)
        res = condense.condense(text, PARAMS)
        for ln in lines:
            if "error" in ln:
                self.assertIn(ln, res.text)

    def test_small_or_empty_returns_none(self):
        self.assertIsNone(condense.condense("", PARAMS))
        self.assertIsNone(condense.condense("a\nb\nc", PARAMS))
        self.assertIsNone(condense.condense("x" * 100000, PARAMS))  # одна длинная строка: не режем

    def test_protected_content(self):
        diff = "diff --git a/x b/x\n@@ -1,2 +1,2 @@\n-a\n+b\n" * 500
        self.assertEqual(condense.is_protected("make", diff), "diff")
        self.assertEqual(condense.is_protected("git diff HEAD", "anything"), "protected_command")
        self.assertEqual(condense.is_protected("cat big.log", "x"), "protected_command")
        code = "\n".join(["def f():", "    return 1", "class A:", "import os"] * 50)
        self.assertEqual(condense.is_protected("python gen.py", code), "source_code")
        self.assertIsNone(condense.is_protected("npm install", noisy_log(200)))

    def test_verify_rejects_lost_lines(self):
        text = noisy_log()
        self.assertEqual(condense.verify(text, "", 30), "empty_result")
        self.assertEqual(condense.verify(text, text, 30), "insufficient_saving")
        self.assertEqual(condense.verify(text, "only tail\n===== 3 failed, 120 passed in 4.2s =====", 30),
                         "lost_important_line")

    def test_repeated_lines_collapsed(self):
        lines = ["downloading chunk 1/9999"] * 50 + [f"progress {i}%" for i in range(3000)] + ["done: total 5"]
        res = condense.condense("\n".join(lines), PARAMS)
        self.assertIn("похожих строк подряд", res.text)
        self.assertIn("done: total 5", res.text)

    def test_unicode_and_garbage(self):
        text = "\n".join(["шум \x00\x1b[31m строка ✓ " + str(i) for i in range(3000)] + ["ошибка: error ✗"])
        res = condense.condense(text, PARAMS)
        self.assertIn("ошибка: error ✗", res.text)


class QualityFixturesTests(unittest.TestCase):
    """Эталонные логи (tests/fixtures): нужные строки остаются дословно при любом профиле."""

    FIX = ROOT / "tests" / "fixtures"

    def test_fixtures_keep_required_lines(self):
        logs = sorted(self.FIX.glob("*.log"))
        self.assertGreaterEqual(len(logs), 6)
        for prof, params in config.PROFILES.items():
            for log in logs:
                with self.subTest(profile=prof, log=log.stem):
                    text = log.read_text(encoding="utf-8")
                    expect = [ln for ln in log.with_suffix(".expect").read_text(encoding="utf-8").splitlines() if ln]
                    res = condense.condense(text, dict(params))
                    self.assertIsNotNone(res)
                    self.assertIsNone(condense.verify(text, res.text, params["min_saving_pct"]))
                    present = set(res.text.splitlines())
                    self.assertEqual([e for e in expect if e not in present], [])
                    self.assertLess(len(res.text), len(text) * 0.6)

    def test_omission_note_reports_levels_and_alarms(self):
        lines = [f"2026-01-01 INFO step {i}" for i in range(300)] + ["FATAL: disk full"]
        res = condense.condense("\n".join(lines), PARAMS)
        notes = [ln for ln in res.text.splitlines() if "пропущено строк" in ln]
        self.assertTrue(notes)
        self.assertIn("INFO", notes[0])
        self.assertIn("ошибок и предупреждений среди них нет", notes[0])
        self.assertIn("FATAL: disk full", res.text)

    def test_library_frames_folded_project_frames_kept(self):
        sp = "/v/lib/python3.12/site-packages"
        tb = ["Traceback (most recent call last):", '  File "/p/app/main.py", line 3, in <module>', "    run()"]
        for k in range(5):
            tb += [f'  File "{sp}/lib/x.py", line {k}, in f{k}', f"    g{k}()"]
        tb += [f'  File "{sp}/lib/last.py", line 9, in boom', "    raise ValueError(1)", "ValueError: 1"]
        text = "\n".join([f"noise line {i}" for i in range(200)] + tb + ["1 failed in 0.1s"])
        res = condense.condense(text, PARAMS)
        self.assertIn('  File "/p/app/main.py", line 3, in <module>', res.text)
        self.assertIn(f'  File "{sp}/lib/last.py", line 9, in boom', res.text)  # последний фрейм
        self.assertNotIn(f'  File "{sp}/lib/x.py", line 2, in f2', res.text)
        self.assertIn("свёрнуто фреймов библиотек: 5", res.text)
        self.assertIsNone(condense.verify(text, res.text, 30))
        # Выключено: все фреймы на месте, а проверка требует их наличия.
        off = condense.condense(text, dict(PARAMS, fold_library_frames=False))
        self.assertIn(f'  File "{sp}/lib/x.py", line 2, in f2', off.text)
        self.assertEqual(condense.verify(text, res.text, 30, fold_library_frames=False), "lost_important_line")

    def test_short_library_runs_not_folded(self):
        lines = ["      at a (node_modules/x/a.js:1:1)", "      at b (node_modules/x/b.js:2:2)",
                 "      at c (src/c.ts:3:3)"]
        self.assertEqual(condense.library_frames(lines), {})

    def test_per_test_passed_lines_are_noise(self):
        lines = [f"tests/test_a.py::test_{i} PASSED" for i in range(300)] + ["==== 300 passed in 2.0s ===="]
        res = condense.condense("\n".join(lines), PARAMS)
        self.assertIsNotNone(res)
        self.assertIn("==== 300 passed in 2.0s ====", res.text)
        self.assertLess(len(res.text), len("\n".join(lines)) / 3)


class EngineTests(Base):
    def test_condense_saves_original_and_footer(self):
        text = noisy_log()
        out = engine.process_output(text, "pip install -r req.txt", str(self.proj), "claude")
        self.assertIsNotNone(out)
        self.assertIn("Полный вывод:", out)
        path = Path(out.rsplit("Полный вывод: ", 1)[1].rstrip("]"))
        self.assertEqual(path.read_text(encoding="utf-8"), text)  # оригинал побайтно
        s = stats.summarize(stats.events(self.state()))
        self.assertEqual(s["condensed"], 1)
        self.assertGreater(s["est_tokens_saved"], 0)

    def test_small_output_untouched(self):
        self.assertIsNone(engine.process_output("ok\n" * 10, "ls", str(self.proj), "claude"))

    def test_disabled_globally(self):
        with mock.patch.dict(os.environ, {"TOKENSAVER_DISABLE": "1"}):
            self.assertIsNone(engine.process_output(noisy_log(), "make", str(self.proj), "claude"))
        (self.proj / ".tokensaver.json").write_text('{"enabled": false}', encoding="utf-8")
        self.assertIsNone(engine.process_output(noisy_log(), "make", str(self.proj), "claude"))

    def test_fail_open_on_internal_error(self):
        with mock.patch.object(condense, "condense", side_effect=RuntimeError("boom")):
            self.assertIsNone(engine.process_output(noisy_log(), "make", str(self.proj), "claude"))
        s = stats.summarize(stats.events(self.state()))
        self.assertEqual(s["errors"], 1)

    def test_breaker_disables_and_recovers(self):
        with mock.patch.object(condense, "condense", side_effect=RuntimeError("boom")):
            for _ in range(guard.PROBLEM_LIMIT):
                engine.process_output(noisy_log(), "make", str(self.proj), "claude")
        st = self.state()
        self.assertFalse(guard.allowed(st, engine.ALG))
        self.assertIsNone(engine.process_output(noisy_log(), "make", str(self.proj), "claude"))
        # После паузы алгоритм возвращается сам.
        with mock.patch("time.time", return_value=__import__("time").time() + guard.COOLDOWN_S + 1):
            self.assertTrue(guard.allowed(st, engine.ALG))

    def test_store_failure_is_critical_and_fail_open(self):
        with mock.patch.object(store, "save", side_effect=OSError("disk full")):
            self.assertIsNone(engine.process_output(noisy_log(), "make", str(self.proj), "claude"))
        self.assertFalse(guard.allowed(self.state(), engine.ALG))
        guard.set_manual(self.state(), engine.ALG, off=False)
        self.assertTrue(guard.allowed(self.state(), engine.ALG))

    def test_project_isolation(self):
        other = Path(self.tmp.name) / "other"
        other.mkdir()
        engine.process_output(noisy_log(), "make", str(self.proj), "claude")
        self.assertNotEqual(self.state(), self.state(other))
        self.assertEqual(stats.summarize(stats.events(self.state(other)))["condensed"], 0)
        self.assertEqual(list(store.originals_dir(self.state(other)).glob("*.txt")), [])

    def test_dry_run_only_measures(self):
        self.assertIsNone(engine.process_output(noisy_log(), "make", str(self.proj), "codex", dry_run=True))
        s = stats.summarize(stats.events(self.state()))
        self.assertEqual(s["condensed"], 0)
        self.assertGreater(s["potential_chars_saved"], 0)

    def test_prune_and_clear(self):
        st = self.state()
        store.save(st, "a" * 10, {})
        self.assertEqual(store.prune(st, 7, 200), 0)
        self.assertEqual(store.clear(st), 1)


class AdaptTests(Base):
    def _events(self, n, fetches):
        st = self.state()
        for i in range(n):
            stats.record(st, {"event": "condensed", "chars_before": 10000, "chars_after": 1000})
        for i in range(fetches):
            stats.record(st, {"event": "original_fetch"})
        return st

    def test_no_change_on_small_sample(self):
        st = self._events(5, 5)
        self.assertIsNone(adapt.step(config.load(self.proj), st))

    def test_raise_threshold_when_originals_needed(self):
        st = self._events(30, 15)
        cfg = config.load(self.proj)
        ch = adapt.step(cfg, st)
        self.assertEqual(ch["new"], int(cfg["threshold_chars"] * 1.5))
        self.assertEqual(adapt.apply(cfg, st)["threshold_chars"], ch["new"])

    def test_bounds_locked_and_recommend(self):
        st = self._events(30, 15)
        cfg = config.load(self.proj)
        cfg["locked"] = ["threshold_chars"]
        self.assertIsNone(adapt.step(cfg, st))
        cfg = config.load(self.proj)
        cfg["adaptation"] = "recommend"
        ch = adapt.step(cfg, st)
        self.assertIsNotNone(ch)
        self.assertEqual(adapt.apply(cfg, st)["threshold_chars"], cfg["threshold_chars"])  # не применено
        self.assertIn("recommendation", adapt.load(st))
        cfg = config.load(self.proj)
        cfg["threshold_chars"] = cfg["threshold_max"]
        self.assertIsNone(adapt.step(cfg, st))  # уже на верхней границе


class HookTests(Base):
    def run_hook(self, name, payload):
        buf = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO(json.dumps(payload))), redirect_stdout(buf):
            self.assertEqual(hooks.run(name), 0)
        return json.loads(buf.getvalue()) if buf.getvalue() else None

    def test_claude_bash_replaced_with_same_shape(self):
        resp = {"stdout": noisy_log(), "stderr": "", "interrupted": False, "isImage": False}
        out = self.run_hook("claude-post-tool-use", {
            "hook_event_name": "PostToolUse", "tool_name": "Bash", "cwd": str(self.proj),
            "tool_input": {"command": "pytest"}, "tool_response": resp})
        new = out["hookSpecificOutput"]["updatedToolOutput"]
        self.assertEqual(set(new), set(resp))
        self.assertIn("ValueError: broken value 17", new["stdout"])
        self.assertLess(len(new["stdout"]), len(resp["stdout"]))

    def test_claude_passthrough_cases(self):
        base = {"tool_name": "Bash", "cwd": str(self.proj), "tool_input": {"command": "git diff"}}
        self.assertIsNone(self.run_hook("claude-post-tool-use", dict(base, tool_response={"stdout": noisy_log()})))
        self.assertIsNone(self.run_hook("claude-post-tool-use", dict(base, tool_name="Edit", tool_response={})))
        self.assertIsNone(self.run_hook("claude-post-tool-use", dict(base, tool_response="error text")))

    def test_bad_stdin_is_silent(self):
        buf = io.StringIO()
        with mock.patch("sys.stdin", io.StringIO("not json")), redirect_stdout(buf):
            self.assertEqual(hooks.run("claude-post-tool-use"), 0)
        self.assertEqual(buf.getvalue(), "")

    def test_read_of_original_counted(self):
        out = engine.process_output(noisy_log(), "make", str(self.proj), "claude")
        path = out.rsplit("Полный вывод: ", 1)[1].rstrip("]")
        self.run_hook("claude-post-tool-use", {"tool_name": "Read", "cwd": str(self.proj),
                                               "tool_input": {"file_path": path}})
        self.assertEqual(stats.summarize(stats.events(self.state()))["original_fetches"], 1)

    def test_codex_replace_and_measure_only(self):
        payload = {"tool_name": "Bash", "cwd": str(self.proj), "tool_input": {"command": "cargo build"},
                   "tool_response": noisy_log()}
        out = self.run_hook("codex-post-tool-use", payload)
        self.assertEqual(out["decision"], "block")
        self.assertTrue(out["reason"].startswith(hooks.CODEX_PREFIX))
        self.assertIn("ValueError: broken value 17", out["reason"])
        (self.proj / ".tokensaver.json").write_text('{"codex_replace_output": false}', encoding="utf-8")
        self.assertIsNone(self.run_hook("codex-post-tool-use", payload))
        self.assertGreater(stats.summarize(stats.events(self.state()))["potential_chars_saved"], 0)

    def test_stop_records_confirmed_usage(self):
        tr = Path(self.tmp.name) / "t.jsonl"
        row = {"type": "assistant", "message": {"id": "m1", "usage": {
            "input_tokens": 5, "cache_creation_input_tokens": 100, "cache_read_input_tokens": 900, "output_tokens": 50}}}
        tr.write_text(json.dumps(row) + "\n" + json.dumps(row) + "\n", encoding="utf-8")  # дубль сообщения
        self.run_hook("claude-stop", {"cwd": str(self.proj), "session_id": "s1", "transcript_path": str(tr)})
        s = stats.summarize(stats.events(self.state()))
        self.assertEqual(s["confirmed_usage"]["cache_read_input_tokens"], 900)
        self.assertEqual(s["confirmed_usage"]["requests"], 1)


class VisibilityTests(HookTests):
    """Пользователь видит результат: уведомление, /tokensaver:stats, строка статуса."""

    def payload(self, sid="s1"):
        return {"hook_event_name": "PostToolUse", "tool_name": "Bash", "cwd": str(self.proj), "session_id": sid,
                "tool_input": {"command": "pytest"}, "tool_response": {"stdout": noisy_log(), "stderr": ""}}

    def test_claude_notice_shown_to_user(self):
        out = self.run_hook("claude-post-tool-use", self.payload())
        msg = out["systemMessage"]
        self.assertTrue(msg.startswith("TokenSaver: вывод сокращён"))
        self.assertIn("оценка", msg)
        self.assertNotIn(msg, out["hookSpecificOutput"]["updatedToolOutput"]["stdout"])  # модели не уходит
        out = self.run_hook("claude-post-tool-use", self.payload())
        self.assertIn("за сессию", out["systemMessage"])
        self.assertIn("в 2 выводах", out["systemMessage"])

    def test_notice_can_be_disabled(self):
        (self.proj / ".tokensaver.json").write_text('{"notify": false}', encoding="utf-8")
        out = self.run_hook("claude-post-tool-use", self.payload())
        self.assertNotIn("systemMessage", out)
        self.assertIn("hookSpecificOutput", out)

    def test_codex_notice(self):
        p = self.payload()
        p["tool_response"] = noisy_log()
        out = self.run_hook("codex-post-tool-use", p)
        self.assertIn("TokenSaver: вывод сокращён", out["systemMessage"])

    def test_session_filter_and_brief(self):
        self.run_hook("claude-post-tool-use", self.payload("a"))
        self.run_hook("claude-post-tool-use", self.payload("b"))
        self.run_hook("claude-post-tool-use", self.payload("b"))
        st = self.state()
        self.assertEqual(stats.summarize(stats.events(st))["condensed"], 3)
        self.assertEqual(stats.summarize(stats.events(st, session_id="b"))["condensed"], 2)
        self.assertIn("сокращений 2", stats.brief(stats.summarize(stats.events(st, session_id="b"))))
        self.assertIn("пока ничего", stats.brief(stats.summarize([])))

    def cli(self, *args, stdin=""):
        return subprocess.run([sys.executable, str(ROOT / "hooks" / "tokensaver.py"), *args], cwd=str(self.proj),
                              input=stdin, capture_output=True, text=True, encoding="utf-8", env=dict(os.environ))

    def test_stats_command_output(self):
        p = self.cli("stats")
        self.assertEqual(p.returncode, 0)
        self.assertIn("пока ничего не сокращал", p.stdout)
        self.run_hook("claude-post-tool-use", self.payload())
        p = self.cli("stats")
        self.assertIn("ОЦЕНКА", p.stdout)
        self.assertIn("ПОДТВЕРЖДЕНО", p.stdout)
        self.assertIn("сокращено: 1", p.stdout)
        self.assertIn("сокращений 1", self.cli("stats", "--brief", "--session", "s1").stdout)

    def test_statusline(self):
        self.run_hook("claude-post-tool-use", self.payload())
        p = self.cli("statusline", stdin=json.dumps({"session_id": "s1", "workspace": {"current_dir": str(self.proj)}}))
        self.assertEqual(p.returncode, 0)
        self.assertTrue(p.stdout.startswith("TokenSaver: сессия ~"))
        self.assertIn("проект ~", p.stdout)
        self.assertEqual(self.cli("statusline", stdin="garbage").returncode, 0)

    def test_skills_call_existing_commands(self):
        for name, cmd in (("stats", "stats"), ("status", "status")):
            text = (ROOT / "skills" / name / "SKILL.md").read_text(encoding="utf-8")
            self.assertTrue(text.startswith("---\n"))
            self.assertIn("disable-model-invocation: true", text)
            self.assertIn('${CLAUDE_PLUGIN_ROOT}/hooks/tokensaver.py" ' + cmd, text)


class UsageTests(unittest.TestCase):
    def test_codex_rollout_last_total(self):
        with tempfile.NamedTemporaryFile("w", suffix=".jsonl", delete=False) as fh:
            for n in (10, 30):
                fh.write(json.dumps({"type": "event_msg", "payload": {"type": "token_count", "info": {
                    "total_token_usage": {"input_tokens": n, "cached_input_tokens": n // 2,
                                          "output_tokens": 3, "reasoning_output_tokens": 1}}}}) + "\n")
            fh.write("garbage\n")
        try:
            self.assertEqual(usage.codex_rollout(fh.name)["input_tokens"], 30)
        finally:
            os.unlink(fh.name)

    def test_missing_files(self):
        self.assertEqual(usage.claude_transcript("/nonexistent"), {})
        self.assertEqual(usage.codex_rollout("/nonexistent"), {})


class NoNetworkNoAI(Base):
    def test_no_network_calls(self):
        def deny(*a, **k):
            raise AssertionError("network access attempted")
        with mock.patch.object(socket.socket, "connect", deny), \
                mock.patch.object(socket, "create_connection", deny):
            engine.process_output(noisy_log(), "make", str(self.proj), "claude")

    def test_no_ai_or_network_imports(self):
        banned = ("anthropic", "openai", "requests", "urllib.request", "http.client", "socket")
        for f in (ROOT / "tokensaver").glob("*.py"):
            src = f.read_text(encoding="utf-8")
            for b in banned:
                self.assertNotIn(f"import {b}", src, f"{f.name} imports {b}")


class AnalyzeTests(Base):
    def test_claude_repeated_reads(self):
        tr = Path(self.tmp.name) / "t.jsonl"
        rows = []
        for i, content in enumerate(["AAA" * 100, "AAA" * 100, "BBB" * 100]):
            rows.append({"type": "assistant", "message": {"content": [
                {"type": "tool_use", "id": f"t{i}", "name": "Read", "input": {"file_path": "/p/a.py"}}]}})
            rows.append({"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": f"t{i}", "content": [{"type": "text", "text": content}]}]}})
        tr.write_text("\n".join(json.dumps(r) for r in rows) + "\nbroken\n", encoding="utf-8")
        rep = analyze.transcript(str(tr), "claude")
        self.assertEqual(rep["tool_calls"], 3)
        self.assertEqual(rep["repeats"][0]["same_result_repeats"], 1)  # третий вызов: файл изменился
        self.assertEqual(rep["est_repeat_tokens"], 75)

    def test_codex_repeated_commands(self):
        tr = Path(self.tmp.name) / "r.jsonl"
        rows = []
        for i in range(3):
            rows.append({"type": "response_item", "payload": {"type": "function_call", "name": "shell",
                         "call_id": f"c{i}", "arguments": json.dumps({"command": ["ls", "-la"]})}})
            rows.append({"type": "response_item", "payload": {"type": "function_call_output",
                         "call_id": f"c{i}", "output": "x" * 400}})
        tr.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
        rep = analyze.transcript(str(tr), "codex")
        self.assertEqual(rep["repeats"][0]["target"], "ls -la")
        self.assertEqual(rep["repeats"][0]["same_result_repeats"], 2)

    def test_instruction_duplicates_read_only(self):
        para = "Всегда запускай тесты командой make test перед коммитом изменений в репозиторий."
        (self.proj / "CLAUDE.md").write_text(f"# Rules\n\n{para}\n\nUnique claude paragraph that is long enough.\n", encoding="utf-8")
        (self.proj / "AGENTS.md").write_text(f"{para}\n", encoding="utf-8")
        (self.proj / "node_modules").mkdir()
        (self.proj / "node_modules" / "AGENTS.md").write_text(para, encoding="utf-8")
        before = (self.proj / "CLAUDE.md").read_text(encoding="utf-8")
        rep = analyze.instructions(self.proj)
        self.assertEqual(sorted(rep["files"]), ["AGENTS.md", "CLAUDE.md"])
        self.assertEqual(len(rep["duplicates"]), 1)
        self.assertEqual((self.proj / "CLAUDE.md").read_text(encoding="utf-8"), before)


class CliTests(Base):
    def test_run_wrapper_keeps_exit_code(self):
        script = "import sys\n" + "for i in range(3000): print('line', i)\n" + \
                 "print('FAILED test_x')\nsys.exit(3)\n"
        p = subprocess.run([sys.executable, str(ROOT / "hooks" / "tokensaver.py"), "run", "--",
                            sys.executable, "-c", script], cwd=str(self.proj), capture_output=True, text=True, encoding="utf-8",
                           env=dict(os.environ))
        self.assertEqual(p.returncode, 3)
        self.assertIn("FAILED test_x", p.stdout)
        self.assertIn("Полный вывод:", p.stdout)


class CodexInstallTests(Base):
    def test_install_merges_and_is_idempotent(self):
        path = Path(self.tmp.name) / "hooks.json"
        path.write_text(json.dumps({"hooks": {"PostToolUse": [
            {"matcher": "^Edit$", "hooks": [{"type": "command", "command": "echo mine"}]}]}}))
        codex_install.apply(True, path)
        codex_install.apply(True, path)
        data = json.loads(path.read_text(encoding="utf-8"))["hooks"]
        self.assertEqual(len(data["PostToolUse"]), 2)
        self.assertEqual(len(data["Stop"]), 1)
        self.assertIn("echo mine", json.dumps(data))
        codex_install.apply(False, path)
        data = json.loads(path.read_text(encoding="utf-8"))["hooks"]
        self.assertEqual(len(data["PostToolUse"]), 1)
        self.assertNotIn("Stop", data)

    def test_migrates_legacy_flat_format(self):
        path = Path(self.tmp.name) / "hooks.json"
        path.write_text(json.dumps({"Stop": [{"hooks": [{"type": "command", "command": "echo x"}]}]}), encoding="utf-8")
        codex_install.apply(True, path)
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertNotIn("Stop", {k for k in data if k != "hooks"})
        self.assertEqual(len(data["hooks"]["Stop"]), 2)


class ReleaseScriptTests(unittest.TestCase):
    def test_manifests_consistent_and_build(self):
        script = ROOT / "scripts" / "release.py"
        p = subprocess.run([sys.executable, str(script), "check"], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(p.returncode, 0, p.stderr)
        with tempfile.TemporaryDirectory() as d:
            p = subprocess.run([sys.executable, str(script), "build", d], capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(p.returncode, 0, p.stderr)
            names = sorted(x.name for x in Path(d).iterdir())
            self.assertEqual(len(names), 3)
            self.assertIn("SHA256SUMS", names)


if __name__ == "__main__":
    unittest.main()

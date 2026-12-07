import ast
import builtins
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import make_fixtures  # noqa: E402
import mirror  # noqa: E402
from mirror_core.classify import classify  # noqa: E402
from mirror_core.readers import read_claude, read_codex, read_cursor  # noqa: E402
from mirror_core.indexes import by_day  # noqa: E402
from mirror_core.model import Action, Turn  # noqa: E402
from mirror_core.approval_size import buckets, size_runs, summary  # noqa: E402

FORBIDDEN_IMPORTS = {"socket", "ssl", "urllib", "http", "requests", "ftplib", "smtplib", "telnetlib", "xmlrpc",
                     "subprocess", "ctypes", "asyncio", "aiohttp", "httpx", "websocket", "websockets"}
FORBIDDEN_CALLS = {"eval", "exec", "__import__", "compile"}
# The one link out of the report: a plain feedback link in the footer, opened only if the reader clicks it.
FEEDBACK_LINK = '<a href="https://tally.so/r/GexjMj" target="_blank" rel="noopener noreferrer">'


def without_feedback_link(html):
    """The report with its single allowed link removed, so the no-external-URL checks stay strict for everything else."""
    assert html.count(FEEDBACK_LINK) == 1, "the report must carry the feedback link exactly once"
    return html.replace(FEEDBACK_LINK, "<a>")


def run_cli(argv, env):
    out = io.StringIO()
    with mock.patch.dict(os.environ, env), contextlib.redirect_stdout(out):
        code = mirror.main(argv)
    return code, out.getvalue()


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.claude, self.codex, self.base = make_fixtures.build(self.root)
        self.cursor = self.root / "cursor"
        self.env = {"MIRROR_HOME": str(self.root / "home"), "MIRROR_CLAUDE_DIR": str(self.claude), "MIRROR_CODEX_DIR": str(self.codex),
                    "MIRROR_CURSOR_DIR": str(self.cursor)}

    def tearDown(self):
        self.tmp.cleanup()


class Classifier(unittest.TestCase):
    def test_english_and_french(self):
        cases = {
            "ok": "approval", "yes go ahead": "approval", "Parfait, merci": "approval", "vas-y": "approval",
            "Can you add a login page?": "directive", "Peux-tu créer un fichier ?": "directive",
            "why didn't you read it?": "challenge", "Pourquoi tu as oublié le bouton ?": "challenge",
            "I don't agree with that": "challenge", "Tu te trompes": "challenge",
            "What is the difference between a cookie and a token?": "question", "Comment ça marche ?": "question",
            "/model": "meta", "<command-name>/model</command-name>": "meta",
            "I think we should keep the design simple.": "context",
            # real misses from the 29 Sep live demo
            "Ok, maybe change this": "challenge", "Then it's not ok, I want you to explain why": "challenge",
            "ok but that's wrong": "challenge", "c'est pas ok, explique pourquoi": "challenge",
            "ok go": "approval", "ok no problem": "approval",
            "Maybe we can change the following items": "challenge",
        }
        for text, want in cases.items():
            self.assertEqual(classify(text), want, text)

    def test_long_paste(self):
        self.assertEqual(classify("x" * 2000), "pasted")


class Readers(Base):
    def test_claude(self):
        turns, actions, tokens = read_claude(self.claude)
        self.assertEqual(len(turns), 6)  # tool_result row skipped; the /model command is dropped at read time
        self.assertEqual(sum(1 for a in actions if a.cat == "write"), 3)
        self.assertEqual(tokens["claude-test-1"]["messages"], 5)

    def test_codex(self):
        turns, actions, tokens = read_codex(self.codex)
        self.assertEqual(len(turns), 2)
        self.assertEqual(sum(1 for a in actions if a.cat == "write"), 1)
        self.assertEqual(tokens["codex-test"]["cached"], 400)


class ApprovalSize(Base):
    def test_claude_and_codex_line_counts(self):
        claude = self.root / "claude-counts" / "projects" / "project"
        claude.mkdir(parents=True)
        rows = [{"type": "assistant", "timestamp": "2026-01-01T09:00:00.000Z", "message": {
            "id": "m", "model": "test", "content": [
                {"type": "tool_use", "name": "Write", "input": {"content": "one\ntwo\n"}},
                {"type": "tool_use", "name": "Edit", "input": {"old_string": "old\nlines", "new_string": "new"}},
                {"type": "tool_use", "name": "MultiEdit", "input": {"edits": [
                    {"old_string": "a", "new_string": "b"}, {"old_string": "c\nd", "new_string": "e"}]}},
                {"type": "tool_use", "name": "NotebookEdit", "input": {"old_source": "old", "new_source": "new\nsource"}},
            ]}}]
        (claude / "counts.jsonl").write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
        _, actions, _ = read_claude(claude.parent.parent)
        self.assertEqual([action.lines for action in actions], [2, 3, 5, 3])

        codex = self.root / "codex-counts" / "sessions" / "2026" / "01" / "01"
        codex.mkdir(parents=True)
        patch = "*** Begin Patch\n*** Update File: a.py\n@@\n-old\n+new\n+more\n*** End Patch"
        rows = [
            {"timestamp": "2026-01-01T09:00:00.000Z", "type": "response_item", "payload": {"type": "custom_tool_call", "name": "apply_patch", "input": patch}},
            {"timestamp": "2026-01-01T09:01:00.000Z", "type": "response_item", "payload": {"type": "function_call", "name": "apply_patch", "arguments": json.dumps({"command": ["apply_patch", patch]})}},
        ]
        (codex / "rollout-2026-01-01T00-00-00-counts.jsonl").write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
        _, actions, _ = read_codex(codex.parents[3])
        self.assertEqual([action.lines for action in actions], [3, 3])

    def test_code_text_is_not_kept(self):
        marker = "SECRET_CODE_7f3a"
        claude = self.root / "claude-secret" / "projects" / "project"
        claude.mkdir(parents=True)
        c_row = {"type": "assistant", "timestamp": "2026-01-01T09:00:00.000Z", "message": {
            "id": "m", "model": "test", "content": [{"type": "tool_use", "name": "Edit", "input": {"old_string": marker, "new_string": marker}}]}}
        (claude / "secret.jsonl").write_text(json.dumps(c_row), encoding="utf-8")
        codex = self.root / "codex-secret" / "sessions" / "2026" / "01" / "01"
        codex.mkdir(parents=True)
        x_row = {"timestamp": "2026-01-01T09:00:00.000Z", "type": "response_item", "payload": {"type": "custom_tool_call", "name": "apply_patch", "input": "+" + marker}}
        (codex / "rollout-2026-01-01T00-00-00-secret.jsonl").write_text(json.dumps(x_row), encoding="utf-8")
        turns1, actions1, _ = read_claude(claude.parent.parent)
        turns2, actions2, _ = read_codex(codex.parents[3])
        objects = turns1 + actions1 + turns2 + actions2
        self.assertNotIn(marker, "".join(repr(vars(obj)) for obj in objects))
        self.assertTrue(all(isinstance(action.lines, int) for action in actions1 + actions2))

    def test_size_runs_and_boundaries(self):
        b = self.base
        actions = [
            Action(b + timedelta(seconds=5), "Claude", "s", "p", "m", "write", lines=200),
            Action(b + timedelta(seconds=9), "Claude", "s", "p", "m", "reply"),
            Action(b + timedelta(seconds=20), "Claude", "s", "p", "m", "write", timed=False, lines=9),
            Action(b + timedelta(seconds=30), "Claude", "s", "p", "m", "write", lines=201),
        ]
        turns = [
            Turn(b + timedelta(seconds=14), "Claude", "s", "p", kind="approval"),
            Turn(b + timedelta(seconds=21), "Claude", "s", "p", kind="approval"),
        ]
        runs = size_runs(turns, actions)
        self.assertEqual(len(runs), 1)  # untimed run is skipped; final run has no next message
        self.assertEqual((runs[0]["lines"], runs[0]["run_s"], runs[0]["reply_s"], runs[0]["quick"]), (200, 4, 5, True))
        grouped = buckets(runs + [{"lines": 201, "run_s": 1, "reply_s": 1, "quick": False, "date": b.date()}])
        self.assertEqual([(row["label"], row["runs"]) for row in grouped], [("under 20", 0), ("20 to 200", 1), ("over 200", 1)])
        self.assertEqual(summary(runs)["days"], 1)

    def test_patch_given_as_an_object_is_counted(self):
        from mirror_core.readers import _patch_lines
        self.assertEqual(_patch_lines({"command": ["apply_patch", "*** Begin Patch\n+a\n-b\n*** End Patch"]}), 2)
        self.assertEqual(_patch_lines(None), 0)

    def test_explain_size_only_reveals(self):
        from mirror_core.render_text import explain_text
        out = explain_text("size")
        self.assertIn("cannot tell you", out.lower())
        self.assertIn("still working", out)
        for word in ("rubber", "practice", "should"):
            self.assertNotIn(word, out.lower())

    def test_buckets_hide_and_show_statistics(self):
        b = self.base
        runs = [{"lines": 1, "run_s": n + 1, "reply_s": n, "quick": n % 2 == 0, "date": b.date()} for n in range(5)]
        rows = buckets(runs)
        shown = rows[0]
        self.assertTrue(shown["shown"])
        self.assertEqual((shown["reply_median_s"], shown["run_median_s"], shown["quick_pct"]), (2, 3, 60.0))
        self.assertFalse(rows[1]["shown"])
        self.assertNotIn("reply_median_s", rows[1])


class CursorReader(Base):
    def test_messages_actions_and_untimed(self):
        turns, actions, _ = read_cursor(self.cursor)
        self.assertEqual(sorted(t.kind for t in turns), ["approval", "challenge", "directive"])  # timestamp-only row and subagent ignored
        self.assertTrue(all(not a.timed for a in actions))
        self.assertEqual(sum(1 for a in actions if a.cat == "write"), 1)
        self.assertEqual(sum(1 for a in actions if a.cat == "research"), 1)
        self.assertEqual(len({t.session for t in turns}), 1)

    def test_no_text_kept(self):
        turns, actions, _ = read_cursor(self.cursor)
        self.assertNotIn("settings page", repr(turns) + repr(actions))
        self.assertNotIn("SUBAGENT", repr(turns) + repr(actions))

    def test_untimed_approval_is_not_counted_as_quick(self):
        t, a, _ = read_cursor(self.cursor)
        s = by_day(t, a)[self.base.date()]
        self.assertEqual(s["idx"]["quick_approvals"], 0)
        self.assertEqual(s["idx"]["approvals_after_writes"], 0)
        self.assertEqual(s["idx"]["approvals_untimed"], 1)


class Indexes(Base):
    def test_quick_approval_and_kinds(self):
        t1, a1, _ = read_claude(self.claude)
        t2, a2, _ = read_codex(self.codex)
        days = by_day(t1 + t2, a1 + a2)
        s = days[self.base.date()]
        self.assertEqual(s["idx"]["approvals_after_writes"], 3)  # ok, Parfait merci, yes go ahead
        self.assertEqual(s["idx"]["quick_approvals"], 2)          # ok (5 s) and codex yes (1 s)
        self.assertEqual(s["kinds"]["challenge"], 1)
        self.assertEqual(sorted(s["tools"]), ["Claude", "Codex"])  # Cursor is read separately in CursorReader

    def test_approvals_by_hour_add_up_to_the_day(self):
        t1, a1, _ = read_claude(self.claude)
        t2, a2, _ = read_codex(self.codex)
        s = by_day(t1 + t2, a1 + a2)[self.base.date()]
        self.assertEqual(sum(s["hours_approvals"].values()), s["idx"]["approvals_after_writes"])
        self.assertEqual(sum(s["hours_quick"].values()), s["idx"]["quick_approvals"])
        self.assertTrue(all(s["hours_quick"].get(h, 0) <= n for h, n in s["hours_approvals"].items()))


class Security(Base):
    def test_no_network_or_exec_code(self):
        offenders = []
        for py in list((ROOT / "mirror_core").glob("*.py")) + list((ROOT / "scripts").glob("*.py")) + [ROOT / "mirror.py"]:
            tree = ast.parse(py.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                mods = []
                if isinstance(node, ast.Import):
                    mods = [a.name.split(".")[0] for a in node.names]
                elif isinstance(node, ast.ImportFrom) and node.module:
                    mods = [node.module.split(".")[0]]
                for m in mods:
                    if m in FORBIDDEN_IMPORTS:
                        offenders.append((py.name, m))
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in FORBIDDEN_CALLS:
                    offenders.append((py.name, node.func.id))
                if isinstance(node, ast.Attribute) and node.attr in ("system", "popen") and getattr(node.value, "id", "") == "os":
                    offenders.append((py.name, "os." + node.attr))
        self.assertEqual(offenders, [])

    def test_only_session_files_are_opened(self):
        opened = []
        real_open = builtins.open

        def spy(file, mode="r", *a, **k):
            if "r" in mode and "+" not in mode:
                opened.append(str(file))
            return real_open(file, mode, *a, **k)

        with mock.patch("builtins.open", spy):
            code, _ = run_cli(["day", "--yes", "--no-feedback"], self.env)
            run_cli(["report", "--yes"], self.env)
            run_cli(["sources"], self.env)
        self.assertEqual(code, 0)
        outside = [p for p in opened if str(self.root / "home") not in p and not p.endswith(".jsonl")]
        self.assertEqual(outside, [], outside)
        bad = [p for p in opened if any(x in p for x in ("auth.json", "config.toml", "settings.json", "notes.txt", "mcp.json", "canvas", "subagents"))]
        self.assertEqual(bad, [])
        self.assertTrue(any(p.endswith("sess-1.jsonl") for p in opened))
        self.assertTrue(any(p.endswith("chat-1.jsonl") for p in opened))

    def test_report_is_offline_and_has_no_prompt_text(self):
        run_cli(["report", "--yes"], self.env)
        html = next((self.root / "home" / "reports").glob("*.html")).read_text(encoding="utf-8")
        self.assertIn("Content-Security-Policy", html)
        rest = without_feedback_link(html)
        self.assertNotIn("http://", rest.replace("http://www.w3.org", ""))
        self.assertNotIn("https://", rest)
        self.assertIn("default-src 'none'", html)  # the link is navigation only: the page still loads nothing
        self.assertIn("approval_size", html)
        for phrase in ("login page", "cookie and a token", "renames files", "bouton de déconnexion"):
            self.assertNotIn(phrase, html)

    def test_share_card_has_numbers_only(self):
        store_dir = self.root / "home"
        store_dir.mkdir(exist_ok=True)
        (store_dir / "feedback.jsonl").write_text(json.dumps({"day": "2026-01-01", "match": "partly", "note": "SECRET NOTE", "numbers": {"prompts": 3}}) + "\n", encoding="utf-8")
        _, out = run_cli(["share-card"], self.env)
        self.assertNotIn("SECRET NOTE", out)
        _, out2 = run_cli(["share-card", "--include-note"], self.env)
        self.assertIn("SECRET NOTE", out2)


class Cli(Base):
    def test_day_output_and_no_text(self):
        code, out = run_cli(["day", "--yes", "--no-feedback"], self.env)
        self.assertEqual(code, 0)
        self.assertIn("Challenge rate", out)
        self.assertNotIn("login page", out)

    def test_consent_required_without_tty(self):
        code, _ = run_cli(["day"], self.env)
        self.assertEqual(code, 1)

    def test_forget(self):
        run_cli(["day", "--yes", "--no-feedback"], self.env)
        self.assertTrue((self.root / "home" / "config.json").exists())
        run_cli(["forget"], self.env)
        self.assertFalse((self.root / "home").exists())


class CodexPlugin(unittest.TestCase):
    P = ROOT / "plugins" / "mirror-codex"

    def test_engine_copy_matches_source(self):
        for f in list((ROOT / "mirror_core").glob("*.py")) + list((ROOT / "mirror_core").glob("*.html")) + [ROOT / "mirror.py"]:
            rel = f.relative_to(ROOT)
            self.assertEqual(f.read_bytes(), (self.P / rel).read_bytes(), f"{rel} is stale: run scripts/build_plugins.py")

    def test_copy_says_dollar_in_codex_copy(self):
        import subprocess, tempfile
        with tempfile.TemporaryDirectory() as home:
            env = dict(os.environ, HOME=home, USERPROFILE=home)
            out = subprocess.run([sys.executable, str(self.P / "mirror.py"), "nudge", "on"], env=env,
                                 capture_output=True, text=True).stdout
        self.assertIn("$mirror:off", out)
        self.assertNotIn("/mirror:", out)

    def test_manifest_hook_skills_and_marketplace(self):
        man = json.loads((self.P / ".codex-plugin" / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(man["name"], "mirror")
        hooks = json.loads((self.P / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
        self.assertEqual(list(hooks), ["UserPromptSubmit"])
        h = hooks["UserPromptSubmit"][0]["hooks"][0]
        self.assertIn("nudge-hook", h["command"])
        self.assertIn("PLUGIN_ROOT", h["command"])
        for skill in ("check", "on", "off", "snooze", "status", "report", "limit", "stop"):
            text = (self.P / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")
            self.assertIn(f"name: {skill}", text)
            self.assertNotIn("CLAUDE_PLUGIN_ROOT", text)
            policy = (self.P / "skills" / skill / "agents" / "openai.yaml").read_text(encoding="utf-8")
            self.assertIn("allow_implicit_invocation: false", policy, skill)
        self.assertEqual(man["version"], json.loads((ROOT / "plugins" / "mirror-claude" / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))["version"])
        market = json.loads((ROOT / ".agents" / "plugins" / "marketplace.json").read_text(encoding="utf-8"))
        entry = market["plugins"][0]
        self.assertEqual(entry["name"], man["name"])
        self.assertTrue((ROOT / entry["source"]["path"] / ".codex-plugin" / "plugin.json").exists())

    def test_report_skill_never_agrees_for_the_user_or_reads_the_report(self):
        text = (self.P / "skills" / "report" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("python3 mirror.py report --open", text)
        self.assertNotIn("report --yes", text)  # the first-run agreement stays the user's decision
        self.assertIn("Never add `--yes`", text)
        self.assertIn("Do not open or read the report file", text)

    def test_report_skill_asks_approval_to_leave_the_sandbox_with_the_same_command(self):
        text = (self.P / "skills" / "report" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("outside the sandbox", text)
        self.assertIn("exactly the same command", text)
        self.assertIn("Mirror saves its report in ~/Mirror", text)
        self.assertNotIn("--yes", text.replace("Never add `--yes`", "").replace("do not add flags", ""))



class EveningLimit(unittest.TestCase):
    """Evening limit (22 Nov 2026). Times are built in local time, so they read the same on any machine."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"MIRROR_HOME": self.tmp.name})
        self.env.start()
        from mirror_core import limit
        self.l = limit

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def at(self, day, hh, mm=0):
        from datetime import datetime
        return datetime(2026, 11, day, hh, mm).astimezone()

    def test_off_by_default_and_parse(self):
        self.assertIsNone(self.l.on_prompt("ok", True, now=self.at(23, 22)))
        self.assertFalse((Path(self.tmp.name) / "limit.json").exists())
        self.assertEqual(self.l.parse_time("19h"), "19:00")
        self.assertEqual(self.l.parse_time("19h30"), "19:30")
        self.assertEqual(self.l.parse_time("7:05"), "07:05")
        self.assertIsNone(self.l.parse_time("7pm"))
        self.assertIsNone(self.l.parse_time("25:00"))
        self.assertIn("24-hour", self.l.set_time("soon"))

    def test_holds_once_past_the_limit_then_carried_on(self):
        self.l.set_time("19:00", now=self.at(23, 10))
        self.assertIsNone(self.l.on_prompt("go", True, now=self.at(23, 18, 59)))
        line = self.l.on_prompt("go", True, now=self.at(23, 19, 12))
        self.assertIn("It's 19:12", line)
        self.assertIn("19:00", line)
        self.assertIsNone(self.l.on_prompt("go", True, now=self.at(23, 19, 13)))  # Enter: sent, carried on
        self.assertIsNone(self.l.on_prompt("more", True, now=self.at(23, 23, 40)))  # once per evening
        self.assertEqual(self.l.evenings()["2026-11-23"]["answer"], "carried_on")
        self.assertIsNotNone(self.l.on_prompt("go", True, now=self.at(24, 19, 5)))  # next evening, again

    def test_commands_and_pasted_text_are_not_held(self):
        self.l.set_time("19:00", now=self.at(23, 10))
        self.assertIsNone(self.l.on_prompt("<pasted_content>...", False, now=self.at(23, 20)))
        self.assertIsNotNone(self.l.on_prompt("go", True, now=self.at(23, 20, 1)))
        self.assertIsNone(self.l.on_prompt("/mirror:stop", True, now=self.at(23, 20, 2)))
        self.assertTrue(self.l.load()["pending"])  # answering Mirror is not carrying on

    def test_stop_and_left_are_recorded(self):
        self.l.set_time("19:00", now=self.at(23, 10))
        self.l.on_prompt("go", True, now=self.at(23, 19, 30))
        self.assertIn("19:31", self.l.stop(now=self.at(23, 19, 31)))
        self.assertEqual(self.l.evenings()["2026-11-23"]["answer"], "stopped")
        self.l.on_prompt("go", True, now=self.at(24, 21))
        self.l.on_prompt("good morning", True, now=self.at(25, 9))  # nothing more that evening
        self.assertEqual(self.l.evenings()["2026-11-24"]["answer"], "left")
        self.l.on_prompt("go", True, now=self.at(25, 20))
        self.l.on_prompt("go", True, now=self.at(25, 20, 1))   # carried on
        self.l.stop(now=self.at(25, 22, 30))                    # then stopped later
        ev = self.l.evenings()["2026-11-25"]
        self.assertEqual((ev["answer"], ev["stopped_at"]), ("carried_on", "22:30"))

    def test_after_midnight_belongs_to_the_evening_before(self):
        self.l.set_time("19:00", now=self.at(23, 10))
        line = self.l.on_prompt("go", True, now=self.at(24, 0, 30))
        self.assertIn("00:30", line)
        self.assertIn("2026-11-23", self.l.evenings())
        self.assertIsNone(self.l.on_prompt("go", True, now=self.at(24, 4, 59)))
        self.assertIsNone(self.l.on_prompt("go", True, now=self.at(24, 9)))  # morning: not past

    def test_state_holds_no_prompt_text(self):
        self.l.set_time("19:00", now=self.at(23, 10))
        self.l.on_prompt("my secret project plan zebra", True, now=self.at(23, 20))
        self.l.on_prompt("another private zebra", True, now=self.at(23, 20, 1))
        self.assertNotIn("zebra", (Path(self.tmp.name) / "limit.json").read_text(encoding="utf-8"))

    def test_mirror_off_and_on_drive_the_limit(self):
        from mirror_core import nudge
        nudge.respond("on")
        self.assertFalse(self.l.load()["enabled"])  # on never invents a limit
        self.l.set_time("19:00")
        nudge.respond("off")
        self.assertFalse(self.l.load()["enabled"])
        nudge.respond("on")
        self.assertTrue(self.l.load()["enabled"])

    def test_hook_blocks_with_the_limit_line(self):
        from mirror_core import nudge
        self.l.set_time("00:00")
        with mock.patch.object(self.l, "_now", return_value=self.at(23, 20)):
            out = json.loads(nudge.hook_main(json.dumps({"session_id": "a", "prompt": "go"})))
        self.assertEqual(out["decision"], "block")
        self.assertIn("You set 00:00", out["reason"])

    def test_time_summary_is_facts_only(self):
        from datetime import date
        from mirror_core.render_text import time_summary, past_limit
        days = [(date(2026, 11, 23), {"active_minutes": 130, "first": "09:00", "last": "23:10"}),
                (date(2026, 11, 24), {"active_minutes": 50, "first": "01:15", "last": "18:00"}),
                (date(2026, 11, 25), {"active_minutes": 20, "first": "10:00", "last": "17:00"})]
        out = "\n".join(time_summary(days, "19:00"))
        self.assertIn("3 h 20 min active over 3 days", out)
        self.assertIn("latest activity 23:10", out)
        self.assertIn("between midnight and 05:00 on 1 of 3 days", out)
        self.assertIn("Past your 19:00 limit on 2 of 3 days", out)
        self.assertFalse(past_limit(days[2][1], "19:00"))
        for word in ("too", "should", "bad", "good", "try"):
            self.assertNotIn(f" {word} ", f" {out.lower()} ")


if __name__ == "__main__":
    unittest.main()


class Doctor(Base):
    def test_doctor_prints_counts_not_text(self):
        code, out = run_cli(["doctor", "--yes"], self.env)
        self.assertEqual(code, 0)
        self.assertIn("parsed:", out)
        for phrase in ("login page", "cookie and a token", "renames files"):
            self.assertNotIn(phrase, out)


class NoTextKept(Base):
    def test_readers_return_no_message_text_or_paths(self):
        t1, a1, k1 = read_claude(self.claude)
        t2, a2, k2 = read_codex(self.codex)
        blob = repr(t1) + repr(a1) + repr(t2) + repr(a2) + repr(k1) + repr(k2)
        for phrase in ("login page", "cookie and a token", "renames files", "bouton de", "yes go ahead", "/home/demo", "-home-demo-app"):
            self.assertNotIn(phrase, blob)
        self.assertFalse(any(hasattr(t, "text") for t in t1 + t2))
        self.assertTrue(all(len(t.project) == 8 for t in t1 + t2))

    def test_commands_are_not_turns(self):
        t1, _, _ = read_claude(self.claude)
        self.assertNotIn("meta", {t.kind for t in t1})


class Feedback(Base):
    def test_feedback_command_and_share_card(self):
        code, _ = run_cli(["feedback", "--yes", "--match", "partly", "--note", "PRIVATE NOTE"], self.env)
        self.assertEqual(code, 0)
        _, card = run_cli(["share-card"], self.env)
        self.assertIn('"match": "partly"', card)
        self.assertNotIn("PRIVATE NOTE", card)


class QuizFirstRun(Base):
    """The one-time "look in the mirror" quiz: first report of a new install only, answers never stored."""

    def _cfg(self):
        return json.loads((self.root / "home" / "config.json").read_text(encoding="utf-8"))

    def _html(self):
        return next((self.root / "home" / "reports").glob("*.html")).read_text(encoding="utf-8")

    def test_new_install_is_marked_pending_and_few_messages_means_no_quiz(self):
        run_cli(["report", "--yes"], self.env)
        self.assertEqual(self._cfg()["quiz"], "pending")
        self.assertIn('"quiz": false', self._html())

    def test_first_report_has_the_quiz_once_and_day_holds_numbers_back(self):
        with mock.patch.object(mirror, "QUIZ_MIN_MESSAGES", 1):
            _, held = run_cli(["day", "--yes", "--no-feedback"], self.env)
            self.assertNotIn("Challenge rate", held)
            self.assertIn("--skip-quiz", held)
            run_cli(["report"], self.env)
            html = self._html()
            self.assertIn('"quiz": true', html)
            rest = without_feedback_link(html)
            self.assertNotIn("https://", rest)
            self.assertNotIn("http://", rest.replace("http://www.w3.org", ""))
            self.assertEqual(self._cfg()["quiz"], "shown")
            run_cli(["report"], self.env)
            self.assertIn('"quiz": false', self._html())
            _, shown = run_cli(["day", "--no-feedback"], self.env)
            self.assertIn("Challenge rate", shown)

    def test_skip_quiz_shows_numbers_and_never_asks(self):
        with mock.patch.object(mirror, "QUIZ_MIN_MESSAGES", 1):
            _, out = run_cli(["day", "--yes", "--no-feedback", "--skip-quiz"], self.env)
            self.assertIn("Challenge rate", out)
            self.assertEqual(self._cfg()["quiz"], "skipped")
            run_cli(["report"], self.env)
            self.assertIn('"quiz": false', self._html())

    def test_existing_install_is_not_quizzed(self):
        home = self.root / "home"
        home.mkdir()
        (home / "config.json").write_text(json.dumps({"consent_version": 2, "consented_at": "2026-09-01T10:00:00"}), encoding="utf-8")
        with mock.patch.object(mirror, "QUIZ_MIN_MESSAGES", 1):
            _, out = run_cli(["day", "--no-feedback"], self.env)
            self.assertIn("Challenge rate", out)
            run_cli(["report"], self.env)
        self.assertIn('"quiz": false', self._html())
        self.assertNotIn("quiz", self._cfg())

    def test_only_a_state_word_is_stored_never_guesses(self):
        with mock.patch.object(mirror, "QUIZ_MIN_MESSAGES", 1):
            run_cli(["report", "--yes"], self.env)
        self.assertEqual(set(self._cfg()), {"consent_version", "consented_at", "quiz"})


class ReportMobileFirst(unittest.TestCase):
    """Cheap guards for the mobile-first rules in CONTRIBUTING.md. A real check at 375 px is still done by eye."""
    TPL = (ROOT / "mirror_core" / "report_template.html").read_text(encoding="utf-8")

    def test_viewport_meta_and_phone_sized_buttons(self):
        self.assertIn('name="viewport"', self.TPL)
        self.assertRegex(self.TPL, r"button\{[^}]*min-height:44px")

    def test_every_report_table_is_in_a_scroll_wrapper(self):
        import re
        for m in re.finditer(r'<table id="(\w+)"', self.TPL):
            before = self.TPL[:m.start()].rsplit('<div class="tw"', 1)
            self.assertEqual(len(before), 2, m.group(1) + " is not wrapped")
            self.assertNotIn("</div>", before[1].split(">", 1)[1], m.group(1) + " is not wrapped")

    def test_charts_are_tappable_on_a_phone(self):
        self.assertIn('class="note readout"', self.TPL.replace("className='note readout'", 'class="note readout"'))
        self.assertIn("B=cw<520?", self.TPL)  # heatmap uses 3-hour bins on a narrow screen
        self.assertIn("nW=cw<520?12:27", self.TPL)  # calendar shows 12 weeks on a narrow screen
        self.assertIn('<details id="more">', self.TPL)

    def test_report_text_is_not_below_14px_except_chart_labels(self):
        import re
        css = self.TPL.split("</style>")[0]
        small = [m for m in re.findall(r"([^{}]+)\{[^}]*font-size:(\d+)px", css) if int(m[1]) < 14]
        for sel, px in small:
            self.assertTrue(any(k in sel for k in ("svg text", ".eyebrow", ".ramp")), sel + " " + px + "px")


class SessionDrift(unittest.TestCase):
    """Use case 2: how messages change by minutes into a stretch and by hour. Synthetic logs only."""

    def setUp(self):
        from mirror_core.drift import drift
        self.drift = drift
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.claude, self.start = make_fixtures.build_drift(self.root / "long")
        self.turns, self.actions, _ = read_claude(self.claude)
        self.env = {"MIRROR_HOME": str(self.root / "home"), "MIRROR_CLAUDE_DIR": str(self.claude),
                    "MIRROR_CODEX_DIR": str(self.root / "none-codex"), "MIRROR_CURSOR_DIR": str(self.root / "none-cursor")}

    def tearDown(self):
        self.tmp.cleanup()

    def test_drift_pools_counts_by_minutes_into_a_stretch(self):
        r = self.drift(self.turns, self.actions)
        self.assertEqual(r["stretches"], 2)  # the 45-minute gap starts a new stretch
        self.assertEqual(r["longest_minutes"], 150)
        b = {c["label"]: c for c in r["buckets"]}
        self.assertEqual([b[k]["messages"] for k in ("0-30 min", "30-60 min", "60-120 min", "120+ min")], [10, 6, 12, 7])
        self.assertEqual(b["0-30 min"]["asked"], 5)        # 3 in stretch 1 and 2 in stretch 2, pooled
        self.assertEqual(b["0-30 min"]["asked_pct"], 50.0)  # 5 of 10, not the mean of 50% and 50%
        self.assertEqual(b["0-30 min"]["stretches"], 2)
        self.assertEqual(b["60-120 min"]["asked_pct"], 0.0)
        self.assertEqual((b["60-120 min"]["quick"], b["60-120 min"]["approvals"]), (6, 6))
        self.assertGreater(b["0-30 min"]["median_chars"], b["120+ min"]["median_chars"])
        self.assertEqual(b["120+ min"]["median_chars"], float(len(make_fixtures.APPROVAL)))

    def test_drift_hides_cells_with_fewer_than_5(self):
        r = self.drift(self.turns, self.actions)
        h15 = r["hours"][(self.start.hour + 3) % 24]  # stretch 2: 4 messages
        self.assertEqual(h15["messages"], 4)
        self.assertIsNone(h15["asked_pct"])
        self.assertIsNone(h15["median_chars"])
        b = {c["label"]: c for c in r["buckets"]}
        self.assertEqual(b["30-60 min"]["approvals"], 3)
        self.assertIsNone(b["30-60 min"]["quick_pct"])  # 3 timed approvals: too few to show a share

    def test_drift_totals_match_the_day_numbers(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        c2, x2, _ = make_fixtures.build(Path(tmp.name))
        t2, a2, _ = read_claude(c2)
        t3, a3, _ = read_codex(x2)
        for turns, actions in ((self.turns, self.actions), (t2 + t3, a2 + a3)):
            r = self.drift(turns, actions)
            days = by_day(turns, actions).values()
            for part in ("buckets", "hours"):
                self.assertEqual(sum(c["messages"] for c in r[part]), sum(s["_counts"]["engaged"] for s in days))
                self.assertEqual(sum(c["approvals"] for c in r[part]), sum(s["idx"]["approvals_after_writes"] for s in days))
                self.assertEqual(sum(c["quick"] for c in r[part]), sum(s["idx"]["quick_approvals"] for s in days))

    def test_drift_window_counts_only_its_days(self):
        everything = self.drift(self.turns, self.actions)
        self.assertEqual(self.drift(self.turns, self.actions, dates={self.start.date()}), everything)
        other = self.drift(self.turns, self.actions, dates={self.start.date() - timedelta(days=30)})
        self.assertEqual(sum(c["messages"] for c in other["buckets"]), 0)
        self.assertEqual((other["stretches"], other["longest_minutes"]), (0, 0))  # stretches outside the window are not counted

    def test_drift_week_and_report_have_no_message_text(self):
        code, out = run_cli(["week", "--yes", "--skip-quiz"], self.env)
        self.assertEqual(code, 0)
        self.assertIn("How a stretch changes your messages", out)
        self.assertIn("0-30 min", out)
        self.assertIn("120+ min", out)
        self.assertIn("1 hour with fewer than 5 messages not shown", out)
        run_cli(["report", "--yes", "--skip-quiz"], self.env)
        html = next((self.root / "home" / "reports").glob("*.html")).read_text(encoding="utf-8")
        self.assertIn('id="drifttab"', html)
        self.assertIn('"label": "60-120 min"', html)
        for text in (out, html):
            self.assertNotIn(make_fixtures.QUESTION, text)
            self.assertNotIn(make_fixtures.DIRECTIVE, text)
            self.assertNotIn("/home/demo/long", text)

    def test_explain_drift_reveals_only(self):
        code, out = run_cli(["explain", "drift"], {})
        self.assertEqual(code, 0)
        self.assertIn("What it cannot tell you: Fewer questions late in a stretch can mean the task got clear", out)
        self.assertNotIn("practice", out.lower())
        tpl = (ROOT / "mirror_core" / "report_template.html").read_text(encoding="utf-8")
        block = tpl.split("session drift (pooled")[1].split("// ---------- calendar")[0]
        _, week = run_cli(["week", "--yes", "--skip-quiz"], self.env)
        week = week.split("How a stretch changes your messages")[1].split("Mirror is an exploration")[0]  # the disclaimer says "not a score"
        for text in (out, block, week):  # what a person reads: the explain entry, the report block, the week section
            for word in ("fatigue", "cognitive", "health", "score", "you should"):
                self.assertNotIn(word, text.lower())


class Docs(unittest.TestCase):
    def test_skill_frontmatter(self):
        s = (ROOT / "SKILL.md").read_text(encoding="utf-8")
        self.assertTrue(s.startswith("---\nname: mirror\ndescription: "))
        self.assertIn("Never open, read, list, search or copy anything in `~/.claude`", s)

    def test_threat_model_names_real_tests(self):
        import re
        doc = (ROOT / "THREAT-MODEL.md").read_text(encoding="utf-8")
        src = (ROOT / "tests" / "test_mirror.py").read_text(encoding="utf-8")
        names = set(re.findall(r"`(test_[a-z_]+)`", doc))
        self.assertTrue(names)
        for n in names:
            self.assertIn("def " + n, src, n)


class Launchers(unittest.TestCase):
    NETWORK_WORDS = ("curl", "wget", "invoke-webrequest", "bitsadmin", "certutil", "powershell", "ssh ", "scp ", "ftp", "nc ", "http://")

    def test_launchers_exist_and_do_not_fetch_anything(self):
        for name in ("Mirror.command", "Mirror.bat", "Mirror Report.command", "Mirror Report.bat"):
            text = (ROOT / name).read_text(encoding="utf-8").lower()
            for w in self.NETWORK_WORDS:
                self.assertNotIn(w, text, name + " contains " + w)
            self.assertIn("mirror.py", text)

    def test_command_file_is_executable_and_bat_is_crlf(self):
        for n in ("Mirror.command", "Mirror Report.command"):
            if os.name != "nt":
                self.assertTrue(os.access(ROOT / n, os.X_OK), n)
            self.assertTrue((ROOT / n).read_text(encoding="utf-8").startswith("#!/bin/bash"))
        for n in ("Mirror.bat", "Mirror Report.bat"):
            self.assertIn(b"\r\n", (ROOT / n).read_bytes(), n)


class ReportsFolder(Base):
    def test_default_is_visible_home_folder_unless_home_overridden(self):
        from mirror_core import store
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("MIRROR_HOME", None)
            os.environ.pop("MIRROR_REPORTS", None)
            self.assertEqual(store.reports_dir(), Path.home() / "Mirror")
        with mock.patch.dict(os.environ, {"MIRROR_HOME": str(self.root / "h")}):
            os.environ.pop("MIRROR_REPORTS", None)
            self.assertEqual(store.reports_dir(), self.root / "h" / "reports")
        self.assertNotIn(Path.home() / "Documents", [store.reports_dir()])

    def test_forget_removes_only_mirror_reports(self):
        rep = self.root / "visible"
        rep.mkdir()
        (rep / "mirror-2026-01-01.html").write_text("x", encoding="utf-8")
        (rep / "my-own-notes.txt").write_text("keep me", encoding="utf-8")
        env = dict(self.env, MIRROR_REPORTS=str(rep))
        run_cli(["day", "--yes", "--no-feedback"], env)
        run_cli(["forget"], env)
        self.assertFalse((rep / "mirror-2026-01-01.html").exists())
        self.assertTrue((rep / "my-own-notes.txt").exists())
        self.assertFalse((self.root / "home").exists())


class Ledger(Base):
    """The numbers-only record of each day in ~/.mirror/days.jsonl."""

    def _rows(self):
        p = self.root / "home" / "days.jsonl"
        return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines()]

    def test_ledger_holds_numbers_only(self):
        from mirror_core import ledger
        from mirror_core.classify import RULES_VERSION
        _, out = run_cli(["day", "--yes", "--no-feedback"], self.env)
        self.assertIn("numbers-only record", out)  # said once, when the file is created
        _, out2 = run_cli(["day", "--yes", "--no-feedback"], self.env)
        self.assertNotIn("numbers-only record", out2)
        raw = (self.root / "home" / "days.jsonl").read_text(encoding="utf-8")
        for phrase in ("login page", "cookie and a token", "renames files", "bouton", "/home/demo", "demo", "sess-1", "rollout", "claude-test", "codex-test"):
            self.assertNotIn(phrase, raw)
        rows = self._rows()
        self.assertTrue(rows)
        for r in rows:
            self.assertEqual(set(r), {"date", "rules", "quick_seconds", "stats"})
            self.assertEqual(r["rules"], RULES_VERSION)
            self.assertTrue(set(r["stats"]) <= set(ledger.FIELDS))

    def test_ledger_keeps_days_the_logs_lost(self):
        run_cli(["day", "--yes", "--no-feedback"], self.env)
        today = self._rows()[-1]
        old = dict(today, date="2026-01-05", rules=0)
        p = self.root / "home" / "days.jsonl"
        p.write_text(json.dumps(old) + "\n" + p.read_text(encoding="utf-8"), encoding="utf-8")
        for f in (self.claude / "projects").rglob("*.jsonl"):
            f.unlink()  # Claude Code's cleanup removes today's session
        run_cli(["report", "--yes"], self.env)
        rows = {r["date"]: r for r in self._rows()}
        self.assertIn("2026-01-05", rows)
        self.assertEqual(rows[today["date"]]["stats"]["prompts"], today["stats"]["prompts"])  # the fuller day is kept
        html = next((self.root / "home" / "reports").glob("*.html")).read_text(encoding="utf-8")
        data = json.loads(html.split("const D=", 1)[1].split(";\n", 1)[0])
        self.assertIn("2026-01-05", [d["date"] for d in data["days"]])
        self.assertEqual(data["ledger"]["days"], 2)
        self.assertEqual(data["ledger"]["other_rules"], 1)  # the old day was counted with older rules

    def test_days_still_in_the_logs_are_recomputed(self):
        from datetime import date
        from mirror_core import ledger
        from mirror_core.indexes import day_stats
        from mirror_core.classify import RULES_VERSION
        logs = by_day(*read_claude(self.claude, 60)[:2])
        d = next(iter(logs))
        small = day_stats([], [])
        rows = {d: {"rules": 0, "quick_seconds": 15, "stats": small},
                date(2026, 1, 5): {"rules": RULES_VERSION, "quick_seconds": 15, "stats": logs[d]}}
        days, out, info = ledger.merge(logs, 15, rows)
        self.assertIs(days[d], logs[d])
        self.assertEqual(out[d]["rules"], RULES_VERSION)
        self.assertIn(date(2026, 1, 5), days)
        self.assertEqual((info["days"], info["other_rules"]), (1, 0))

    def test_broken_ledger_lines_are_skipped_and_hours_come_back_as_numbers(self):
        from mirror_core import ledger
        run_cli(["day", "--yes", "--no-feedback"], self.env)
        p = self.root / "home" / "days.jsonl"
        p.write_text("not json\n" + json.dumps({"date": "2026-01-01", "stats": "x"}) + "\n" + p.read_text(encoding="utf-8"), encoding="utf-8")
        with mock.patch.dict(os.environ, self.env):
            rows = ledger.read()
        self.assertEqual(len(rows), 1)
        s = next(iter(rows.values()))["stats"]
        self.assertTrue(all(isinstance(h, int) for h in s["hours_prompts"]))

    def test_ledger_off_stops_reading_and_writing_and_forget_deletes_only_it(self):
        run_cli(["day", "--yes", "--no-feedback"], self.env)
        p = self.root / "home" / "days.jsonl"
        p.write_text(p.read_text(encoding="utf-8") + json.dumps(dict(json.loads(p.read_text(encoding="utf-8").splitlines()[0]), date="2026-01-05")) + "\n", encoding="utf-8")
        before = p.read_text(encoding="utf-8")
        _, out = run_cli(["ledger", "off"], self.env)
        self.assertIn("off", out)
        cfg = json.loads((self.root / "home" / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(cfg["ledger"], "off")
        run_cli(["report", "--yes"], self.env)
        self.assertEqual(p.read_text(encoding="utf-8"), before)  # not written
        html = next((self.root / "home" / "reports").glob("*.html")).read_text(encoding="utf-8")
        data = json.loads(html.split("const D=", 1)[1].split(";\n", 1)[0])
        self.assertNotIn("2026-01-05", [d["date"] for d in data["days"]])  # not read: log days only
        self.assertTrue(data["ledger"]["off"])
        _, out = run_cli(["ledger", "status"], self.env)
        self.assertIn("off", out)
        run_cli(["ledger", "forget"], self.env)
        self.assertFalse(p.exists())
        self.assertTrue((self.root / "home" / "config.json").exists())  # only the ledger goes
        run_cli(["day", "--yes", "--no-feedback"], self.env)
        self.assertFalse(p.exists())  # still off
        run_cli(["ledger", "on"], self.env)
        run_cli(["day", "--yes", "--no-feedback"], self.env)
        self.assertTrue(p.exists())

    def test_forget_deletes_ledger_and_markers(self):
        run_cli(["day", "--yes", "--no-feedback"], self.env)
        run_cli(["mark", "tried a new rule"], self.env)
        self.assertTrue((self.root / "home" / "days.jsonl").exists())
        self.assertTrue((self.root / "home" / "marks.jsonl").exists())
        run_cli(["forget"], self.env)
        self.assertFalse((self.root / "home").exists())


class Markers(Base):
    LINE = "Before and after is not cause and effect: many things change at once."

    def test_mark_add_list_remove(self):
        code, out = run_cli(["mark", "started", "using", "Coanda", "--day", "2026-11-02"], self.env)
        self.assertEqual(code, 0)
        self.assertIn("2026-11-02", out)
        run_cli(["mark", "new model", "--day", "2026-10-01"], self.env)
        _, out = run_cli(["mark", "list"], self.env)
        self.assertLess(out.index("new model"), out.index("started using Coanda"))  # oldest first
        code, out = run_cli(["mark", "remove", "1"], self.env)
        self.assertEqual(code, 0)
        _, out = run_cli(["mark", "list"], self.env)
        self.assertNotIn("new model", out)
        self.assertEqual(run_cli(["mark", "remove", "9"], self.env)[0], 2)

    def test_mark_refuses_empty_long_or_bad_day(self):
        self.assertEqual(run_cli(["mark", " "], self.env)[0], 2)
        self.assertEqual(run_cli(["mark", "x" * 200], self.env)[0], 2)
        self.assertEqual(run_cli(["mark", "ok", "--day", "yesterday"], self.env)[0], 2)
        self.assertFalse((self.root / "home" / "marks.jsonl").exists())

    def test_markers_never_in_share_card(self):
        run_cli(["feedback", "--yes", "--match", "yes", "--note", "a note"], self.env)
        run_cli(["mark", "SECRET MARKER words"], self.env)
        for argv in (["share-card"], ["share-card", "--include-note"]):
            _, card = run_cli(argv, self.env)
            self.assertNotIn("SECRET MARKER", card)
        tpl = (ROOT / "mirror_core" / "report_template.html").read_text(encoding="utf-8")
        card_js = tpl.split("function card(){", 1)[1].split("$('card').value", 1)[0]
        self.assertNotIn("marks", card_js)  # the report's share box builds from your day answers only

    def test_report_shows_before_and_after_with_the_plain_line_and_no_verdict(self):
        from datetime import date
        run_cli(["mark", "tried a <b>new</b> tool", "--day", (date.today() - timedelta(days=2)).isoformat()], self.env)
        run_cli(["report", "--yes"], self.env)
        html = next((self.root / "home" / "reports").glob("*.html")).read_text(encoding="utf-8")
        self.assertIn(self.LINE, html)
        self.assertIn("tried a <b>new<\\/b> tool", html)  # carried as data, escaped when shown
        block = html.split("before and after a marker", 1)[1].split("(function(){const L=D.ledger", 1)[0].lower()
        for word in ("better", "worse", "improv", "worked", "caused", "success", "s2", "s3"):
            self.assertNotIn(word, block)
        self.assertIn("esc(k.note)", block)


class Nudge(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"MIRROR_HOME": self.tmp.name})
        self.env.start()
        from mirror_core import nudge
        self.n = nudge
        from datetime import datetime, timezone
        self.t0 = datetime(2026, 9, 28, 9, 0, tzinfo=timezone.utc)

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def run_prompts(self, texts, start, step_min=1, sid="s"):
        out = []
        for i, t in enumerate(texts):
            out.append(self.n.on_prompt(sid, t, now=start + timedelta(minutes=i * step_min)))
        return out

    def test_off_by_default_intro_once(self):
        out = self.run_prompts(["ok"] * 40, self.t0)
        self.assertEqual(out[0], self.n.INTRO)
        self.assertEqual([m for m in out[1:] if m], [])

    def test_fires_at_threshold_and_resets(self):
        self.n.respond("on", now=self.t0)
        out = self.run_prompts(["go ahead"] * 30, self.t0)
        self.assertIn("30 messages", out[29])
        self.assertEqual([m for m in out[:29] if m], [])

    def test_question_or_pushback_resets_streak(self):
        self.n.respond("on", now=self.t0)
        out = self.run_prompts(["ok"] * 20 + ["why did you skip the tests?"] + ["ok"] * 20, self.t0)
        self.assertEqual([m for m in out if m], [])

    def test_commands_and_pastes_not_counted(self):
        self.n.respond("on", now=self.t0)
        out = self.run_prompts(["/model", "/mirror:status", "x" * 3000] * 20, self.t0)
        self.assertEqual([m for m in out if m], [])

    def test_cooldown_and_snooze(self):
        self.n.respond("on", now=self.t0)
        out = self.run_prompts(["ok"] * 60, self.t0)  # 60 minutes: second streak inside the 2 h cooldown
        self.assertEqual(len([m for m in out if m]), 1)
        self.n.respond("snooze", minutes=600, now=self.t0 + timedelta(hours=3))
        out = self.run_prompts(["ok"] * 40, self.t0 + timedelta(hours=3))
        self.assertEqual([m for m in out if m], [])

    def test_off_stops_everything(self):
        self.n.respond("on", now=self.t0)
        self.n.respond("off", now=self.t0)
        out = self.run_prompts(["ok"] * 40, self.t0)
        self.assertEqual([m for m in out if m], [])

    def test_ignored_nudges_back_off_then_step_back(self):
        self.n.respond("on", now=self.t0)
        msgs = []
        t = self.t0
        for _ in range(4):
            out = self.run_prompts(["ok"] * 30, t)
            msgs += [m for m in out if m]
            t += timedelta(hours=20)  # beyond any cooldown multiple
        self.assertEqual(msgs[-1], self.n.STEP_BACK)
        out = self.run_prompts(["ok"] * 30, t)
        self.assertEqual([m for m in out if m], [])  # quiet for a day

    def test_answering_resets_ignored_count(self):
        self.n.respond("on", now=self.t0)
        self.run_prompts(["ok"] * 30, self.t0)
        self.n.respond("check", now=self.t0 + timedelta(minutes=31))
        self.assertEqual(self.n.load()["ignored_in_row"], 0)
        self.assertIn("check 1", self.n.status())

    def test_pushback_after_nudge_counts_as_acted(self):
        self.n.respond("on", now=self.t0)
        self.run_prompts(["ok"] * 30, self.t0)  # nudge on the 30th
        st = self.n.load(); st["ignored_in_row"] = 2; self.n.save(st)
        self.n.on_prompt("s", "Then it's not ok, explain why", now=self.t0 + timedelta(minutes=31))
        st = self.n.load()
        self.assertFalse(st["pending"])
        self.assertEqual(st["ignored_in_row"], 0)
        self.assertIn("acted (asked or pushed back) 1", self.n.status())

    def test_sending_anyway_counts_as_ignored(self):
        self.n.respond("on", now=self.t0)
        self.run_prompts(["ok"] * 30, self.t0)
        self.n.on_prompt("s", "ok", now=self.t0 + timedelta(minutes=31))
        st = self.n.load()
        self.assertFalse(st["pending"])
        self.assertEqual(st["ignored_in_row"], 1)
        self.assertIn("sent anyway 1", self.n.status())

    def test_new_instruction_after_nudge_counts_as_edited(self):
        self.n.respond("on", now=self.t0)
        self.run_prompts(["ok"] * 30, self.t0)
        st = self.n.load(); st["ignored_in_row"] = 2; self.n.save(st)
        self.n.on_prompt("s", "Now write the tests for the payment step", now=self.t0 + timedelta(minutes=31))
        self.assertEqual(self.n.load()["ignored_in_row"], 0)
        self.assertIn("edited 1", self.n.status())

    def test_state_holds_no_prompt_text(self):
        self.n.respond("on", now=self.t0)
        self.run_prompts(["SECRET CLIENT NAME ok"] * 35 + ["why SECRET?"], self.t0)
        raw = (Path(self.tmp.name) / "nudge.json").read_text(encoding="utf-8")
        self.assertNotIn("SECRET", raw)

    def test_hook_never_raises(self):
        self.assertEqual(self.n.hook_main("not json"), "")
        self.assertEqual(self.n.hook_main('{"user_prompt": null}'), json.dumps({"systemMessage": self.n.INTRO}))

    def test_hook_reads_both_prompt_keys_and_blocks_on_nudge(self):
        self.n.respond("on")  # real clock: the hook below uses it too
        st = self.n.load(); st["threshold"] = 3; self.n.save(st)
        outs = [self.n.hook_main(json.dumps({"session_id": "a", "prompt": "ok"})) for _ in range(3)]
        self.assertEqual(outs[:2], ["", ""])
        out = json.loads(outs[2])
        self.assertEqual(out["decision"], "block")
        self.assertIn("Mirror held this message", out["reason"])
        st = self.n.load(); st["last_nudge"] = None; self.n.save(st)
        outs = [self.n.hook_main(json.dumps({"session_id": "b", "user_prompt": "ok"})) for _ in range(3)]
        self.assertEqual(json.loads(outs[2])["decision"], "block")


    def test_band_present_shortens_the_reason_but_still_blocks(self):
        from datetime import datetime, timezone
        self.n.respond("on")
        st = self.n.load(); st["threshold"] = 3; self.n.save(st)
        band = Path(self.tmp.name) / "band.json"
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        band.write_text(json.dumps({"sessions": {"a": now}}), encoding="utf-8")
        outs = [self.n.hook_main(json.dumps({"session_id": "a", "prompt": "ok"})) for _ in range(3)]
        out = json.loads(outs[2])
        self.assertEqual(out["decision"], "block")
        self.assertEqual(out["reason"], self.n.BAND_LINE)
        # Another session, or a stale heartbeat, gets today's full line.
        self.assertFalse(self.n.band_present("b"))
        stale = (datetime.now(timezone.utc) - timedelta(seconds=self.n.BAND_FRESH_SECONDS + 5)).isoformat(timespec="seconds")
        band.write_text(json.dumps({"sessions": {"a": stale}}), encoding="utf-8")
        self.assertFalse(self.n.band_present("a"))
        band.write_text("not json", encoding="utf-8")
        self.assertFalse(self.n.band_present("a"))

class BandContract(unittest.TestCase):
    """Band contract v1 (22 Nov 2026): nudge-now.json out, answers in, one pending nudge per session."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name)
        self.env = mock.patch.dict(os.environ, {"MIRROR_HOME": self.tmp.name})
        self.env.start()
        from mirror_core import nudge
        from datetime import datetime, timezone
        # hook_main reads the real clock: on the first message of a week the welcome-back line answers
        # first (seen Mon 7 Dec 2026), and in the evening the limit could. Neither is under test here.
        self.quiet = [mock.patch.object(nudge.welcome, "on_prompt", return_value=None),
                      mock.patch.object(nudge.limit, "on_prompt", return_value=None)]
        for q in self.quiet:
            q.start()
        self.n = nudge
        self.dt = datetime
        self.utc = timezone.utc
        self.t0 = datetime(2026, 11, 22, 18, 0, tzinfo=timezone.utc)
        self.n.respond("on", now=self.t0)
        st = self.n.load(); st["threshold"] = 3; self.n.save(st)

    def tearDown(self):
        for q in self.quiet:
            q.stop()
        self.env.stop()
        self.tmp.cleanup()

    def fire(self, sid="a", start=None):
        t = start or self.t0
        out = None
        for i in range(3):
            out = self.n._on_prompt(sid, "ok", now=t + timedelta(seconds=i))
        return out

    def now_file(self):
        return json.loads((self.home / "nudge-now.json").read_text(encoding="utf-8"))

    def band(self, **kw):
        (self.home / "band.json").write_text(json.dumps(kw), encoding="utf-8")

    def answer(self, sid, button, delta=10, at=None):
        stamp = at or (self.t0 + timedelta(seconds=2 + delta)).isoformat(timespec="seconds")
        self.band(v=1, sessions={}, answers={sid: {"at": stamp, "button": button}})

    # M1
    def test_nudge_now_carries_every_field(self):
        msg, shown_in = self.fire()
        self.assertEqual(shown_in, "chat")
        f = self.now_file()
        self.assertEqual(sorted(f), ["ask", "at", "buttons", "session_id", "shown_in", "text", "v"])
        self.assertEqual(f["v"], 1)
        self.assertEqual(f["session_id"], "a")
        self.assertEqual(f["text"], "3 messages without a question.")
        self.assertEqual(f["ask"], self.n.ASK_PLAIN)
        self.assertEqual(f["shown_in"], "chat")
        self.assertEqual(f["buttons"], ["check", "send", "snooze", "dismiss", "off"])
        self.assertEqual(self.dt.fromisoformat(f["at"]), self.t0 + timedelta(seconds=2))
        self.assertIn(f["text"] + " " + f["ask"], msg)  # the chat line says the same words
        self.assertFalse(list(self.home.glob("*.tmp")))  # atomic: no temp file left

    def test_shown_in_follows_band_present(self):
        now = self.t0 + timedelta(seconds=2)
        self.band(v=1, sessions={"a": now.isoformat(timespec="seconds")})
        _, shown_in = self.fire()
        self.assertEqual(shown_in, "band")
        self.assertEqual(self.now_file()["shown_in"], "band")

    def test_hook_pointer_matches_shown_in(self):
        st = self.n.load(); st["last_nudge"] = None; self.n.save(st)
        self.band(sessions={"a": self.dt.now(self.utc).isoformat(timespec="seconds")})
        outs = [self.n.hook_main(json.dumps({"session_id": "a", "prompt": "ok"})) for _ in range(3)]
        self.assertEqual(json.loads(outs[2])["reason"], self.n.BAND_LINE)
        self.assertEqual(self.now_file()["shown_in"], "band")

    def test_action_copy_wording_is_exact(self):
        st = self.n.load(); st["action_copy"] = 1.0; self.n.save(st)
        self.fire()
        self.assertEqual(self.now_file()["ask"], self.n.ASK_ACTION)

    def test_ratio_rule_text(self):
        st = self.n.load(); st.update(rule="ratio", window=5, ratio_threshold=0.9); self.n.save(st)
        for i in range(5):
            self.n.on_prompt("a", "ok", now=self.t0 + timedelta(seconds=i))
        self.assertEqual(self.now_file()["text"], "5 of your last 5 messages had no question or pushback.")

    def test_wording_is_localised_for_codex(self):
        with mock.patch.object(self.n, "localize", lambda t: t.replace("Claude's last answer", "the last answer")):
            self.fire()
        self.assertEqual(self.now_file()["ask"], "Review the last answer?")

    def test_file_removed_when_the_nudge_closes(self):
        self.fire()
        self.assertTrue((self.home / "nudge-now.json").exists())
        self.n.on_prompt("a", "ok", now=self.t0 + timedelta(minutes=1))
        self.assertFalse((self.home / "nudge-now.json").exists())
        self.fire(start=self.t0 + timedelta(hours=10))
        self.n.respond("off", now=self.t0 + timedelta(hours=11))
        self.assertFalse((self.home / "nudge-now.json").exists())

    def test_held_back_nudge_writes_nothing(self):
        st = self.n.load(); st["holdback"] = 0.9; self.n.save(st)
        with mock.patch.object(self.n, "_rand", lambda: 0.0):
            msg, shown_in = self.fire()
        self.assertEqual((msg, shown_in), (None, None))
        self.assertFalse((self.home / "nudge-now.json").exists())

    # M2
    def test_pending_nudge_belongs_to_its_session(self):
        self.fire("a")
        self.assertEqual(self.n.load()["pending_session"], "a")
        self.n.on_prompt("b", "ok", now=self.t0 + timedelta(minutes=1))
        st = self.n.load()
        self.assertTrue(st["pending"])  # b did not close it
        self.assertEqual(st["log"][-1]["event"], "nudge")  # and was not labelled by it
        self.assertTrue((self.home / "nudge-now.json").exists())
        self.n.on_prompt("a", "why?", now=self.t0 + timedelta(minutes=2))
        st = self.n.load()
        self.assertFalse(st["pending"])
        self.assertEqual([e["response"] for e in st["log"] if e["event"] == "response"], ["acted"])

    # M3
    def test_dismissed_closes_without_touching_the_cooldown(self):
        self.fire()
        st = self.n.load(); st["ignored_in_row"] = 2; self.n.save(st)
        self.answer("a", "dismiss")
        self.assertEqual(self.n.apply_answers(now=self.t0 + timedelta(seconds=20)), "dismiss")
        st = self.n.load()
        self.assertFalse(st["pending"])
        self.assertEqual(st["ignored_in_row"], 2)
        self.assertEqual(st["log"][-1]["response"], "dismissed")
        self.assertIn("dismissed 1", self.n.status())
        self.assertFalse((self.home / "nudge-now.json").exists())

    def test_sent_anyway_is_exact_with_no_cooldown_doubling(self):
        self.fire()
        self.answer("a", "send")
        self.n.apply_answers(now=self.t0 + timedelta(seconds=20))
        st = self.n.load()
        self.assertEqual(st["log"][-1]["response"], "sent_anyway")
        self.assertEqual(st["ignored_in_row"], 0)
        self.assertIn("sent anyway 1", self.n.status())
        # the held prompt then arrives and is counted as an ordinary message, not labelled again
        self.n.on_prompt("a", "ok", now=self.t0 + timedelta(seconds=21))
        self.assertEqual([e["response"] for e in self.n.load()["log"] if e["event"] == "response"], ["sent_anyway"])

    def test_typed_approval_still_counts_as_ignored(self):
        self.fire()
        self.n.on_prompt("a", "ok", now=self.t0 + timedelta(minutes=1))
        self.assertEqual(self.n.load()["ignored_in_row"], 1)

    def test_check_closes_pending(self):
        self.fire()
        st = self.n.load(); st["ignored_in_row"] = 2; self.n.save(st)
        self.answer("a", "check")
        self.n.apply_answers(now=self.t0 + timedelta(seconds=20))
        st = self.n.load()
        self.assertEqual((st["log"][-1]["response"], st["ignored_in_row"], st["pending"]), ("check", 0, False))

    def test_snooze_and_off_act_as_their_commands(self):
        self.fire()
        self.answer("a", "snooze")
        self.n.apply_answers(now=self.t0 + timedelta(seconds=20))
        st = self.n.load()
        self.assertEqual([e["response"] for e in st["log"] if e["event"] == "response"], ["snooze"])
        self.assertEqual(self.n._parse(st["snooze_until"]), self.t0 + timedelta(seconds=20, minutes=st["cooldown_minutes"]))
        self.fire(start=self.t0 + timedelta(days=1))
        self.answer("a", "off", at=(self.t0 + timedelta(days=1, seconds=30)).isoformat(timespec="seconds"))
        self.n.apply_answers(now=self.t0 + timedelta(days=1, seconds=40))
        st = self.n.load()
        self.assertEqual((st["enabled"], [e["response"] for e in st["log"] if e["event"] == "response"][-1]), (False, "off"))

    def test_an_answer_is_never_applied_twice(self):
        self.fire()
        self.answer("a", "dismiss")
        self.assertEqual(self.n.apply_answers(now=self.t0 + timedelta(seconds=20)), "dismiss")
        self.assertEqual(self.n.load()["answers_applied"]["a"], (self.t0 + timedelta(seconds=12)).isoformat(timespec="seconds"))
        # same file, a second hook call: nothing to close
        self.assertIsNone(self.n.apply_answers(now=self.t0 + timedelta(seconds=25)))
        # a new nudge in the same session, the old answer is older than it: not applied
        self.fire(start=self.t0 + timedelta(hours=10))
        self.assertIsNone(self.n.apply_answers(now=self.t0 + timedelta(hours=10, seconds=5)))
        self.assertTrue(self.n.load()["pending"])
        # an answer stamped at the new nudge's own second would apply once, then never again
        self.answer("a", "send", at=(self.t0 + timedelta(hours=10, seconds=2)).isoformat(timespec="seconds"))
        self.assertEqual(self.n.apply_answers(now=self.t0 + timedelta(hours=10, seconds=5)), "send")
        self.assertIsNone(self.n.apply_answers(now=self.t0 + timedelta(hours=10, seconds=6)))

    def test_answer_for_another_session_or_before_the_nudge_is_ignored(self):
        self.fire("a")
        self.answer("b", "dismiss")
        self.assertIsNone(self.n.apply_answers(now=self.t0 + timedelta(seconds=20)))
        self.answer("a", "dismiss", at=(self.t0 + timedelta(seconds=1)).isoformat(timespec="seconds"))  # nudge is at +2
        self.assertIsNone(self.n.apply_answers(now=self.t0 + timedelta(seconds=20)))
        self.answer("a", "dismiss", at=(self.t0 + timedelta(seconds=2)).isoformat(timespec="seconds"))  # at the nudge: applies
        self.assertEqual(self.n.apply_answers(now=self.t0 + timedelta(seconds=20)), "dismiss")

    def test_bad_answers_are_ignored(self):
        self.fire()
        for bad in ({"at": "yesterday", "button": "dismiss"}, {"at": 5, "button": "dismiss"},
                    {"at": "2026-11-22T18:00:10+00:00", "button": "explode"}, "dismiss", None, {"button": "dismiss"}):
            self.band(v=1, answers={"a": bad})
            self.assertIsNone(self.n.apply_answers(now=self.t0 + timedelta(seconds=20)))
        (self.home / "band.json").write_text("{broken", encoding="utf-8")
        self.assertIsNone(self.n.apply_answers())
        self.assertTrue(self.n.load()["pending"])

    def test_hook_applies_the_answer_before_the_next_message(self):
        st = self.n.load(); st["last_nudge"] = None; self.n.save(st)
        for _ in range(3):
            self.n.hook_main(json.dumps({"session_id": "a", "prompt": "ok"}))
        at = (self.dt.now(self.utc) + timedelta(seconds=1)).isoformat(timespec="seconds")
        self.band(v=1, sessions={}, answers={"a": {"at": at, "button": "dismiss"}})
        self.n.hook_main(json.dumps({"session_id": "a", "prompt": "ok"}))
        responses = [e["response"] for e in self.n.load()["log"] if e["event"] == "response"]
        self.assertEqual(responses, ["dismissed"])  # the message itself was not labelled "sent_anyway"

    def test_this_module_never_writes_band_json(self):
        self.fire()
        self.answer("a", "dismiss")
        before = (self.home / "band.json").read_bytes()
        self.n.apply_answers(now=self.t0 + timedelta(seconds=20))
        self.assertEqual((self.home / "band.json").read_bytes(), before)
        src = Path(self.n.__file__).read_text(encoding="utf-8")
        self.assertNotIn("band.json\").write", src)
        self.assertEqual(src.count('"band.json"'), 1)  # one place, a read

    # M4
    def test_v_is_accepted_and_a_file_without_v_too(self):
        stamp = (self.t0 + timedelta(seconds=2)).isoformat(timespec="seconds")
        for body, ok in (({"v": 1, "sessions": {"a": stamp}}, True), ({"sessions": {"a": stamp}}, True),
                         ({"v": 2, "sessions": {"a": stamp}}, False), ({"v": "1", "sessions": {"a": stamp}}, False),
                         ({"v": True, "sessions": {"a": stamp}}, False), ([], False)):
            self.band(**body) if isinstance(body, dict) else (self.home / "band.json").write_text("[]", encoding="utf-8")
            self.assertEqual(self.n.band_present("a", now=self.t0 + timedelta(seconds=10)), ok, body)

    def test_answers_in_a_file_with_an_unknown_version_are_ignored(self):
        self.fire()
        self.band(v=2, answers={"a": {"at": (self.t0 + timedelta(seconds=30)).isoformat(timespec="seconds"), "button": "dismiss"}})
        self.assertIsNone(self.n.apply_answers(now=self.t0 + timedelta(seconds=40)))

    def test_state_and_file_hold_no_prompt_text(self):
        self.n.on_prompt("a", "ok SECRET CLIENT", now=self.t0 - timedelta(minutes=1))
        self.n.on_prompt("a", "ok SECRET CLIENT", now=self.t0)
        self.n.on_prompt("a", "ok SECRET CLIENT", now=self.t0 + timedelta(seconds=1))
        self.assertTrue((self.home / "nudge-now.json").exists())
        raw = (self.home / "nudge.json").read_text(encoding="utf-8") + (self.home / "nudge-now.json").read_text(encoding="utf-8")
        self.assertNotIn("SECRET", raw)


class Welcome(unittest.TestCase):
    """Welcome-back line (23 Oct 2026). Times are mid-day UTC so local-week edges do not matter."""
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = mock.patch.dict(os.environ, {"MIRROR_HOME": self.tmp.name})
        self.env.start()
        from mirror_core import welcome
        self.w = welcome
        from datetime import datetime, timezone
        self.wed = datetime(2026, 10, 14, 12, 0, tzinfo=timezone.utc)  # a Wednesday
        self.next_mon = self.wed + timedelta(days=5)

    def tearDown(self):
        self.env.stop()
        self.tmp.cleanup()

    def on(self, now=None):
        self.w.set_enabled(True, now or self.wed)

    def test_off_by_default(self):
        self.assertIsNone(self.w.on_prompt("ok", True, now=self.wed))
        self.assertIsNone(self.w.on_prompt("ok", True, now=self.next_mon))
        self.assertFalse((Path(self.tmp.name) / "welcome.json").exists())

    def test_offers_first_prompt_of_a_new_week_once(self):
        self.on()
        self.assertIsNone(self.w.on_prompt("ok", True, now=self.wed + timedelta(hours=1)))
        self.assertEqual(self.w.on_prompt("go", True, now=self.next_mon), self.w.LINE)
        self.assertIsNone(self.w.on_prompt("go", True, now=self.next_mon + timedelta(minutes=1)))
        self.assertIsNone(self.w.on_prompt("go", True, now=self.next_mon + timedelta(days=1)))

    def test_long_gap_inside_a_week_does_not_offer_twice(self):
        self.on()
        self.assertEqual(self.w.on_prompt("go", True, now=self.next_mon), self.w.LINE)
        self.assertIsNone(self.w.on_prompt("go", True, now=self.next_mon + timedelta(days=4)))

    def test_gap_of_three_days_in_the_same_week_counts(self):
        self.on(self.wed - timedelta(days=2))  # Monday
        self.assertEqual(self.w.on_prompt("go", True, now=self.wed + timedelta(days=1)), self.w.LINE)

    def test_first_ever_prompt_and_commands_are_not_held(self):
        self.w.set_enabled(True, self.wed)
        st = self.w.load(); st["last_seen"] = None; self.w.save(st)
        self.assertIsNone(self.w.on_prompt("ok", True, now=self.next_mon))
        self.assertIsNone(self.w.on_prompt("/model", False, now=self.next_mon + timedelta(days=7)))
        self.assertIsNone(self.w.on_prompt("x" * 3000, False, now=self.next_mon + timedelta(days=14)))

    def test_clock_going_back_never_fires(self):
        self.on(self.next_mon)
        self.assertIsNone(self.w.on_prompt("go", True, now=self.wed))

    def test_report_after_offer_is_opened_and_carrying_on_is_skipped(self):
        self.on()
        self.w.on_prompt("go", True, now=self.next_mon)
        self.w.on_prompt("/mirror:report", False, now=self.next_mon + timedelta(minutes=1))
        self.w.on_prompt("go", True, now=self.next_mon + timedelta(days=7))
        self.w.on_prompt("carry on", True, now=self.next_mon + timedelta(days=7, minutes=1))
        resp = [e["response"] for e in self.w.load()["log"] if e["event"] == "response"]
        self.assertEqual(resp, ["opened", "skipped"])

    def test_report_built_counts_as_opened(self):
        self.on()
        self.w.on_prompt("go", True, now=self.next_mon)
        self.w.note_report(now=self.next_mon + timedelta(minutes=2))
        self.assertEqual(self.w.load()["log"][-1]["response"], "opened")
        self.assertFalse(self.w.load()["pending"])

    def test_three_skips_in_a_row_pause_for_a_month(self):
        self.on()
        t = self.wed
        for i in range(3):
            t = t + timedelta(days=7)
            self.assertEqual(self.w.on_prompt("go", True, now=t), self.w.LINE)
            self.w.on_prompt("carry on", True, now=t + timedelta(minutes=1))
        t = t + timedelta(days=7)
        self.assertEqual(self.w.on_prompt("go", True, now=t), self.w.PAUSE_LINE)
        self.assertIsNone(self.w.on_prompt("go", True, now=t + timedelta(days=14)))
        self.assertIsNone(self.w.on_prompt("go", True, now=t + timedelta(days=21)))
        self.assertEqual(self.w.on_prompt("go", True, now=t + timedelta(days=31)), self.w.LINE)

    def test_start_of_day_mode(self):
        self.on()
        self.w.configure("when", "start-of-day")
        self.assertIsNone(self.w.on_prompt("go", True, now=self.wed + timedelta(hours=2)))
        self.assertEqual(self.w.on_prompt("go", True, now=self.wed + timedelta(hours=22)), self.w.LINE)
        self.assertIsNone(self.w.on_prompt("go", True, now=self.wed + timedelta(hours=23)))

    def test_holdback_logs_a_held_arm_and_shows_nothing(self):
        self.on()
        self.w.configure("holdback", "0.9")
        with mock.patch.object(self.w, "_rand", lambda: 0.0):
            self.assertIsNone(self.w.on_prompt("go", True, now=self.next_mon))
        self.assertEqual(self.w.load()["log"][-1]["event"], "withheld")
        self.w.on_prompt("go", True, now=self.next_mon + timedelta(minutes=1))
        self.assertEqual(self.w.load()["skipped_in_row"], 0)  # the user saw nothing: not a skip

    def test_snooze_and_off(self):
        self.on()
        self.w.snooze(self.next_mon + timedelta(days=1), self.wed)
        self.assertIsNone(self.w.on_prompt("go", True, now=self.next_mon))
        self.w.set_enabled(False, self.next_mon)
        self.assertIsNone(self.w.on_prompt("go", True, now=self.next_mon + timedelta(days=30)))

    def test_nudge_on_and_off_drive_the_welcome(self):
        from mirror_core import nudge
        nudge.respond("on", now=self.wed)
        self.assertTrue(self.w.load()["enabled"])
        nudge.respond("off", now=self.wed)
        self.assertFalse(self.w.load()["enabled"])

    def test_hook_blocks_with_the_welcome_line_and_stays_quiet_after(self):
        self.on(self.wed - timedelta(days=30))
        out = json.loads(self.w_hook({"session_id": "a", "prompt": "go on"}))
        self.assertEqual(out["decision"], "block")
        self.assertIn("quick look in the Mirror", out["reason"])
        self.assertNotIn("quick look in the Mirror", self.w_hook({"session_id": "a", "prompt": "go on"}))

    def w_hook(self, data):
        from mirror_core import nudge
        return nudge.hook_main(json.dumps(data))

    def test_state_holds_no_prompt_text(self):
        self.on()
        self.w.on_prompt("SECRET-PHRASE-123 please", True, now=self.next_mon)
        self.assertNotIn("SECRET-PHRASE-123", (Path(self.tmp.name) / "welcome.json").read_text(encoding="utf-8"))

    def test_settings_validate(self):
        self.assertIn("must be", self.w.configure("when", "weekly"))
        self.assertIn("must be", self.w.configure("gap-days", "99"))
        self.assertEqual(self.w.configure("gap-days", "5"), "gap-days set to 5.")


class NudgeExperiment(Nudge):
    """Ratio rule and hold-back arm (5 Oct 2026)."""

    def on(self, **settings):
        self.n.respond("on", now=self.t0)
        for k, v in settings.items():
            self.assertNotIn("must be", self.n.configure(k, v))

    def test_holdback_withholds_and_logs(self):
        self.on(holdback="0.9", threshold="5")
        with mock.patch.object(self.n, "_rand", lambda: 0.0):
            out = self.run_prompts(["ok"] * 5, self.t0)
        self.assertEqual([m for m in out if m], [])
        st = self.n.load()
        self.assertEqual([e["event"] for e in st["log"]][-1], "withheld")
        self.assertEqual(st["pending_arm"], "held")
        self.assertIsNotNone(st["last_nudge"])  # held-back moments start the cooldown too

    def test_held_back_cooldown_matches_shown(self):
        self.on(holdback="0.9", threshold="5", cooldown="45")
        with mock.patch.object(self.n, "_rand", lambda: 0.0):
            out = self.run_prompts(["ok"] * 10, self.t0)  # second streak inside 45 min
        self.assertEqual(len([e for e in self.n.load()["log"] if e["event"] == "withheld"]), 1)

    def test_sent_anyway_after_held_back_is_not_ignored(self):
        self.on(holdback="0.9", threshold="5")
        with mock.patch.object(self.n, "_rand", lambda: 0.0):
            self.run_prompts(["ok"] * 5, self.t0)
            self.n.on_prompt("s", "ok", now=self.t0 + timedelta(minutes=6))
        st = self.n.load()
        self.assertEqual(st["ignored_in_row"], 0)
        resp = [e for e in st["log"] if e["event"] == "response"][-1]
        self.assertEqual((resp["response"], resp["arm"]), ("sent_anyway", "held"))

    def test_shown_arm_unchanged_and_status_compares_arms(self):
        self.on(holdback="0.5", threshold="5", cooldown="5")
        t = self.t0
        for i, (r, answer) in enumerate(((0.9, "why did you do that?"), (0.1, "ok"), (0.9, "ok"), (0.1, "why?"))):
            sid = f"round{i}"  # a fresh session per round so streaks do not carry over
            with mock.patch.object(self.n, "_rand", lambda r=r: r):
                out = self.run_prompts(["ok"] * 5, t, sid=sid)
            if r >= 0.5:
                self.assertIn("5 messages", out[-1])
            else:
                self.assertIsNone(out[-1])
            self.n.on_prompt(sid, answer, now=t + timedelta(minutes=6))
            t += timedelta(minutes=30)
        line = self.n.status().splitlines()[-1]
        self.assertIn("shown 2 moments, acted 50%", line)
        self.assertIn("held back 2 moments, acted 50%", line)
        self.assertIn("+0 points", line)

    def test_action_copy_is_off_by_default(self):
        self.assertEqual(self.n.load()["action_copy"], 0.0)
        self.on(threshold="5")
        out = self.run_prompts(["ok"] * 5, self.t0)
        self.assertIn("Review Claude's last answer?", out[-1])
        self.assertEqual([e for e in self.n.load()["log"] if e["event"] == "nudge"][-1]["variant"], "plain")
        self.assertNotIn("Copy test", self.n.status())

    def test_action_copy_asks_for_a_line_and_logs_variant(self):
        self.on(threshold="5", **{"action-copy": "0.5"})
        with mock.patch.object(self.n, "_rand", lambda: 0.1):
            out = self.run_prompts(["ok"] * 5, self.t0)
        self.assertIn("add one line", out[-1])
        self.assertNotIn("Review Claude's last answer?", out[-1])
        self.assertIn("Enter: send anyway", out[-1])  # still not enforced
        self.n.on_prompt("s", "it changes the nudge copy, so add a test", now=self.t0 + timedelta(minutes=6))
        resp = [e for e in self.n.load()["log"] if e["event"] == "response"][-1]
        self.assertEqual((resp["response"], resp["variant"]), ("edited", "action"))
        self.assertIn("add-a-line 1 nudges, acted 0%, acted or edited 100%", self.n.status())

    def test_action_copy_plain_arm_when_coin_is_high(self):
        self.on(threshold="5", **{"action-copy": "0.5"})
        with mock.patch.object(self.n, "_rand", lambda: 0.9):
            out = self.run_prompts(["ok"] * 5, self.t0)
        self.assertIn("Review Claude's last answer?", out[-1])
        self.assertEqual(self.n.load()["pending_variant"], "plain")

    def test_ratio_fires_where_streak_would_not(self):
        self.on(rule="ratio", **{"ratio-threshold": "0.9"})
        out = self.run_prompts(["ok"] * 14 + ["why is this failing?"] + ["ok"] * 5, self.t0)
        self.assertEqual([m for m in out[:19] if m], [])  # not before the window of 20 is full
        self.assertIn("19 of your last 20", out[19])
        ev = [e for e in self.n.load()["log"] if e["event"] == "nudge"][-1]
        self.assertEqual((ev["rule"], ev["r"]), ("ratio", 0.95))

    def test_ratio_below_threshold_and_window_cleared(self):
        self.on(rule="ratio", **{"ratio-threshold": "0.9"})
        out = self.run_prompts((["ok"] * 3 + ["why?"]) * 10, self.t0)  # 75% passive
        self.assertEqual([m for m in out if m], [])
        self.on(rule="ratio", **{"ratio-threshold": "0.75", "cooldown": "5"})
        out = self.run_prompts(["ok"] * 20, self.t0 + timedelta(hours=1), sid="t")
        self.assertTrue(out[19])
        sess = self.n.load()["sessions"]["t"]
        self.assertEqual(sess["recent"], [])  # cleared after firing

    def test_ratio_windows_are_per_session(self):
        self.on(rule="ratio")
        out = [self.n.on_prompt("a" if i % 2 else "b", "ok", now=self.t0 + timedelta(minutes=i)) for i in range(30)]
        self.assertEqual([m for m in out if m], [])  # each session has only 15

    def test_bad_settings_are_refused(self):
        self.assertIn("must be", self.n.configure("holdback", "2"))
        self.assertIn("must be", self.n.configure("action-copy", "1.5"))
        self.assertIn("must be", self.n.configure("rule", "sometimes"))
        self.assertIn("Unknown", self.n.configure("colour", "red"))
        self.assertEqual(self.n.load()["holdback"], 0.0)

    def test_experiment_state_holds_no_prompt_text(self):
        self.on(rule="ratio", holdback="0.5")
        self.run_prompts(["SECRET ok"] * 45 + ["why SECRET?"], self.t0)
        raw = (Path(self.tmp.name) / "nudge.json").read_text(encoding="utf-8")
        self.assertNotIn("SECRET", raw)

    def test_cli_sets_values(self):
        from contextlib import redirect_stdout
        import io
        sys.path.insert(0, str(ROOT))
        import mirror as cli
        buf = io.StringIO()
        with redirect_stdout(buf):
            cli.main(["nudge", "holdback", "0.5"])
            cli.main(["nudge", "rule", "ratio"])
        self.assertIn("holdback set to 0.5", buf.getvalue())
        self.assertEqual(self.n.load()["rule"], "ratio")


class ClaudePlugin(unittest.TestCase):
    P = ROOT / "plugins" / "mirror-claude"

    def test_engine_copy_matches_source(self):
        for f in list((ROOT / "mirror_core").glob("*.py")) + list((ROOT / "mirror_core").glob("*.html")) + [ROOT / "mirror.py"]:
            rel = f.relative_to(ROOT)
            self.assertEqual(f.read_bytes(), (self.P / rel).read_bytes(), f"{rel} is stale: run scripts/build_plugins.py")

    def test_manifest_hook_and_skills(self):
        man = json.loads((self.P / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(man["name"], "mirror")
        hooks = json.loads((self.P / "hooks" / "hooks.json").read_text(encoding="utf-8"))["hooks"]
        self.assertEqual(list(hooks), ["UserPromptSubmit"])
        h = hooks["UserPromptSubmit"][0]["hooks"][0]
        self.assertNotIn("async", h)  # async hooks send systemMessage to Claude, not the user
        self.assertIn("nudge-hook", h["command"])
        for skill in ("check", "on", "off", "snooze", "status", "report", "limit", "stop"):
            text = (self.P / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")
            self.assertIn("disable-model-invocation: true", text, skill)
        market = json.loads((ROOT / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
        self.assertEqual(market["plugins"][0]["name"], man["name"])

    def test_report_command_opens_report_and_never_agrees_for_the_user(self):
        text = (self.P / "skills" / "report" / "SKILL.md").read_text(encoding="utf-8")
        self.assertIn("mirror.py\" report --open", text)
        self.assertNotIn("--yes", text)  # the first-run agreement stays the user's decision


class TeamMirror(Base):
    def card(self, value=40):
        from mirror_core.team import build_card, NUMBER_KEYS
        card = build_card({}, self.base.date())
        card['numbers'] = dict.fromkeys(NUMBER_KEYS, value)
        return card

    def folder(self, values=(3, 30, 35, 40, 50, 96)):
        folder = self.root / 'cards'
        folder.mkdir(exist_ok=True)
        (folder / 'cards.json').write_text(json.dumps([self.card(v) for v in values]), encoding='utf-8')
        return folder

    def test_card_from_fixtures_and_consent(self):
        from mirror_core.team import validate_card
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code, out = run_cli(['share-card', '--json', '--yes', '--day', self.base.date().isoformat()], self.env)
        self.assertEqual(code, 0)
        card = json.loads(out)
        self.assertEqual(set(card), {'kind', 'card_version', 'mirror_version', 'period', 'numbers'})
        self.assertEqual(validate_card(card), card)
        for forbidden in ('sess-1', 'chat-1', 'claude-test', 'codex-test', 'Claude', 'Cursor', 'note', self.base.date().isoformat(), str(self.root)):
            self.assertNotIn(forbidden, out)
        self.assertIn('Numbers only', err.getvalue())

    def test_refused_consent_reads_no_logs(self):
        with mock.patch('mirror._consent', return_value=False), mock.patch('mirror._load') as read:
            code, out = run_cli(['share-card', '--json'], self.env)
        self.assertEqual((code, out), (1, ''))
        read.assert_not_called()

    def test_default_quick_seconds_and_since(self):
        with mock.patch('mirror.by_day', wraps=by_day) as daily, mock.patch('mirror._load', return_value=([], [], {}, [], ())) as read, contextlib.redirect_stderr(io.StringIO()):
            code, out = run_cli(['share-card', '--json', '--yes', '--days', '90', '--quick-seconds', '99'], self.env)
        self.assertEqual(code, 0)
        self.assertEqual(read.call_args[0][0].since, 90)
        self.assertEqual(daily.call_args[0][2], 15)
        self.assertEqual(json.loads(out)['period']['days'], 90)

    def test_validation_rejects_unwanted_data(self):
        from mirror_core.team import validate_card
        for mutate in (
            lambda c: c.update(name='Alice'),
            lambda c: c['numbers'].update(name=1),
            lambda c: c['numbers'].update(question_or_pushback_pct=True),
            lambda c: c['numbers'].update(question_or_pushback_pct=101),
            lambda c: c['numbers'].update(question_or_pushback_pct=float('nan')),
            lambda c: c['numbers'].update(actions_per_message=float('inf')),
            lambda c: c.update(kind='other'),
            lambda c: c.update(card_version=True),
            lambda c: c['period'].update(name='Alice'),
        ):
            c = self.card()
            mutate(c)
            self.assertIsNone(validate_card(c))

    def test_pooled_thresholds_and_period(self):
        from mirror_core.team import build_card
        end = self.base.date()
        def stats(msgs, qp, acts, minutes, approvals, quick, run):
            return {'_counts': {'engaged': msgs, 'question': qp, 'challenge': 0},
                    'ai_actions': acts, 'active_minutes': minutes,
                    'idx': {'approvals_after_writes': approvals, 'quick_approvals': quick, 'longest_write_run': run}}
        days = {end: stats(15, 5, 20, 12, 3, 1, 4), end-timedelta(days=1): stats(5, 3, 10, 15, 2, 1, 6),
                end-timedelta(days=28): stats(100, 100, 100, 100, 100, 100, 100)}
        nums = build_card(days, end)['numbers']
        self.assertEqual(list(nums.values()), [40, 40, 1.5, 6, 15])
        nums = build_card(days, end, 1)['numbers']
        self.assertEqual(list(nums.values()), [None, None, None, 4, 10])
        self.assertEqual(build_card({}, end)['numbers']['active_minutes_per_day'], None)

    def test_four_cards_write_nothing(self):
        code, out = run_cli(['team', str(self.folder((20, 30, 40, 50)))], self.env)
        self.assertEqual(code, 2)
        self.assertIn('this folder has 4', out)
        self.assertFalse((self.root / 'home').exists())

    def test_outputs_only_ranges_and_skips_names(self):
        from mirror_core.team import validate_summary
        folder = self.folder()
        (folder / 'private.json').write_text('{"name":"Alice"}', encoding='utf-8')
        code, out = run_cli(['team', str(folder)], self.env)
        self.assertEqual(code, 0)
        self.assertIn('1 files skipped', out)
        files = list((self.root / 'home' / 'reports').iterdir())
        self.assertEqual(len(files), 3)
        for content in [out] + [p.read_text(encoding='utf-8') for p in files]:
            self.assertNotIn('Alice', content)
            self.assertNotIn('96', content)
            self.assertNotRegex(content, r'(?<![\d.])3%')
            self.assertIn('median', content)
        page = next(p for p in files if p.suffix == '.html').read_text(encoding='utf-8')
        self.assertIn('Content-Security-Policy', page)
        self.assertNotIn('http://', page)
        self.assertNotIn('https://', page)
        self.assertNotIn('<script', page)
        self.assertIn('middle half', page)
        summary = json.loads(next(p for p in files if p.suffix == '.json').read_text())
        self.assertEqual(validate_summary(summary), summary)
        self.assertEqual(summary['numbers']['question_or_pushback_pct']['median'], 38)

    def test_missing_number_is_suppressed(self):
        from mirror_core.team import summarize, team_text
        cards = [self.card() for _ in range(6)]
        for c in cards[:2]:
            c['numbers']['quick_approval_pct'] = None
        summary = summarize(cards)
        self.assertEqual(summary['numbers']['quick_approval_pct'], {'n': 4, 'too_few': True})
        line = next(l for l in team_text(summary).splitlines() if l.startswith('Approvals'))
        self.assertIn('too few cards', line)
        self.assertNotIn('median', line)

    def test_mine_folder_and_summary_write_nothing(self):
        from mirror_core.team import summarize
        folder = self.folder()
        mine = self.root / 'mine.json'
        mine.write_text(json.dumps(self.card()), encoding='utf-8')
        summary = self.root / 'summary.json'
        summary.write_text(json.dumps(summarize([self.card() for _ in range(5)])), encoding='utf-8')
        before = sorted(self.root.rglob('*'))
        for path in (folder, summary):
            code, out = run_cli(['team', str(path), '--mine', str(mine)], self.env)
            self.assertEqual(code, 0)
            self.assertIn('Yours is inside', out)
            self.assertIn('Mirror wrote nothing and sent nothing', out)
        self.assertEqual(before, sorted(self.root.rglob('*')))
        code, out = run_cli(['team', str(summary)], self.env)
        self.assertEqual(code, 0)
        self.assertIn('Team mirror', out)
        self.assertEqual(before, sorted(self.root.rglob('*')))

    def test_summary_validation(self):
        from mirror_core.team import summarize, validate_summary
        for mutate in (lambda s: s.update(name='Alice'), lambda s: s.update(cards=True),
                       lambda s: s.update(weeks=['<script>']),
                       lambda s: s['numbers']['quick_approval_pct'].update(name='Alice'),
                       lambda s: s['numbers']['quick_approval_pct'].update(n=4),
                       lambda s: s['numbers']['quick_approval_pct'].update(p25=90),
                       lambda s: s['numbers']['quick_approval_pct'].update(median=True)):
            summary = summarize([self.card() for _ in range(5)])
            mutate(summary)
            self.assertIsNone(validate_summary(summary))

    def test_load_cards_invalid_oversize_and_nested(self):
        from mirror_core.team import load_cards
        folder = self.folder()
        (folder / 'bad.json').write_text('{', encoding='utf-8')
        (folder / 'large.json').write_text(' ' * (65536 + 1), encoding='utf-8')
        (folder / 'nested').mkdir()
        (folder / 'nested' / 'card.json').write_text(json.dumps(self.card()), encoding='utf-8')
        cards, skipped = load_cards(folder)
        self.assertEqual((len(cards), skipped), (6, 2))

    def test_forget_team_reports_only(self):
        reports = self.root / 'reports'
        reports.mkdir()
        for name in ('mirror-team-test.html', 'mirror-team-test.txt', 'mirror-team-test.json', 'keep.txt', 'keep.json'):
            (reports / name).write_text('test', encoding='utf-8')
        run_cli(['forget'], dict(self.env, MIRROR_REPORTS=str(reports)))
        self.assertEqual(sorted(p.name for p in reports.iterdir()), ['keep.json', 'keep.txt'])


class WeeklyGuess(Base):
    """Guess first, every week: one question in the terminal before a new week's report. Only numbers are kept."""

    def setUp(self):
        super().setUp()
        from datetime import datetime
        from mirror_core import guess
        self.g = guess
        today = datetime.now().astimezone()
        base = (today - timedelta(days=today.weekday() + 5)).replace(hour=9, minute=0, second=0, microsecond=0)  # last Wednesday
        self.tmp.cleanup()
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.claude, self.codex, self.base = make_fixtures.build(self.root, base)
        self.cursor = self.root / "cursor"
        self.env.update({"MIRROR_HOME": str(self.root / "home"), "MIRROR_CLAUDE_DIR": str(self.claude),
                         "MIRROR_CODEX_DIR": str(self.codex), "MIRROR_CURSOR_DIR": str(self.cursor)})
        cfg = self.root / "home"
        cfg.mkdir()
        (cfg / "config.json").write_text(json.dumps({"consent_version": 2, "consented_at": "2026-09-01T10:00:00"}), encoding="utf-8")
        self.min = mock.patch.object(guess, "MIN_MESSAGES", 1)
        self.min.start()

    def tearDown(self):
        self.min.stop()
        super().tearDown()

    def _report(self, answers=None, tty=True, extra=()):
        asked = []

        def fake_input(prompt=""):
            asked.append(prompt)
            return answers.pop(0) if answers else ""
        stdin = mock.Mock()
        stdin.isatty.return_value = tty
        with mock.patch.object(mirror.sys, "stdin", stdin), mock.patch.object(builtins, "input", fake_input):
            _, out = run_cli(["report", *extra], self.env)
        html = next((self.root / "home" / "reports").glob("*.html")).read_text(encoding="utf-8")
        data = json.loads(html.split("const D=", 1)[1].split(";\n", 1)[0])
        return asked, out, data["guess"]

    def _state(self):
        return json.loads((self.root / "home" / "guess.json").read_text(encoding="utf-8"))

    def test_last_week_is_the_previous_calendar_week(self):
        from datetime import date
        mon, sun, key = self.g.last_week(date(2026, 11, 22))
        self.assertEqual((mon, sun, key), (date(2026, 11, 9), date(2026, 11, 15), "2026-W46"))
        self.assertEqual(self.g.last_week(date(2026, 11, 16))[0], date(2026, 11, 9))

    def test_count_pools_questions_and_pushback_over_last_week_only(self):
        from datetime import date
        day = lambda e, c, q: {"_counts": {"engaged": e, "challenge": c, "question": q, "approval": 0}}
        days = {date(2026, 11, 8): day(50, 50, 0), date(2026, 11, 10): day(6, 1, 1), date(2026, 11, 15): day(4, 0, 2),
                date(2026, 11, 16): day(50, 50, 0)}
        with mock.patch.object(self.g, "MIN_MESSAGES", 10):
            c = self.g.count(days, date(2026, 11, 22))
            self.assertEqual((c["messages"], c["share"]), (10, 40.0))
            self.assertIsNone(self.g.count({date(2026, 11, 10): day(9, 9, 0)}, date(2026, 11, 22))["share"])

    def test_asks_once_a_week_and_the_page_shows_the_gap(self):
        asked, out, g = self._report(["35%"])
        self.assertEqual(len(asked), 1)
        self.assertIn(self.g.QUESTION, out)
        self.assertEqual(g["now"]["guess"], 35.0)
        self.assertIsNotNone(g["now"]["share"])
        self.assertEqual([h["guess"] for h in g["history"]], [35.0])
        asked, _, g = self._report()
        self.assertEqual(asked, [])  # the same week is never asked twice
        self.assertIsNone(g["now"])
        self.assertEqual(len(g["history"]), 1)

    def test_state_holds_two_numbers_per_week_and_no_text(self):
        self._report(["40"])
        st = self._state()
        self.assertEqual(set(st), {"enabled", "weeks"})
        self.assertEqual(set(st["weeks"][0]), {"week", "guess", "count"})
        raw = (self.root / "home" / "guess.json").read_text(encoding="utf-8")
        for word in ("login", "cookie", "bouton", "rename"):
            self.assertNotIn(word, raw)

    def test_enter_skips_silently_and_is_not_asked_again_that_week(self):
        asked, out, g = self._report([""])
        self.assertEqual(len(asked), 1)
        self.assertNotIn("Kept", out)
        self.assertNotIn("skip", out.split(self.g.QUESTION, 1)[1].lower().replace("enter to skip", ""))
        self.assertIsNone(g["now"])
        self.assertEqual(g["history"], [])
        self.assertEqual(set(self._state()["weeks"][0]), {"week"})  # a skip keeps no number
        self.assertEqual(self._report()[0], [])

    def test_bad_answer_is_asked_once_more_then_skips(self):
        asked, _, g = self._report(["lots", "120"])
        self.assertEqual(len(asked), 2)
        self.assertIsNone(g["now"])
        self.assertEqual(self.g.parse("12,5"), 12.5)
        self.assertIsNone(self.g.parse("-1"))

    def test_never_on_the_same_open_as_the_first_run_quiz(self):
        (self.root / "home" / "config.json").unlink()  # a new install: the quiz is due
        with mock.patch.object(mirror, "QUIZ_MIN_MESSAGES", 1):
            asked, _, g = self._report(["30"], extra=("--yes",))
            self.assertEqual(asked, [])
            self.assertIsNone(g["now"])
            self.assertEqual(self._report(["30"])[0], [])  # the quiz week counts as asked

    def test_not_asked_without_a_terminal_and_nothing_stored(self):
        asked, _, g = self._report(["30"], tty=False)
        self.assertEqual(asked, [])
        self.assertFalse((self.root / "home" / "guess.json").exists())

    def test_guess_off_stops_the_question_and_forget_deletes_it(self):
        _, out = run_cli(["guess", "off"], self.env)
        self.assertIn("off", out)
        self.assertEqual(self._report(["30"])[0], [])
        _, out = run_cli(["guess", "status"], self.env)
        self.assertIn("Weekly guess: off", out)
        run_cli(["guess", "on"], self.env)
        self.assertEqual(len(self._report(["30"])[0]), 1)
        run_cli(["forget"], self.env)
        self.assertFalse((self.root / "home" / "guess.json").exists())

    def test_no_score_streak_or_verdict_in_the_words(self):
        tpl = (ROOT / "mirror_core" / "report_template.html").read_text(encoding="utf-8")
        page = tpl.split("function guessInit", 1)[1].split("// ---------- one-time quiz", 1)[0]
        src = (ROOT / "mirror_core" / "guess.py").read_text(encoding="utf-8").split('"""', 2)[2]
        for text in (page.lower(), src.lower()):
            for word in ("streak", "score", "badge", "right", "wrong", "correct", "well done", "great", "accura"):
                self.assertNotIn(word, text)

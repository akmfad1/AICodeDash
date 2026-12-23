"""Unit tests for AI Code Dash (stdlib only): pricing, Codex/Antigravity parsers, disk cache, settings, analysis, bot."""
import hashlib
import hmac
import json
import sqlite3
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import bot  # noqa: E402
import providers  # noqa: E402
import server  # noqa: E402


def _varint(n):
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def _pb_varint(field, val):
    return _varint((field << 3) | 0) + _varint(val)


def _pb_bytes(field, val):
    if isinstance(val, str):
        val = val.encode("utf-8")
    return _varint((field << 3) | 2) + _varint(len(val)) + val


class TestPricing(unittest.TestCase):
    def test_known_models_priced(self):
        for m in ("claude-opus-5-5", "gpt-6-3-astra", "codex-auto-review", "gemini-4-neon", "gemini-neon", "gemini-hydrogen"):
            self.assertIn(m, server.PRICING)
            self.assertGreater(server.cost_of(m, 1000, 500, 0, 0, 2000), 0.0)
        # Prefix fallback for dated/suffixed variants
        self.assertEqual(server.cost_of("gemini-4-neon-001", 1000, 500, 0, 0, 2000),
                         server.cost_of("gemini-4-neon", 1000, 500, 0, 0, 2000))

    def test_unknown_model_zero(self):
        self.assertEqual(server.cost_of("nonexistent-model-xyz", 1000, 1000, 0, 0, 0), 0.0)


class TestCodexParser(unittest.TestCase):
    def test_parse_codex_tools_mcp_errors_compaction_and_limits(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            idx = td / "session_index.jsonl"
            idx.write_text(json.dumps({"id": "sess-1", "thread_name": "عنوان تستی"}) + "\n", "utf-8")
            sf = td / "s1.jsonl"
            lines = [
                {"type": "session_meta", "timestamp": "2026-12-20T10:00:00Z",
                 "payload": {"id": "sess-1", "cwd": "d:\\Proj\\App", "originator": "codex_cli", "git": {"branch": "main"}}},
                {"type": "turn_context", "timestamp": "2026-12-20T10:00:01Z",
                 "payload": {"model": "gpt-6.3-astra", "effort": "high"}},
                {"type": "event_msg", "timestamp": "2026-12-20T10:00:02Z",
                 "payload": {"type": "item_completed", "item": {"type": "UserMessage", "content": [{"text": "سلام تست"}]}}},
                {"type": "token_usage_record", "timestamp": "2026-12-20T10:00:05Z",
                 "payload": {"response_id": "r1", "usage": {"input_tokens": 5000, "cached_input_tokens": 3000,
                                                            "cache_write_input_tokens": 0, "output_tokens": 400,
                                                            "reasoning_output_tokens": 100}}},
                {"type": "response_item", "timestamp": "2026-12-20T10:00:06Z",
                 "payload": {"type": "function_call", "name": "exec", "arguments": '{"cmd":"dir"}'}},
                {"type": "response_item", "timestamp": "2026-12-20T10:00:07Z",
                 "payload": {"type": "function_call", "name": "spawn_agent", "arguments": '{"agent_type":"explorer"}'}},
                {"type": "event_msg", "timestamp": "2026-12-20T10:00:08Z",
                 "payload": {"type": "item_completed", "item": {"type": "CommandExecution", "exit_code": 1, "status": "failed"}}},
                {"type": "event_msg", "timestamp": "2026-12-20T10:00:09Z",
                 "payload": {"type": "item_completed", "item": {"type": "McpToolCall", "server": "ssh-remote", "tool": "ssh_exec", "error": {"message": "timeout"}}}},
                {"type": "compacted", "timestamp": "2026-12-20T10:01:00Z", "payload": {}},
                {"type": "event_msg", "timestamp": "2026-12-20T10:01:10Z",
                 "payload": {"type": "token_count", "rate_limits": {
                     "plan_type": "plus", "limit_id": "codex",
                     "primary": {"window_minutes": 300, "used_percent": 25, "resets_at": 1797868800},
                 }}},
            ]
            sf.write_text("\n".join(json.dumps(x) for x in lines) + "\n", "utf-8")
            with mock.patch.object(providers, "CODEX", td):
                providers._codex_titles["key"] = None
                rec = providers.parse_codex(sf)
            self.assertEqual(rec["session"], "sess-1")
            self.assertEqual(rec["title"], "عنوان تستی")
            self.assertEqual(rec["cwd"], "D:\\Proj\\App")
            self.assertEqual(rec["turns"], 1)
            self.assertEqual(rec["tools"]["exec"], 1)
            self.assertEqual(rec["mcp"]["ssh-remote"], 1)
            self.assertEqual(rec["agents"]["explorer"], 1)
            self.assertEqual(rec["errors"], 2)
            self.assertEqual(len(rec["compactions"]), 1)
            self.assertEqual(len(rec["msgs"]), 1)
            self.assertEqual(rec["msgs"][0][2], "gpt-6-3-astra")
            self.assertEqual(rec["limits"]["plan"], "plus")


class TestAntigravityParser(unittest.TestCase):
    def test_parse_antigravity_tools_mcp_skills_agents_errors(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            agy_dir = td / "antigravity"
            (agy_dir / "conversations").mkdir(parents=True)
            # Build conversation_summaries.db
            sdb = sqlite3.connect(agy_dir / "conversation_summaries.db")
            sdb.execute("create table conversation_summaries (conversation_id text, title text, preview text, workspace_uris text)")
            sdb.execute("insert into conversation_summaries values (?, ?, ?, ?)",
                        ("cid-1", "گفت‌وگوی تستی", "پیش‌نمایش", json.dumps(["file:///d:/Python_Source/Demo"])))
            sdb.commit()
            sdb.close()
            # Build conversation db
            cdb = agy_dir / "conversations" / "cid-1.db"
            db = sqlite3.connect(cdb)
            db.execute("create table gen_metadata (idx int, data blob)")
            db.execute("create table steps (idx int, step_type int, metadata blob, step_payload blob, error_details blob)")
            gen_inner = _pb_bytes(4, _pb_varint(1, 77)) + _pb_bytes(21, "Gemini 4 Neon (High)")
            db.execute("insert into gen_metadata values (0, ?)", (_pb_bytes(1, gen_inner),))

            ts_meta = _pb_bytes(1, _pb_varint(1, 1797860000))
            # Step 0: user prompt
            user_payload = _pb_bytes(19, _pb_bytes(2, "بررسی کن"))
            db.execute("insert into steps values (0, 14, ?, ?, NULL)", (ts_meta, user_payload))
            # Step 1: call_mcp_tool with error + usage
            call_mcp = _pb_bytes(2, "call_mcp_tool") + _pb_bytes(3, json.dumps({"ServerName": "timex_ssh-remote"}))
            usage_pb = (_pb_varint(1, 77) + _pb_varint(2, 2000) + _pb_varint(3, 500) + _pb_varint(4, 0)
                        + _pb_varint(5, 10000) + _pb_varint(9, 100) + _pb_bytes(11, "resp-1"))
            meta1 = ts_meta + _pb_bytes(4, call_mcp) + _pb_bytes(9, usage_pb)
            err_pb = _pb_bytes(2, "connection refused")
            db.execute("insert into steps values (1, 132, ?, NULL, ?)", (meta1, err_pb))
            # Step 2: read_file of SKILL.md
            call_skill = _pb_bytes(2, "read_file") + _pb_bytes(3, json.dumps({"Path": "D:/TimexBuild/skills/deploy/SKILL.md"}))
            db.execute("insert into steps values (2, 132, ?, NULL, NULL)", (ts_meta + _pb_bytes(4, call_skill),))
            # Step 3: invoke_subagent
            call_sub = _pb_bytes(2, "invoke_subagent") + _pb_bytes(3, json.dumps({"TypeName": "browser"}))
            db.execute("insert into steps values (3, 132, ?, NULL, NULL)", (ts_meta + _pb_bytes(4, call_sub),))
            # Step 4: reply
            reply_payload = _pb_bytes(20, _pb_bytes(1, "انجام شد"))
            db.execute("insert into steps values (4, 15, ?, ?, NULL)", (ts_meta, reply_payload))
            db.commit()
            db.close()

            with mock.patch.object(providers, "AGY_DIRS", [agy_dir]):
                providers._agy_summaries["key"] = None
                rec = providers.parse_antigravity(cdb)
                conv = providers.agy_conversation(cdb)
            self.assertEqual(rec["title"], "گفت‌وگوی تستی")
            self.assertEqual(rec["cwd"], "D:/Python_Source/Demo")
            self.assertEqual(rec["turns"], 1)
            self.assertEqual(rec["tools"]["call_mcp_tool"], 1)
            self.assertEqual(rec["tools"]["read_file"], 1)
            self.assertEqual(rec["mcp"]["timex_ssh-remote"], 1)
            self.assertEqual(rec["skills"]["deploy"], 1)
            self.assertEqual(rec["agents"]["browser"], 1)
            self.assertEqual(rec["errors"], 1)
            self.assertEqual(rec["errTs"][0][1], "mcp: timex_ssh-remote")
            self.assertEqual(rec["msgs"][0][2], "gemini-4-neon")
            self.assertEqual(rec["msgs"][0][9], "High")
            self.assertTrue(any(i["k"] == "user" and i["text"] == "بررسی کن" for i in conv))
            self.assertTrue(any(i["k"] == "assistant" and i["text"] == "انجام شد" for i in conv))


class TestCacheAndConfig(unittest.TestCase):
    def test_index_disk_cache_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            f1 = td / "a.jsonl"
            f1.write_text("x", "utf-8")
            calls = [0]

            def fake_parse(p):
                calls[0] += 1
                r = providers.blank()
                r.update(session="s1", cwd="D:\\App", first="2026-12-20T10:00:00Z", last="2026-12-20T10:05:00Z", turns=1)
                r["tools"]["read_file"] += 2
                r["msgs"].append(("m1", "2026-12-20T10:01:00Z", "gemini-4-neon", 1000, 200, 0, 0, 500, 50, "High"))
                return r

            with mock.patch.object(server, "CACHE", td / "cache.db"):
                ix1 = server.Index(find=lambda: {f1: (100.0, 1)}, parse=fake_parse, src="antigravity")
                ix1.refresh()
                self.assertEqual(calls[0], 1)
                self.assertEqual(ix1.sessions["s1"]["src"], "antigravity")
                # Second Index instance loads from disk cache without re-parsing
                ix2 = server.Index(find=lambda: {f1: (100.0, 1)}, parse=fake_parse, src="antigravity")
                ix2.refresh()
                self.assertEqual(calls[0], 1)
                self.assertEqual(ix2.sessions["s1"]["tools"]["read_file"], 2)
                self.assertEqual(len(ix2.msgs), 1)

    def test_set_codex_setting_preserves_sections(self):
        with tempfile.TemporaryDirectory() as td:
            td = Path(td)
            (td / "models_cache.json").write_text(json.dumps({"models": [{"slug": "gpt-6.3-astra"}, {"slug": "gpt-6.2-sol"}]}), "utf-8")
            cfg = td / "config.toml"
            cfg.write_text('# comment\nmodel = "gpt-6.3-astra"\n\n[features]\nmemories = true\n', "utf-8")
            with mock.patch.object(providers, "CODEX", td):
                res = server.set_codex_setting("model", "gpt-6.2-sol")
                self.assertTrue(res.get("ok"))
                res2 = server.set_codex_setting("model_reasoning_effort", "medium")
                self.assertTrue(res2.get("ok"))
                bad = server.set_codex_setting("model", "not-allowed")
                self.assertIn("error", bad)
            parsed = server.read_toml(cfg)
            self.assertEqual(parsed["model"], "gpt-6.2-sol")
            self.assertEqual(parsed["model_reasoning_effort"], "medium")
            self.assertTrue(parsed["features"]["memories"])
            self.assertIn("# comment", cfg.read_text("utf-8"))


class TestPromos(unittest.TestCase):
    def test_add_edit_use_delete_and_reminders(self):
        def until(**kw):
            return (datetime.now(timezone.utc) + timedelta(**kw)).isoformat()
        with tempfile.TemporaryDirectory() as td, mock.patch.object(server, "LOCAL", Path(td) / "local.json"), \
                mock.patch.object(bot, "send", return_value=1) as send:
            new = {"src": "claude", "kind": "reset", "title": "free reset", "until": until(days=2)}
            for bad in ({"title": " "}, {"src": "x"}, {"kind": "x"}, {"until": until(hours=-1)}, {"until": "x"}, {"id": "missing"}):
                self.assertIn("error", server.set_promo({**new, **bad}))
            self.assertIn("error", server.set_promo({"delete": True}))
            self.assertEqual(server.set_promo({**new, "title": "later", "until": until(days=9)}), {"ok": True})
            self.assertEqual(server.set_promo(new), {"ok": True})
            p, later = server.live_promos()   # nearest deadline first
            self.assertEqual((p["title"], later["title"]), ("free reset", "later"))

            bot.promo_alerts()
            bot.promo_alerts()
            self.assertEqual(send.call_count, 1)   # 3-day reminder, once
            server.set_promo({**new, "id": p["id"], "until": until(hours=5)})
            bot.promo_alerts()
            self.assertEqual(send.call_count, 2)   # new deadline, under 24 hours
            server.set_promo({**new, "id": p["id"], "until": until(hours=6)})
            server.set_promo({"id": p["id"], "used": True})
            bot.promo_alerts()
            self.assertEqual(send.call_count, 2)   # used: nothing to remind of

            server.set_promo({"id": p["id"], "delete": True})
            self.assertEqual([x["title"] for x in server.live_promos()], ["later"])


class TestBotHelpers(unittest.TestCase):
    def test_mini_app_hmac(self):
        tok, uid = "123456:TESTTOKEN", 99999
        fields = {"auth_date": str(int(time.time())), "user": json.dumps({"id": uid})}
        check = "\n".join(f"{k}={v}" for k, v in sorted(fields.items()))
        secret = hmac.new(b"WebAppData", tok.encode(), hashlib.sha256).digest()
        fields["hash"] = hmac.new(secret, check.encode(), hashlib.sha256).hexdigest()
        init = urlencode(fields)
        with mock.patch.object(bot, "TOKEN", tok), mock.patch.object(bot, "CHAT", uid):
            self.assertTrue(bot.mini_app_ok(init))
            self.assertFalse(bot.mini_app_ok(init + "tampered"))

    def test_antigravity_verdict_allow_always(self):
        run = object.__new__(bot.AntigravityRun)
        p = {"options": [
            {"optionId": "o1", "kind": "allow_once"},
            {"optionId": "o2", "kind": "allow_always"},
            {"optionId": "o3", "kind": "reject_once"},
        ]}
        self.assertEqual(run.verdict("session/request_permission", p, {"updatedPermissions": [{}]}, True)["outcome"]["optionId"], "o2")
        self.assertEqual(run.verdict("session/request_permission", p, {}, True)["outcome"]["optionId"], "o1")
        self.assertEqual(run.verdict("session/request_permission", p, {}, False)["outcome"]["optionId"], "o3")


if __name__ == "__main__":
    unittest.main()

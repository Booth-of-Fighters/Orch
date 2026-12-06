"""「账号与额度」面板：登录状态、API key、余额、用量（零依赖：python -m unittest discover -s tests -v）。"""
from __future__ import annotations

import datetime as dt
import json
import os
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import orch  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _ui import ui_source  # noqa: E402

HTML = ui_source()
SECRET = "sk-test-0123456789abcdefWXYZ"

AGENTS_TOML = """\
[settings]
commander = "claude"

[agents.claude]
label = "Claude"
color = "#E07A55"
cmd = ["claude", "-p"]

[agents.claude-review]
label = "Claude Review"
cmd = ["claude", "-p", "--tools", "Read"]

[agents.codex]
label = "ChatGPT (Codex)"
color = "#C9C3F0"
quota_probe = "codex"
cmd = ["codex", "exec", "-"]

[agents.gemini]
label = "Gemini"
cmd = ["agy", "-p", "x"]

[agents.deepseek]
label = "DeepSeek"
cmd = ["dsh", "x"]
"""

NOW = dt.datetime(2026, 12, 1, 12, 0, 0, tzinfo=dt.timezone(dt.timedelta(hours=9)))


def fake_probe(table):
    """按命令的前两个词返回预设的 (退出码, 输出)。"""
    def probe(args, timeout=8.0):
        return table.get((Path(args[0]).name, args[1]), (None, ""))
    return probe


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "agents.toml").write_text(AGENTS_TOML, encoding="utf-8")
        self.ctx = orch.Ctx(self.tmp)
        orch._account_cache.clear()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.addCleanup(orch._account_cache.clear)

    def report(self, *, installed=("claude", "codex", "agy"), probes=None, env=None, balance=None, snap=None, fresh=False):
        which = lambda name: f"/fake/bin/{name}" if name in installed else None  # noqa: E731
        with mock.patch.object(orch.shutil, "which", which), \
             mock.patch.object(orch, "_probe", fake_probe(probes or {})), \
             mock.patch.object(orch, "codex_rate_snapshot", lambda *a, **k: snap), \
             mock.patch.object(orch, "deepseek_balance", balance or (lambda key: {"ok": True, "available": True, "items": []})), \
             mock.patch.dict(os.environ, env or {}, clear=False):
            if not env:
                os.environ.pop("DEEPSEEK_API_KEY", None)
            return orch.accounts_report(self.ctx, fresh=fresh, now=NOW)


class TestHelpers(unittest.TestCase):
    def test_account_kind_reads_the_executable_name(self):
        self.assertEqual(orch.account_kind(["codex", "exec"]), "codex")
        self.assertEqual(orch.account_kind(["C:\\Users\\me\\AppData\\Roaming\\npm\\codex.CMD", "exec"]), "codex")
        self.assertEqual(orch.account_kind(["/usr/local/bin/claude", "-p"]), "claude")
        self.assertEqual(orch.account_kind(["agy.exe"]), "agy")
        self.assertIsNone(orch.account_kind(["dsh"]))
        self.assertIsNone(orch.account_kind([]))
        self.assertIsNone(orch.account_kind(None))

    def test_mask_account(self):
        self.assertEqual(orch.mask_account("feather0000@gmail.com"), "fe…0@gmail.com")
        self.assertEqual(orch.mask_account("ab@x.io"), "ab@x.io")
        self.assertIsNone(orch.mask_account(None))
        self.assertIsNone(orch.mask_account(""))


class TestCheckAccount(unittest.TestCase):
    def check(self, kind, code, out):
        with mock.patch.object(orch, "_probe", lambda args, timeout=8.0: (code, out)):
            return orch.check_account(kind, "/fake/" + kind)

    def test_claude_logged_in(self):
        out = json.dumps({"loggedIn": True, "authMethod": "claude.ai", "email": "feather0000@gmail.com",
                          "subscriptionType": "max", "configDirectory": "/home/x/.claude"})
        r = self.check("claude", 0, out)
        self.assertEqual(r, {"state": "in", "detail": "订阅账号（max）", "account": "fe…0@gmail.com"})

    def test_claude_logged_out_and_garbled(self):
        self.assertEqual(self.check("claude", 1, '{"loggedIn": false, "authMethod": "none"}')["state"], "out")
        self.assertEqual(self.check("claude", 0, "Update available\n")["state"], "unknown")
        self.assertEqual(self.check("claude", None, "")["state"], "unknown")

    def test_codex(self):
        self.assertEqual(self.check("codex", 0, "Logged in using ChatGPT\n"), {"state": "in", "detail": "ChatGPT 账号", "account": None})
        self.assertEqual(self.check("codex", 0, "Logged in using an API key - sk-***\n")["detail"], "API key")
        self.assertEqual(self.check("codex", 1, "Not logged in\n")["state"], "out")
        # 旧版本没有这个子命令：说「查不到」，不能误报成未登录
        self.assertEqual(self.check("codex", 1, "error: unrecognized subcommand\n")["state"], "unknown")
        self.assertEqual(self.check("codex", 0, "???")["state"], "unknown")

    def test_antigravity_has_no_status_command(self):
        with mock.patch.object(orch, "_probe", side_effect=AssertionError("不应该运行任何命令")):
            self.assertEqual(orch.check_account("agy", "/fake/agy")["state"], "unknown")


class TestReport(Base):
    PROBES = {("claude", "auth"): (0, '{"loggedIn": true, "authMethod": "claude.ai", "email": "a.person@example.com"}'),
              ("codex", "login"): (0, "Logged in using ChatGPT")}

    def test_accounts_grouped_by_login(self):
        r = self.report(probes=self.PROBES)
        rows = {a["kind"]: a for a in r["accounts"]}
        self.assertEqual(sorted(rows), ["agy", "claude", "codex"])          # dsh 不是登录型的
        self.assertEqual(rows["claude"]["agents"], ["claude", "claude-review"])
        self.assertEqual(rows["claude"]["state"], "in")
        self.assertEqual(rows["claude"]["account"], "a.…n@example.com")
        self.assertEqual(rows["codex"]["state"], "in")
        self.assertEqual(rows["agy"]["state"], "unknown")
        self.assertEqual(rows["codex"]["color"], "#C9C3F0")

    def test_missing_command(self):
        r = self.report(installed=("claude",), probes=self.PROBES)
        rows = {a["kind"]: a for a in r["accounts"]}
        self.assertEqual(rows["codex"]["state"], "missing")
        self.assertFalse(rows["codex"]["can_login"])
        self.assertIn("codex", rows["codex"]["detail"])

    def test_codex_quota_windows(self):
        soon = NOW.timestamp() + 3600
        snap = {"primary": {"used_percent": 34.4, "resets_at": soon}, "secondary": {"used_percent": 91.0, "resets_at": NOW.timestamp() - 10}}
        r = self.report(probes=self.PROBES, snap=snap)
        codex = next(a for a in r["accounts"] if a["kind"] == "codex")
        self.assertEqual([(q["label"], q["used"]) for q in codex["quota"]], [("5 小时", 34)])   # 已过重置时间的窗口不显示

    def test_status_is_cached_until_fresh(self):
        calls = []
        def probe(args, timeout=8.0):
            calls.append(args[1])
            return 0, "Logged in using ChatGPT"
        which = lambda name: f"/fake/bin/{name}" if name == "codex" else None  # noqa: E731
        with mock.patch.object(orch.shutil, "which", which), mock.patch.object(orch, "_probe", probe), \
             mock.patch.object(orch, "codex_rate_snapshot", lambda *a, **k: None):
            orch.accounts_report(self.ctx, now=NOW)
            orch.accounts_report(self.ctx, now=NOW)
            self.assertEqual(len(calls), 1)
            orch.accounts_report(self.ctx, fresh=True, now=NOW)
            self.assertEqual(len(calls), 2)

    def test_key_never_leaves_the_server(self):
        seen = []
        def balance(key):
            seen.append(key)
            return {"ok": True, "available": True, "items": [{"currency": "CNY", "total": "12.34", "granted": "2.34", "topped_up": "10.00"}]}
        r = self.report(env={"DEEPSEEK_API_KEY": SECRET}, balance=balance)
        p = r["providers"][0]
        self.assertEqual((p["id"], p["key_env"], p["configured"], p["tail"]), ("deepseek", "DEEPSEEK_API_KEY", True, "WXYZ"))
        self.assertEqual(p["balance"]["items"][0]["total"], "12.34")
        self.assertEqual(seen, [SECRET])
        blob = json.dumps(r, ensure_ascii=False) + repr(list(orch._account_cache))
        self.assertNotIn(SECRET, blob)
        self.assertNotIn(SECRET[:12], blob)

    def test_unconfigured_key_makes_no_request(self):
        r = self.report(balance=lambda key: self.fail("没有 key 不应该去查余额"))
        self.assertEqual(r["providers"], [{"id": "deepseek", "label": "DeepSeek", "key_env": "DEEPSEEK_API_KEY",
                                           "configured": False, "tail": "", "balance": None}])

    def test_short_key_shows_no_tail(self):
        r = self.report(env={"DEEPSEEK_API_KEY": "short"})
        self.assertEqual(r["providers"][0]["tail"], "")

    def test_providers_from_config(self):
        with (self.tmp / "agents.toml").open("a", encoding="utf-8") as f:
            f.write('\n[providers.xai]\nlabel = "Grok"\nkey_env = "XAI_API_KEY"\n\n[providers.broken]\nlabel = "没有写变量名"\n')
        self.ctx = orch.Ctx(self.tmp)
        r = self.report(env={"XAI_API_KEY": "xai-0123456789abcd"}, balance=lambda key: self.fail("这家没配余额查询"))
        self.assertEqual([(p["id"], p["configured"], p["balance"]) for p in r["providers"]], [("xai", True, None)])

    def test_usage_last_seven_days(self):
        runs = self.ctx.runs
        runs.mkdir(parents=True)
        def rec(rid, agent, days_ago, secs, status="done", **kw):
            t = NOW - dt.timedelta(days=days_ago)
            r = {"id": rid, "agent": agent, "kind": "dispatch", "title": rid, "status": status,
                 "created": t.isoformat(), "started": t.isoformat(), "ended": (t + dt.timedelta(seconds=secs)).isoformat()}
            r.update(kw)
            (runs / f"{rid}.json").write_text(json.dumps(r), encoding="utf-8")
        rec("a", "codex", 1, 100)
        rec("b", "codex", 2, 50, status="failed")
        rec("c", "codex", 3, 10, status="failed", handed_to_agent="deepseek")   # 额度交接不算失败
        rec("d", "codex", 9, 999)                                               # 超过 7 天
        rec("e", "gemini", 1, 30)
        rec("f", "selftest", 1, 5)                                              # 试音不计
        r = self.report()
        self.assertEqual(r["usage"], [{"agent": "codex", "runs": 3, "failed": 1, "seconds": 160},
                                      {"agent": "gemini", "runs": 1, "failed": 0, "seconds": 30}])


class TestBalance(unittest.TestCase):
    def serve(self, code, payload):
        seen = {}
        class H(BaseHTTPRequestHandler):
            def do_GET(self):
                seen["auth"] = self.headers.get("Authorization")
                seen["path"] = self.path
                body = json.dumps(payload).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            def log_message(self, *a):
                pass
        srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(srv.server_close)
        self.addCleanup(srv.shutdown)
        return f"http://127.0.0.1:{srv.server_address[1]}/user/balance", seen

    def test_ok(self):
        url, seen = self.serve(200, {"is_available": True, "balance_infos": [
            {"currency": "CNY", "total_balance": "110.00", "granted_balance": "10.00", "topped_up_balance": "100.00"}]})
        r = orch.deepseek_balance(SECRET, url)
        self.assertEqual(r, {"ok": True, "available": True,
                             "items": [{"currency": "CNY", "total": "110.00", "granted": "10.00", "topped_up": "100.00"}]})
        self.assertEqual(seen, {"auth": f"Bearer {SECRET}", "path": "/user/balance"})

    def test_bad_key_and_server_error(self):
        url, _ = self.serve(401, {"error": {"message": "Authentication Fails"}})
        r = orch.deepseek_balance(SECRET, url)
        self.assertEqual(r, {"ok": False, "error": "key 无效或已停用"})
        url, _ = self.serve(500, {})
        self.assertIn("HTTP 500", orch.deepseek_balance(SECRET, url)["error"])

    def test_unreachable(self):
        r = orch.deepseek_balance(SECRET, "http://127.0.0.1:9/user/balance")
        self.assertFalse(r["ok"])
        self.assertNotIn(SECRET, json.dumps(r, ensure_ascii=False))


class TestLoginTerminal(unittest.TestCase):
    def test_rejects_unknown_kind_and_missing_command(self):
        self.assertFalse(orch.open_login_terminal("rm -rf")["ok"])
        with mock.patch.object(orch.shutil, "which", lambda name: None):
            r = orch.open_login_terminal("codex")
        self.assertFalse(r["ok"])
        self.assertIn("codex", r["error"])

    def test_runs_only_the_fixed_official_command(self):
        for kind, line in (("codex", "codex login"), ("claude", "claude auth login"), ("agy", "agy")):
            spawned = []
            with mock.patch.object(orch.shutil, "which", lambda name: "/fake/" + name), \
                 mock.patch.object(orch.subprocess, "Popen", lambda args, **kw: spawned.append(args)):
                r = orch.open_login_terminal(kind)
            self.assertEqual(r, {"ok": True, "command": line})
            self.assertEqual(len(spawned), 1)
            flat = " ".join(spawned[0])
            self.assertIn(line if os.name != "nt" else kind, flat)

    def test_login_clears_cached_status(self):
        orch._account_cache[("account", "codex", "/fake/codex")] = (0.0, {"state": "out"})
        orch._account_cache[("account", "claude", "/fake/claude")] = (0.0, {"state": "in"})
        with mock.patch.object(orch.shutil, "which", lambda name: "/fake/" + name), \
             mock.patch.object(orch.subprocess, "Popen", lambda args, **kw: None):
            orch.open_login_terminal("codex")
        self.assertEqual([k[1] for k in orch._account_cache], ["claude"])
        orch._account_cache.clear()


class TestHttp(Base):
    def setUp(self):
        super().setUp()
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), orch.make_handler(self.ctx))
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.addCleanup(self.srv.server_close)
        self.addCleanup(self.srv.shutdown)

    def call(self, path, *, body=None, headers=None):
        data = None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(self.base + path, data=data, headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode("utf-8") or "{}")

    def test_get_accounts(self):
        with mock.patch.object(orch.shutil, "which", lambda name: None), mock.patch.dict(os.environ, {"DEEPSEEK_API_KEY": ""}):
            code, data = self.call("/api/accounts")
        self.assertEqual(code, 200)
        for key in ("accounts", "providers", "usage", "platform", "checked"):
            self.assertIn(key, data)
        self.assertTrue(all(a["state"] == "missing" for a in data["accounts"]))

    def test_login_needs_the_dashboard_header(self):
        with mock.patch.object(orch, "open_login_terminal", side_effect=AssertionError("没带请求头不应该执行")):
            code, data = self.call("/api/accounts/login", body={"kind": "codex"})
        self.assertEqual(code, 403)

    def test_login_rejects_anything_outside_the_table(self):
        with mock.patch.object(orch, "open_login_terminal", side_effect=AssertionError("不在表里不应该执行")):
            for kind in ("calc.exe", "codex && calc", "", None, ["codex"]):
                code, data = self.call("/api/accounts/login", body={"kind": kind}, headers={"X-Orch": "1"})
                self.assertEqual(code, 400, kind)

    def test_login_calls_through_for_known_kind(self):
        with mock.patch.object(orch, "open_login_terminal", return_value={"ok": True, "command": "codex login"}) as m:
            code, data = self.call("/api/accounts/login", body={"kind": "codex"}, headers={"X-Orch": "1"})
        self.assertEqual((code, data), (200, {"ok": True, "command": "codex login"}))
        m.assert_called_once_with("codex")


class TestPage(unittest.TestCase):
    def test_panel_is_wired(self):
        for needle in ('id="accounts-open"', 'id="accounts-dialog"', "function renderAccounts(", "/api/accounts/login",
                       "orch 不保存密码、令牌或 key"):
            self.assertIn(needle, HTML)

    def test_page_has_no_key_input(self):
        # 选的是「只认环境变量」：页面上不该有任何让人填 key 的输入框
        dialog = HTML[HTML.index('id="accounts-dialog"'):HTML.index('id="close-dialog"')]
        self.assertNotIn("<input", dialog)
        self.assertNotIn("<textarea", dialog)


if __name__ == "__main__":
    unittest.main()

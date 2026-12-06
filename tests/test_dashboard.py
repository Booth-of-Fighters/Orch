"""看板改版的验收测试（零依赖：python -m unittest discover -s tests -v）。

规范见 plans/2026-11-24-final.md。
"""
from __future__ import annotations

import datetime as dt
import json
import re
import shutil
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import orch  # noqa: E402
from _ui import ui_source  # noqa: E402

AGENTS_TOML = """\
[settings]
commander = "claude"
default_dispatch_to = "deepseek"
default_plan_agent = "gemini"
default_review_agent = "deepseek-review"

[agents.claude]
label = "Claude"
role = "总指挥"
color = "#E07A55"
cmd = ["claude", "-p"]

[agents.gemini]
label = "Gemini"
role = "副指挥"
color = "#6E9BFF"
cmd = ["agy", "-p", "x"]

[agents.deepseek]
label = "DeepSeek"
role = "执行"
cmd = ["dsh", "x"]

[agents.deepseek-review]
label = "DeepSeek Review"
role = "审查"
cmd = ["dsh", "x"]
"""

NOW = dt.datetime(2026, 11, 24, 23, 0, 0, tzinfo=dt.timezone(dt.timedelta(hours=9)))


def iso(seconds_ago: float) -> str:
    return (NOW - dt.timedelta(seconds=seconds_ago)).isoformat(timespec="seconds")


def run(rid, agent, kind, status="done", *, created=100, ended=50, **extra):
    r = {"id": rid, "agent": agent, "kind": kind, "title": f"任务 {rid}", "status": status,
         "created": iso(created), "started": iso(created - 1),
         "ended": None if status in ("queued", "running") else iso(ended),
         "out": None, "log": f"logs/{rid}.log", "prompt_file": f".orch/runs/{rid}.prompt.md"}
    r.update(extra)
    return r


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        (self.tmp / "agents.toml").write_text(AGENTS_TOML, encoding="utf-8")
        self.ctx = orch.Ctx(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def wf(self, runs):
        return orch.compute_workflow(self.ctx.agents(), runs, self.ctx.cfg.get("settings", {}), NOW)


class TestComputeWorkflow(Base):
    def edge(self, edges, eid):
        hits = [e for e in edges if e["id"] == eid]
        self.assertTrue(hits, f"没有找到边 {eid}：{edges}")
        return hits[0]

    def test_idle(self):
        w = self.wf([])
        self.assertEqual(w["stage"], "idle")
        self.assertEqual(w["active_edges"], [])
        self.assertEqual(w["recent_edges"], [])
        self.assertEqual(w["active_count"], 0)
        self.assertEqual(w["commander"], "claude")
        self.assertEqual(w["roles"], {"plan": "gemini", "dispatch": "deepseek", "review": "deepseek-review"})
        self.assertEqual(set(w["counts"]), {"plan", "dispatch", "review", "accept", "call"})

    def test_nodes(self):
        w = self.wf([run("x1", "ghost", "run")])
        keys = [n["key"] for n in w["nodes"]]
        self.assertEqual(keys, ["user", "claude", "gemini", "deepseek", "deepseek-review", "ghost"])
        self.assertEqual(w["nodes"][0]["label"], "你")
        self.assertIn("历史席位", w["nodes"][-1]["role"])

    def test_plan_running(self):
        w = self.wf([run("p1", "gemini", "plan", "running")])
        e = self.edge(w["active_edges"], "plan")
        self.assertEqual((e["from"], e["to"], e["run_id"], e["label"]), ("claude", "gemini", "p1", "并列方案"))
        self.assertEqual(w["stage"], "planning")
        self.assertEqual(w["stage_run"], "p1")
        busy = {n["key"]: n["busy"] for n in w["nodes"]}
        self.assertTrue(busy["gemini"])
        self.assertTrue(busy["claude"], "有任务在跑时总指挥也应该是 busy")
        self.assertFalse(busy["deepseek"])

    def test_plan_done_waits_for_decision_beyond_recent_window(self):
        w = self.wf([run("p1", "gemini", "plan", "done", ended=3)])
        e = self.edge(w["recent_edges"], "proposal")
        self.assertEqual((e["from"], e["to"]), ("gemini", "user"))
        self.assertEqual(w["stage"], "waiting_decision")
        w2 = self.wf([run("p1", "gemini", "plan", "done", ended=600)])
        self.assertEqual(w2["recent_edges"], [], "超过 8 秒就不应再有回程边")
        self.assertEqual(w2["stage"], "waiting_decision", "stage 不受 8 秒窗口限制")

    def test_dispatch_running_and_receipt(self):
        w = self.wf([run("d1", "deepseek", "dispatch", "running")])
        e = self.edge(w["active_edges"], "dispatch")
        self.assertEqual((e["from"], e["to"]), ("claude", "deepseek"))
        self.assertEqual(w["stage"], "dispatching")
        w = self.wf([run("d1", "deepseek", "dispatch", "done", ended=2)])
        e = self.edge(w["recent_edges"], "receipt")
        self.assertEqual((e["from"], e["to"]), ("deepseek", "claude"))

    def test_accept_detection(self):
        for extra in ({"out": "reviews/x-gemini.md"}, {"title": "验收：交互和文案"}, {"title": "Accept UI"}):
            w = self.wf([run("a1", "gemini", "run", "running", **extra)])
            self.edge(w["active_edges"], "accept")
            self.assertEqual(w["stage"], "accepting")
        w = self.wf([run("c1", "gemini", "run", "running")])
        self.edge(w["active_edges"], "call")
        self.assertEqual(w["stage"], "working")

    def test_review_verdicts(self):
        w = self.wf([run("r1", "deepseek-review", "review", "running")])
        self.edge(w["active_edges"], "review")
        self.assertEqual(w["stage"], "reviewing")
        w = self.wf([run("r1", "deepseek-review", "review", "done", ended=2, verdict="REQUEST_CHANGES")])
        e = self.edge(w["recent_edges"], "rework")
        self.assertEqual((e["from"], e["to"]), ("deepseek-review", "deepseek"))
        self.assertEqual(w["stage"], "changes_requested")
        w = self.wf([run("r1", "deepseek-review", "review", "done", ended=2, verdict="APPROVE")])
        e = self.edge(w["recent_edges"], "approved")
        self.assertEqual((e["from"], e["to"]), ("deepseek-review", "user"))
        self.assertEqual(w["stage"], "approved")

    def test_failed(self):
        w = self.wf([run("f1", "deepseek", "dispatch", "failed", ended=1)])
        e = self.edge(w["recent_edges"], "failed")
        self.assertEqual((e["from"], e["to"]), ("deepseek", "claude"))
        self.assertEqual(w["stage"], "error")
        self.assertEqual(w["stage_run"], "f1")

    def test_stage_uses_newest_active_and_counts(self):
        runs = [run("d2", "deepseek", "dispatch", "running", created=10),
                run("p2", "gemini", "plan", "running", created=20),
                run("p1", "gemini", "plan", "done", created=300, ended=200),
                run("r1", "deepseek-review", "review", "done", created=400, ended=350)]
        w = self.wf(runs)
        self.assertEqual(w["stage"], "dispatching")
        self.assertEqual(w["stage_run"], "d2")
        self.assertEqual(w["active_count"], 2)
        self.assertEqual(w["counts"], {"plan": 2, "dispatch": 1, "review": 1, "accept": 0, "call": 0})


class TestServer(Base):
    def setUp(self):
        super().setUp()
        runs = self.ctx.runs
        runs.mkdir(parents=True)
        rec = run("1124-000000-abc", "gemini", "plan", "done")
        (runs / "1124-000000-abc.json").write_text(json.dumps(rec, ensure_ascii=False), encoding="utf-8")
        (runs / "1124-000000-abc.prompt.md").write_text("PROMPT_BODY", encoding="utf-8")
        (self.ctx.orch / "worker-errors.log").write_text("secret-ish", encoding="utf-8")
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), orch.make_handler(self.ctx))
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        super().tearDown()

    def get(self, path):
        try:
            with urllib.request.urlopen(self.base + path, timeout=5) as r:
                return r.status, r.headers.get("Content-Type", ""), r.read().decode("utf-8")
        except urllib.error.HTTPError as e:
            return e.code, e.headers.get("Content-Type", ""), e.read().decode("utf-8")

    def test_api_runs_contract(self):
        code, _, body = self.get("/api/runs")
        self.assertEqual(code, 200)
        j = json.loads(body)
        for k in ("project", "agents", "runs", "now", "workflow"):
            self.assertIn(k, j)
        colors = {a["key"]: a["color"] for a in j["agents"]}
        self.assertEqual(colors["claude"], "#E07A55")
        self.assertEqual(colors["gemini"], "#6E9BFF")
        for c in colors.values():
            self.assertRegex(c, r"^#[0-9A-Fa-f]{6}$")
        self.assertEqual(j["workflow"]["stage"], "waiting_decision")

    def test_prompt_file_viewable(self):
        code, _, body = self.get("/api/file?path=.orch/runs/1124-000000-abc.prompt.md")
        self.assertEqual(code, 200, body)
        self.assertEqual(json.loads(body)["text"], "PROMPT_BODY")

    def test_file_forbidden(self):
        for p in (".orch/worker-errors.log", ".orch/runs/1124-000000-abc.json",
                  "agents.toml", "../agents.toml", ".orch/runs/../worker-errors.log"):
            code, _, _ = self.get("/api/file?path=" + urllib.request.quote(p))
            self.assertEqual(code, 403, p)

    def test_stop_requires_header(self):
        req = urllib.request.Request(self.base + "/api/stop?id=1124-000000-abc", method="POST")
        with self.assertRaises(urllib.error.HTTPError) as cm:
            urllib.request.urlopen(req, timeout=5)
        self.assertEqual(cm.exception.code, 403)


class TestDashboardHtml(unittest.TestCase):
    html = ui_source()

    def test_offline(self):
        self.assertIsNone(re.search(r"https?://", self.html), "看板不能引用任何外链")

    def test_structure(self):
        for i in ("flow", "broadcast", "lanes", "events", "drawer", "d-stop", "d-copy"):
            self.assertRegex(self.html, rf'id="{i}"', i)

    def test_fonts_and_numbers(self):
        m = re.search(r"--font-mono:([^;]+);", self.html)
        self.assertTrue(m, "缺少 --font-mono 变量")
        self.assertIn("Microsoft YaHei UI", m.group(1), "等宽字体栈末尾必须带中文字体")
        self.assertIn("tabular-nums", self.html)

    def test_motion_rules(self):
        for s in ("requestAnimationFrame", "getPointAtLength", "prefers-reduced-motion",
                  "document.hidden", "performance.now"):
            self.assertIn(s, self.html, s)

    def test_copy(self):
        for s in ("orch · 指挥台", "两份方案已就位", "确认中止？", "实时日志", "交付回执", "事件流"):
            self.assertIn(s, self.html, s)


if __name__ == "__main__":
    unittest.main()

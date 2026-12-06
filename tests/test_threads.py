"""「按任务」视图的归组规则（零依赖：python -m unittest discover -s tests -v）。"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import orch  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _ui import ui_source  # noqa: E402

HTML = ui_source()


def run(rid, agent, kind, minute, *, mins=2, status="done", **kw):
    """造一条运行记录。minute 是当天 10 点之后的第几分钟。"""
    def at(m):
        return f"2026-11-30T{10 + int(m) // 60:02d}:{int(m) % 60:02d}:00+09:00"
    rec = {"id": rid, "agent": agent, "kind": kind, "title": kw.pop("title", rid), "status": status,
           "created": at(minute), "started": at(minute),
           "ended": None if status in ("running", "queued") else at(minute + mins)}
    rec.update(kw)
    return rec


def threads_of(runs):
    data = orch.compute_threads(runs)
    return {t["id"]: t for t in data["threads"]}, data["loose"]


def shape(thread):
    return [f"{s['agent']}:{s['kind']}:{s['outcome']}" for s in thread["steps"]]


class TestTaskRoot(unittest.TestCase):
    def test_rework_files_fold_into_the_original(self):
        self.assertEqual(orch.task_root("tasks/glass-ui.md"), "glass-ui")
        self.assertEqual(orch.task_root("tasks/glass-ui-fix1.md"), "glass-ui")
        self.assertEqual(orch.task_root("tasks/demo-audio-fix2.md"), "demo-audio")
        self.assertEqual(orch.task_root("tasks\\demo-audio-rework.md"), "demo-audio")
        self.assertEqual(orch.task_root("tasks/导出-返工2.md"), "导出")

    def test_keeps_names_that_only_look_like_a_suffix(self):
        self.assertEqual(orch.task_root("tasks/fix.md"), "fix")
        self.assertEqual(orch.task_root("tasks/prefix-cache.md"), "prefix-cache")
        self.assertIsNone(orch.task_root(None))


class TestGrouping(unittest.TestCase):
    def test_dispatch_rework_and_linked_acceptance_form_one_thread(self):
        runs = [
            run("d1", "codex", "dispatch", 0, task="tasks/export.md", receipt="receipts/export.json", receipt_status="done", title="导出 CSV"),
            run("a1", "gemini", "run", 5, task="tasks/export.md", title="验收：导出"),
            run("d2", "codex", "dispatch", 10, task="tasks/export-fix1.md", receipt="receipts/export-fix1.json", receipt_status="done"),
            run("a2", "gemini", "run", 15, task="tasks/export.md", title="验收：复查"),
        ]
        threads, loose = threads_of(list(reversed(runs)))  # 接口给的是新的在前
        self.assertEqual(list(threads), ["export"])
        t = threads["export"]
        self.assertEqual(shape(t), ["codex:dispatch:delivered", "gemini:accept:rework",
                                    "codex:dispatch:delivered", "gemini:accept:reviewed"])
        self.assertEqual(t["title"], "导出 CSV")
        self.assertEqual(t["rounds"], 2)
        self.assertEqual(t["status"], "reviewed")
        self.assertEqual(t["seconds"], 4 * 120)
        self.assertEqual(loose, [])

    def test_unlinked_acceptance_is_guessed_and_flagged(self):
        runs = [
            run("d1", "codex", "dispatch", 0, task="tasks/dashboard-redesign.md", receipt_status="done", receipt="r"),
            run("d2", "codex", "dispatch", 1, task="tasks/demo-audio.md", receipt_status="done", receipt="r"),
            # 名字里有 audio：即使 dashboard 那张单更晚结束，也归到 demo-audio
            run("d3", "codex", "dispatch", 4, task="tasks/dashboard-redesign-fix1.md", receipt_status="done", receipt="r"),
            run("a1", "gemini", "run", 8, out="reviews/2026-11-25-audio-gemini.md", title="验收：交互和文案"),
            # 名字对不上任何一张：归到最近交付的那条
            run("a2", "gemini", "run", 9, title="验收：整体走查"),
        ]
        threads, loose = threads_of(runs)
        audio = threads["demo-audio"]["steps"]
        self.assertEqual([s["id"] for s in audio], ["d2", "a1"])
        self.assertTrue(audio[1]["inferred"])
        self.assertFalse(audio[0]["inferred"])
        self.assertEqual([s["id"] for s in threads["dashboard-redesign"]["steps"]], ["d1", "d3", "a2"])
        self.assertEqual(loose, [])

    def test_acceptance_is_not_attached_to_later_or_stale_work(self):
        runs = [
            run("a0", "gemini", "run", 0, title="验收：还没人干活"),
            run("d1", "codex", "dispatch", 5, task="tasks/x.md", receipt_status="done", receipt="r"),
            run("a9", "gemini", "run", 5 + 13 * 60, title="验收：隔了半天"),
        ]
        threads, loose = threads_of(runs)
        self.assertEqual(shape(threads["x"]), ["codex:dispatch:delivered"])
        self.assertEqual(sorted(loose), ["a0", "a9"])

    def test_plans_branch_reviews_and_calls_stay_loose(self):
        runs = [
            run("p1", "gemini", "plan", 0, out="plans/x.md"),
            run("d1", "codex", "dispatch", 5, task="tasks/x.md", receipt_status="done", receipt="r"),
            run("r1", "claude-review", "review", 10, out="reviews/20261130-main-r1.md", verdict="APPROVE"),
            run("c1", "claude", "run", 12, title="连通测试 claude"),
        ]
        threads, loose = threads_of(runs)
        self.assertEqual(list(threads), ["x"])
        self.assertEqual(loose, ["c1", "r1", "p1"])  # 新的在前

    def test_quota_handoff_and_parallel_members_share_the_thread(self):
        runs = [
            run("d1", "codex", "dispatch", 0, mins=1, status="failed", task="tasks/limit.md", handed_to_agent="gemini+deepseek"),
            run("d2", "gemini", "dispatch", 1, task="tasks/limit.md", receipt_status="done", receipt="r", handed_from="d1"),
            run("d3", "deepseek", "dispatch", 1, task="tasks/limit.md", receipt_status="done", receipt="r", handed_from="d1"),
        ]
        threads, _ = threads_of(runs)
        t = threads["limit"]
        self.assertEqual(sorted(shape(t)), sorted(["codex:dispatch:handed", "gemini:dispatch:delivered", "deepseek:dispatch:delivered"]))
        self.assertEqual(t["rounds"], 1)
        self.assertEqual(t["status"], "unreviewed")


class TestStatus(unittest.TestCase):
    def status(self, **kw):
        base = dict(task="tasks/t.md", receipt="receipts/t.json")
        base.update(kw)
        threads, _ = threads_of([run("d1", "codex", "dispatch", 0, **base)])
        return threads["t"]["status"], threads["t"]["steps"][0]["outcome"]

    def test_single_dispatch_outcomes(self):
        self.assertEqual(self.status(receipt_status="done"), ("unreviewed", "delivered"))
        self.assertEqual(self.status(receipt_status="partial"), ("attention", "partial"))
        self.assertEqual(self.status(receipt_status="blocked"), ("attention", "blocked"))
        self.assertEqual(self.status(warning="agent 正常结束，但没有写回执"), ("attention", "noreceipt"))
        self.assertEqual(self.status(status="failed"), ("attention", "failed"))
        self.assertEqual(self.status(status="lost"), ("attention", "lost"))
        self.assertEqual(self.status(status="running"), ("running", "running"))

    def test_verdict_decides_when_present(self):
        d = run("d1", "codex", "dispatch", 0, task="tasks/t.md", receipt_status="done", receipt="r")
        ok, _ = threads_of([d, run("r1", "claude-review", "review", 5, task="tasks/t.md", verdict="APPROVE")])
        bad, _ = threads_of([d, run("r1", "claude-review", "review", 5, task="tasks/t.md", verdict="REQUEST_CHANGES")])
        self.assertEqual(ok["t"]["status"], "pass")
        self.assertEqual(bad["t"]["status"], "rework")

    def test_running_step_makes_the_thread_running(self):
        threads, _ = threads_of([
            run("d1", "codex", "dispatch", 0, task="tasks/t.md", receipt_status="done", receipt="r"),
            run("a1", "gemini", "run", 5, status="running", task="tasks/t.md", title="验收"),
        ])
        self.assertEqual(threads["t"]["status"], "running")
        self.assertEqual(threads["t"]["seconds"], 120)  # 没结束的那一步不计入

    def test_newest_thread_first(self):
        data = orch.compute_threads([
            run("d1", "codex", "dispatch", 0, task="tasks/old.md"),
            run("d2", "codex", "dispatch", 30, task="tasks/new.md"),
        ])
        self.assertEqual([t["id"] for t in data["threads"]], ["new", "old"])
        self.assertEqual(orch.compute_threads([]), {"threads": [], "loose": []})


class TestWiring(unittest.TestCase):
    def test_run_accepts_task_option(self):
        src = (ROOT / "orch.py").read_text(encoding="utf-8")
        self.assertIn('s.add_argument("--task"', src)
        self.assertIn('"threads": compute_threads(runs)', src)

    def test_workflow_text_tells_the_commander_to_link_acceptance(self):
        self.assertIn("--task tasks/<名字>.md", orch.CLAUDE_SECTION)

    def test_dashboard_has_both_views(self):
        for needle in ('id="view-seg"', 'data-view="agents"', 'data-view="tasks"', 'id="threads"',
                       "function renderThreads()", "threads:data.threads || null"):
            self.assertIn(needle, HTML)
        # 每种结果都有对应的文字和样式，不会画出没有含义的端点
        for outcome in ("delivered", "pass", "rework", "reviewed", "partial", "blocked",
                        "noreceipt", "handed", "failed", "lost", "stopped", "running"):
            self.assertRegex(HTML, rf"\b{outcome}:\[", outcome)


if __name__ == "__main__":
    unittest.main()

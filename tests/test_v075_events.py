"""0.7.5 事件页的筛选与分组（规范 §7.3）。用 node 跑 ui/js/events.js 里的纯函数。"""
import json
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "ui" / "js" / "events.js"

HARNESS = r"""
const fs = require("fs"), vm = require("vm");
const el = () => new Proxy(function () {}, {get:(t, k) => k === Symbol.toPrimitive ? () => "" : k === "children" ? [] : el(), apply:() => el(), set:() => true});
const box = {console, Date, Map, Set, WeakMap, document:el(), window:{}, $:() => el(), lsGet:() => null, lsSet() {},
  parseTime:s => { if (!s) return null; const d = new Date(s); return isNaN(d) ? null : d; },
  kindOf:r => r.kind, esc:String, state:{runs:[],agents:[],workflow:null}, setInterval() {}, setTimeout() {}};
vm.createContext(box);
vm.runInContext(fs.readFileSync(process.argv[1], "utf8") + "\n;this.api={buildEvents,filterEvents,groupEventsByDay,renderEvents};", box);
const runs = [
 {id:"r1", agent:"codex", title:"修 登录 页", kind:"dispatch", status:"done", started:"2026-12-23T08:00:00", ended:"2026-12-23T09:00:00"},
 {id:"r2", agent:"gemini", title:"Plan B", kind:"plan", status:"running", created:"2026-12-22T08:00:00"},
 {id:"r3", agent:"codex", title:"旧单", kind:"dispatch", status:"lost", started:"2025-12-21T08:00:00", ended:"2025-12-21T08:10:00"},
 {id:"r4", agent:"deepseek", title:"停", kind:"dispatch", status:"stopped", started:"2026-12-20T08:00:00", ended:"2026-12-20T08:10:00"}];
const {buildEvents, filterEvents, groupEventsByDay} = box.api;
const evs = buildEvents(runs, "claude"), ids = list => Array.from(list, e => e.runId + ":" + e.type);
const f = o => ids(filterEvents(evs, {text:"", agent:"", type:"", status:"", ...o}));
console.log(JSON.stringify({all:ids(evs), from:evs[0].from, unique:new Set(evs.map(e => e.id)).size,
  text:f({text:"登录 修"}), upper:f({text:"plan b"}), byId:f({text:"r4"}), none:f({text:"登录 gemini"}),
  agent:f({agent:"gemini"}), type:f({type:"plan"}), bad:f({status:"bad"}), running:f({status:"running"}),
  stopped:f({status:"stopped"}), done:f({status:"done"}),
  days:Array.from(groupEventsByDay(evs, new Date("2026-12-23T12:00:00")), g => [g.key, g.label, g.events.length])}));
"""


@unittest.skipUnless(shutil.which("node"), "需要 node")
class EventsPageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        done = subprocess.run(["node", "-e", HARNESS, str(SOURCE)], capture_output=True, text=True, encoding="utf-8")
        if done.returncode:
            raise AssertionError(done.stderr[-1500:])
        cls.got = json.loads(done.stdout)

    def test_build(self):
        self.assertEqual(self.got["all"], ["r1:end", "r1:start", "r2:start", "r4:end", "r4:start", "r3:end", "r3:start"])
        self.assertEqual((self.got["from"], self.got["unique"]), ("claude", 7))

    def test_filter(self):
        self.assertEqual(self.got["text"], ["r1:end", "r1:start"])
        self.assertEqual(self.got["upper"], ["r2:start"])
        self.assertEqual(self.got["byId"], ["r4:end", "r4:start"])
        self.assertEqual(self.got["none"], [])
        self.assertEqual(self.got["agent"], ["r2:start"])
        self.assertEqual(self.got["type"], ["r2:start"])
        self.assertEqual(self.got["bad"], ["r3:end", "r3:start"])
        self.assertEqual(self.got["running"], ["r2:start"])
        self.assertEqual(self.got["stopped"], ["r4:end", "r4:start"])
        self.assertEqual(self.got["done"], ["r1:end", "r1:start"])

    def test_days(self):
        self.assertEqual(self.got["days"], [["2026-12-23", "今天", 2], ["2026-12-22", "昨天", 1],
                                            ["2026-12-20", "12月20日", 2], ["2025-12-21", "2025年12月21日", 2]])


if __name__ == "__main__":
    unittest.main()

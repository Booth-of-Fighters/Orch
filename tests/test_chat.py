"""指挥席聊天模式（chat.py）：用一个假的 Claude 进程把协议走一遍。"""
from __future__ import annotations

import json
import queue
import sys
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import chat  # noqa: E402
import console  # noqa: E402


class _Pipe:
    """一头写、一头按行读的内存管道。"""

    def __init__(self):
        self.lines: queue.Queue = queue.Queue()
        self.closed = False

    def write(self, text):
        if self.closed:
            raise ValueError("closed")
        for line in text.splitlines():
            self.lines.put(line)

    def flush(self):
        pass

    def close(self):
        if not self.closed:
            self.closed = True
            self.lines.put(None)

    def __iter__(self):
        while True:
            line = self.lines.get()
            if line is None:
                return
            yield line + "\n"


class FakeClaude:
    """假的 claude 进程：记下收到的每一行，测试用 say() 让它「说话」。"""

    instances: list = []

    def __init__(self, argv, cwd, exit_at_once=None):
        self.argv, self.cwd, self.pid = list(argv), cwd, 4242
        self.stdin, self.stdout, self.stderr = _Pipe(), _Pipe(), _Pipe()
        self.code = None
        self.received: list[dict] = []
        self._got = threading.Condition()
        FakeClaude.instances.append(self)
        threading.Thread(target=self._pump, daemon=True).start()
        if exit_at_once is not None:
            self.stderr.write("No conversation found to continue\n")
            self.exit(exit_at_once)

    def _pump(self):
        for line in self.stdin:
            message = json.loads(line)
            with self._got:
                self.received.append(message)
                self._got.notify_all()
            request = message.get("request") or {}
            if message.get("type") == "control_request" and request.get("subtype") in ("initialize", "interrupt"):
                self.say({"type": "control_response", "response": {
                    "subtype": "success", "request_id": message["request_id"], "response": {}}})
        self.exit(0)                               # 输入结束就退出，和真的一样

    def say(self, message):
        self.stdout.write(json.dumps(message, ensure_ascii=False) + "\n")

    def exit(self, code):
        if self.code is None:
            self.code = code
            self.stdout.close()
            self.stderr.close()

    def poll(self):
        return self.code

    def wait(self, timeout=None):
        deadline = time.time() + (timeout if timeout is not None else 5)
        while self.code is None and time.time() < deadline:
            time.sleep(0.01)
        if self.code is None:
            raise TimeoutError
        return self.code

    def kill(self):
        self.exit(-9)

    def wait_for(self, predicate, timeout=3.0):
        with self._got:
            ok = self._got.wait_for(lambda: any(predicate(m) for m in self.received), timeout)
        if not ok:
            raise AssertionError(f"没等到期望的消息，收到的是：{self.received}")
        return next(m for m in self.received if predicate(m))


def spawn(argv, *, cwd):
    return FakeClaude(argv, cwd)


def wait_until(predicate, timeout=3.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


def events(session, kind=None):
    items, _, _ = session.events_since(0)
    return [e for e in items if kind is None or e["type"] == kind]


class CommandTest(unittest.TestCase):
    def test_command_has_no_permission_loosening_flags(self):
        for resume in (True, False):
            cmd = chat.build_chat_cmd("claude", resume)
            joined = " ".join(cmd)
            for banned in ("--dangerously-skip-permissions", "--permission-mode", "--allowedTools",
                           "--allowed-tools", "bypassPermissions", "acceptEdits", "--settings"):
                self.assertNotIn(banned, joined)
            self.assertEqual(cmd[cmd.index("--permission-prompt-tool") + 1], "stdio")
            self.assertEqual(cmd[cmd.index("--input-format") + 1], "stream-json")
            self.assertEqual(cmd[cmd.index("--output-format") + 1], "stream-json")
            self.assertEqual("--continue" in cmd, resume)


class ChatSessionTest(unittest.TestCase):
    def setUp(self):
        FakeClaude.instances.clear()
        self.session = chat.ChatSession("p1", "D:/proj", chat.build_chat_cmd("claude", False), spawn=spawn)
        self.session.start()
        self.claude = FakeClaude.instances[-1]
        self.assertTrue(wait_until(lambda: self.session.state() == "ready"))

    def tearDown(self):
        self.session.stop(timeout=1)

    def test_handshake_then_ready(self):
        first = self.claude.received[0]
        self.assertEqual(first["type"], "control_request")
        self.assertEqual(first["request"], {"subtype": "initialize", "hooks": None})
        self.assertEqual(self.claude.cwd, "D:/proj")
        self.assertEqual(events(self.session, "ready")[0]["seq"], 1)

    def test_send_stream_and_result(self):
        self.assertTrue(self.session.send("  你好  "))
        sent = self.claude.wait_for(lambda m: m.get("type") == "user")
        self.assertEqual(sent, {"type": "user", "message": {"role": "user", "content": "你好"},
                                "parent_tool_use_id": None, "session_id": "default"})
        self.assertEqual(self.session.state(), "responding")
        self.claude.say({"type": "stream_event", "event": {"type": "message_start"}})
        for piece in ("你", "好呀"):
            self.claude.say({"type": "stream_event", "event": {
                "type": "content_block_delta", "index": 0, "delta": {"type": "text_delta", "text": piece}}})
        self.claude.say({"type": "assistant", "message": {"content": [
            {"type": "text", "text": "你好呀"},
            {"type": "tool_use", "id": "tu1", "name": "Bash", "input": {"command": "python orch.py status"}}]}})
        self.claude.say({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "tu1", "content": [{"type": "text", "text": "3 项进行中"}]}]}})
        self.claude.say({"type": "result", "subtype": "success", "is_error": False, "duration_ms": 1200})
        self.assertTrue(wait_until(lambda: self.session.state() == "ready"))
        kinds = [e["type"] for e in events(self.session)]
        self.assertEqual(kinds, ["ready", "user", "delta", "delta", "assistant", "tool_result", "result"])
        assistant = events(self.session, "assistant")[0]
        self.assertTrue(assistant["streamed"])
        self.assertEqual(assistant["blocks"][1], {"type": "tool_use", "id": "tu1", "name": "Bash",
                                                  "input": {"command": "python orch.py status"}})
        self.assertEqual(events(self.session, "tool_result")[0]["text"], "3 项进行中")

    def test_empty_or_dead_send_is_refused(self):
        self.assertFalse(self.session.send("   "))
        self.assertFalse(self.session.send(None))
        self.session.stop(timeout=1)
        self.assertFalse(self.session.send("还在吗"))

    def ask(self, request_id="r1", tool="Bash", tool_input=None):
        self.claude.say({"type": "control_request", "request_id": request_id, "request": {
            "subtype": "can_use_tool", "tool_name": tool, "tool_use_id": "tu9",
            "input": tool_input if tool_input is not None else {"command": "git push origin main"}}})
        self.assertTrue(wait_until(lambda: self.session.state() == "awaiting_approval"))

    def replies(self):
        return [m for m in self.claude.received if m.get("type") == "control_response"]

    def test_approval_waits_for_the_user(self):
        self.ask()
        time.sleep(0.15)
        self.assertEqual(self.replies(), [])                      # 没人点之前，绝不自己回答
        card = events(self.session, "approval")[0]
        self.assertEqual((card["id"], card["tool"], card["input"]), ("r1", "Bash", {"command": "git push origin main"}))
        self.assertTrue(self.session.decide("r1", True))
        reply = self.claude.wait_for(lambda m: m.get("type") == "control_response")
        self.assertEqual(reply["response"], {"subtype": "success", "request_id": "r1", "response": {
            "behavior": "allow", "updatedInput": {"command": "git push origin main"}}})
        self.assertNotIn("updatedPermissions", json.dumps(reply))  # 只允许这一次，不写长期规则
        self.assertFalse(self.session.decide("r1", True))          # 同一条不能回答两次
        self.assertEqual(len(self.replies()), 1)
        self.assertNotEqual(self.session.state(), "awaiting_approval")

    def test_deny_carries_the_reason(self):
        self.ask()
        self.assertTrue(self.session.decide("r1", False, "  先别推，等我看完 diff  "))
        reply = self.claude.wait_for(lambda m: m.get("type") == "control_response")
        self.assertEqual(reply["response"]["response"], {"behavior": "deny", "message": "先别推，等我看完 diff"})
        self.ask("r2")
        self.session.decide("r2", False)
        self.assertTrue(wait_until(lambda: len(self.replies()) == 2))
        self.assertEqual(self.replies()[1]["response"]["response"]["message"], chat.DEFAULT_DENY)

    def test_unknown_request_id_is_ignored(self):
        self.assertFalse(self.session.decide("nope", True))
        self.assertEqual(self.replies(), [])

    def test_question_returns_answers_in_the_documented_shape(self):
        questions = [{"question": "用哪种格式？", "header": "格式", "multiSelect": False,
                      "options": [{"label": "摘要", "description": "简短"}, {"label": "详细", "description": "完整"}]}]
        self.ask("q1", "AskUserQuestion", {"questions": questions})
        self.assertEqual(events(self.session, "question")[0]["questions"], questions)
        self.assertEqual(events(self.session, "approval"), [])
        self.assertFalse(self.session.decide("q1", True))          # 没给答案不算回答
        self.assertTrue(self.session.decide("q1", True, answers={"用哪种格式？": "摘要"}))
        reply = self.claude.wait_for(lambda m: m.get("type") == "control_response")
        self.assertEqual(reply["response"]["response"], {
            "behavior": "allow", "updatedInput": {"questions": questions, "answers": {"用哪种格式？": "摘要"}}})

    def test_cancelled_by_claude(self):
        self.ask()
        self.claude.say({"type": "control_cancel_request", "request_id": "r1"})
        self.assertTrue(wait_until(lambda: self.session.state() != "awaiting_approval"))
        self.assertEqual(events(self.session, "approval_done")[0]["behavior"], "cancelled")
        self.assertFalse(self.session.decide("r1", True))
        self.assertEqual(self.replies(), [])

    def test_unsupported_control_request_gets_an_error_not_a_guess(self):
        self.claude.say({"type": "control_request", "request_id": "h1", "request": {"subtype": "hook_callback"}})
        reply = self.claude.wait_for(lambda m: m.get("type") == "control_response")
        self.assertEqual(reply["response"]["subtype"], "error")
        self.assertEqual(reply["response"]["request_id"], "h1")

    def test_interrupt(self):
        self.assertTrue(self.session.interrupt())
        self.claude.wait_for(lambda m: (m.get("request") or {}).get("subtype") == "interrupt")

    def test_subagent_chatter_and_garbage_are_skipped(self):
        self.claude.stdout.write("not json at all\n")
        self.claude.say({"type": "assistant", "parent_tool_use_id": "tu1",
                         "message": {"content": [{"type": "text", "text": "子代理内部"}]}})
        self.claude.say({"type": "assistant", "message": {"content": [{"type": "text", "text": "主对话"}]}})
        self.assertTrue(wait_until(lambda: events(self.session, "assistant")))
        self.assertEqual([e["blocks"][0]["text"] for e in events(self.session, "assistant")], ["主对话"])

    def test_long_tool_output_is_clipped(self):
        self.claude.say({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "t", "content": "x" * (chat.MAX_TOOL_TEXT + 500), "is_error": True}]}})
        self.assertTrue(wait_until(lambda: events(self.session, "tool_result")))
        result = events(self.session, "tool_result")[0]
        self.assertIn("后面还有 500 个字符", result["text"])
        self.assertTrue(result["is_error"])

    def test_events_since_cursor_wait_and_reset(self):
        _, seq, reset = self.session.events_since(0)
        self.assertFalse(reset)
        started = time.time()
        items, seq2, _ = self.session.events_since(seq, 0.2)       # 没有新事件：等到超时
        self.assertEqual((items, seq2), ([], seq))
        self.assertGreaterEqual(time.time() - started, 0.15)
        threading.Timer(0.05, lambda: self.session.send("嗨")).start()
        items, _, _ = self.session.events_since(seq, 2)            # 有新事件：立刻返回
        self.assertEqual([e["type"] for e in items], ["user"])
        _, _, reset = self.session.events_since(seq + 999)         # 页面的游标比这边还新：让它清空重来
        self.assertTrue(reset)

    def test_stop_cancels_pending_and_closes_input(self):
        self.ask()
        self.session.stop(timeout=2)
        self.assertFalse(self.session.alive())
        self.assertEqual(self.session.state(), "exited")
        self.assertEqual(self.replies(), [])                       # 退出时也不替用户回答
        self.assertEqual(events(self.session, "approval_done")[0]["behavior"], "cancelled")
        self.assertEqual(events(self.session, "error"), [])        # 自己停的不算意外结束
        self.assertEqual(self.session._poll(0, 5), ("", 0))        # 结束后不再长等

    def test_unexpected_exit_is_reported(self):
        self.claude.stderr.write("API Error: overloaded\n")
        time.sleep(0.05)
        self.claude.exit(1)
        self.assertTrue(wait_until(lambda: events(self.session, "exit")))
        error = events(self.session, "error")[0]["text"]
        self.assertIn("退出码 1", error)
        self.assertIn("overloaded", error)


class ProxyTest(unittest.TestCase):
    def test_missing_scheme_is_completed_and_socks_is_explained(self):
        fixes, notes = chat.proxy_env_fixes({
            "HTTPS_PROXY": "127.0.0.1:7890", "http_proxy": " user:secret@10.0.0.2:8080 ",
            "HTTP_PROXY": "http://ok.example:3128", "ALL_PROXY": "socks5://127.0.0.1:1080", "PATH": "x"})
        self.assertEqual(fixes, {"HTTPS_PROXY": "http://127.0.0.1:7890", "http_proxy": "http://user:secret@10.0.0.2:8080"})
        self.assertEqual(len(notes), 2)
        self.assertFalse(any("secret" in note or "7890" in note for note in notes))   # 说明里不带地址和密码
        fixes, notes = chat.proxy_env_fixes({"https_proxy": "socks5://127.0.0.1:1080", "HTTP_PROXY": ""})
        self.assertEqual(fixes, {})                                                    # SOCKS 不替用户改
        self.assertIn("SOCKS", notes[0])
        self.assertEqual(chat.proxy_env_fixes({"HTTPS_PROXY": "https://proxy.example:8080"}), ({}, []))

    def test_overrides_reach_the_spawned_process_only_when_needed(self):
        seen = {}

        def recording(argv, *, cwd, **kwargs):
            seen.update(kwargs)
            return FakeClaude(argv, cwd)

        original = chat.proxy_env_fixes
        try:
            chat.proxy_env_fixes = lambda environ: ({"HTTPS_PROXY": "http://127.0.0.1:7890"}, ["已自动补上"])
            session = chat.ChatSession("p", "D:/p", chat.build_chat_cmd("claude", False), spawn=recording)
            session.start()
            self.assertEqual(seen, {"env_overrides": {"HTTPS_PROXY": "http://127.0.0.1:7890"}})
            self.assertEqual(events(session, "note")[0]["text"], "已自动补上")
            session.stop(timeout=1)
            seen.clear()
            chat.proxy_env_fixes = lambda environ: ({}, [])
            session = chat.ChatSession("p", "D:/p", chat.build_chat_cmd("claude", False), spawn=recording)
            session.start()
            self.assertEqual(seen, {})                                                 # 没问题时不碰环境
            session.stop(timeout=1)
        finally:
            chat.proxy_env_fixes = original

    def test_error_text_gets_one_plain_explanation(self):
        FakeClaude.instances.clear()
        session = chat.ChatSession("p", "D:/p", chat.build_chat_cmd("claude", False), spawn=spawn)
        session.start()
        try:
            claude = FakeClaude.instances[-1]
            for _ in range(2):
                claude.say({"type": "assistant", "message": {"content": [
                    {"type": "text", "text": "API Error: Unable to connect to API (UnsupportedProxyProtocol)"}]}})
            claude.say({"type": "result", "subtype": "success", "is_error": True,
                        "result": "API Error: Unable to connect to API (UnsupportedProxyProtocol)"})
            self.assertTrue(wait_until(lambda: events(session, "result")))
            hints = [e for e in events(session, "note") if "代理地址的写法" in e["text"]]
            self.assertEqual(len(hints), 1)                                            # 只说一次
            self.assertIn("http://127.0.0.1:7890", hints[0]["text"])
        finally:
            session.stop(timeout=1)


class ResumeFallbackTest(unittest.TestCase):
    def test_retries_once_without_continue(self):
        FakeClaude.instances.clear()

        def flaky(argv, *, cwd):
            return FakeClaude(argv, cwd, exit_at_once=1 if "--continue" in argv else None)

        session = chat.ChatSession("p", "D:/p", chat.build_chat_cmd("claude", True), spawn=flaky)
        session.start()
        try:
            self.assertTrue(wait_until(lambda: session.state() == "ready"))
            self.assertEqual(len(FakeClaude.instances), 2)
            self.assertNotIn("--continue", FakeClaude.instances[1].argv)
            self.assertEqual(events(session, "note")[0]["text"], "没有找到可以继续的对话，已开启新会话。")
            self.assertEqual(events(session, "error"), [])
        finally:
            session.stop(timeout=1)


class PoolTest(unittest.TestCase):
    def test_pool_starts_chat_sessions_without_pywinpty(self):
        pool = console.ConsolePool(claude_path="claude", chat_spawn=spawn)
        self.assertEqual(pool.available(chat=True), (True, ""))
        session = pool.start("p1", "D:/p1", resume=False, chat=True)
        try:
            self.assertEqual(session.kind, "chat")
            self.assertTrue(wait_until(lambda: session.state() == "ready"))
            summary = pool.summary()["p1"]
            self.assertEqual((summary["kind"], summary["alive"], summary["state"]), ("chat", True, "ready"))
            self.assertIs(pool.start("p1", "D:/p1", chat=True), session)   # 活着就复用
        finally:
            self.assertEqual(pool.shutdown_all(timeout=1), 1)

    def test_no_claude_means_unavailable(self):
        pool = console.ConsolePool(claude_path=None)
        pool._command = lambda: None
        self.assertEqual(pool.available(chat=True), (False, "找不到 claude 命令"))


if __name__ == "__main__":
    unittest.main()

import base64
import binascii
import os
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen
from unittest.mock import patch

import orch
from harness import make_session
from harness.agy import AgySession
from harness.attachments import MAX_SIZE, store_upload
from harness.claude import ClaudeSession
from harness.codex import CodexSession
from harness.dsh import DshSession
from harness.pool import SessionPool
from test_v07_harness_codex import HarnessCase


PNG_DATA = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jE24AAAAASUVORK5CYII="
HEADING = "附件（已保存在项目里，可以直接读取）："


class TestUpload(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name).resolve()
        self.ctx = orch.Ctx(self.root)
        state = SimpleNamespace(app=orch.AppState(self.root / "state.json"),
                                ctx_for=lambda project: self.ctx if project == "p" else None,
                                note_client=lambda *_: None)
        config = {"agents": {"chat": {"cmd": ["claude"]}}}
        settings = patch("orch._dashboard_config", return_value=(config, None))
        settings.start()
        self.addCleanup(settings.stop)
        self.harness = orch._RuntimeHarness(state, SessionPool, make_session)
        self.addCleanup(self.harness.pool.stop_all)
        self.state = state

    def upload(self, name="图像.png", mime="image/png", data=PNG_DATA):
        return self.harness.upload("p", "chat", name=name, mime=mime, data=data)

    def test_upload_stores_bytes_with_safe_unique_name(self):
        original = r'..\bad/表:<>"*?|.png'
        result = self.upload(original)
        self.assertTrue(result["ok"], result)
        fields = result["attachment"]
        self.assertEqual(set(fields), {"path", "name", "mime", "size", "kind"})
        path = Path(fields["path"])
        self.assertEqual(path.parent, self.root / ".orch" / "uploads")
        self.assertRegex(path.name, r"^\d{8}-\d{6}-[0-9a-f]{4}-")
        self.assertTrue(path.name.endswith("-" + fields["name"]))
        self.assertEqual(fields["name"], ".._bad_表_______.png")
        self.assertEqual(path.read_bytes(), base64.b64decode(PNG_DATA))
        self.assertEqual((fields["mime"], fields["size"], fields["kind"]),
                         ("image/png", path.stat().st_size, "image"))
        self.assertNotEqual(self.upload(original)["attachment"]["path"], fields["path"])
        self.assertEqual(self.upload(".gitignore", "", "")["attachment"]["name"], ".gitignore")
        self.assertEqual(self.upload("空.txt", "", "")["attachment"]["kind"], "file")
        self.assertIn("upload", orch._HARNESS_METHODS)

    def test_maximum_decoded_size_and_malformed_data(self):
        at_limit = binascii.b2a_base64(b"x" * MAX_SIZE, newline=False).decode("ascii")
        self.assertEqual(self.upload("max.bin", "", at_limit)["attachment"]["size"], MAX_SIZE)
        too_large = binascii.b2a_base64(b"x" * (MAX_SIZE + 1), newline=False).decode("ascii")
        self.assertEqual(self.upload("too.bin", "", too_large),
                         {"ok": False, "error": "单个文件不能超过 20 MB"})
        self.assertEqual(self.upload(data="%%%%"), {"ok": False, "error": "附件编码无效"})
        self.assertEqual(len(list((self.root / ".orch/uploads").iterdir())), 1)

    def test_send_drops_paths_outside_uploads_and_untrusted_metadata(self):
        attachment = self.upload()["attachment"]
        outside = self.root / ".orch" / Path(attachment["path"]).name
        outside.write_text("private", encoding="utf-8")
        impostor = {**attachment, "path": str(outside)}
        supplied = {**attachment, "size": 9999, "data": "untrusted"}
        with patch.object(self.harness.pool, "send", return_value=True) as send:
            self.assertEqual(self.harness.send("p", "chat", "", "send", [impostor, supplied]), {"ok": True})
            send.assert_called_once_with("p", "chat", "", mode="send", attachments=[attachment])
        self.assertEqual(self.harness.send("p", "chat", "", "send", [impostor]), {"ok": False})

    def _start_http(self):
        srv = ThreadingHTTPServer(("127.0.0.1", 0), orch.make_handler(self.state))
        http = threading.Thread(target=srv.serve_forever, daemon=True)
        http.start()
        self.addCleanup(srv.server_close)
        self.addCleanup(http.join, 3)
        self.addCleanup(srv.shutdown)
        self.url = f"http://127.0.0.1:{srv.server_port}/api/harness/upload?"

    def test_http_upload_route_and_path_traversal(self):
        self._start_http()
        path = Path(self.upload("图像")["attachment"]["path"])
        outside = self.root / ".orch" / "private.png"
        outside.write_bytes(path.read_bytes())
        with urlopen(self.url + urlencode({"project": "p", "name": path.name}), timeout=2) as response:
            self.assertEqual(response.headers["Content-Type"], "image/png")
            self.assertEqual(response.read(), path.read_bytes())
        name = Path(self.upload("page.html", "text/html", "PGgxPmhlbGxvPC9oMT4=")["attachment"]["path"]).name
        with urlopen(self.url + urlencode({"project": "p", "name": name}), timeout=2) as response:
            self.assertEqual(response.headers["Content-Type"], "application/octet-stream")
            self.assertEqual(response.headers["Content-Disposition"], "attachment")
            self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
        for project, name in [("p", "../private.png"), ("p", r"..\private.png"), ("p", str(outside)),
                              ("p", path.name + ":stream"), ("p", "%2e%2e%2fprivate.png"),
                              ("unknown", path.name), ("", path.name)]:
            with self.subTest(project=project, name=name), self.assertRaises(HTTPError) as rejected:
                urlopen(self.url + urlencode({"project": project, "name": name}), timeout=2)
            self.assertEqual(rejected.exception.code, 404)

    def test_upload_route_and_send_reject_link_to_outside_file(self):
        self._start_http()
        outside = self.root / "private"
        outside.mkdir()
        path = outside / "private.png"
        path.write_bytes(base64.b64decode(PNG_DATA))
        if os.name == "nt":
            import _winapi

            self.ctx.orch.mkdir()
            uploads = self.ctx.orch / "uploads"
            _winapi.CreateJunction(str(outside), str(uploads))
            link = uploads / path.name
            self.assertFalse(self.upload()["ok"])
        else:
            uploads = Path(self.upload()["attachment"]["path"]).parent
            link = uploads / path.name
            link.symlink_to(path)
        with self.assertRaises(HTTPError) as rejected:
            urlopen(self.url + urlencode({"project": "p", "name": link.name}), timeout=2)
        self.assertEqual(rejected.exception.code, 404)
        self.assertEqual(self.harness.send("p", "chat", "", "send", [{"path": str(link), "mime": "image/png"}]),
                         {"ok": False})


class AttachmentCase(HarnessCase):
    def upload(self, name="画面.png", mime="image/png", data=PNG_DATA):
        result = store_upload(self.root, name, mime, data)
        self.assertTrue(result["ok"], result)
        return result["attachment"]


class TestClaudeAttachments(AttachmentCase, unittest.TestCase):
    driver = ClaudeSession

    def test_attachments_only_native_image_and_metadata_only_journal(self):
        session, fake = self.make()
        self.event(session, "ready")
        image = self.upload()
        file = self.upload("notes.txt", "text/plain", "cHJpdmF0ZS1wYXlsb2Fk")
        self.assertTrue(session.send("", attachments=[image, file]))
        [frame] = fake.wait_for(lambda f: f.get("type") == "user")
        blocks = frame["message"]["content"]
        self.assertEqual(blocks, [
            {"type": "text", "text": (f"{HEADING}\n- {image['path']}（画面.png，{image['size']} B）"
                                      f"\n- {file['path']}（notes.txt，{file['size']} B）")},
            {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": PNG_DATA}},
        ])
        self.assertEqual(self.event(session, "user")["attachments"], [image, file])
        journal = (Path(self.root) / ".orch/harness/claude.jsonl").read_text(encoding="utf-8")
        self.assertNotIn(PNG_DATA, journal)
        self.assertNotIn("private-payload", journal)
        reopened = self.driver("p", self.root)
        self.assertEqual(self.event(reopened, "user")["attachments"], [image, file])

    def test_queue_merges_in_order_and_interrupt_attachments_stay_separate(self):
        session, fake = self.make()
        self.event(session, "ready")
        self.assertTrue(session.send("first"))
        images = [self.upload(f"{i}.png") for i in range(3)]
        self.assertTrue(session.send("A", mode="queue", attachments=[images[0]]))
        self.assertTrue(session.send("", mode="queue", attachments=[images[1]]))
        self.assertTrue(session.send("urgent", mode="interrupt", attachments=[images[2]]))
        fake.wait_for(lambda f: (f.get("request") or {}).get("subtype") == "interrupt")
        fake.say({"type": "result", "subtype": "success"})
        self.assertEqual(self.event(session, "user", 2)["attachments"], images[2:])
        fake.say({"type": "result", "subtype": "success"})
        merged = self.event(session, "user", 3)
        self.assertEqual(merged["attachments"], images[:2])
        self.assertEqual(merged["text"], "A")


class TestCodexAttachments(AttachmentCase, unittest.TestCase):
    driver = CodexSession

    def test_app_server_local_image(self):
        session, fake = self.make()
        fake.respond(fake.request("initialize"), {"userAgent": "codex"})
        fake.respond(fake.request("thread/start"), {"thread": {"id": "thread1"}})
        self.event(session, "ready")
        image = self.upload()
        session.send("看图", attachments=[image])
        inputs = fake.request("turn/start")["params"]["input"]
        self.assertIn(image["path"], inputs[0]["text"])
        self.assertEqual(inputs[1:], [{"type": "localImage", "path": image["path"]}])

    def test_exec_and_resume_use_image_flags(self):
        session, fake = self.make()
        fake.respond(fake.request("initialize"), error={"message": "unavailable"})
        self.assertEqual(self.event(session, "ready")["protocol"], "turn")
        images = [self.upload("two words.png"), self.upload("second.png")]
        flags = [f'--image={image["path"]}' for image in images]
        self.assertTrue(session.send("看图", attachments=images))
        turn = self.process(2)
        self.assertEqual(turn.argv[-3:], [*flags, "-"])
        turn.say({"type": "thread.started", "thread_id": "thread2"})
        turn.say({"type": "turn.completed"})
        turn.finish()
        self.event(session, "result")
        self.assertTrue(session.send("再看一次", attachments=images))
        self.assertEqual(self.process(3).argv[-3:], [*flags, "-"])
        self.assertIn("resume", self.process(3).argv)


class TestAgyAttachments(AttachmentCase, unittest.TestCase):
    driver = AgySession

    def test_acp_image_requires_advertised_capability(self):
        for supports_images in (True, False):
            with self.subTest(supports_images=supports_images):
                session, fake = self.make()
                fake.respond(fake.request("initialize"), {"protocolVersion": 1, "agentCapabilities": {
                    "promptCapabilities": {"image": supports_images},
                }})
                fake.respond(fake.request("session/new"), {"sessionId": "agy1"})
                self.event(session, "ready")
                image = self.upload()
                session.send("看图", attachments=[image])
                blocks = fake.request("session/prompt")["params"]["prompt"]
                self.assertIn(image["path"], blocks[0]["text"])
                expected = [{"type": "image", "mimeType": "image/png", "data": PNG_DATA}]
                self.assertEqual(blocks[1:], expected if supports_images else [])


class TestDshAttachments(AttachmentCase, unittest.TestCase):
    driver = DshSession

    def test_sdk_image_and_path_retry_on_explicit_rejection(self):
        session, fake = self.make()
        fake.respond(fake.request("initialize"), {"serverInfo": {"name": "deepseek-harness-sdk-runtime"}})
        self.event(session, "ready")
        image = self.upload()
        session.send("看图", attachments=[image])
        first = fake.request("session/prompt")
        blocks = first["params"]["contentBlocks"]
        self.assertIn(image["path"], blocks[0]["text"])
        self.assertEqual(blocks[1:], [{"type": "image", "mimeType": "image/png", "data": PNG_DATA}])
        fake.respond(first, error={"code": -32602, "message": "invalid content blocks"})
        self.assertEqual(fake.request("session/prompt", count=2)["params"]["contentBlocks"], blocks[:1])


class TestAttachmentUI(unittest.TestCase):
    def test_shared_compose_accessibility_and_copy(self):
        js = orch.resource_path("ui/js/harness.js").read_text(encoding="utf-8")
        css = orch.resource_path("ui/css/harness.css").read_text(encoding="utf-8")
        for required in ('setAttribute("aria-label", "添加图片或文件")', '"移除 " + attachment.name',
                         "松开即可添加", "单个文件不能超过 20 MB", "一次最多 8 个附件",
                         "input.onpaste", "panel.ondrop", "picker.multiple = true",
                         'link.target = "_blank"', "attachments:event.attachments"):
            self.assertIn(required, js)
        self.assertIn("width:40px; height:40px", css)
        self.assertRegex(
            css,
            r"\.harness-attachment-sent img\s*\{\s*"
            r"width:auto; height:auto; max-width:min\(160px,100%\); max-height:120px",
        )

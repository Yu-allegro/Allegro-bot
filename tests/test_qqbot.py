# -*- coding: utf-8 -*-
import json
import logging
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import qqbot


class QqBindingTests(unittest.TestCase):
    def test_binding_code_is_strong_and_expires(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "state.json"
            with patch.object(qqbot, "STATE_PATH", state_path):
                st = qqbot.state()
            self.assertTrue(st["bind_code"].startswith("ALLEGRO-"))
            self.assertGreater(len(st["bind_code"]), 30)
            self.assertGreater(st["bind_code_expires_at"], time.time())

    def test_bind_succeeds_and_status_replies(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "state.json"
            state_path.write_text(
                json.dumps({"bind_code": "ALLEGRO-secret123", "bind_code_expires_at": time.time() + 60}),
                encoding="utf-8",
            )
            sent = []
            with patch.object(qqbot, "STATE_PATH", state_path), patch.object(
                qqbot, "send_text", side_effect=lambda oid, txt: sent.append((oid, txt)) or (True, {})
            ):
                qqbot.handle_event(
                    "C2C_MESSAGE_CREATE",
                    {"author": {"user_openid": "user_abc"}, "content": "allegro-secret123"},
                    None,
                )
                saved = json.loads(state_path.read_text(encoding="utf-8"))
                self.assertEqual(saved["user_openid"], "user_abc")
                self.assertIn("Allegro-bot", sent[0][1])

                qqbot.handle_event(
                    "C2C_MESSAGE_CREATE",
                    {"author": {"user_openid": "user_abc"}, "content": "状态"},
                    None,
                )
                self.assertIn("Allegro-bot (pjsek-tracker)", sent[1][1])

    def test_existing_binding_cannot_be_overwritten(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "state.json"
            state_path.write_text(
                json.dumps(
                    {
                        "user_openid": "owner",
                        "bind_code": "ALLEGRO-secret",
                        "bind_code_expires_at": time.time() + 60,
                    }
                ),
                encoding="utf-8",
            )
            event = {"author": {"user_openid": "attacker"}, "content": "ALLEGRO-secret"}
            with patch.object(qqbot, "STATE_PATH", state_path), patch.object(qqbot, "send_text"):
                qqbot.handle_event("C2C_MESSAGE_CREATE", event, None)
            saved = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertEqual(saved["user_openid"], "owner")

    def test_expired_binding_code_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            state_path = Path(tmp) / "state.json"
            state_path.write_text(
                json.dumps({"bind_code": "ALLEGRO-expired", "bind_code_expires_at": time.time() - 1}),
                encoding="utf-8",
            )
            event = {"author": {"user_openid": "attacker"}, "content": "ALLEGRO-expired"}
            with patch.object(qqbot, "STATE_PATH", state_path), patch.object(qqbot, "send_text"):
                qqbot.handle_event("C2C_MESSAGE_CREATE", event, None)
            saved = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertNotEqual(saved.get("user_openid"), "attacker")


class DeliverC2cTests(unittest.TestCase):
    def test_deliver_c2c_sends_text_and_images_in_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            img = t / "card_normal.webp"
            Image.new("RGB", (64, 36), (100, 140, 220)).save(img, format="WEBP")
            tmp_dir = t / "_tmp"

            texts = []
            uploads = []
            medias = []
            with patch.object(qqbot, "TMP_DIR", tmp_dir), \
                 patch.object(qqbot, "state", return_value={"user_openid": "u1"}), \
                 patch.object(qqbot, "send_text", side_effect=lambda oid, msg: texts.append(msg) or (True, {})), \
                 patch.object(qqbot, "upload_local", side_effect=lambda oid, p, ft, file_name=None: uploads.append((Path(p).suffix, ft, file_name)) or "file_1"), \
                 patch.object(qqbot, "send_media", side_effect=lambda oid, info: medias.append(info) or (True, {})):
                res = qqbot.deliver_c2c({}, [img], "Allegro-bot 推送测试", details=["详情 1"], cards={"n_cards": 1, "n_files": 1})

            self.assertTrue(res["enabled"])
            self.assertEqual(res["sent"], 1)
            self.assertEqual(len(texts), 3)
            self.assertEqual(texts[1], "详情 1")
            self.assertEqual(uploads[0][0], ".jpg")
            self.assertEqual(uploads[0][1], 1)
            self.assertEqual(medias, ["file_1"])

    def test_no_file_log_during_unittest(self):
        qqbot.setup_logging()
        file_handlers = [h for h in logging.getLogger("allegro.qqbot").handlers if isinstance(h, logging.FileHandler)]
        self.assertEqual(file_handlers, [])


if __name__ == "__main__":
    unittest.main()

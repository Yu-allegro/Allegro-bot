# -*- coding: utf-8 -*-
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import mysekai_alert as M
from src import qqbot


def _make_site(site_id, drops=None, fixtures=None):
    return {
        "mysekaiSiteId": site_id,
        "userMysekaiSiteHarvestFixtures": list(fixtures or []),
        "userMysekaiSiteHarvestResourceDrops": list(drops or []),
    }


def _make_drop(res_id, x, z, seq=1, qty=1, status="before_drop", rtype="mysekai_material"):
    return {
        "resourceType": rtype,
        "resourceId": res_id,
        "positionX": x,
        "positionZ": z,
        "hp": 0,
        "seq": seq,
        "mysekaiSiteHarvestResourceDropStatus": status,
        "quantity": qty,
    }


class TestMysekaiAlert(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.src = self.base / "mysekai-state.json"
        self.state_path = self.base / "mysekai_alert_state.json"
        self.status_path = self.base / "mysekai_alert_status.json"
        self.master_path = self.base / "master.json"
        self.master_path.write_text(
            json.dumps(
                {
                    "mysekaiMaterials": [
                        {"id": 5, "name": "夕桐"},
                        {"id": 12, "name": "钻石"},
                        {"id": 20, "name": "四叶草"},
                        {"id": 99, "name": "测试素材"},
                    ],
                    "mysekaiSiteHarvestFixtures": [
                        {"id": 8003, "mysekaiSiteHarvestFixtureType": "birthday_plant"},
                        {"id": 1001, "mysekaiSiteHarvestFixtureType": "mineral"},
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        self.cfg = {
            "deliver_to_phone": True,
            "mysekai_state_path": str(self.src),
            "mysekai_master_path": str(self.master_path),
            "mysekai_watch_material_ids": [12, 5, 20],
            "mysekai_alert_poll_sec": 2,
        }

    def tearDown(self):
        self.tmp.cleanup()

    def _write_src(self, doc, bump=1):
        self.src.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
        now = time.time() + bump
        os.utime(self.src, (now, now))

    def test_disabled_delivery_preserves_queue(self):
        state = {"pending_messages": ["old"]}
        self.cfg["deliver_to_phone"] = False
        with mock.patch.object(M, "send_alert") as send:
            self.assertFalse(M.flush_pending(self.cfg, state, self.state_path))
        send.assert_not_called()
        self.assertEqual(state["pending_messages"], ["old"])

    def test_failed_retry_still_captures_new_drop(self):
        state = {"initialized": True, "pending_messages": ["old"]}
        self._write_src({"updatedResources": {"userMysekaiHarvestMaps": [
            _make_site(5, drops=[_make_drop(12, 1, 2)])
        ]}})
        with mock.patch.object(M, "send_alert", return_value=False) as send, self.assertLogs(M.log, "WARNING"):
            self.assertFalse(M.run_once(self.cfg, state, state_path=self.state_path, status_path=self.status_path))
        send.assert_called_once_with(self.cfg, "old")
        pending = json.loads(self.state_path.read_text(encoding="utf-8"))["pending_messages"]
        self.assertEqual(len(pending), 2)
        self.assertEqual(pending[0], "old")
        self.assertIn("钻石", pending[1])
        self.assertIn("补发失败", json.loads(self.status_path.read_text(encoding="utf-8"))["last_error"])

    def test_missing_file_degrades_cleanly(self):
        state = {}
        with mock.patch.object(M, "send_alert") as send_mock:
            sent = M.run_once(self.cfg, state, state_path=self.state_path, status_path=self.status_path)
        self.assertFalse(sent)
        send_mock.assert_not_called()
        st = json.loads(self.status_path.read_text(encoding="utf-8"))
        self.assertTrue(st["waiting_file"])
        self.assertEqual(st["last_error"], "")

    def test_baseline_silent_then_alerts_new_and_ignores_collected_and_dups(self):
        state = {}
        self._write_src(
            {
                "harvestUpdatedAt": "2026-12-07T10:00:00Z",
                "harvestSource": {"kind": "mysekai"},
                "updatedResources": {
                    "userMysekaiHarvestMaps": [
                        _make_site(5, drops=[_make_drop(5, -14, 0, seq=1)]),
                    ]
                },
            },
            bump=1,
        )
        with mock.patch.object(M, "send_alert", return_value=True) as send_mock:
            sent = M.run_once(self.cfg, state, state_path=self.state_path, status_path=self.status_path)
        self.assertFalse(sent)
        send_mock.assert_not_called()
        self.assertTrue(state["initialized"])

        # Non-harvest update (same rare drops + already collected) must not push
        self._write_src(
            {
                "harvestUpdatedAt": "2026-12-07T10:00:00Z",
                "harvestSource": {"kind": "mysekai"},
                "updatedResources": {
                    "userMysekaiHarvestMaps": [
                        _make_site(
                            5,
                            drops=[
                                _make_drop(5, -14, 0, seq=1),
                                _make_drop(12, 1, 1, seq=2, status="dropped"),
                            ],
                        ),
                    ],
                    "extra": 1,
                },
            },
            bump=2,
        )
        with mock.patch.object(M, "send_alert", return_value=True) as send_mock:
            sent = M.run_once(self.cfg, state, state_path=self.state_path, status_path=self.status_path)
        self.assertFalse(sent)
        send_mock.assert_not_called()

        # Birthday delivery brings new diamond on birthday_plant + clover
        self._write_src(
            {
                "harvestUpdatedAt": "2026-12-07T10:05:00Z",
                "harvestSource": {"kind": "birthday_delivery", "isRefreshed": True},
                "updatedResources": {
                    "userMysekaiHarvestMaps": [
                        _make_site(
                            7,
                            fixtures=[{"mysekaiSiteHarvestFixtureId": 8003, "positionX": 9, "positionZ": -4}],
                            drops=[
                                _make_drop(12, 9, -4, seq=10, qty=1),
                                _make_drop(12, 9, -4, seq=11, qty=1),
                                _make_drop(20, -2, 6, seq=12, qty=1),
                            ],
                        )
                    ]
                },
            },
            bump=3,
        )
        sent_texts = []
        with mock.patch.object(M, "send_alert", side_effect=lambda c, t: sent_texts.append(t) or True):
            sent = M.run_once(self.cfg, state, state_path=self.state_path, status_path=self.status_path)
        self.assertTrue(sent)
        self.assertEqual(len(sent_texts), 1)
        txt = sent_texts[0]
        self.assertIn("🎂 烤森生日浇水刷出稀有材料！", txt)
        self.assertIn("【烂漫花田】", txt)
        self.assertIn("钻石 ×2  (x=9, z=-4) [💐生日祝福花]", txt)
        self.assertIn("四叶草 ×1  (x=-2, z=6)", txt)
        self.assertIn("合计：钻石 ×2、四叶草 ×1", txt)

        # Disappears then respawns -> triggers again
        self._write_src(
            {
                "harvestUpdatedAt": "2026-12-07T10:10:00Z",
                "harvestSource": {"kind": "mysekai"},
                "updatedResources": {"userMysekaiHarvestMaps": [_make_site(7, drops=[])]},
            },
            bump=4,
        )
        with mock.patch.object(M, "send_alert", return_value=True):
            M.run_once(self.cfg, state, state_path=self.state_path, status_path=self.status_path)
        self._write_src(
            {
                "harvestUpdatedAt": "2026-12-07T10:15:00Z",
                "harvestSource": {"kind": "mysekai"},
                "updatedResources": {
                    "userMysekaiHarvestMaps": [_make_site(7, drops=[_make_drop(12, 9, -4, seq=10, qty=1)])]
                },
            },
            bump=5,
        )
        sent_texts.clear()
        with mock.patch.object(M, "send_alert", side_effect=lambda c, t: sent_texts.append(t) or True):
            sent = M.run_once(self.cfg, state, state_path=self.state_path, status_path=self.status_path)
        self.assertTrue(sent)
        self.assertIn("🌿 烤森发现稀有材料！", sent_texts[0])

    def test_birthday_empty_receipt_and_send_retry(self):
        state = {}
        self._write_src(
            {
                "harvestUpdatedAt": "2026-12-07T11:00:00Z",
                "harvestSource": {"kind": "mysekai"},
                "updatedResources": {"userMysekaiHarvestMaps": [_make_site(5, drops=[])]},
            },
            bump=1,
        )
        with mock.patch.object(M, "send_alert", return_value=True):
            M.run_once(self.cfg, state, state_path=self.state_path, status_path=self.status_path)

        # Birthday refresh with no hits & notify_empty=False -> silent
        self._write_src(
            {
                "harvestUpdatedAt": "2026-12-07T11:05:00Z",
                "harvestSource": {"kind": "birthday_delivery", "isRefreshed": True},
                "updatedResources": {"userMysekaiHarvestMaps": [_make_site(5, drops=[])]},
            },
            bump=2,
        )
        with mock.patch.object(M, "send_alert", return_value=True) as send_mock:
            sent = M.run_once(self.cfg, state, state_path=self.state_path, status_path=self.status_path)
        self.assertFalse(sent)
        send_mock.assert_not_called()

        # Enable notify_empty -> queues message; simulate first send failure then retry recovery
        state["notify_empty"] = True
        self._write_src(
            {
                "harvestUpdatedAt": "2026-12-07T11:10:00Z",
                "harvestSource": {"kind": "birthday_delivery", "isRefreshed": True},
                "updatedResources": {"userMysekaiHarvestMaps": [_make_site(5, drops=[])]},
            },
            bump=3,
        )
        with mock.patch.object(M, "send_alert", return_value=False):
            with self.assertRaises(RuntimeError):
                M.run_once(self.cfg, state, state_path=self.state_path, status_path=self.status_path)
        self.assertEqual(len(state["pending_messages"]), 1)

        sent_texts = []
        with mock.patch.object(M, "send_alert", side_effect=lambda c, t: sent_texts.append(t) or True):
            sent = M.run_once(self.cfg, state, state_path=self.state_path, status_path=self.status_path)
        self.assertTrue(sent)
        self.assertEqual(state["pending_messages"], [])
        self.assertEqual(sent_texts[0], "🎂 烤森生日浇水已刷新，本轮未发现监听的稀有材料。")

    def test_commands_and_qqbot_integration(self):
        r1 = M.handle_command("烤森监听 关", self.cfg, state_path=self.state_path, master_path=self.master_path)
        self.assertIn("暂停", r1)
        r2 = M.handle_command("/烤森监听 钻石 四叶草 回执开", self.cfg, state_path=self.state_path, master_path=self.master_path)
        self.assertIn("钻石(12)、四叶草(20)", r2)
        self.assertIn("空回执", r2)
        r3 = M.handle_command("烤森监听", self.cfg, state_path=self.state_path, master_path=self.master_path)
        self.assertIn("运行中", r3)
        self.assertIn("钻石(12)、四叶草(20)", r3)
        self.assertIsNone(M.handle_command("状态", self.cfg, state_path=self.state_path, master_path=self.master_path))

        qtmp = Path(self.tmp.name) / "qqbase"
        qtmp.mkdir()
        (qtmp / "config.json").write_text(
            json.dumps(
                {
                    "mysekai_alert_enabled": True,
                    "mysekai_master_path": str(self.master_path),
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        (qtmp / "qqbot_state.json").write_text(json.dumps({"user_openid": "owner-openid"}), encoding="utf-8")
        (qtmp / "mysekai_alert_status.json").write_text(
            json.dumps(
                {
                    "last_check": time.strftime("%Y-%m-%d %H:%M:%S"),
                    "watch_names": ["钻石", "四叶草"],
                    "paused": False,
                    "last_error": "",
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        sent_qq = []
        with mock.patch.object(qqbot, "BASE_DIR", qtmp), \
             mock.patch.object(qqbot, "CONFIG_PATH", qtmp / "config.json"), \
             mock.patch.object(qqbot, "STATE_PATH", qtmp / "qqbot_state.json"), \
             mock.patch.object(qqbot, "STATUS_PATH", qtmp / "status.json"), \
             mock.patch.object(M, "STATE_PATH", self.state_path), \
             mock.patch.object(qqbot, "send_text", side_effect=lambda oid, txt: sent_qq.append((oid, txt)) or (True, {})):
            status_txt = qqbot._status_text()
            self.assertIn("烤森稀有监听：钻石、四叶草", status_txt)
            qqbot.handle_event(
                "C2C_MESSAGE_CREATE",
                {"author": {"user_openid": "owner-openid"}, "content": "烤森监听 关"},
                None,
            )
            self.assertEqual(len(sent_qq), 1)
            self.assertIn("已暂停", sent_qq[0][1])

            qqbot.handle_event(
                "C2C_MESSAGE_CREATE",
                {"author": {"user_openid": "stranger-openid"}, "content": "烤森监听 关"},
                None,
            )
            self.assertEqual(sent_qq[1][1], "这台机器人未对您开放。")

    def test_bark_push_only_dual_channel_resilience_and_invalid_url(self):
        class _FakeResp:
            status = 200

            def __init__(self, payload: bytes) -> None:
                self._payload = payload

            def read(self) -> bytes:
                return self._payload

            def __enter__(self):
                return self

            def __exit__(self, *args):
                return False

        captured = []

        def fake_urlopen(req, timeout=10):
            captured.append((req.full_url, json.loads(req.data.decode("utf-8")), timeout))
            return _FakeResp(b'{"code":200,"message":"success"}')

        bark_cfg = {
            **self.cfg,
            "mysekai_bark_url": "https://api.day.app/testkey/",
            "mysekai_bark_group": "MySekai-Test",
            "mysekai_bark_sound": "bell",
        }
        fake_qq_unbound = mock.MagicMock()
        fake_qq_unbound.state.return_value = {}

        # Bark-only delivery when QQ user_openid is unbound
        with mock.patch.object(M, "_get_qqbot", return_value=fake_qq_unbound), \
             mock.patch.object(M.urllib.request, "urlopen", side_effect=fake_urlopen):
            ok = M.send_alert(bark_cfg, "🌿 烤森发现稀有材料！\n【心愿沙滩】\n- 钻石 ×1")
        self.assertTrue(ok)
        self.assertEqual(len(captured), 1)
        self.assertEqual(captured[0][0], "https://api.day.app/testkey")
        self.assertEqual(captured[0][1]["title"], "🌿 烤森发现稀有材料！")
        self.assertEqual(captured[0][1]["body"], "【心愿沙滩】\n- 钻石 ×1")
        self.assertEqual(captured[0][1]["group"], "MySekai-Test")
        self.assertEqual(captured[0][1]["sound"], "bell")

        # Dual-channel resilience: QQ succeeds even if Bark fails
        fake_qq_bound = mock.MagicMock()
        fake_qq_bound.state.return_value = {"user_openid": "owner-openid"}
        fake_qq_bound.send_text.return_value = (True, {})
        with mock.patch.object(M, "_get_qqbot", return_value=fake_qq_bound), \
             mock.patch.object(M.urllib.request, "urlopen", side_effect=OSError("network down")):
            self.assertTrue(M.send_alert(bark_cfg, "单行提醒"))

        # Dual-channel resilience: QQ fails -> Bark succeeds
        fake_qq_bound.send_text.side_effect = RuntimeError("qq error")
        with mock.patch.object(M, "_get_qqbot", return_value=fake_qq_bound), \
             mock.patch.object(M.urllib.request, "urlopen", side_effect=fake_urlopen):
            self.assertTrue(M.send_alert(bark_cfg, "单行提醒"))
        self.assertEqual(captured[-1][1]["title"], "烤森提醒")
        self.assertEqual(captured[-1][1]["body"], "单行提醒")

        # Both fail -> run_once keeps message in pending_messages and raises for retry
        self._write_src(
            {
                "harvestUpdatedAt": "2026-12-07T11:00:00Z",
                "harvestSource": {"kind": "mysekai"},
                "updatedResources": {"userMysekaiHarvestMaps": [_make_site(5, drops=[])]},
            },
            bump=1,
        )
        state = {}
        with mock.patch.object(M, "_get_qqbot", return_value=fake_qq_bound), \
             mock.patch.object(M.urllib.request, "urlopen", side_effect=OSError("bark down")):
            M.run_once(bark_cfg, state, state_path=self.state_path, status_path=self.status_path)
            self._write_src(
                {
                    "harvestUpdatedAt": "2026-12-07T11:05:00Z",
                    "harvestSource": {"kind": "mysekai"},
                    "updatedResources": {
                        "userMysekaiHarvestMaps": [
                            _make_site(5, drops=[_make_drop(12, x=1, z=2, seq=1)]),
                        ]
                    },
                },
                bump=2,
            )
            with self.assertRaises(RuntimeError):
                M.run_once(bark_cfg, state, state_path=self.state_path, status_path=self.status_path)
        self.assertEqual(len(state["pending_messages"]), 1)

        # Invalid URL scheme rejected without calling urlopen
        bad_cfg = {**self.cfg, "mysekai_bark_url": "file:///etc/passwd"}
        with mock.patch.object(M.urllib.request, "urlopen") as urlopen_mock:
            self.assertFalse(M.send_bark(bad_cfg, "测试"))
        urlopen_mock.assert_not_called()


if __name__ == "__main__":
    unittest.main()

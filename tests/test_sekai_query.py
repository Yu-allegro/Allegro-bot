# -*- coding: utf-8 -*-
"""Offline unit tests for Allegro-bot CN Phase 1 query module + sanitization check."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from unittest.mock import patch

try:
    import msgpack
except ImportError:
    msgpack = None

try:
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    _AES_BACKEND = "cryptography"
except ImportError:
    try:
        from Crypto.Cipher import AES as _PYCRYPTO_AES
        _AES_BACKEND = "pycryptodome"
    except ImportError:
        _AES_BACKEND = None

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import qqbot
from src import sekai_query as SQ


def _aes_encrypt_pkcs7(plain: bytes, key: bytes, iv: bytes) -> bytes:
    pad_len = 16 - (len(plain) % 16)
    padded = plain + bytes([pad_len]) * pad_len
    if _AES_BACKEND == "cryptography":
        enc = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
        return enc.update(padded) + enc.finalize()
    if _AES_BACKEND == "pycryptodome":
        return _PYCRYPTO_AES.new(key, _PYCRYPTO_AES.MODE_CBC, iv).encrypt(padded)
    raise RuntimeError("No AES backend installed")


def _seed_master(master_dir: Path) -> None:
    master_dir.mkdir(parents=True, exist_ok=True)
    now_ms = int(time.time() * 1000)
    tables = {
        "cards": [
            {"id": 101, "characterId": 20, "prefix": "紫暮下的秘密", "cardRarityType": "rarity_4",
             "attr": "mysterious", "skillId": 1, "releaseAt": 1700000000000, "cardSupplyId": 3},
            {"id": 102, "characterId": 5, "prefix": "闪耀第一步", "cardRarityType": "rarity_4",
             "attr": "happy", "skillId": 1, "releaseAt": 1710000000000, "cardSupplyId": 1},
        ],
        "skills": [
            {"id": 1, "name": "回响的心意", "description": "{{1;d}}秒内，得分提升{{1;v}}%",
             "skillEffects": [{"id": 1, "skillEffectDetails": [{"level": 4, "activateEffectDuration": 5, "activateEffectValue": 130}]}]},
        ],
        "musics": [
            {"id": 112, "title": "群青赞歌", "pronunciation": "gunjou", "lyricist": "A", "composer": "B", "arranger": "C",
             "publishedAt": 1700000000000, "categories": ["vocaloid"]},
        ],
        "musicDifficulties": [
            {"musicId": 112, "musicDifficulty": "master", "playLevel": 31, "totalNoteCount": 1235},
        ],
        "events": [
            {"id": 120, "name": "星夜回声", "eventType": "marathon",
             "startAt": now_ms - 86400_000, "aggregateAt": now_ms + 86400_000 * 3},
        ],
        "gameCharacterUnits": [{"id": 20, "gameCharacterId": 20, "unit": "25_ji_night_cord_de"}],
        "eventDeckBonuses": [{"eventId": 120, "gameCharacterUnitId": 20, "cardAttr": "mysterious"}],
        "eventCards": [{"eventId": 120, "cardId": 101}],
        "gachas": [],
    }
    for name, rows in tables.items():
        (master_dir / f"{name}.json").write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")


def _sample_suite() -> dict:
    return {
        "userGamedata": {"userId": 10001, "name": "开源测试者", "rank": 120, "deck": 1},
        "userProfile": {"word": "开心打歌"},
        "userDecks": [{"deckId": 1, "member1": 101, "member2": 102}],
        "userCards": [{"cardId": 101, "level": 60, "masterRank": 1}, {"cardId": 102, "level": 60, "masterRank": 0}],
        "userMusicResults": [
            {"musicId": 112, "musicDifficultyType": "master", "playType": "solo", "playResult": "full_perfect",
             "fullComboFlg": True, "fullPerfectFlg": True, "highScore": 1500000},
        ],
        "userChallengeLiveSoloResults": [{"characterId": 20, "highScore": 1400000}],
    }


class AllegroQueryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.master_dir = self.root / "cn_master"
        _seed_master(self.master_dir)
        self.suite_path = self.root / "suite.json"
        self.suite_path.write_text(json.dumps(_sample_suite(), ensure_ascii=False), encoding="utf-8")
        self.store = SQ.CnMasterStore(self.master_dir, allow_network=False)
        self.conf = {
            "query_enabled": True,
            "query_master_dir": str(self.master_dir),
            "query_suite_path": str(self.suite_path),
            "query_allow_network": False,
        }

    def tearDown(self):
        self.tmp.cleanup()

    def test_master_swr_serves_stale_during_one_refresh(self):
        path = self.master_dir / "cards.json"
        os.utime(path, (1, 1))
        started, release = threading.Event(), threading.Event()
        workers = []

        def fetch(url, timeout):
            workers.append(threading.current_thread())
            started.set()
            release.wait(5)
            return b'[{"id": 999}]'

        store = SQ.CnMasterStore(self.master_dir, http_get=fetch, stale_while_revalidate=True)
        try:
            self.assertEqual(store.get_table("cards")[0]["id"], 101)
            self.assertTrue(started.wait(3))
            self.assertTrue(workers[0].daemon)
            self.assertEqual(store.get_table("cards")[0]["id"], 101)
        finally:
            release.set()
            for worker in workers:
                worker.join(5)
        self.assertEqual(store.get_table("cards"), [{"id": 999}])
        self.assertEqual(len(workers), 1)

    def test_master_etag_304_renews_ttl_without_rewrite(self):
        store = SQ.CnMasterStore(self.master_dir, ttl_sec=60, mirror_urls=("https://example.org/{table}",))
        response = BytesIO(b'[{"id": 7}]')
        response.headers = {"ETag": '"v1"'}
        unchanged = urllib.error.HTTPError("https://example.org/items", 304, "", {}, None)
        with patch.object(SQ.urllib.request, "urlopen", side_effect=[response, unchanged]) as request:
            self.assertEqual(store.get_table("items"), [{"id": 7}])
            path = self.master_dir / "items.json"
            before = path.stat()
            with patch.object(SQ.time, "time", return_value=before.st_mtime + 61):
                self.assertEqual(store.get_table("items"), [{"id": 7}])
                self.assertEqual(store.get_table("items"), [{"id": 7}])
            self.assertEqual(request.call_count, 2)
            self.assertEqual(request.call_args.args[0].get_header("If-none-match"), '"v1"')
            self.assertEqual(path.stat().st_mtime_ns, before.st_mtime_ns)

    def test_configured_master_shares_only_matching_swr_settings(self):
        store = SQ._configured_store(self.conf)
        self.assertTrue(store.stale_while_revalidate)
        self.assertIs(store, SQ._configured_store(dict(self.conf)))
        self.assertFalse(SQ._configured_store(dict(self.conf, query_master_swr=False)).stale_while_revalidate)
        self.assertFalse(self.store.stale_while_revalidate)

    def test_concurrent_schema_restorer_reuse(self):
        schema = self.root / "schemas" / "suite_user_cn_6.4.0.avsc"
        schema.parent.mkdir()
        schema.touch()
        (self.root / "nuverse_schema.py").write_text("def get_default_restorer(path): return object()")
        barrier = threading.Barrier(6)

        def load(_):
            barrier.wait(timeout=5)
            return SQ._load_schema_restorer()

        with (
            patch.object(SQ, "BASE_DIR", self.root),
            patch.dict(sys.modules),
            patch.dict(SQ._SCHEMA_CACHE),
            ThreadPoolExecutor(max_workers=6) as pool,
        ):
            results = list(pool.map(load, range(6)))
        self.assertIsNotNone(results[0])
        self.assertTrue(all(item is results[0] for item in results))
        self.assertFalse(SQ._needs_schema_restore({"userMysekaiHarvestMaps": [[1]]}))
        self.assertTrue(SQ._needs_schema_restore({"userCards": [[1]]}))

    def test_sanitization_no_private_ips_or_paths(self):
        import re
        ip_re = re.compile(
            r"\b(?!127\.)(?!0\.)(?!10\.)(?!192\.168\.)(?!172\.(?:1[6-9]|2\d|3[01])\.)"
            r"(?!192\.0\.2\.)(?!198\.51\.100\.)(?!203\.0\.113\.)"
            r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)(?:\.(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)){3}\b"
        )
        scan_targets = list((ROOT / "src").glob("*.py")) + list((ROOT / "example_config").glob("*.json"))
        self.assertGreater(len(scan_targets), 0)
        for p in scan_targets:
            content = p.read_text(encoding="utf-8")
            self.assertIsNone(ip_re.search(content), f"{p.name} leaked routable IPv4")
            self.assertNotIn("/opt/", content, f"{p.name} leaked /opt/ server path")

    def test_all_seven_groups_and_suite_formats(self):
        self.assertIsNone(SQ.handle_command("状态", self.conf, store=self.store))
        self.assertIn("国服查询指令速查", SQ.handle_command("帮助", self.conf, store=self.store)["text"])
        self.assertTrue(SQ.handle_command("查卡 mzk 紫 4星", self.conf, store=self.store)["image_bytes"].startswith(b"\x89PNG"))
        self.assertTrue(SQ.handle_command("查曲 112", self.conf, store=self.store)["image_bytes"].startswith(b"\x89PNG"))
        self.assertTrue(SQ.handle_command("活动", self.conf, store=self.store)["image_bytes"].startswith(b"\x89PNG"))
        self.assertTrue(SQ.handle_command("个人信息", self.conf, store=self.store)["image_bytes"].startswith(b"\x89PNG"))
        self.assertTrue(SQ.handle_command("b30", self.conf, store=self.store)["image_bytes"].startswith(b"\x89PNG"))

        bc = SQ.CnBorderClient(
            ttl_sec=90,
            http_get=lambda _u, _t: json.dumps({"items": [{"rank": 100, "score": 30000000}]}).encode("utf-8"),
        )
        self.assertTrue(SQ.handle_command("榜线", self.conf, store=self.store, border_client=bc)["image_bytes"].startswith(b"\x89PNG"))

        # Wrapped JSON suite format (pure stdlib)
        wrap_p = self.root / "wrapped.json"
        wrap_p.write_text(json.dumps({"decoded": _sample_suite()}, ensure_ascii=False), encoding="utf-8")
        loaded_wrap, _ = SQ.load_cn_suite(wrap_p)
        self.assertEqual(loaded_wrap["userGamedata"]["rank"], 120)

    @unittest.skipUnless(
        msgpack is not None and _AES_BACKEND is not None,
        "optional msgpack/AES backend not installed",
    )
    def test_encrypted_msgpack_suite_roundtrip(self):
        key = bytes.fromhex("0123456789abcdef0123456789abcdef")
        iv = bytes.fromhex("fedcba9876543210fedcba9876543210")
        cfg = self.root / "aes.json"
        cfg.write_text(json.dumps({"aes_key_hex": key.hex(), "aes_iv_hex": iv.hex()}), encoding="utf-8")
        enc_p = self.root / "s.bin"
        enc_p.write_bytes(_aes_encrypt_pkcs7(msgpack.packb(_sample_suite(), use_bin_type=True), key, iv))
        loaded, _ = SQ.load_cn_suite(enc_p, aes_config_path=cfg)
        self.assertEqual(loaded["userGamedata"]["rank"], 120)

    def test_qqbot_image_reply_and_fallback(self):
        state_p = self.root / "state.json"
        cfg_p = self.root / "config.json"
        tmp_dir = self.root / "_tmp"
        state_p.write_text(json.dumps({"user_openid": "u1"}), encoding="utf-8")
        cfg_p.write_text(json.dumps(self.conf), encoding="utf-8")

        sent_img = []
        sent_txt = []
        with patch.object(qqbot, "STATE_PATH", state_p), \
             patch.object(qqbot, "CONFIG_PATH", cfg_p), \
             patch.object(qqbot, "TMP_DIR", tmp_dir), \
             patch.object(qqbot, "send_local_file", side_effect=lambda *a, **kw: sent_img.append(a) or True), \
             patch.object(qqbot, "send_text", side_effect=lambda oid, txt: sent_txt.append(txt) or (True, {})):
            qqbot.handle_event("C2C_MESSAGE_CREATE", {"author": {"user_openid": "u1"}, "content": "查卡 101"}, None)
        self.assertEqual(len(sent_img), 1)
        self.assertEqual(sent_txt, [])
        self.assertEqual(list(tmp_dir.glob("q_*")), [])

        # Fallback to text when image upload fails
        with patch.object(qqbot, "STATE_PATH", state_p), \
             patch.object(qqbot, "CONFIG_PATH", cfg_p), \
             patch.object(qqbot, "TMP_DIR", tmp_dir), \
             patch.object(qqbot, "send_local_file", return_value=False), \
             patch.object(qqbot, "send_text", side_effect=lambda oid, txt: sent_txt.append(txt) or (True, {})):
            qqbot.handle_event("C2C_MESSAGE_CREATE", {"author": {"user_openid": "u1"}, "content": "查卡 101"}, None)
        self.assertEqual(len(sent_txt), 1)
        self.assertIn("紫暮下的秘密", sent_txt[0])


    def test_partial_suite_rejected_cleanly(self):
        partial_p = self.root / "partial.json"
        partial_p.write_text(
            json.dumps({"now": 1, "refreshableTypes": [], "userCustomProfileCards": []}),
            encoding="utf-8",
        )
        res = SQ.handle_command("个人信息", dict(self.conf, query_suite_path=str(partial_p)), store=self.store)
        self.assertNotIn("image_bytes", res)
        self.assertIn("不完整", res["text"])
        for bad in ("userGamedata", "parts_name", "suite-latest.bin", "`"):
            self.assertNotIn(bad, res["text"])

    def test_compact_user_music_results_support(self):
        base = _sample_suite()
        base.pop("userMusicResults", None)
        base["compactUserMusicResults"] = {
            "__ENUM__": {
                "playType": ["solo", "multi"],
                "playResult": ["full_perfect", "full_combo", "clear", "not_clear"],
                "musicDifficultyType": ["easy", "normal", "hard", "expert", "master", "append"],
            },
            "musicId": [112, 112],
            "musicDifficultyType": [4, 4],
            "playType": [0, 1],
            "playResult": [2, 0],
            "highScore": [2500000, 1800000],
            "fullComboFlg": [False, True],
            "fullPerfectFlg": [False, True],
        }
        self.assertEqual(SQ._build_best_music_status(base)[(112, "master")], {"status": "ap", "high_score": 2500000})
        compact_p = self.root / "compact_suite.json"
        compact_p.write_text(json.dumps(base, ensure_ascii=False), encoding="utf-8")
        cconf = dict(self.conf, query_suite_path=str(compact_p))
        for cmd in ("个人信息", "进度 master", "b30"):
            res = SQ.handle_command(cmd, cconf, store=self.store)
            self.assertTrue(res["image_bytes"].startswith(b"\x89PNG"), cmd)
            if cmd == "b30":
                self.assertIn("32.00", res["text"])

    def test_public_repo_desensitization_guard(self):
        import re
        repo = Path(__file__).resolve().parent.parent
        ip_re = re.compile(
            r"\b(?!127\.)(?!0\.)(?!10\.)(?!192\.168\.)(?!172\.(?:1[6-9]|2\d|3[01])\.)"
            r"(?!192\.0\.2\.)(?!198\.51\.100\.)(?!203\.0\.113\.)"
            r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)(?:\.(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)){3}\b"
        )
        forbidden = ("fffzkai/ranking", "DEFAULT_FORECAST_URLS")
        targets = list((repo / "src").glob("*.py")) + list((repo / "example_config").glob("*.json"))
        readme = repo / "README.md"
        if readme.is_file():
            targets.append(readme)
        for path in targets:
            text = path.read_text(encoding="utf-8")
            self.assertIsNone(ip_re.search(text), f"Routable IPv4 leaked in {path.name}")
            self.assertNotIn("/opt/", text, f"Private /opt/ path leaked in {path.name}")
            for bad in forbidden:
                self.assertNotIn(bad, text, f"Private token {bad!r} leaked in {path.name}")


if __name__ == "__main__":
    unittest.main()

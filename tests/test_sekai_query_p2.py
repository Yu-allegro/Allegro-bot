# -*- coding: utf-8 -*-
"""Offline unit tests for Allegro-bot CN Phase 2 query handlers & sanitization."""
from __future__ import annotations

import json
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import qqbot
from src import sekai_query as SQ
from src import sekai_query_p2 as SQ2


def _seed_master(master_dir: Path) -> None:
    master_dir.mkdir(parents=True, exist_ok=True)
    now_ms = int(time.time() * 1000)
    tables = {
        "cards": [
            {"id": 101, "characterId": 20, "prefix": "紫暮下的秘密", "cardRarityType": "rarity_4", "attr": "mysterious", "releaseAt": 1700000000000},
            {"id": 102, "characterId": 20, "prefix": "夜色丝带", "cardRarityType": "rarity_4", "attr": "cute", "releaseAt": 1710000000000},
        ],
        "musics": [{"id": 112, "title": "群青赞歌"}],
        "musicDifficulties": [{"musicId": 112, "musicDifficulty": "master", "playLevel": 31, "totalNoteCount": 1235}],
        "events": [{"id": 158, "name": "星夜回声", "eventType": "marathon", "startAt": now_ms - 86400_000, "aggregateAt": now_ms + 86400_000 * 3}],
        "honors": [{"id": 1, "groupId": 1, "honorRarity": "high", "name": "瑞希粉丝", "levels": [{"level": 1, "description": "角色等级达到 5 级"}]}],
        "honorGroups": [{"id": 1, "honorType": "character", "name": "瑞希粉丝"}],
        "challengeLiveHighScoreRewards": [{"id": 1, "characterId": 20, "highScore": 1000000}],
        "areaItemLevels": [{"areaItemId": 1, "level": 5, "targetUnit": "school_refusal", "targetCardAttr": "any", "targetGameCharacterId": 0, "power1BonusRate": 10.0}],
        "bonds": [{"id": 1, "groupId": 11920, "characterId1": 19, "characterId2": 20}],
        "characterMissionV2s": [{"id": 1, "characterId": 20, "characterMissionType": "play_live", "parameterGroupId": 1}],
        "characterMissionV2ParameterGroups": [{"id": 1, "requirement": 500, "seq": 1}],
    }
    for name, rows in tables.items():
        (master_dir / f"{name}.json").write_text(json.dumps(rows, ensure_ascii=False), encoding="utf-8")


def _sample_suite() -> dict:
    return {
        "userGamedata": {"userId": 10001, "name": "开源测试者", "rank": 120, "deck": 1},
        "userCards": [{"cardId": 101, "level": 60, "masterRank": 2}],
        "userHonors": [[1, 1, 1700000000000]],
        "userChallengeLiveSoloResults": [{"characterId": 20, "highScore": 900000}],
        "userChallengeLiveSoloStages": [["normal", 20, 1, 20]],
        "userAreas": [{"areaId": 1, "areaItems": [{"areaItemId": 1, "level": 5}]}],
        "userCharacters": [{"characterId": 20, "characterRank": 30}],
        "userBonds": [{"bondsGroupId": 11920, "rank": 18, "exp": 0}],
        "userCharacterMissionV2s": [{"characterId": 20, "characterMissionType": "play_live", "progress": 210}],
    }


class AllegroQueryP2Tests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.master_dir = self.root / "cn_master"
        _seed_master(self.master_dir)
        self.suite_p = self.root / "suite.json"
        self.suite_p.write_text(json.dumps(_sample_suite(), ensure_ascii=False), encoding="utf-8")
        self.store = SQ.CnMasterStore(self.master_dir, allow_network=False)
        self.conf = {
            "query_enabled": True,
            "query_master_dir": str(self.master_dir),
            "query_suite_path": str(self.suite_p),
            "query_allow_network": False,
        }

    def tearDown(self):
        self.tmp.cleanup()

    def test_sanitization_phase2_files(self):
        import re
        ip_re = re.compile(
            r"\b(?!127\.)(?!0\.)(?!10\.)(?!192\.168\.)(?!172\.(?:1[6-9]|2\d|3[01])\.)"
            r"(?!192\.0\.2\.)(?!198\.51\.100\.)(?!203\.0\.113\.)"
            r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)(?:\.(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)){3}\b"
        )
        forbidden = ("fffzkai", "ayaya")
        for p in list((ROOT / "src").glob("*.py")) + list((ROOT / "example_config").glob("*.json")) + [ROOT / "README.md"]:
            txt = p.read_text(encoding="utf-8").lower()
            self.assertIsNone(ip_re.search(txt), f"{p.name} leaked routable IPv4")
            self.assertNotIn("/opt/", txt, f"{p.name} leaked /opt/ server path")
            for bad in forbidden:
                self.assertNotIn(bad.lower(), txt, f"{p.name} leaked {bad}")

    def test_all_phase2_commands_and_qq_delivery(self):
        bc = SQ.CnBorderClient(
            ttl_sec=90,
            http_get=lambda _u, _t: json.dumps({"items": [{"rank": 100, "score": 12000000, "prediction": 22000000}]}).encode("utf-8"),
        )
        self.assertFalse(hasattr(SQ2, "BorderHistoryStore"))
        for removed in ("谱面 112 master", "时速", "日速", "sk时速", "sk日速", "sks 30", "skds 3"):
            self.assertIsNone(SQ.handle_command(removed, self.conf, store=self.store), removed)
        for cmd in ("查箱 25时", "牌子", "榜线预测", "打歌奖励",
                    "每日挑战", "角色加成", "羁绊", "队长次数", "cr任务 瑞希"):
            res = SQ.handle_command(cmd, self.conf, store=self.store, border_client=bc)
            self.assertTrue(res["image_bytes"].startswith(b"\x89PNG"), cmd)
            if cmd == "打歌奖励":
                self.assertIn("硬币 9,000", res["text"])
                self.assertIn("水晶 70", res["text"])
                self.assertIn("评级水晶 110", res["text"])

        bc_nopred = SQ.CnBorderClient(
            ttl_sec=90,
            http_get=lambda _u, _t: json.dumps({"items": [{"rank": 100, "score": 12000000}]}).encode("utf-8"),
        )
        r_nopred = SQ.handle_command("榜线预测", self.conf, store=self.store, border_client=bc_nopred)
        self.assertNotIn("image_bytes", r_nopred)
        self.assertIn("暂无预测", r_nopred["text"])

        state_p = self.root / "state.json"
        cfg_p = self.root / "config.json"
        tmp_dir = self.root / "_tmp"
        state_p.write_text(json.dumps({"user_openid": "u1"}), encoding="utf-8")
        cfg_p.write_text(json.dumps(self.conf), encoding="utf-8")
        sent = []
        with patch.object(qqbot, "STATE_PATH", state_p), \
             patch.object(qqbot, "CONFIG_PATH", cfg_p), \
             patch.object(qqbot, "TMP_DIR", tmp_dir), \
             patch.object(qqbot, "send_local_file", side_effect=lambda *a, **kw: sent.append(a) or True):
            qqbot.handle_event("C2C_MESSAGE_CREATE", {"author": {"user_openid": "u1"}, "content": "查箱 25时"}, None)
        self.assertEqual(len(sent), 1)
        self.assertEqual(list(tmp_dir.glob("q_*")), [])

    def test_card_box_dual_thumbnails_and_url_helpers(self):
        import io
        from PIL import Image
        from src import query_render_p2 as QR2

        self.assertEqual(
            SQ.card_thumb_urls("res026_no052", trained=False)[0],
            "https://storage.exmeaning.com/sekai-cn-assets/thumbnail/chara/res026_no052_normal.webp",
        )
        self.assertEqual(
            SQ.card_thumb_urls("res026_no052", trained=True)[0],
            "https://storage.exmeaning.com/sekai-cn-assets/thumbnail/chara/res026_no052_after_training.webp",
        )
        p_norm = self.root / "t_norm.png"
        p_tr = self.root / "t_tr.png"
        Image.new("RGBA", (128, 128), (220, 70, 90, 255)).save(p_norm)
        Image.new("RGBA", (128, 128), (60, 140, 235, 255)).save(p_tr)
        cards = [
            {"id": 101, "character_id": 20, "title": "双图持有", "rarity": "rarity_4", "attr": "mysterious",
             "owned": True, "level": 60, "master_rank": 5, "has_trained": True,
             "normal_thumb": str(p_norm), "trained_thumb": str(p_tr)},
            {"id": 102, "character_id": 20, "title": "双图未持有", "rarity": "rarity_4", "attr": "cute",
             "owned": False, "has_trained": True,
             "normal_thumb": str(p_norm), "trained_thumb": str(p_tr)},
            {"id": 103, "character_id": 5, "title": "单图生日", "rarity": "rarity_birthday", "attr": "happy",
             "owned": True, "level": 60, "has_trained": False, "normal_thumb": str(p_norm)},
            {"id": 104, "character_id": 20, "title": "兜底头像", "rarity": "rarity_4", "attr": "cool",
             "owned": True, "level": 60, "has_trained": True},
        ]
        b_with = QR2.render_card_box({"name": "玩家", "cards": cards, "owned_count": 3, "total_count": 4})
        b_without = QR2.render_card_box({"name": "玩家", "cards": [dict(c, normal_thumb=None, trained_thumb=None) for c in cards], "owned_count": 3, "total_count": 4})
        self.assertNotEqual(b_with, b_without)
        with Image.open(io.BytesIO(b_with)) as im:
            self.assertEqual(im.width, 1080)
            left_px = im.getpixel((90, 230))
            right_px = im.getpixel((175, 230))
            self.assertGreater(left_px[0], left_px[2] + 50)
            self.assertGreater(right_px[2], right_px[0] + 50)

    def test_cn_honor_wording_recovery_and_profile_badges(self):
        honors = [
            {"id": 3009, "groupId": 10, "name": "演出专家 初级", "honorMissionType": "easy_full_combo", "levels": [
                {"level": 1, "description": "在5首歌曲的EASY难度中达成FULL COMBO。", "honorRarity": "low"},
                {"level": 2, "description": "在5首歌曲的EASY难度中达成FULL COMBO。", "honorRarity": "low"},
                {"level": 3, "description": "在5首歌曲的EASY难度中达成FULL COMBO。", "honorRarity": "high"},
            ]},
            {"id": 111, "groupId": 10, "name": "另一种歌声", "honorRarity": "middle", "levels": [
                {"level": 1, "description": "解锁10种Another Vocal ver.歌曲。"},
                {"level": 2, "description": "解锁10种Another Vocal ver.歌曲。"},
            ]},
        ]
        groups = [{"id": 10, "honorType": "achievement", "name": "成就"}]
        hms = [
            {"id": 1, "seq": 1, "honorMissionType": "easy_full_combo", "requirement": 5, "sentence": "在5首歌曲的EASY难度中达成FULL COMBO。", "rewards": []},
            {"id": 2, "seq": 2, "honorMissionType": "easy_full_combo", "requirement": 10, "sentence": "在10首歌曲的EASY难度中达成FULL COMBO。", "rewards": []},
            {"id": 3, "seq": 3, "honorMissionType": "easy_full_combo", "requirement": 20, "sentence": "在20首歌曲的EASY难度中达成FULL COMBO。", "rewards": []},
            {"id": 10, "seq": 1, "honorMissionType": "collect_another_vocal", "requirement": 10, "sentence": "解锁10首歌曲的Another Vocal ver.。", "rewards": [{"resourceBoxId": 5001}]},
            {"id": 11, "seq": 2, "honorMissionType": "collect_another_vocal", "requirement": 25, "sentence": "解锁25首歌曲的Another Vocal ver.。", "rewards": [{"resourceBoxId": 5002}]},
        ]
        compact_rb = {
            "__ENUM__": {"resourceBoxPurpose": ["mission_reward"], "resourceType": ["honor"]},
            "resourceBoxId": [5001, 5002], "resourceId": [111, 111],
            "resourceBoxPurpose": [0, 0], "resourceLevel": [1, 2], "resourceType": [0, 0],
        }
        (self.master_dir / "honors.json").write_text(json.dumps(honors, ensure_ascii=False), encoding="utf-8")
        (self.master_dir / "honorGroups.json").write_text(json.dumps(groups, ensure_ascii=False), encoding="utf-8")
        (self.master_dir / "honorMissions.json").write_text(json.dumps(hms, ensure_ascii=False), encoding="utf-8")
        (self.master_dir / "compactResourceBoxDetails.json").write_text(json.dumps(compact_rb, ensure_ascii=False), encoding="utf-8")

        m_idx = SQ2._get_honor_mission_index(self.store)
        h_map = {h["id"]: h for h in honors}
        g_map = {g["id"]: g for g in groups}
        d1 = SQ2.resolve_honor_display(3009, 3, h_map, g_map, m_idx, SQ)
        self.assertEqual(d1["description"], "在20首歌曲的EASY难度中达成FULL COMBO。")
        self.assertEqual(d1["rarity_label"], "金")
        d2 = SQ2.resolve_honor_display(111, 2, h_map, g_map, m_idx, SQ)
        self.assertEqual(d2["description"], "解锁25首歌曲的Another Vocal ver.。")

        s_prof = _sample_suite()
        s_prof["userHonors"] = [[3009, 3, 1700000000000], [111, 2, 1700000000000]]
        s_prof["userProfileHonors"] = [
            {"seq": 1, "profileHonorType": "normal", "honorId": 3009, "honorLevel": 3},
            {"seq": 2, "profileHonorType": "normal", "honorId": 111, "honorLevel": 2},
        ]
        p = self.root / "suite_prof.json"
        p.write_text(json.dumps(s_prof, ensure_ascii=False), encoding="utf-8")
        res_h = SQ.handle_command("称号", dict(self.conf, query_suite_path=str(p)), store=self.store)
        self.assertTrue(res_h["image_bytes"].startswith(b"\x89PNG"))
        res_p = SQ.handle_command("个人信息", dict(self.conf, query_suite_path=str(p)), store=self.store)
        self.assertTrue(res_p["image_bytes"].startswith(b"\x89PNG"))

    def test_bonds_asset_urls_and_deck_card_thumbnails(self):
        self.assertEqual(
            SQ.bonds_chara_urls(21)[0],
            "https://storage.exmeaning.com/sekai-cn-assets/bonds_honor/character/chr_sd_21_01/chr_sd_21_01.webp",
        )
        self.assertEqual(
            SQ.bonds_word_urls("honorname_2126_03", 1212602)[0],
            "https://storage.exmeaning.com/sekai-cn-assets/bonds_honor/word/honorname_2126_03_02/honorname_2126_03_02.webp",
        )
        cards = [{"id": 101, "characterId": 26, "prefix": "测试卡", "cardRarityType": "rarity_4", "attr": "cool", "assetbundleName": "res026_no001"}]
        (self.master_dir / "cards.json").write_text(json.dumps(cards, ensure_ascii=False), encoding="utf-8")
        s_deck = _sample_suite()
        s_deck["userDecks"] = [{"deckId": 1, "member1": 101}]
        s_deck["userCards"] = [{"cardId": 101, "level": 60, "masterRank": 2, "specialTrainingStatus": "done", "defaultImage": "special_training"}]
        payload = SQ._build_profile_payload(s_deck, "2026-12-23 16:00:00", self.store, "profile", conf={"query_remote_assets": True})
        self.assertTrue(payload["deck"][0]["trained"])
        self.assertIn("after_training.webp", payload["deck"][0]["thumb_urls"][0])


if __name__ == "__main__":
    unittest.main()

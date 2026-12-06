# -*- coding: utf-8 -*-
import io
import sys
import tempfile
import unittest
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.card_render import (
    _find_attr_icon,
    _load_avatar_centered,
    render_card_image,
)


def _create_synthetic_attr_dir(root: Path) -> Path:
    colors = {
        "Cool.webp": (64, 128, 228, 255),
        "cute.webp": (238, 92, 165, 255),
        "Happy.webp": (245, 148, 36, 255),
        "Mysterious.webp": (142, 92, 212, 255),
        "Pure.webp": (70, 184, 108, 255),
    }
    for fname, rgba in colors.items():
        Image.new("RGBA", (88, 88), rgba).save(root / fname, format="WEBP")
    return root


class CardRenderTests(unittest.TestCase):
    def test_render_four_star_and_dual_skill_bloomfes(self):
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            n_img = t / "normal.png"
            a_img = t / "after.png"
            Image.new("RGB", (1024, 576), (120, 150, 220)).save(n_img)
            Image.new("RGB", (1024, 576), (190, 120, 210)).save(a_img)

            out = t / "card.png"
            res = render_card_image(
                {
                    "cardId": 1362,
                    "characterId": 18,
                    "character": "朝比奈まふゆ",
                    "cardName": "見つけてもらったから",
                    "rarity": "4★",
                    "attr": "cool",
                    "releaseAt": 1774846800000,
                    "skillName": "眠りを拒絶して",
                    "desc": "5秒間 スコアが120%UPする",
                    "trainingSkillName": "アンビバレンツ",
                    "trainingDesc": "5秒間 スコアが110%UP、更に「朝比奈まふゆ」のキャラクターランクによって1～50%UPする",
                },
                normal_img_path=n_img,
                trained_img_path=a_img,
                out_path=out,
            )
            self.assertEqual(res, out)
            self.assertTrue(out.is_file())
            self.assertTrue(out.read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))
            with Image.open(out) as im:
                self.assertEqual(im.width, 1200)
                self.assertGreater(im.height, 600)

    def test_render_birthday_single_art_bytes(self):
        raw = render_card_image(
            {
                "cardId": 1400,
                "characterId": 8,
                "character": "日野森雫",
                "cardName": "Happy Birthday！！",
                "rarity": "生日",
                "attr": "happy",
                "skillName": "みんなと祝う特別な日",
                "desc": "ライフが850回復し、5秒間 スコアが80%UPする",
            }
        )
        self.assertIsInstance(raw, bytes)
        self.assertTrue(raw.startswith(b"\x89PNG\r\n\x1a\n"))

    def test_find_attr_icon_case_insensitive_and_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            attr_dir = _create_synthetic_attr_dir(Path(tmp))
            for attr in ("cool", "cute", "happy", "mysterious", "pure", "CUTE", "Cool"):
                found = _find_attr_icon(attr, attr_dir)
                self.assertIsNotNone(found, f"Missing icon for {attr}")
                self.assertTrue(found.is_file())

            with tempfile.TemporaryDirectory() as empty_dir:
                self.assertIsNone(_find_attr_icon("cool", Path(empty_dir)))
            self.assertIsNone(_find_attr_icon("cool", attr_dir / "__nonexistent__"))
            self.assertIsNone(_find_attr_icon("", attr_dir))

    def test_attr_icon_rendered_vs_fallback_differs_in_badge_region(self):
        card = {
            "cardId": 1470,
            "characterId": 15,
            "character": "草薙寧々",
            "cardName": "憧れを焼き付けて",
            "rarity": "4★",
            "attr": "cute",
            "releaseAt": 1774846800000,
            "skillName": "華麗なるファン対応？",
            "desc": "5秒間 スコアが120%UPする",
        }
        with tempfile.TemporaryDirectory() as tmp_icon, tempfile.TemporaryDirectory() as empty_dir:
            attr_dir = _create_synthetic_attr_dir(Path(tmp_icon))
            bytes_with_icon = render_card_image(card, attr_dir=attr_dir)
            bytes_fallback = render_card_image(card, attr_dir=Path(empty_dir))

        with Image.open(io.BytesIO(bytes_with_icon)) as im_icon, Image.open(io.BytesIO(bytes_fallback)) as im_fb:
            self.assertEqual(im_icon.size, (1200, im_fb.height))
            crop_icon = im_icon.crop((992, 85, 1154, 119)).tobytes()
            crop_fb = im_fb.crop((992, 85, 1154, 119)).tobytes()
            self.assertNotEqual(crop_icon, crop_fb)

    def test_all_attrs_rarities_long_titles_and_light_unit_pill(self):
        for rarity in ("1★", "2★", "3★", "4★", "生日"):
            for attr in ("cool", "cute", "happy", "mysterious", "pure", ""):
                raw = render_card_image(
                    {
                        "cardId": 9999,
                        "characterId": 23,
                        "character": "鏡音レン",
                        "cardName": "这是一个非常非常非常长的测试卡牌标题用来验证自动缩放和省略号截断效果不会撞到右侧徽章",
                        "rarity": rarity,
                        "attr": attr,
                        "skillName": "这是一个非常非常非常长的技能名称用来测试长文本在技能标题行的自适应排版与居中对齐",
                        "desc": "5秒間 スコアが120%UPする",
                    }
                )
                with Image.open(io.BytesIO(raw)) as im:
                    self.assertEqual(im.width, 1200)
                    self.assertGreater(im.height, 600)

    def test_load_avatar_centered_optical_centroid(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "offcenter.png"
            src = Image.new("RGBA", (100, 100), (0, 0, 0, 0))
            for y in range(60, 80):
                for x in range(10, 30):
                    src.putpixel((x, y), (80, 140, 220, 255))
            src.putpixel((0, 0), (0, 0, 0, 1))
            src.save(p)

            centered = _load_avatar_centered(p, 70)
            self.assertEqual(centered.size, (70, 70))
            bbox = centered.getchannel("A").point(lambda a: 255 if a > 15 else 0).getbbox()
            self.assertIsNotNone(bbox)
            cx = (bbox[0] + bbox[2]) / 2.0
            cy = (bbox[1] + bbox[3]) / 2.0
            self.assertAlmostEqual(cx, 35.0, delta=1.0)
            self.assertAlmostEqual(cy, 35.0, delta=1.0)


if __name__ == "__main__":
    unittest.main()

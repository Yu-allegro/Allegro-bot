# -*- coding: utf-8 -*-
"""Render a sample PJSK card showcase PNG with Allegro-bot's pure-Pillow renderer."""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from card_render import render_card_image


def main() -> None:
    parser = argparse.ArgumentParser(description="Allegro-bot sample card renderer")
    parser.add_argument("--normal", type=Path, default=None, help="Optional untrained artwork path")
    parser.add_argument("--trained", type=Path, default=None, help="Optional trained artwork path")
    parser.add_argument("--out", type=Path, default=ROOT / "output" / "sample_card.png", help="Output PNG path")
    parser.add_argument("--push", action="store_true", help="Also push generated PNG via bound qqbot")
    args = parser.parse_args()

    sample_card = {
        "cardId": 1476,
        "characterId": 21,
        "character": "初音ミク",
        "cardName": "共に歩める未来",
        "rarity": "4★",
        "attr": "cute",
        "releaseAt": 1790665200000,
        "skillName": "大きな節目と軌跡",
        "desc": "5秒間 スコアが90%UP\n自身と異なるユニットを最大2種類まで、1種類編成する毎にスコアが30%UPする(最大150%)",
        "trainingSkillName": "これからの歩み",
        "trainingDesc": "5秒間 スコアが110%UP、更に「初音ミク」のキャラクターランクによって50%UPする（ランク2毎に+1%、現在の合計160%/最大160%）",
    }

    out_path = render_card_image(
        sample_card,
        normal_img_path=args.normal,
        trained_img_path=args.trained,
        out_path=args.out,
    )
    print(f"Rendered: {out_path}")

    if args.push:
        import qqbot

        qqbot.setup_logging(verbose=True)
        openid = qqbot.state().get("user_openid")
        if not openid:
            raise SystemExit("QQ bot is not bound yet; run `python qqbot.py --gateway` first.")
        ok = qqbot.send_local_file(openid, out_path, as_image=True)
        print(f"QQ push: {ok}")


if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
"""Allegro-bot (pjsek-tracker) pure-Pillow PJSK card showcase renderer."""
from __future__ import annotations

import datetime
import io
import os
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_AVATAR_DIR = BASE_DIR / "assets" / "avatars"
DEFAULT_ATTR_DIR = BASE_DIR / "assets" / "attributes"

UNIT_META = {
    1: ("Leo/need", (51, 170, 238)),
    2: ("Leo/need", (51, 170, 238)),
    3: ("Leo/need", (51, 170, 238)),
    4: ("Leo/need", (51, 170, 238)),
    5: ("MMJ", (136, 221, 68)),
    6: ("MMJ", (136, 221, 68)),
    7: ("MMJ", (136, 221, 68)),
    8: ("MMJ", (136, 221, 68)),
    9: ("VBS", (238, 17, 102)),
    10: ("VBS", (238, 17, 102)),
    11: ("VBS", (238, 17, 102)),
    12: ("VBS", (238, 17, 102)),
    13: ("WxS", (255, 153, 0)),
    14: ("WxS", (255, 153, 0)),
    15: ("WxS", (255, 153, 0)),
    16: ("WxS", (255, 153, 0)),
    17: ("25时", (136, 68, 153)),
    18: ("25时", (136, 68, 153)),
    19: ("25时", (136, 68, 153)),
    20: ("25时", (136, 68, 153)),
    21: ("VS", (51, 204, 187)),
    22: ("VS", (255, 204, 17)),
    23: ("VS", (255, 238, 17)),
    24: ("VS", (255, 187, 204)),
    25: ("VS", (221, 68, 68)),
    26: ("VS", (51, 102, 204)),
}

ATTR_META = {
    "cool": ("Cool", (64, 128, 228)),
    "cute": ("Cute", (238, 92, 165)),
    "happy": ("Happy", (245, 148, 36)),
    "mysterious": ("Mysterious", (142, 92, 212)),
    "pure": ("Pure", (70, 184, 108)),
}

_FONT_CANDIDATES_REGULAR = (
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\NotoSansSC-VF.ttf",
    r"C:\Windows\Fonts\YuGothR.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
)
_FONT_CANDIDATES_BOLD = (
    r"C:\Windows\Fonts\msyhbd.ttc",
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\YuGothB.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
)


def _find_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates = _FONT_CANDIDATES_BOLD if bold else _FONT_CANDIDATES_REGULAR
    for path in candidates:
        if os.path.isfile(path):
            try:
                return ImageFont.truetype(path, size=size)
            except OSError:
                continue
    return ImageFont.load_default()


def _mix_color(c1: tuple[int, int, int], c2: tuple[int, int, int], ratio: float) -> tuple[int, int, int]:
    return tuple(int(round(a * (1.0 - ratio) + b * ratio)) for a, b in zip(c1, c2))


def _darken_color(c: tuple[int, int, int], factor: float) -> tuple[int, int, int]:
    return tuple(max(0, min(255, int(round(v * factor)))) for v in c)


def _contrast_fg(bg: tuple[int, int, int]) -> tuple[int, int, int]:
    r, g, b = bg[:3]
    lum = 0.299 * r + 0.587 * g + 0.114 * b
    return (38, 42, 54) if lum > 185 else (255, 255, 255)


def _text_optical_center_y(draw: ImageDraw.ImageDraw, text: str, font) -> float:
    bb = draw.textbbox((0, 0), text, font=font)
    bbox_mid = (bb[1] + bb[3]) / 2.0
    if text and all(ord(ch) < 128 for ch in text):
        bb_cap = draw.textbbox((0, 0), "H", font=font)
        if bb[3] > bb_cap[3]:
            cap_mid = (bb_cap[1] + bb_cap[3]) / 2.0
            return cap_mid + 0.5 * (bbox_mid - cap_mid)
    return bbox_mid


def _draw_text_aligned(
    draw: ImageDraw.ImageDraw,
    x: float,
    cy: float,
    text: str,
    font,
    fill: tuple[int, ...],
    h_align: str = "left",
) -> None:
    bb = draw.textbbox((0, 0), text, font=font)
    tw = bb[2] - bb[0]
    if h_align == "center":
        tx = round(x - tw / 2.0 - bb[0])
    elif h_align == "right":
        tx = round(x - tw - bb[0])
    else:
        tx = round(x - bb[0])
    ty = round(cy - _text_optical_center_y(draw, text, font))
    draw.text((tx, ty), text, font=font, fill=fill)


def _fit_font(
    draw: ImageDraw.ImageDraw,
    text: str,
    max_width: int,
    start_size: int,
    min_size: int = 18,
    bold: bool = True,
) -> tuple[ImageFont.FreeTypeFont | ImageFont.ImageFont, str]:
    for size in range(start_size, min_size - 1, -1):
        font = _find_font(size, bold=bold)
        bb = draw.textbbox((0, 0), text, font=font)
        if bb[2] - bb[0] <= max_width:
            return font, text
    font = _find_font(min_size, bold=bold)
    trimmed = text
    while trimmed:
        trial = trimmed + "…"
        bb = draw.textbbox((0, 0), trial, font=font)
        if bb[2] - bb[0] <= max_width:
            return font, trial
        trimmed = trimmed[:-1]
    return font, "…"


def _round_mask(size: tuple[int, int], radius: int) -> Image.Image:
    w, h = size
    mask = Image.new("L", (w, h), 0)
    draw = ImageDraw.Draw(mask)
    draw.rounded_rectangle((0, 0, w - 1, h - 1), radius=radius, fill=255)
    return mask


def _draw_shadow_card(
    canvas: Image.Image,
    box: tuple[int, int, int, int],
    radius: int = 18,
    fill=(255, 255, 255),
    outline=None,
    outline_width: int = 1,
) -> None:
    x0, y0, x1, y1 = box
    shadow = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.rounded_rectangle((x0, y0 + 3, x1, y1 + 5), radius=radius, fill=(140, 152, 184, 34))
    canvas.alpha_composite(shadow)
    draw = ImageDraw.Draw(canvas)
    draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=outline_width)


def _draw_pill(
    draw: ImageDraw.ImageDraw,
    x: float,
    cy: float,
    text: str,
    font,
    bg: tuple[int, int, int],
    fg: tuple[int, int, int] | None = None,
    pad_x: int = 12,
    height: int = 28,
    radius: int = 10,
    outline: tuple[int, int, int] | None = None,
    outline_width: int = 0,
    min_width: int = 0,
) -> tuple[int, int]:
    bb = draw.textbbox((0, 0), text, font=font)
    tw = bb[2] - bb[0]
    w = max(min_width, int(tw + pad_x * 2))
    x0 = round(x)
    y0 = round(cy - height / 2.0)
    y1 = y0 + height
    draw.rounded_rectangle(
        (x0, y0, x0 + w, y1),
        radius=radius,
        fill=bg,
        outline=outline,
        width=outline_width,
    )
    if fg is None:
        fg = _contrast_fg(bg)
    _draw_text_aligned(draw, x0 + w / 2.0, (y0 + y1) / 2.0, text, font, fg, h_align="center")
    return w, height


def _draw_attr_badge(
    canvas: Image.Image,
    rx: int,
    cy: float,
    width: int,
    height: int,
    attr_label: str,
    attr_color: tuple[int, int, int],
    icon_path: Path | None,
    font,
) -> None:
    y0 = round(cy - height / 2.0)
    y1 = y0 + height
    radius = 12
    draw = ImageDraw.Draw(canvas)

    if icon_path and icon_path.is_file():
        fill = _mix_color(attr_color, (255, 255, 255), 0.88)
        outline = _mix_color(attr_color, (255, 255, 255), 0.35)
        draw.rounded_rectangle((rx, y0, rx + width, y1), radius=radius, fill=fill, outline=outline, width=2)
        with Image.open(icon_path) as raw_icon:
            icon = raw_icon.convert("RGBA").resize((22, 22), Image.Resampling.LANCZOS)
        bb = draw.textbbox((0, 0), attr_label, font=font)
        tw = bb[2] - bb[0]
        gap = 7
        group_w = 22 + gap + tw
        gx = round(rx + (width - group_w) / 2.0)
        canvas.alpha_composite(icon, (gx, round((y0 + y1) / 2.0 - 11)))
        draw = ImageDraw.Draw(canvas)
        _draw_text_aligned(
            draw,
            gx + 22 + gap,
            (y0 + y1) / 2.0,
            attr_label,
            font,
            _darken_color(attr_color, 0.78),
            h_align="left",
        )
    else:
        draw.rounded_rectangle((rx, y0, rx + width, y1), radius=radius, fill=attr_color)
        _draw_text_aligned(
            draw,
            rx + width / 2.0,
            (y0 + y1) / 2.0,
            attr_label,
            font,
            (255, 255, 255),
            h_align="center",
        )


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> list[str]:
    lines: list[str] = []
    for raw_para in (text or "").splitlines():
        if not raw_para.strip():
            continue
        cur = ""
        for ch in raw_para:
            trial = cur + ch
            bb = draw.textbbox((0, 0), trial, font=font)
            if bb[2] - bb[0] > max_width and cur:
                lines.append(cur)
                cur = ch
            else:
                cur = trial
        if cur:
            lines.append(cur)
    return lines or ["（暂无描述）"]


def _load_artwork(path: str | Path | None, size: tuple[int, int], label: str, accent: tuple[int, int, int]) -> Image.Image:
    w, h = size
    if path and Path(path).is_file():
        with Image.open(path) as im:
            rgb = im.convert("RGBA")
            sw, sh = rgb.size
            scale = max(w / sw, h / sh)
            nw, nh = max(w, int(round(sw * scale))), max(h, int(round(sh * scale)))
            resized = rgb.resize((nw, nh), Image.Resampling.LANCZOS)
            left = (nw - w) // 2
            top = (nh - h) // 2
            cropped = resized.crop((left, top, left + w, top + h))
    else:
        cropped = Image.new("RGBA", (w, h), (236, 241, 250, 255))
        d = ImageDraw.Draw(cropped)
        r, g, b = accent
        d.rectangle((0, h - 10, w, h), fill=(r, g, b, 190))
        f = _find_font(24, bold=True)
        txt = f"{label} 卡面预览"
        _draw_text_aligned(d, w / 2.0, h / 2.0, txt, f, (118, 130, 152, 255), h_align="center")

    rounded = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    rounded.paste(cropped, (0, 0), _round_mask((w, h), 14))
    return rounded


def _find_avatar(character_id: int | None, avatar_dir: Path | None) -> Path | None:
    if not character_id:
        return None
    root = avatar_dir or DEFAULT_AVATAR_DIR
    if not root.is_dir():
        return None
    prefix = f"{int(character_id):02d}_"
    for p in sorted(root.iterdir()):
        if p.is_file() and p.name.startswith(prefix) and p.suffix.lower() in {".png", ".webp", ".jpg"}:
            return p
    return None


def _load_avatar_centered(path: Path, box_size: int) -> Image.Image:
    with Image.open(path) as raw:
        im = raw.convert("RGBA")
    alpha = im.getchannel("A")
    mask = alpha.point(lambda a: 255 if a > 15 else 0)
    bbox = mask.getbbox()
    cropped = im.crop(bbox) if bbox else im
    cw, ch = cropped.size
    if cw <= 0 or ch <= 0:
        return Image.new("RGBA", (box_size, box_size), (0, 0, 0, 0))
    scale = min(box_size / cw, box_size / ch)
    nw = max(1, int(round(cw * scale)))
    nh = max(1, int(round(ch * scale)))
    resized = cropped.resize((nw, nh), Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", (box_size, box_size), (0, 0, 0, 0))
    ox = (box_size - nw) // 2
    oy = (box_size - nh) // 2
    canvas.alpha_composite(resized, (ox, oy))
    return canvas


def _find_attr_icon(attr_raw: str, attr_dir: Path | None) -> Path | None:
    target = (attr_raw or "").strip().lower()
    if not target:
        return None
    root = attr_dir or DEFAULT_ATTR_DIR
    if not root.is_dir():
        return None
    for p in sorted(root.iterdir()):
        if p.is_file() and p.stem.lower() == target and p.suffix.lower() in {".png", ".webp", ".jpg"}:
            return p
    return None


def _format_release(release_at: Any) -> str:
    if not release_at:
        return ""
    try:
        ts = float(release_at)
        if ts > 1e11:
            ts /= 1000.0
        dt = datetime.datetime.fromtimestamp(ts, tz=datetime.timezone(datetime.timedelta(hours=9)))
        return f"实装 {dt:%Y-%m-%d}"
    except (ValueError, TypeError, OSError):
        return ""


def render_card_image(
    card_info: dict[str, Any],
    normal_img_path: str | Path | None = None,
    trained_img_path: str | Path | None = None,
    avatar_dir: str | Path | None = None,
    out_path: str | Path | None = None,
    attr_dir: str | Path | None = None,
) -> Path | bytes:
    """Render an Allegro-bot (pjsek-tracker) PJSK card showcase PNG using pure Pillow."""
    W = 1200
    M = 28
    PAD = 24
    INNER_W = W - M * 2

    cid = card_info.get("characterId")
    unit_name, unit_color = UNIT_META.get(int(cid), ("PJSK", (86, 132, 224))) if cid else ("PJSK", (86, 132, 224))
    f_sub = _find_font(19, bold=False)
    f_badge = _find_font(17, bold=True)
    f_caption = _find_font(20, bold=False)
    f_sk_desc = _find_font(21, bold=False)
    f_foot = _find_font(15, bold=False)

    rarity_txt = str(card_info.get("rarity") or "4★").strip()
    if rarity_txt.endswith("★") and rarity_txt[:-1].isdigit():
        star_pill = " ".join("★" * int(rarity_txt[:-1]))
        star_bg = (242, 148, 28)
        f_rarity = _find_font(28, bold=True)
    elif rarity_txt == "生日":
        star_pill = "BDAY"
        star_bg = (238, 108, 162)
        f_rarity = _find_font(19, bold=True)
    else:
        star_pill = rarity_txt
        star_bg = (120, 136, 160)
        f_rarity = f_badge

    attr_raw = str(card_info.get("attr") or "").strip().lower()
    attr_label, attr_bg = ATTR_META.get(attr_raw, ("", (90, 128, 210)))
    attr_icon_path = _find_attr_icon(attr_raw, Path(attr_dir) if attr_dir is not None else None) if attr_label else None

    header_h = 106
    has_trained = bool(trained_img_path) or (
        "1★" not in rarity_txt and "2★" not in rarity_txt and "生日" not in rarity_txt
    )
    art_gap = 20
    if has_trained:
        art_w = (INNER_W - PAD * 2 - art_gap) // 2
        art_h = int(round(art_w * 9 / 16))
    else:
        art_w = min(720, INNER_W - PAD * 2)
        art_h = int(round(art_w * 9 / 16))
    caption_strip_h = 50
    art_card_h = PAD + art_h + caption_strip_h

    skills: list[tuple[str, str, str]] = []
    if card_info.get("trainingSkillName"):
        skills.append(("特训前", str(card_info.get("skillName") or "（未命名技能）"), str(card_info.get("desc") or "（技能描述暂缺）")))
        skills.append(("特训后", str(card_info.get("trainingSkillName") or "（未命名技能）"), str(card_info.get("trainingDesc") or "（开花后描述暂缺）")))
    else:
        skills.append(("技能", str(card_info.get("skillName") or "（未命名技能）"), str(card_info.get("desc") or "（技能描述暂缺）")))

    SKILL_HEADER_H = 30
    SKILL_HEADER_GAP = 10
    SKILL_LINE_H = 32
    SKILL_BLOCK_GAP = 28
    FOOTER_H = 40

    dummy_img = Image.new("RGBA", (10, 10))
    dummy_draw = ImageDraw.Draw(dummy_img)
    skill_blocks: list[tuple[str, str, list[str]]] = []
    skill_content_h = PAD
    for idx, (tag, sname, sdesc) in enumerate(skills):
        wrapped = _wrap_text(dummy_draw, sdesc, f_sk_desc, INNER_W - PAD * 2 - 8)
        skill_blocks.append((tag, sname, wrapped))
        if idx > 0:
            skill_content_h += SKILL_BLOCK_GAP
        skill_content_h += SKILL_HEADER_H + SKILL_HEADER_GAP + len(wrapped) * SKILL_LINE_H
    skill_card_h = max(120, skill_content_h + PAD)

    hx0, hy0, hx1, hy1 = M, M, W - M, M + header_h
    ay0 = hy1 + 16
    ay1 = ay0 + art_card_h
    sy0 = ay1 + 16
    sy1 = sy0 + skill_card_h
    H = sy1 + FOOTER_H

    canvas = Image.new("RGBA", (W, H), (242, 245, 252, 255))

    _draw_shadow_card(canvas, (hx0, hy0, hx1, hy1), radius=18, fill=(255, 255, 255), outline=unit_color, outline_width=3)
    draw = ImageDraw.Draw(canvas)
    header_cy = hy0 + header_h / 2.0

    av_path = _find_avatar(cid, Path(avatar_dir) if avatar_dir is not None else None)
    text_x = hx0 + 22
    if av_path:
        av_box = 70
        av_centered = _load_avatar_centered(av_path, av_box)
        canvas.alpha_composite(av_centered, (hx0 + 18, round(header_cy - av_box / 2.0)))
        draw = ImageDraw.Draw(canvas)
        text_x = hx0 + 104

    rw = 162
    rx = hx1 - 18 - rw
    badge_h = 34
    badge_r = 12

    if attr_label:
        top_cy = hy0 + 32
        bot_cy = hy0 + 74
        _draw_pill(draw, rx, top_cy, star_pill, f_rarity, star_bg, fg=(255, 255, 255), height=badge_h, radius=badge_r, min_width=rw)
        _draw_attr_badge(canvas, rx, bot_cy, rw, badge_h, attr_label, attr_bg, attr_icon_path, f_badge)
        draw = ImageDraw.Draw(canvas)
    else:
        _draw_pill(draw, rx, header_cy, star_pill, f_rarity, star_bg, fg=(255, 255, 255), height=badge_h, radius=badge_r, min_width=rw)

    max_text_w = rx - 18 - text_x
    card_title = str(card_info.get("cardName") or card_info.get("character") or "未命名卡牌")
    f_title, fitted_title = _fit_font(draw, card_title, max_text_w, start_size=30, min_size=22, bold=True)
    _draw_text_aligned(draw, text_x, hy0 + 33, fitted_title, f_title, (26, 31, 44), h_align="left")

    sub_x = text_x
    sub_cy = hy0 + 74
    pw, _ = _draw_pill(
        draw,
        sub_x,
        sub_cy,
        unit_name,
        f_badge,
        unit_color,
        fg=_contrast_fg(unit_color),
        pad_x=12,
        height=28,
        radius=10,
    )
    sub_x += pw + 12

    meta_parts = []
    if card_info.get("cardId") is not None:
        meta_parts.append(f"#{card_info['cardId']}")
    if card_info.get("character"):
        meta_parts.append(str(card_info["character"]))
    rel = _format_release(card_info.get("releaseAt"))
    if rel:
        meta_parts.append(rel)
    if meta_parts:
        _draw_text_aligned(draw, sub_x, sub_cy, " · ".join(meta_parts), f_sub, (102, 114, 134), h_align="left")

    _draw_shadow_card(canvas, (M, ay0, W - M, ay1), radius=18, fill=(255, 255, 255))

    cap_cy = ay0 + PAD + art_h + caption_strip_h / 2.0
    if has_trained:
        art1 = _load_artwork(normal_img_path, (art_w, art_h), "特训前", unit_color)
        art2 = _load_artwork(trained_img_path, (art_w, art_h), "特训后", unit_color)
        ax1 = M + PAD
        ax2 = ax1 + art_w + art_gap
        canvas.alpha_composite(art1, (ax1, ay0 + PAD))
        canvas.alpha_composite(art2, (ax2, ay0 + PAD))
        draw = ImageDraw.Draw(canvas)
        for cx, cap in ((ax1 + art_w / 2.0, "特训前"), (ax2 + art_w / 2.0, "特训后")):
            _draw_text_aligned(draw, cx, cap_cy, cap, f_caption, (76, 86, 106), h_align="center")
    else:
        art1 = _load_artwork(normal_img_path, (art_w, art_h), rarity_txt or "卡面", unit_color)
        ax = (W - art_w) // 2
        canvas.alpha_composite(art1, (ax, ay0 + PAD))
        draw = ImageDraw.Draw(canvas)
        cap = "生日纪念" if rarity_txt == "生日" else "卡面"
        _draw_text_aligned(draw, W / 2.0, cap_cy, cap, f_caption, (76, 86, 106), h_align="center")

    _draw_shadow_card(canvas, (M, sy0, W - M, sy1), radius=18, fill=(255, 255, 255))
    draw = ImageDraw.Draw(canvas)

    cur_y = sy0 + PAD
    for idx, (tag, sname, wrapped) in enumerate(skill_blocks):
        if idx > 0:
            div_y = cur_y + SKILL_BLOCK_GAP // 2
            draw.line((M + PAD, div_y, W - M - PAD, div_y), fill=(234, 238, 246), width=1)
            cur_y += SKILL_BLOCK_GAP

        row_cy = cur_y + SKILL_HEADER_H / 2.0
        px = M + PAD
        pw1, _ = _draw_pill(draw, px, row_cy, "技能", f_badge, (236, 72, 128), fg=(255, 255, 255), pad_x=11, height=28, radius=9)
        px += pw1 + 8
        if tag != "技能":
            tag_bg = (124, 98, 224) if tag == "特训后" else (72, 152, 232)
            pw2, _ = _draw_pill(draw, px, row_cy, tag, f_badge, tag_bg, fg=(255, 255, 255), pad_x=11, height=28, radius=9)
            px += pw2 + 12
        else:
            px += 4

        max_sname_w = (W - M - PAD) - px
        f_sk_name, fitted_sname = _fit_font(draw, sname, max_sname_w, start_size=24, min_size=18, bold=True)
        _draw_text_aligned(draw, px, row_cy, fitted_sname, f_sk_name, (26, 31, 44), h_align="left")

        cur_y += SKILL_HEADER_H + SKILL_HEADER_GAP
        for ln in wrapped:
            _draw_text_aligned(draw, M + PAD + 2, cur_y + SKILL_LINE_H / 2.0, ln, f_sk_desc, (64, 74, 94), h_align="left")
            cur_y += SKILL_LINE_H

    credit = "Generated by Allegro-bot (pjsek-tracker) · Layout inspired by lunabot"
    _draw_text_aligned(draw, W - M, sy1 + FOOTER_H / 2.0, credit, f_foot, (138, 148, 170), h_align="right")

    if out_path is not None:
        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        canvas.convert("RGB").save(out, format="PNG")
        return out
    buf = io.BytesIO()
    canvas.convert("RGB").save(buf, format="PNG")
    return buf.getvalue()

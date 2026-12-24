# -*- coding: utf-8 -*-
"""Allegro-bot (pjsek-tracker) pure-Pillow PJSK card showcase renderer."""
from __future__ import annotations

from collections import OrderedDict
from threading import Lock
import datetime
import io
import os
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

BASE_DIR = Path(__file__).resolve().parent.parent
DEFAULT_AVATAR_DIR = BASE_DIR / "assets" / "avatars"
DEFAULT_ATTR_DIR = BASE_DIR / "assets" / "attributes"

_UNIT_GROUPS = (
    (range(1, 5), ("Leo/need", (51, 170, 238))),
    (range(5, 9), ("MMJ", (136, 221, 68))),
    (range(9, 13), ("VBS", (238, 17, 102))),
    (range(13, 17), ("WxS", (255, 153, 0))),
    (range(17, 21), ("25时", (136, 68, 153))),
)
_VS_COLORS = {
    21: (51, 204, 187), 22: (255, 204, 17), 23: (255, 238, 17),
    24: (255, 187, 204), 25: (221, 68, 68), 26: (51, 102, 204),
}
UNIT_META = {
    **{cid: meta for ids, meta in _UNIT_GROUPS for cid in ids},
    **{cid: ("VS", rgb) for cid, rgb in _VS_COLORS.items()},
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
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
)
_FONT_CANDIDATES_BOLD = (
    r"C:\Windows\Fonts\msyhbd.ttc",
    r"C:\Windows\Fonts\msyh.ttc",
    r"C:\Windows\Fonts\YuGothB.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
)

_FONT_PATH_CACHE: dict[bool, str | None] = {}


class _RenderCache:
    """Thread-safe LRU. Replace stale file versions in the same logical slot."""

    def __init__(self, limit, mib=0, versioned=False):
        self.limit = limit
        self.budget = mib * 1024 * 1024
        self.versioned = versioned
        self._lock = Lock()
        self._items = OrderedDict()
        self.bytes = self.hits = self.misses = self.evictions = 0

    def _slot(self, key):
        # File keys contain path, mtime, optional size, optional avatar width.
        return (key[0], *key[3:]) if self.versioned else key

    def get(self, key):
        slot = self._slot(key)
        with self._lock:
            item = self._items.get(slot)
            if item is None or item[0] != key:
                self.misses += 1
                return None
            self.hits += 1
            self._items.move_to_end(slot)
            return item[1]

    def __setitem__(self, key, value):
        cost = value.width * value.height * (1 if value.mode == "L" else 4) if self.budget else 0
        slot = self._slot(key)
        with self._lock:
            old = self._items.pop(slot, None)
            if old is not None:
                self.bytes -= old[2]
            if cost > self.budget:
                return
            self._items[slot] = (key, value, cost)
            self.bytes += cost
            while len(self._items) > self.limit or self.bytes > self.budget:
                _, (_, _, removed) = self._items.popitem(last=False)
                self.bytes -= removed
                self.evictions += 1

    def __len__(self):
        with self._lock:
            return len(self._items)

    def values(self):
        with self._lock:
            return [item[1] for item in self._items.values()]

    def clear(self):
        with self._lock:
            self._items.clear()
            self.bytes = self.hits = self.misses = self.evictions = 0


# Partition the 64 MiB pixel budget so that large shadows cannot evict avatars.
_FONT_CACHE = _RenderCache(64)
_MASK_CACHE = _RenderCache(128, 16)
_SHADOW_CACHE = _RenderCache(64, 24)
_DIR_CACHE = _RenderCache(32, versioned=True)
_AVATAR_CACHE = _RenderCache(128, 20, versioned=True)
_ATTR_ICON_CACHE = _RenderCache(64, 4, versioned=True)


_DUMMY_DRAW = ImageDraw.Draw(Image.new("RGBA", (1, 1)))


def _find_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    key = (bool(bold), int(size))
    cached = _FONT_CACHE.get(key)
    if cached is not None:
        return cached
    if bold not in _FONT_PATH_CACHE:
        cands = _FONT_CANDIDATES_BOLD if bold else _FONT_CANDIDATES_REGULAR
        _FONT_PATH_CACHE[bold] = next((p for p in cands if os.path.isfile(p)), None)
    path = _FONT_PATH_CACHE[bold]
    if path:
        try:
            font = ImageFont.truetype(path, size=size)
            _FONT_CACHE[key] = font
            return font
        except OSError:
            pass
    font = ImageFont.load_default()
    _FONT_CACHE[key] = font
    return font


def _mix_color(c1: tuple[int, int, int], c2: tuple[int, int, int], ratio: float) -> tuple[int, int, int]:
    return tuple(int(round(a * (1.0 - ratio) + b * ratio)) for a, b in zip(c1, c2))


def _darken_color(c: tuple[int, int, int], factor: float) -> tuple[int, int, int]:
    return tuple(max(0, min(255, int(round(v * factor)))) for v in c)


def _contrast_fg(bg: tuple[int, int, int]) -> tuple[int, int, int]:
    r, g, b = bg[:3]
    return (38, 42, 54) if (0.299 * r + 0.587 * g + 0.114 * b) > 185 else (255, 255, 255)


def _text_width(draw: ImageDraw.ImageDraw, text: str, font) -> float:
    gl = getattr(font, "getlength", None)
    if gl is not None:
        return float(gl(text))
    bb = draw.textbbox((0, 0), text, font=font)
    return float(bb[2] - bb[0])


def _text_optical_center_y(draw: ImageDraw.ImageDraw, text: str, font) -> float:
    bb = draw.textbbox((0, 0), text, font=font)
    bbox_mid = (bb[1] + bb[3]) / 2.0
    if text and text.isascii():
        bb_cap = draw.textbbox((0, 0), "H", font=font)
        if bb[3] > bb_cap[3]:
            cap_mid = (bb_cap[1] + bb_cap[3]) / 2.0
            return cap_mid + 0.5 * (bbox_mid - cap_mid)
    return bbox_mid


def _draw_text_aligned(
    draw: ImageDraw.ImageDraw, x: float, cy: float, text: str, font,
    fill: tuple[int, ...], h_align: str = "left",
) -> None:
    bb = draw.textbbox((0, 0), text, font=font)
    tw = bb[2] - bb[0]
    tx = round(x - tw / 2.0 - bb[0]) if h_align == "center" else (round(x - tw - bb[0]) if h_align == "right" else round(x - bb[0]))
    draw.text((tx, round(cy - _text_optical_center_y(draw, text, font))), text, font=font, fill=fill)


def _bisect_max(lo: int, hi: int, pred) -> int | None:
    best = None
    while lo <= hi:
        mid = (lo + hi) // 2
        if pred(mid):
            best, lo = mid, mid + 1
        else:
            hi = mid - 1
    return best


def _fit_font(
    draw: ImageDraw.ImageDraw, text: str, max_width: int,
    start_size: int, min_size: int = 18, bold: bool = True,
) -> tuple[ImageFont.FreeTypeFont | ImageFont.ImageFont, str]:
    size = _bisect_max(min_size, start_size, lambda sz: _text_width(draw, text, _find_font(sz, bold=bold)) <= max_width)
    if size is not None:
        return _find_font(size, bold=bold), text
    font = _find_font(min_size, bold=bold)
    keep = _bisect_max(0, len(text), lambda m: _text_width(draw, text[:m] + "…", font) <= max_width) or 0
    return font, (text[:keep] + "…") if keep else "…"


def _round_mask(size: tuple[int, int], radius: int) -> Image.Image:
    key = (size[0], size[1], radius)
    cached = _MASK_CACHE.get(key)
    if cached is not None:
        return cached
    mask = Image.new("L", size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size[0] - 1, size[1] - 1), radius=radius, fill=255)
    _MASK_CACHE[key] = mask
    return mask


def _draw_shadow_card(
    canvas: Image.Image, box: tuple[int, int, int, int], radius: int = 18,
    fill=(255, 255, 255), outline=None, outline_width: int = 1,
) -> None:
    x0, y0, x1, y1 = box
    w, h = x1 - x0, y1 - y0
    skey = (w, h, radius)
    shadow = _SHADOW_CACHE.get(skey)
    if shadow is None:
        shadow = Image.new("RGBA", (w + 1, h + 6), (0, 0, 0, 0))
        ImageDraw.Draw(shadow).rounded_rectangle((0, 3, w, h + 5), radius=radius, fill=(140, 152, 184, 34))
        _SHADOW_CACHE[skey] = shadow
    canvas.alpha_composite(shadow, (x0, y0))
    ImageDraw.Draw(canvas).rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=outline_width)


def _draw_pill(
    draw: ImageDraw.ImageDraw, x: float, cy: float, text: str, font,
    bg: tuple[int, int, int], fg: tuple[int, int, int] | None = None,
    pad_x: int = 12, height: int = 28, radius: int = 10, min_width: int = 0,
) -> tuple[int, int]:
    w = max(min_width, int(_text_width(draw, text, font) + pad_x * 2))
    x0, y0 = round(x), round(cy - height / 2.0)
    draw.rounded_rectangle((x0, y0, x0 + w, y0 + height), radius=radius, fill=bg)
    _draw_text_aligned(draw, x0 + w / 2.0, y0 + height / 2.0, text, font,
                       fg if fg is not None else _contrast_fg(bg), h_align="center")
    return w, height


def _draw_attr_badge(
    canvas: Image.Image, rx: int, cy: float, width: int, height: int,
    attr_label: str, attr_color: tuple[int, int, int], icon_path: Path | None, font,
) -> None:
    y0, y1 = round(cy - height / 2.0), round(cy - height / 2.0) + height
    draw = ImageDraw.Draw(canvas)
    if icon_path and icon_path.is_file():
        st = icon_path.stat()
        ikey = (str(icon_path), st.st_mtime_ns, st.st_size)
        icon = _ATTR_ICON_CACHE.get(ikey)
        if icon is None:
            with Image.open(icon_path) as raw_icon:
                icon = raw_icon.convert("RGBA").resize((22, 22), Image.Resampling.LANCZOS)
            _ATTR_ICON_CACHE[ikey] = icon
        fill = _mix_color(attr_color, (255, 255, 255), 0.88)
        outline = _mix_color(attr_color, (255, 255, 255), 0.35)
        draw.rounded_rectangle((rx, y0, rx + width, y1), radius=12, fill=fill, outline=outline, width=2)
        gx = round(rx + (width - (29 + _text_width(draw, attr_label, font))) / 2.0)
        canvas.alpha_composite(icon, (gx, round((y0 + y1) / 2.0 - 11)))
        _draw_text_aligned(ImageDraw.Draw(canvas), gx + 29, (y0 + y1) / 2.0,
                           attr_label, font, _darken_color(attr_color, 0.78), h_align="left")
    else:
        draw.rounded_rectangle((rx, y0, rx + width, y1), radius=12, fill=attr_color)
        _draw_text_aligned(draw, rx + width / 2.0, (y0 + y1) / 2.0, attr_label, font, (255, 255, 255), h_align="center")


def _wrap_text(draw: ImageDraw.ImageDraw, text: str, font, max_width: int) -> list[str]:
    lines: list[str] = []
    for raw_para in (text or "").splitlines():
        if not raw_para.strip():
            continue
        idx, n = 0, len(raw_para)
        while idx < n:
            if _text_width(draw, raw_para[idx:], font) <= max_width:
                lines.append(raw_para[idx:])
                break
            fit = _bisect_max(1, n - idx, lambda m: _text_width(draw, raw_para[idx:idx + m], font) <= max_width) or 1
            lines.append(raw_para[idx:idx + fit])
            idx += fit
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
            cropped = resized.crop(((nw - w) // 2, (nh - h) // 2, (nw - w) // 2 + w, (nh - h) // 2 + h))
    else:
        cropped = Image.new("RGBA", (w, h), (236, 241, 250, 255))
        d = ImageDraw.Draw(cropped)
        d.rectangle((0, h - 10, w, h), fill=(*accent, 190))
        _draw_text_aligned(d, w / 2.0, h / 2.0, f"{label} 卡面预览", _find_font(24, bold=True), (118, 130, 152, 255), h_align="center")
    rounded = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    rounded.paste(cropped, (0, 0), _round_mask((w, h), 14))
    return rounded


def _list_image_files(root: Path) -> list[Path]:
    if not root.is_dir():
        return []
    key = (str(root), root.stat().st_mtime_ns)
    cached = _DIR_CACHE.get(key)
    if cached is None:
        cached = [p for p in sorted(root.iterdir()) if p.is_file() and p.suffix.lower() in {".png", ".webp", ".jpg"}]
        _DIR_CACHE[key] = cached
    return cached


def _find_avatar(character_id: int | None, avatar_dir: Path | None) -> Path | None:
    if not character_id:
        return None
    prefix = f"{int(character_id):02d}_"
    return next((p for p in _list_image_files(avatar_dir or DEFAULT_AVATAR_DIR) if p.name.startswith(prefix)), None)


def _find_attr_icon(attr_raw: str, attr_dir: Path | None) -> Path | None:
    target = (attr_raw or "").strip().lower()
    return next((p for p in _list_image_files(attr_dir or DEFAULT_ATTR_DIR) if p.stem.lower() == target), None) if target else None


def _load_avatar_centered(path: Path, box_size: int) -> Image.Image:
    st = path.stat()
    key = (str(path), st.st_mtime_ns, st.st_size, box_size)
    cached = _AVATAR_CACHE.get(key)
    if cached is not None:
        return cached
    with Image.open(path) as raw:
        im = raw.convert("RGBA")
    bbox = im.getchannel("A").point(lambda a: 255 if a > 15 else 0).getbbox()
    cropped = im.crop(bbox) if bbox else im
    cw, ch = cropped.size
    if cw <= 0 or ch <= 0:
        return Image.new("RGBA", (box_size, box_size), (0, 0, 0, 0))
    scale = min(box_size / cw, box_size / ch)
    nw, nh = max(1, int(round(cw * scale))), max(1, int(round(ch * scale)))
    resized = cropped.resize((nw, nh), Image.Resampling.LANCZOS)
    canvas = Image.new("RGBA", (box_size, box_size), (0, 0, 0, 0))
    canvas.alpha_composite(resized, ((box_size - nw) // 2, (box_size - nh) // 2))
    _AVATAR_CACHE[key] = canvas
    return canvas


def _format_release(release_at: Any) -> str:
    if not release_at:
        return ""
    try:
        ts = float(release_at)
        dt = datetime.datetime.fromtimestamp(ts / 1000.0 if ts > 1e11 else ts,
                                             tz=datetime.timezone(datetime.timedelta(hours=9)))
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
    W, M, PAD = 1200, 28, 24
    INNER_W = W - M * 2

    cid = card_info.get("characterId")
    unit_name, unit_color = UNIT_META.get(int(cid), ("PJSK", (86, 132, 224))) if cid else ("PJSK", (86, 132, 224))
    f_sub, f_badge, f_caption = _find_font(19), _find_font(17, bold=True), _find_font(20)
    f_sk_desc, f_foot = _find_font(21), _find_font(15)

    rarity_txt = str(card_info.get("rarity") or "4★").strip()
    if rarity_txt.endswith("★") and rarity_txt[:-1].isdigit():
        star_pill, star_bg, f_rarity = " ".join("★" * int(rarity_txt[:-1])), (242, 148, 28), _find_font(28, bold=True)
    elif rarity_txt == "生日":
        star_pill, star_bg, f_rarity = "BDAY", (238, 108, 162), _find_font(19, bold=True)
    else:
        star_pill, star_bg, f_rarity = rarity_txt, (120, 136, 160), f_badge

    attr_raw = str(card_info.get("attr") or "").strip().lower()
    attr_label, attr_bg = ATTR_META.get(attr_raw, ("", (90, 128, 210)))
    attr_icon_path = _find_attr_icon(attr_raw, Path(attr_dir) if attr_dir is not None else None) if attr_label else None

    header_h, art_gap, caption_strip_h = 106, 20, 50
    has_trained = bool(trained_img_path) or ("1★" not in rarity_txt and "2★" not in rarity_txt and "生日" not in rarity_txt)
    art_w = (INNER_W - PAD * 2 - art_gap) // 2 if has_trained else min(720, INNER_W - PAD * 2)
    art_h = int(round(art_w * 9 / 16))
    art_card_h = PAD + art_h + caption_strip_h

    skills: list[tuple[str, str, str]] = []
    if card_info.get("trainingSkillName"):
        skills.append(("特训前", str(card_info.get("skillName") or "（未命名技能）"), str(card_info.get("desc") or "（技能描述暂缺）")))
        skills.append(("特训后", str(card_info.get("trainingSkillName") or "（未命名技能）"), str(card_info.get("trainingDesc") or "（开花后描述暂缺）")))
    else:
        skills.append(("技能", str(card_info.get("skillName") or "（未命名技能）"), str(card_info.get("desc") or "（技能描述暂缺）")))

    SKILL_HEADER_H, SKILL_HEADER_GAP, SKILL_LINE_H, SKILL_BLOCK_GAP, FOOTER_H = 30, 10, 32, 28, 40
    skill_blocks, skill_content_h = [], PAD
    for idx, (tag, sname, sdesc) in enumerate(skills):
        wrapped = _wrap_text(_DUMMY_DRAW, sdesc, f_sk_desc, INNER_W - PAD * 2 - 8)
        skill_blocks.append((tag, sname, wrapped))
        skill_content_h += (SKILL_BLOCK_GAP if idx > 0 else 0) + SKILL_HEADER_H + SKILL_HEADER_GAP + len(wrapped) * SKILL_LINE_H
    skill_card_h = max(120, skill_content_h + PAD)

    hx0, hy0, hx1, hy1 = M, M, W - M, M + header_h
    ay0, sy0 = hy1 + 16, hy1 + 16 + art_card_h + 16
    ay1, sy1 = ay0 + art_card_h, hy1 + 16 + art_card_h + 16 + skill_card_h
    canvas = Image.new("RGBA", (W, sy1 + FOOTER_H), (242, 245, 252, 255))

    _draw_shadow_card(canvas, (hx0, hy0, hx1, hy1), radius=18, fill=(255, 255, 255), outline=unit_color, outline_width=3)
    header_cy = hy0 + header_h / 2.0
    av_path = _find_avatar(cid, Path(avatar_dir) if avatar_dir is not None else None)
    text_x = hx0 + 22
    if av_path:
        canvas.alpha_composite(_load_avatar_centered(av_path, 70), (hx0 + 18, round(header_cy - 35)))
        text_x = hx0 + 104

    draw = ImageDraw.Draw(canvas)
    rw, rx, badge_h = 162, hx1 - 18 - 162, 34
    _draw_pill(draw, rx, hy0 + 32 if attr_label else header_cy, star_pill, f_rarity, star_bg,
               fg=(255, 255, 255), height=badge_h, radius=12, min_width=rw)
    if attr_label:
        _draw_attr_badge(canvas, rx, hy0 + 74, rw, badge_h, attr_label, attr_bg, attr_icon_path, f_badge)
        draw = ImageDraw.Draw(canvas)

    card_title = str(card_info.get("cardName") or card_info.get("character") or "未命名卡牌")
    f_title, fitted_title = _fit_font(draw, card_title, rx - 18 - text_x, start_size=30, min_size=22, bold=True)
    _draw_text_aligned(draw, text_x, hy0 + 33, fitted_title, f_title, (26, 31, 44), h_align="left")

    pw, _ = _draw_pill(draw, text_x, hy0 + 74, unit_name, f_badge, unit_color, fg=_contrast_fg(unit_color), pad_x=12, height=28, radius=10)
    meta_parts = [p for p in (
        f"#{card_info['cardId']}" if card_info.get("cardId") is not None else "",
        str(card_info.get("character") or ""), _format_release(card_info.get("releaseAt")),
    ) if p]
    if meta_parts:
        _draw_text_aligned(draw, text_x + pw + 12, hy0 + 74, " · ".join(meta_parts), f_sub, (102, 114, 134), h_align="left")

    _draw_shadow_card(canvas, (M, ay0, W - M, ay1), radius=18, fill=(255, 255, 255))
    cap_cy = ay0 + PAD + art_h + caption_strip_h / 2.0
    art_specs = (
        ((M + PAD, normal_img_path, "特训前", "特训前"), (M + PAD + art_w + art_gap, trained_img_path, "特训后", "特训后"))
        if has_trained else (((W - art_w) // 2, normal_img_path, rarity_txt or "卡面", "生日纪念" if rarity_txt == "生日" else "卡面"),)
    )
    for ax, img_p, ph_lbl, cap_lbl in art_specs:
        canvas.alpha_composite(_load_artwork(img_p, (art_w, art_h), ph_lbl, unit_color), (ax, ay0 + PAD))
        _draw_text_aligned(ImageDraw.Draw(canvas), ax + art_w / 2.0, cap_cy, cap_lbl, f_caption, (76, 86, 106), h_align="center")

    _draw_shadow_card(canvas, (M, sy0, W - M, sy1), radius=18, fill=(255, 255, 255))
    draw = ImageDraw.Draw(canvas)
    cur_y = sy0 + PAD
    for idx, (tag, sname, wrapped) in enumerate(skill_blocks):
        if idx > 0:
            draw.line((M + PAD, cur_y + SKILL_BLOCK_GAP // 2, W - M - PAD, cur_y + SKILL_BLOCK_GAP // 2), fill=(234, 238, 246), width=1)
            cur_y += SKILL_BLOCK_GAP
        row_cy, px = cur_y + SKILL_HEADER_H / 2.0, M + PAD
        pw1, _ = _draw_pill(draw, px, row_cy, "技能", f_badge, (236, 72, 128), fg=(255, 255, 255), pad_x=11, height=28, radius=9)
        px += pw1 + 8
        if tag != "技能":
            pw2, _ = _draw_pill(draw, px, row_cy, tag, f_badge, (124, 98, 224) if tag == "特训后" else (72, 152, 232),
                                fg=(255, 255, 255), pad_x=11, height=28, radius=9)
            px += pw2 + 12
        else:
            px += 4
        f_sk_name, fitted_sname = _fit_font(draw, sname, (W - M - PAD) - px, start_size=24, min_size=18, bold=True)
        _draw_text_aligned(draw, px, row_cy, fitted_sname, f_sk_name, (26, 31, 44), h_align="left")
        cur_y += SKILL_HEADER_H + SKILL_HEADER_GAP
        for ln in wrapped:
            _draw_text_aligned(draw, M + PAD + 2, cur_y + SKILL_LINE_H / 2.0, ln, f_sk_desc, (64, 74, 94), h_align="left")
            cur_y += SKILL_LINE_H

    _draw_text_aligned(draw, W - M, sy1 + FOOTER_H / 2.0,
                       "Generated by Allegro-bot (pjsek-tracker) · Layout inspired by lunabot",
                       f_foot, (138, 148, 170), h_align="right")

    rgb = canvas.convert("RGB")
    if out_path is not None:
        out = Path(out_path)
        out.parent.mkdir(parents=True, exist_ok=True)
        rgb.save(out, format="PNG")
        return out
    buf = io.BytesIO()
    rgb.save(buf, format="PNG")
    return buf.getvalue()

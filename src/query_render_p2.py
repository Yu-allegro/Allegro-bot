# -*- coding: utf-8 -*-
"""Zero-browser pure-Pillow CN PJSK Phase 2 query card renderers (1080px).

Covers card box, honors, border forecast, challenge live,
power bonus, bonds, leader play count, and character rank missions.
Layout structure inspired by Team-Haruki/Haruki-Drawing-API (MIT).
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

if __package__:
    from . import card_render as _CR
    from . import query_render as _QR
else:
    import card_render as _CR
    import query_render as _QR

W = _QR.W
M = _QR.M
INNER_W = _QR.INNER_W
PAD = _QR.PAD
BG_COLOR = _QR.BG_COLOR
TEXT_DARK = _QR.TEXT_DARK
TEXT_BODY = _QR.TEXT_BODY
TEXT_MUTED = _QR.TEXT_MUTED
LINE_SOFT = _QR.LINE_SOFT
PANEL_TINT = _QR.PANEL_TINT

_HONOR_RARITY_STYLE = {
    "low": ("铜", (184, 128, 92)),
    "middle": ("银", (134, 152, 174)),
    "high": ("金", (226, 168, 38)),
    "highest": ("彩", (186, 86, 224)),
}


def _draw_desaturated_avatar(
    canvas: Image.Image,
    character_id: int | None,
    x: int,
    y: int,
    size: int,
    avatar_dir: Path | None,
    fallback_label: str = "",
    accent: tuple[int, int, int] = (150, 160, 176),
    owned: bool = True,
) -> None:
    if owned:
        _QR._draw_avatar_circle(canvas, character_id, x, y, size, avatar_dir,
                                fallback_label=fallback_label, accent=accent)
        return
    tmp = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    _QR._draw_avatar_circle(tmp, character_id, 0, 0, size, avatar_dir,
                            fallback_label=fallback_label, accent=(168, 176, 192))
    r, g, b, a = tmp.split()
    gray = tmp.convert("L")
    # Blend slightly toward soft light gray so unowned cards look cleanly muted
    muted = Image.eval(gray, lambda v: min(255, int(v * 0.65 + 78)))
    dim_alpha = Image.eval(a, lambda v: int(v * 0.58))
    desat = Image.merge("RGBA", (muted, muted, muted, dim_alpha))
    canvas.alpha_composite(desat, (x, y))


def _load_card_thumb(
    source: Any,
    size: int,
    owned: bool,
    allow_remote: bool = False,
    cache_dir: Path | None = None,
) -> Image.Image | None:
    if not source:
        return None
    raw_img: Image.Image | None = None
    if isinstance(source, (tuple, list)):
        if allow_remote:
            raw_img = _QR._fetch_remote_image(source, cache_dir=cache_dir)
    else:
        s = str(source)
        if s.startswith(("http://", "https://")):
            if allow_remote:
                raw_img = _QR._fetch_remote_image(s, cache_dir=cache_dir)
        else:
            p = Path(s)
            if p.is_file():
                try:
                    with Image.open(p) as im:
                        raw_img = im.convert("RGBA")
                except Exception:
                    raw_img = None
    if raw_img is None:
        return None
    sw, sh = raw_img.size
    scale = max(size / max(1, sw), size / max(1, sh))
    nw, nh = max(size, int(round(sw * scale))), max(size, int(round(sh * scale)))
    resized = raw_img.resize((nw, nh), Image.Resampling.LANCZOS)
    cropped = resized.crop(((nw - size) // 2, (nh - size) // 2, (nw - size) // 2 + size, (nh - size) // 2 + size))
    if not owned:
        _, _, _, a = cropped.split()
        gray = cropped.convert("L")
        muted = Image.eval(gray, lambda v: min(255, int(v * 0.70 + 62)))
        dim_a = Image.eval(a, lambda v: int(v * 0.85))
        cropped = Image.merge("RGBA", (muted, muted, muted, dim_a))
    rounded = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    rounded.paste(cropped, (0, 0), _CR._round_mask((size, size), 10))
    return rounded


def render_card_box(
    data: dict[str, Any],
    avatar_dir: str | Path | None = None,
    attr_dir: str | Path | None = None,
    out_path: str | Path | None = None,
    allow_remote: bool = False,
) -> bytes | Path:
    """Render 5-column card box grid with untrained/trained thumbnails and owned state."""
    del attr_dir
    av_dir = Path(avatar_dir) if avatar_dir is not None else None
    cache_dir = Path(data["thumb_cache_dir"]) if data.get("thumb_cache_dir") else None
    cards = list(data.get("cards") or [])[:40]
    if allow_remote:
        remote_sources: list[Any] = []
        for c in cards:
            if c.get("normal_thumb"):
                remote_sources.append(c["normal_thumb"])
            if c.get("trained_thumb") and (c.get("has_trained") or c.get("trained_thumb")):
                remote_sources.append(c["trained_thumb"])
        if remote_sources:
            _QR._prefetch_remote_images(remote_sources, cache_dir=cache_dir, max_workers=8)

    owned_cnt = int(data.get("owned_count") or 0)
    total_cnt = int(data.get("total_count") or len(cards))
    pct = (owned_cnt * 100.0 / total_cnt) if total_cnt > 0 else 0.0
    accent = (106, 114, 224)

    cols = 5
    rows = max(1, math.ceil(max(1, len(cards)) / cols))
    tile_h, gx, gy = 176, 12, 12
    thumb_sz = 78
    header_h = 112
    body_h = PAD * 2 + rows * tile_h + (rows - 1) * gy
    footer_h = 46
    y_hdr = M
    y_body = y_hdr + header_h + 16
    canvas = Image.new("RGBA", (W, y_body + body_h + footer_h), BG_COLOR)

    _CR._draw_shadow_card(canvas, (M, y_hdr, W - M, y_hdr + header_h), radius=18,
                          fill=(255, 255, 255), outline=accent, outline_width=3)
    draw = ImageDraw.Draw(canvas)
    _CR._draw_text_aligned(draw, M + PAD, y_hdr + 38, f"{data.get('name') or '国服玩家'} · 卡牌一览（查箱）",
                           _CR._find_font(29, bold=True), TEXT_DARK, h_align="left")
    sub = f"筛选：{data.get('filter_label') or '全部卡牌'}（展示 {len(cards)} / {total_cnt} 张）"
    _CR._draw_text_aligned(draw, M + PAD, y_hdr + 78, sub, _CR._find_font(18, bold=False), TEXT_MUTED, h_align="left")
    _CR._draw_pill(draw, W - M - PAD - 230, y_hdr + 56, f"持有 {owned_cnt}/{total_cnt} · {pct:.1f}%",
                   _CR._find_font(18, bold=True), accent, fg=(255, 255, 255), height=34, radius=10, min_width=230)

    _CR._draw_shadow_card(canvas, (M, y_body, W - M, y_body + body_h), radius=18, fill=(255, 255, 255))
    draw = ImageDraw.Draw(canvas)
    if not cards:
        _CR._draw_text_aligned(draw, W / 2.0, y_body + body_h / 2.0, "没有符合条件的卡牌",
                               _CR._find_font(22, bold=True), TEXT_MUTED, h_align="center")
    else:
        tw = (INNER_W - PAD * 2 - gx * (cols - 1)) / float(cols)
        for idx, c in enumerate(cards):
            ci, ri = idx % cols, idx // cols
            x0 = round(M + PAD + ci * (tw + gx))
            y0 = round(y_body + PAD + ri * (tile_h + gy))
            x1 = round(x0 + tw)
            cx = (x0 + x1) / 2.0
            owned = bool(c.get("owned"))
            r_txt, r_col = _QR._rarity_info(c.get("rarity"))
            _, _, a_col = _QR._attr_info(c.get("attr"))
            tile_bg = (255, 255, 255) if owned else (241, 243, 248)
            border = _CR._mix_color(a_col, (255, 255, 255), 0.35) if owned else (218, 222, 232)
            draw.rounded_rectangle((x0, y0, x1, y0 + tile_h), radius=12, fill=tile_bg, outline=border, width=2)
            # Top attribute stripe
            stripe_col = a_col if owned else (196, 202, 214)
            draw.rounded_rectangle((x0 + 8, y0 + 6, x1 - 8, y0 + 11), radius=3, fill=stripe_col)
            _CR._draw_pill(draw, x0 + 8, y0 + 24, r_txt, _CR._find_font(13, bold=True),
                           r_col if owned else (178, 184, 196), fg=(255, 255, 255), pad_x=6, height=20, radius=6)
            _CR._draw_text_aligned(draw, x1 - 8, y0 + 24, f"#{c.get('id', '')}",
                                   _CR._find_font(13, bold=False), TEXT_MUTED, h_align="right")

            t_norm = _load_card_thumb(c.get("normal_thumb"), thumb_sz, owned,
                                      allow_remote=allow_remote, cache_dir=cache_dir)
            want_trained = bool(c.get("has_trained")) or bool(c.get("trained_thumb"))
            t_tr = (_load_card_thumb(c.get("trained_thumb"), thumb_sz, owned,
                                     allow_remote=allow_remote, cache_dir=cache_dir)
                    if want_trained else None)
            frame_col = _CR._mix_color(a_col, (255, 255, 255), 0.25) if owned else (204, 210, 222)
            ty = y0 + 40
            if t_norm is not None and t_tr is not None:
                lx = x0 + 11
                rx = x1 - 11 - thumb_sz
                canvas.alpha_composite(t_norm, (lx, ty))
                canvas.alpha_composite(t_tr, (rx, ty))
                draw = ImageDraw.Draw(canvas)
                draw.rounded_rectangle((lx, ty, lx + thumb_sz - 1, ty + thumb_sz - 1), radius=10, outline=frame_col, width=1)
                draw.rounded_rectangle((rx, ty, rx + thumb_sz - 1, ty + thumb_sz - 1), radius=10, outline=frame_col, width=1)
            elif t_norm is not None or t_tr is not None:
                only = t_norm if t_norm is not None else t_tr
                ox = round(cx - thumb_sz / 2.0)
                canvas.alpha_composite(only, (ox, ty))
                draw = ImageDraw.Draw(canvas)
                draw.rounded_rectangle((ox, ty, ox + thumb_sz - 1, ty + thumb_sz - 1), radius=10, outline=frame_col, width=1)
            else:
                _draw_desaturated_avatar(canvas, c.get("character_id"), round(cx - 32), y0 + 47, 64, av_dir,
                                         fallback_label=str(c.get("character") or ""), accent=a_col, owned=owned)
                draw = ImageDraw.Draw(canvas)

            f_ct, fitted_ct = _CR._fit_font(draw, str(c.get("title") or "未命名"), int(tw - 14),
                                            start_size=15, min_size=13, bold=True)
            _CR._draw_text_aligned(draw, cx, y0 + 134, fitted_ct, f_ct,
                                   TEXT_DARK if owned else (146, 152, 166), h_align="center")
            if owned:
                st_txt = f"Lv.{c.get('level', '-')}"
                if c.get("master_rank"):
                    st_txt += f" · 破{c['master_rank']}"
                st_col = _CR._darken_color(a_col, 0.78)
            else:
                st_txt = "未持有"
                st_col = (156, 162, 176)
            _CR._draw_text_aligned(draw, cx, y0 + 158, st_txt, _CR._find_font(14, bold=True), st_col, h_align="center")

    _QR._draw_footer(canvas, y_body + body_h, footer_h, sync_time=str(data.get("sync_time") or ""))
    return _QR._save_or_bytes(canvas, out_path)


def render_honors_card(
    data: dict[str, Any],
    avatar_dir: str | Path | None = None,
    attr_dir: str | Path | None = None,
    out_path: str | Path | None = None,
    allow_remote: bool = False,
) -> bytes | Path:
    """Render player honor/title summary & game-styled badge list card."""
    del attr_dir
    av_dir = Path(avatar_dir) if avatar_dir is not None else None
    cache_dir = data.get("thumb_cache_dir") or None
    accent = (218, 158, 42)
    items = list(data.get("items") or [])[:16]
    rarity_counts = data.get("rarity_counts") or {}
    type_counts = data.get("type_counts") or {}

    if allow_remote and items:
        urls_to_fetch: list[Any] = []
        for it in items:
            if it.get("bg_urls"):
                urls_to_fetch.append(it["bg_urls"])
            if it.get("rank_urls"):
                urls_to_fetch.append(it["rank_urls"])
        if urls_to_fetch:
            _QR._prefetch_remote_images(urls_to_fetch, cache_dir=cache_dir)

    row_h = 70
    header_h = 114
    summary_h = 92
    list_h = 62 + max(1, len(items)) * row_h + 14
    footer_h = 46
    y_hdr = M
    y_sum = y_hdr + header_h + 16
    y_list = y_sum + summary_h + 16
    canvas = Image.new("RGBA", (W, y_list + list_h + footer_h), BG_COLOR)

    _CR._draw_shadow_card(canvas, (M, y_hdr, W - M, y_hdr + header_h), radius=18,
                          fill=(255, 255, 255), outline=accent, outline_width=3)
    draw = ImageDraw.Draw(canvas)
    _CR._draw_text_aligned(draw, M + PAD, y_hdr + 38, f"{data.get('name') or '国服玩家'} · 称号总览",
                           _CR._find_font(30, bold=True), TEXT_DARK, h_align="left")
    _CR._draw_text_aligned(draw, M + PAD, y_hdr + 80,
                           f"等级 {data.get('rank', '-')}  ·  筛选：{data.get('filter_label') or '全部称号'}",
                           _CR._find_font(18, bold=False), TEXT_MUTED, h_align="left")
    _CR._draw_pill(draw, W - M - PAD - 180, y_hdr + 56, f"共持有 {_QR._fmt_int(data.get('total_owned', len(items)))} 枚",
                   _CR._find_font(18, bold=True), accent, fg=(255, 255, 255), height=34, radius=10, min_width=180)

    # Category & rarity summary strip
    _CR._draw_shadow_card(canvas, (M, y_sum, W - M, y_sum + summary_h), radius=18, fill=(255, 255, 255))
    draw = ImageDraw.Draw(canvas)
    rx = M + PAD
    for rk in ("highest", "high", "middle", "low"):
        rl, rc = _HONOR_RARITY_STYLE[rk]
        pw, _ = _CR._draw_pill(draw, rx, y_sum + 30, f"{rl} {rarity_counts.get(rl, 0)}",
                               _CR._find_font(16, bold=True), rc, fg=(255, 255, 255), pad_x=12, height=28, radius=9)
        rx += pw + 10
    tc_txt = "  ·  ".join(f"{k} {v}" for k, v in type_counts.items() if v > 0) or "暂无分类统计"
    _CR._draw_text_aligned(draw, M + PAD, y_sum + 66, f"分类统计：{tc_txt}",
                           _CR._find_font(17, bold=False), TEXT_BODY, h_align="left")

    # Honor list
    _CR._draw_shadow_card(canvas, (M, y_list, W - M, y_list + list_h), radius=18, fill=(255, 255, 255))
    draw = ImageDraw.Draw(canvas)
    _CR._draw_text_aligned(draw, M + PAD, y_list + 28, f"称号明细（展示前 {len(items)} 枚）",
                           _CR._find_font(20, bold=True), TEXT_DARK, h_align="left")
    ry = y_list + 56
    if not items:
        _CR._draw_text_aligned(draw, W / 2.0, ry + 20, "没有找到符合条件的称号",
                               _CR._find_font(20, bold=False), TEXT_MUTED, h_align="center")
    else:
        for idx, it in enumerate(items):
            if idx % 2 == 1:
                ImageDraw.Draw(canvas).rounded_rectangle((M + 14, ry, W - M - 14, ry + row_h - 6), radius=10, fill=PANEL_TINT)
            badge = _QR.render_honor_badge(dict(it, is_sub=False), (248, 52),
                                           allow_remote=allow_remote, cache_dir=cache_dir, avatar_dir=av_dir)
            canvas.alpha_composite(badge, (M + PAD, ry + 6))

            draw = ImageDraw.Draw(canvas)
            r_raw = str(it.get("rarity") or "low")
            r_lbl, r_col = _HONOR_RARITY_STYLE.get(r_raw, (str(it.get("rarity_label") or "铜"), (150, 160, 178)))
            tx = M + PAD + 266
            px = tx
            pw_r, _ = _CR._draw_pill(draw, px, ry + 21, r_lbl, _CR._find_font(14, bold=True),
                                     r_col, fg=(255, 255, 255), height=23, radius=6, min_width=36)
            px += pw_r + 7
            pw_l, _ = _CR._draw_pill(draw, px, ry + 21, f"Lv.{it.get('level', 1)}",
                                     _CR._find_font(14, bold=True), _CR._mix_color(r_col, (255, 255, 255), 0.84),
                                     fg=_CR._darken_color(r_col, 0.72), height=23, radius=6, min_width=52)
            px += pw_l + 7
            t_lbl = str(it.get("type_label") or "").strip()
            if t_lbl:
                pw_t, _ = _CR._draw_pill(draw, px, ry + 21, t_lbl,
                                         _CR._find_font(14, bold=False), (232, 236, 246),
                                         fg=TEXT_BODY, pad_x=9, height=23, radius=6)
                px += pw_t + 10
            max_nw = max(120, (W - M - PAD) - px)
            f_hn, fitted_hn = _CR._fit_font(draw, str(it.get("name") or "未命名称号"), max_nw,
                                            start_size=19, min_size=15, bold=True)
            _CR._draw_text_aligned(draw, px, ry + 21, fitted_hn, f_hn, TEXT_DARK, h_align="left")

            desc = str(it.get("description") or "").strip()
            if desc:
                f_hd, fitted_hd = _CR._fit_font(draw, desc, (W - M - PAD) - tx,
                                                start_size=16, min_size=13, bold=False)
                _CR._draw_text_aligned(draw, tx, ry + 48, fitted_hd, f_hd, TEXT_MUTED, h_align="left")
            ry += row_h

    _QR._draw_footer(canvas, y_list + list_h, footer_h, sync_time=str(data.get("sync_time") or ""))
    return _QR._save_or_bytes(canvas, out_path)


def render_border_predict_card(
    data: dict[str, Any],
    avatar_dir: str | Path | None = None,
    attr_dir: str | Path | None = None,
    out_path: str | Path | None = None,
    allow_remote: bool = False,
) -> bytes | Path:
    """Render CN border final score forecast card."""
    del avatar_dir, attr_dir, allow_remote
    badge_lbl, accent, primary_col_lbl = "国服活动结活预测", (142, 82, 218), "结活预测"

    items = list(data.get("items") or [])
    header_h = 132
    table_h = 68 + max(1, len(items)) * 54 + 16
    footer_h = 44
    y_hdr = M
    y_tbl = y_hdr + header_h + 16
    canvas = Image.new("RGBA", (W, y_tbl + table_h + footer_h), BG_COLOR)

    _CR._draw_shadow_card(canvas, (M, y_hdr, W - M, y_hdr + header_h), radius=18,
                          fill=(255, 255, 255), outline=accent, outline_width=3)
    draw = ImageDraw.Draw(canvas)
    _CR._draw_pill(draw, M + PAD, y_hdr + 36, badge_lbl,
                   _CR._find_font(18, bold=True), accent, fg=(255, 255, 255), height=30, radius=9, min_width=174)
    if data.get("source"):
        _CR._draw_text_aligned(draw, W - M - PAD, y_hdr + 36, f"来源：{data['source']}",
                               _CR._find_font(17, bold=False), TEXT_MUTED, h_align="right")
    ev_name = str(data.get("event_name") or f"活动 #{data.get('event_id', '-')}")
    f_ev, fitted_ev = _CR._fit_font(draw, ev_name, INNER_W - PAD * 2, start_size=30, min_size=21, bold=True)
    _CR._draw_text_aligned(draw, M + PAD, y_hdr + 80, fitted_ev, f_ev, TEXT_DARK, h_align="left")
    sub = f"更新时间：{data.get('updated_at') or '刚刚'}（北京时间）"
    if data.get("window_label"):
        sub += f"  ·  {data['window_label']}"
    _CR._draw_text_aligned(draw, M + PAD, y_hdr + 114, sub, _CR._find_font(17, bold=False), TEXT_MUTED, h_align="left")

    _CR._draw_shadow_card(canvas, (M, y_tbl, W - M, y_tbl + table_h), radius=18, fill=(255, 255, 255))
    draw = ImageDraw.Draw(canvas)
    _CR._draw_text_aligned(draw, M + PAD + 48, y_tbl + 32, "档位", _CR._find_font(18, bold=True), TEXT_MUTED, h_align="center")
    _CR._draw_text_aligned(draw, M + PAD + 260, y_tbl + 32, "当前分数", _CR._find_font(18, bold=True), TEXT_MUTED, h_align="right")
    _CR._draw_text_aligned(draw, M + PAD + 465, y_tbl + 32, primary_col_lbl, _CR._find_font(18, bold=True), TEXT_MUTED, h_align="right")
    _CR._draw_text_aligned(draw, M + PAD + 650, y_tbl + 32, "距预测",
                           _CR._find_font(18, bold=True), TEXT_MUTED, h_align="right")
    _CR._draw_text_aligned(draw, W - M - PAD, y_tbl + 32, "相对热度", _CR._find_font(18, bold=True), TEXT_MUTED, h_align="right")
    draw.line((M + PAD, y_tbl + 52, W - M - PAD, y_tbl + 52), fill=LINE_SOFT, width=2)

    ry = y_tbl + 64
    if not items:
        _CR._draw_text_aligned(draw, W / 2.0, ry + 20, "暂无可展示的数据",
                               _CR._find_font(20, bold=False), TEXT_MUTED, h_align="center")
    else:
        max_pred = max(1, max(int(it.get("prediction") or it.get("metric") or 0) for it in items))
        for idx, it in enumerate(items):
            if idx % 2 == 1:
                draw.rounded_rectangle((M + 14, ry - 4, W - M - 14, ry + 44), radius=9, fill=PANEL_TINT)
            rk = int(it.get("rank") or 0)
            rk_col = (232, 92, 128) if rk <= 100 else ((238, 152, 46) if rk <= 1000 else accent)
            _CR._draw_pill(draw, M + PAD, ry + 20, f"T{rk}", _CR._find_font(17, bold=True),
                           rk_col, fg=(255, 255, 255), height=30, radius=9, min_width=96)
            _CR._draw_text_aligned(draw, M + PAD + 260, ry + 20, _QR._fmt_int(it.get("score")),
                                   _CR._find_font(20, bold=True), TEXT_DARK, h_align="right")
            pred = int(it.get("prediction") or it.get("metric") or 0)
            _CR._draw_text_aligned(draw, M + PAD + 465, ry + 20, _QR._fmt_int(pred),
                                   _CR._find_font(20, bold=True), _CR._darken_color(accent, 0.80), h_align="right")
            delta = it.get("delta")
            d_txt = (f"+{_QR._fmt_int(delta)}" if delta is not None and delta >= 0 else (_QR._fmt_int(delta) if delta is not None else "—"))
            _CR._draw_text_aligned(draw, M + PAD + 650, ry + 20, d_txt,
                                   _CR._find_font(18, bold=False), TEXT_BODY, h_align="right")
            bar_x = M + PAD + 684
            bar_w = (W - M - PAD) - bar_x
            _QR._draw_progress_bar(draw, bar_x, ry + 12, bar_w, 16, pred / max_pred, rk_col, radius=8)
            ry += 54

    _QR._draw_footer(canvas, y_tbl + table_h, footer_h)
    return _QR._save_or_bytes(canvas, out_path)


def render_challenge_card(
    data: dict[str, Any],
    avatar_dir: str | Path | None = None,
    attr_dir: str | Path | None = None,
    out_path: str | Path | None = None,
    allow_remote: bool = False,
) -> bytes | Path:
    """Render 26-character Challenge Live solo progress grid."""
    del attr_dir, allow_remote
    av_dir = Path(avatar_dir) if avatar_dir is not None else None
    rows = list(data.get("characters") or [])
    accent = (232, 108, 64)
    cols = 2
    n_rows = max(1, math.ceil(max(1, len(rows)) / cols))
    tile_h, gx, gy = 66, 16, 10
    header_h = 114
    body_h = PAD * 2 + n_rows * tile_h + (n_rows - 1) * gy
    footer_h = 46
    y_hdr = M
    y_body = y_hdr + header_h + 16
    canvas = Image.new("RGBA", (W, y_body + body_h + footer_h), BG_COLOR)

    _CR._draw_shadow_card(canvas, (M, y_hdr, W - M, y_hdr + header_h), radius=18,
                          fill=(255, 255, 255), outline=accent, outline_width=3)
    draw = ImageDraw.Draw(canvas)
    _CR._draw_text_aligned(draw, M + PAD, y_hdr + 38, f"{data.get('name') or '国服玩家'} · 每日挑战总览",
                           _CR._find_font(30, bold=True), TEXT_DARK, h_align="left")
    _CR._draw_text_aligned(draw, M + PAD, y_hdr + 80,
                           f"总最高分 {_QR._fmt_int(data.get('total_score', 0))}  ·  已解锁角色 {len(rows)} / 26",
                           _CR._find_font(19, bold=False), TEXT_MUTED, h_align="left")
    _CR._draw_pill(draw, W - M - PAD - 210, y_hdr + 56,
                   f"待领档位 {data.get('remaining_rewards', 0)} 个",
                   _CR._find_font(18, bold=True), accent, fg=(255, 255, 255), height=34, radius=10, min_width=210)

    _CR._draw_shadow_card(canvas, (M, y_body, W - M, y_body + body_h), radius=18, fill=(255, 255, 255))
    draw = ImageDraw.Draw(canvas)
    tw = (INNER_W - PAD * 2 - gx * (cols - 1)) / float(cols)
    for idx, ch in enumerate(rows):
        ci, ri = idx % cols, idx // cols
        x0 = round(M + PAD + ci * (tw + gx))
        y0 = round(y_body + PAD + ri * (tile_h + gy))
        x1 = round(x0 + tw)
        cid = ch.get("character_id")
        _, ucol = _QR._unit_info(None, cid)
        draw.rounded_rectangle((x0, y0, x1, y0 + tile_h), radius=11, fill=PANEL_TINT, outline=LINE_SOFT, width=1)
        _QR._draw_avatar_circle(canvas, cid, x0 + 10, y0 + 10, 46, av_dir,
                                fallback_label=str(ch.get("name") or ""), accent=ucol)
        draw = ImageDraw.Draw(canvas)
        _CR._draw_text_aligned(draw, x0 + 66, y0 + 22, str(ch.get("name") or "")[:5],
                               _CR._find_font(17, bold=True), TEXT_DARK, h_align="left")
        _CR._draw_pill(draw, x0 + 132, y0 + 22, f"Lv.{ch.get('stage_rank', 0)}",
                       _CR._find_font(14, bold=True), _CR._mix_color(ucol, (255, 255, 255), 0.84),
                       fg=_CR._darken_color(ucol, 0.72), pad_x=8, height=22, radius=6)
        hs = int(ch.get("high_score") or 0)
        cap = max(1, int(ch.get("cap_score") or 1000000))
        _CR._draw_text_aligned(draw, x1 - 12, y0 + 22, _QR._fmt_int(hs),
                               _CR._find_font(18, bold=True), _CR._darken_color(ucol, 0.78), h_align="right")
        _QR._draw_progress_bar(draw, x0 + 66, y0 + 44, tw - 178, 12, hs / cap, ucol, radius=6)
        gap_txt = "已满档" if ch.get("remaining_tiers", 0) == 0 and hs >= cap else f"余 {ch.get('remaining_tiers', 0)} 档"
        _CR._draw_text_aligned(draw, x1 - 12, y0 + 50, gap_txt,
                               _CR._find_font(13, bold=False), TEXT_MUTED, h_align="right")

    _QR._draw_footer(canvas, y_body + body_h, footer_h, sync_time=str(data.get("sync_time") or ""))
    return _QR._save_or_bytes(canvas, out_path)


def render_power_bonus_card(
    data: dict[str, Any],
    avatar_dir: str | Path | None = None,
    attr_dir: str | Path | None = None,
    out_path: str | Path | None = None,
    allow_remote: bool = False,
) -> bytes | Path:
    """Render attribute, unit, and 26-character power bonus summary."""
    del attr_dir, allow_remote
    av_dir = Path(avatar_dir) if avatar_dir is not None else None
    accent = (56, 152, 224)
    attr_bonuses = data.get("attr_bonuses") or {}
    unit_bonuses = data.get("unit_bonuses") or {}
    chars = list(data.get("characters") or [])

    header_h = 112
    top_box_h = 148
    cols = 2
    n_rows = max(1, math.ceil(max(1, len(chars)) / cols))
    tile_h, gx, gy = 58, 14, 8
    body_h = 56 + n_rows * tile_h + (n_rows - 1) * gy + 16
    footer_h = 46

    y_hdr = M
    y_top = y_hdr + header_h + 16
    y_body = y_top + top_box_h + 16
    canvas = Image.new("RGBA", (W, y_body + body_h + footer_h), BG_COLOR)

    _CR._draw_shadow_card(canvas, (M, y_hdr, W - M, y_hdr + header_h), radius=18,
                          fill=(255, 255, 255), outline=accent, outline_width=3)
    draw = ImageDraw.Draw(canvas)
    _CR._draw_text_aligned(draw, M + PAD, y_hdr + 38, f"{data.get('name') or '国服玩家'} · 综合力加成一览",
                           _CR._find_font(30, bold=True), TEXT_DARK, h_align="left")
    _CR._draw_text_aligned(draw, M + PAD, y_hdr + 78,
                           f"已升级区域道具 {data.get('area_item_count', 0)} 项  ·  平均角色等级 {float(data.get('avg_char_rank') or 0):.1f}",
                           _CR._find_font(18, bold=False), TEXT_MUTED, h_align="left")

    # Attr & Unit bonus pills
    _CR._draw_shadow_card(canvas, (M, y_top, W - M, y_top + top_box_h), radius=18, fill=(255, 255, 255))
    draw = ImageDraw.Draw(canvas)
    _CR._draw_text_aligned(draw, M + PAD, y_top + 26, "属性加成", _CR._find_font(18, bold=True), TEXT_DARK, h_align="left")
    ax = M + PAD + 92
    for ak in ("cute", "cool", "pure", "happy", "mysterious"):
        albl, acol = _QR.ATTR_LABELS[ak]
        val = float(attr_bonuses.get(ak) or 0.0)
        pw, _ = _CR._draw_pill(draw, ax, y_top + 26, f"{albl} +{val:.1f}%",
                               _CR._find_font(16, bold=True), acol, fg=(255, 255, 255), pad_x=13, height=30, radius=9)
        ax += pw + 12

    draw.line((M + PAD, y_top + 60, W - M - PAD, y_top + 60), fill=LINE_SOFT, width=1)
    _CR._draw_text_aligned(draw, M + PAD, y_top + 92, "团体加成", _CR._find_font(18, bold=True), TEXT_DARK, h_align="left")
    ux = M + PAD + 92
    short_unit = {
        "light_sound": "L/n", "idol": "MMJ", "street": "VBS",
        "theme_park": "WxS", "school_refusal": "25时", "piapro": "VS",
    }
    for uk in ("light_sound", "idol", "street", "theme_park", "school_refusal", "piapro"):
        _, ucol = _QR.UNIT_LABELS[uk]
        val = float(unit_bonuses.get(uk) or 0.0)
        pw, _ = _CR._draw_pill(draw, ux, y_top + 92, f"{short_unit[uk]} +{val:.1f}%",
                               _CR._find_font(15, bold=True), ucol, pad_x=10, height=28, radius=8)
        ux += pw + 9
    _CR._draw_text_aligned(draw, M + PAD, y_top + 126,
                           "说明：角色总加成 = 区域道具加成 + 角色等级加成（每升 1 级约 +0.1%），不含卡牌自身属性。",
                           _CR._find_font(15, bold=False), TEXT_MUTED, h_align="left")

    # 26-character grid
    _CR._draw_shadow_card(canvas, (M, y_body, W - M, y_body + body_h), radius=18, fill=(255, 255, 255))
    draw = ImageDraw.Draw(canvas)
    _CR._draw_text_aligned(draw, M + PAD, y_body + 26, "各角色综合加成明细",
                           _CR._find_font(19, bold=True), TEXT_DARK, h_align="left")
    tw = (INNER_W - PAD * 2 - gx * (cols - 1)) / float(cols)
    for idx, ch in enumerate(chars):
        ci, ri = idx % cols, idx // cols
        x0 = round(M + PAD + ci * (tw + gx))
        y0 = round(y_body + 52 + ri * (tile_h + gy))
        x1 = round(x0 + tw)
        cid = ch.get("character_id")
        _, ucol = _QR._unit_info(None, cid)
        draw.rounded_rectangle((x0, y0, x1, y0 + tile_h), radius=10, fill=PANEL_TINT, outline=LINE_SOFT, width=1)
        _QR._draw_avatar_circle(canvas, cid, x0 + 8, y0 + 8, 42, av_dir,
                                fallback_label=str(ch.get("name") or ""), accent=ucol)
        draw = ImageDraw.Draw(canvas)
        _CR._draw_text_aligned(draw, x0 + 58, y0 + 20, str(ch.get("name") or "")[:5],
                               _CR._find_font(17, bold=True), TEXT_DARK, h_align="left")
        _CR._draw_text_aligned(draw, x0 + 58, y0 + 41, f"角色等级 {ch.get('char_rank', 0)}",
                               _CR._find_font(14, bold=False), TEXT_MUTED, h_align="left")
        detail = f"道具 +{ch.get('item_bonus', 0):.1f}%  等级 +{ch.get('rank_bonus', 0):.1f}%"
        _CR._draw_text_aligned(draw, x1 - 110, y0 + 29, detail,
                               _CR._find_font(14, bold=False), TEXT_BODY, h_align="right")
        _CR._draw_pill(draw, x1 - 96, y0 + 29, f"+{ch.get('total_bonus', 0):.1f}%",
                       _CR._find_font(15, bold=True), ucol, height=28, radius=8, min_width=86)

    _QR._draw_footer(canvas, y_body + body_h, footer_h, sync_time=str(data.get("sync_time") or ""))
    return _QR._save_or_bytes(canvas, out_path)


def render_bonds_card(
    data: dict[str, Any],
    avatar_dir: str | Path | None = None,
    attr_dir: str | Path | None = None,
    out_path: str | Path | None = None,
    allow_remote: bool = False,
) -> bytes | Path:
    """Render 2-column unlocked bond rank pairs card."""
    del attr_dir, allow_remote
    av_dir = Path(avatar_dir) if avatar_dir is not None else None
    pairs = list(data.get("pairs") or [])[:24]
    accent = (232, 92, 152)
    cols = 2
    n_rows = max(1, math.ceil(max(1, len(pairs)) / cols))
    tile_h, gx, gy = 64, 16, 10
    header_h = 112
    body_h = PAD * 2 + n_rows * tile_h + (n_rows - 1) * gy
    footer_h = 46
    y_hdr = M
    y_body = y_hdr + header_h + 16
    canvas = Image.new("RGBA", (W, y_body + body_h + footer_h), BG_COLOR)

    _CR._draw_shadow_card(canvas, (M, y_hdr, W - M, y_hdr + header_h), radius=18,
                          fill=(255, 255, 255), outline=accent, outline_width=3)
    draw = ImageDraw.Draw(canvas)
    _CR._draw_text_aligned(draw, M + PAD, y_hdr + 38, f"{data.get('name') or '国服玩家'} · 角色羁绊等级",
                           _CR._find_font(30, bold=True), TEXT_DARK, h_align="left")
    _CR._draw_text_aligned(draw, M + PAD, y_hdr + 78,
                           f"筛选：{data.get('filter_label') or '全部组合'}  ·  已解锁 {data.get('total_pairs', len(pairs))} 组",
                           _CR._find_font(18, bold=False), TEXT_MUTED, h_align="left")
    max_rk = max((int(p.get("rank") or 0) for p in pairs), default=0)
    _CR._draw_pill(draw, W - M - PAD - 160, y_hdr + 56, f"最高 Lv.{max_rk}",
                   _CR._find_font(18, bold=True), accent, fg=(255, 255, 255), height=34, radius=10, min_width=160)

    _CR._draw_shadow_card(canvas, (M, y_body, W - M, y_body + body_h), radius=18, fill=(255, 255, 255))
    draw = ImageDraw.Draw(canvas)
    if not pairs:
        _CR._draw_text_aligned(draw, W / 2.0, y_body + body_h / 2.0, "暂无符合条件的羁绊记录",
                               _CR._find_font(20, bold=False), TEXT_MUTED, h_align="center")
    else:
        tw = (INNER_W - PAD * 2 - gx * (cols - 1)) / float(cols)
        bar_max = max(1, max_rk)
        for idx, p in enumerate(pairs):
            ci, ri = idx % cols, idx // cols
            x0 = round(M + PAD + ci * (tw + gx))
            y0 = round(y_body + PAD + ri * (tile_h + gy))
            x1 = round(x0 + tw)
            c1, c2 = p.get("cid1"), p.get("cid2")
            _, col1 = _QR._unit_info(None, c1)
            _, col2 = _QR._unit_info(None, c2)
            draw.rounded_rectangle((x0, y0, x1, y0 + tile_h), radius=11, fill=PANEL_TINT, outline=LINE_SOFT, width=1)
            _QR._draw_avatar_circle(canvas, c1, x0 + 10, y0 + 10, 44, av_dir,
                                    fallback_label=str(p.get("name1") or ""), accent=col1)
            _QR._draw_avatar_circle(canvas, c2, x0 + 48, y0 + 10, 44, av_dir,
                                    fallback_label=str(p.get("name2") or ""), accent=col2)
            draw = ImageDraw.Draw(canvas)
            pair_lbl = f"{p.get('name1', '')} × {p.get('name2', '')}"
            f_pl, fitted_pl = _CR._fit_font(draw, pair_lbl, int(tw - 210), start_size=17, min_size=14, bold=True)
            _CR._draw_text_aligned(draw, x0 + 102, y0 + 23, fitted_pl, f_pl, TEXT_DARK, h_align="left")
            rk = int(p.get("rank") or 0)
            _CR._draw_pill(draw, x1 - 86, y0 + 23, f"Lv.{rk}",
                           _CR._find_font(15, bold=True), accent, fg=(255, 255, 255), height=24, radius=7, min_width=74)
            _QR._draw_progress_bar(draw, x0 + 102, y0 + 43, tw - 116, 10, rk / bar_max, col1, radius=5)

    _QR._draw_footer(canvas, y_body + body_h, footer_h, sync_time=str(data.get("sync_time") or ""))
    return _QR._save_or_bytes(canvas, out_path)


def render_leader_count_card(
    data: dict[str, Any],
    avatar_dir: str | Path | None = None,
    attr_dir: str | Path | None = None,
    out_path: str | Path | None = None,
    allow_remote: bool = False,
) -> bytes | Path:
    """Render ranked 26-character leader live play counts."""
    del attr_dir, allow_remote
    av_dir = Path(avatar_dir) if avatar_dir is not None else None
    rows = list(data.get("characters") or [])
    accent = (72, 134, 232)
    cols = 2
    n_rows = max(1, math.ceil(max(1, len(rows)) / cols))
    tile_h, gx, gy = 56, 16, 8
    header_h = 112
    body_h = PAD * 2 + n_rows * tile_h + (n_rows - 1) * gy
    footer_h = 46
    y_hdr = M
    y_body = y_hdr + header_h + 16
    canvas = Image.new("RGBA", (W, y_body + body_h + footer_h), BG_COLOR)

    _CR._draw_shadow_card(canvas, (M, y_hdr, W - M, y_hdr + header_h), radius=18,
                          fill=(255, 255, 255), outline=accent, outline_width=3)
    draw = ImageDraw.Draw(canvas)
    _CR._draw_text_aligned(draw, M + PAD, y_hdr + 38, f"{data.get('name') or '国服玩家'} · 角色队长演出次数",
                           _CR._find_font(30, bold=True), TEXT_DARK, h_align="left")
    _CR._draw_text_aligned(draw, M + PAD, y_hdr + 78, "统计来自角色队长演出任务进度",
                           _CR._find_font(18, bold=False), TEXT_MUTED, h_align="left")
    _CR._draw_pill(draw, W - M - PAD - 210, y_hdr + 56, f"累计 {_QR._fmt_int(data.get('total_plays', 0))} 次",
                   _CR._find_font(18, bold=True), accent, fg=(255, 255, 255), height=34, radius=10, min_width=210)

    _CR._draw_shadow_card(canvas, (M, y_body, W - M, y_body + body_h), radius=18, fill=(255, 255, 255))
    draw = ImageDraw.Draw(canvas)
    tw = (INNER_W - PAD * 2 - gx * (cols - 1)) / float(cols)
    max_cnt = max(1, max((int(r.get("count") or 0) for r in rows), default=1))
    for idx, ch in enumerate(rows):
        ci, ri = idx % cols, idx // cols
        x0 = round(M + PAD + ci * (tw + gx))
        y0 = round(y_body + PAD + ri * (tile_h + gy))
        x1 = round(x0 + tw)
        cid = ch.get("character_id")
        _, ucol = _QR._unit_info(None, cid)
        draw.rounded_rectangle((x0, y0, x1, y0 + tile_h), radius=10, fill=PANEL_TINT, outline=LINE_SOFT, width=1)
        _CR._draw_text_aligned(draw, x0 + 22, y0 + tile_h / 2.0, f"#{idx + 1}",
                               _CR._find_font(15, bold=True), TEXT_MUTED, h_align="center")
        _QR._draw_avatar_circle(canvas, cid, x0 + 42, y0 + 8, 40, av_dir,
                                fallback_label=str(ch.get("name") or ""), accent=ucol)
        draw = ImageDraw.Draw(canvas)
        _CR._draw_text_aligned(draw, x0 + 90, y0 + 20, str(ch.get("name") or "")[:5],
                               _CR._find_font(16, bold=True), TEXT_DARK, h_align="left")
        cnt = int(ch.get("count") or 0)
        _CR._draw_text_aligned(draw, x1 - 12, y0 + 20, f"{_QR._fmt_int(cnt)} 次",
                               _CR._find_font(16, bold=True), _CR._darken_color(ucol, 0.78), h_align="right")
        _QR._draw_progress_bar(draw, x0 + 90, y0 + 37, tw - 104, 10, cnt / max_cnt, ucol, radius=5)

    _QR._draw_footer(canvas, y_body + body_h, footer_h, sync_time=str(data.get("sync_time") or ""))
    return _QR._save_or_bytes(canvas, out_path)


def render_cr_mission_card(
    data: dict[str, Any],
    avatar_dir: str | Path | None = None,
    attr_dir: str | Path | None = None,
    out_path: str | Path | None = None,
    allow_remote: bool = False,
) -> bytes | Path:
    """Render single-character Rank Mission V2 progress card (pure Chinese labels)."""
    del attr_dir, allow_remote
    av_dir = Path(avatar_dir) if avatar_dir is not None else None
    cid = data.get("character_id")
    _, accent = _QR._unit_info(None, cid)
    missions = list(data.get("missions") or [])[:18]

    header_h = 118
    body_h = 62 + max(1, len(missions)) * 52 + 16
    footer_h = 46
    y_hdr = M
    y_body = y_hdr + header_h + 16
    canvas = Image.new("RGBA", (W, y_body + body_h + footer_h), BG_COLOR)

    _CR._draw_shadow_card(canvas, (M, y_hdr, W - M, y_hdr + header_h), radius=18,
                          fill=(255, 255, 255), outline=accent, outline_width=3)
    _QR._draw_avatar_circle(canvas, cid, M + 20, y_hdr + 22, 74, av_dir,
                            fallback_label=str(data.get("character") or ""), accent=accent)
    draw = ImageDraw.Draw(canvas)
    _CR._draw_text_aligned(draw, M + 110, y_hdr + 38, f"{data.get('character') or '角色'} · 角色等级任务",
                           _CR._find_font(30, bold=True), TEXT_DARK, h_align="left")
    _CR._draw_text_aligned(draw, M + 110, y_hdr + 80,
                           f"{data.get('name') or '国服玩家'}  ·  共 {len(missions)} 项任务进度",
                           _CR._find_font(18, bold=False), TEXT_MUTED, h_align="left")
    _CR._draw_pill(draw, W - M - PAD - 150, y_hdr + 58, f"当前 Lv.{data.get('char_rank', 0)}",
                   _CR._find_font(19, bold=True), accent, height=34, radius=10, min_width=150)

    _CR._draw_shadow_card(canvas, (M, y_body, W - M, y_body + body_h), radius=18, fill=(255, 255, 255))
    draw = ImageDraw.Draw(canvas)
    _CR._draw_text_aligned(draw, M + PAD, y_body + 28, "任务分类与下一档进度",
                           _CR._find_font(20, bold=True), TEXT_DARK, h_align="left")
    ry = y_body + 56
    if not missions:
        _CR._draw_text_aligned(draw, W / 2.0, ry + 18, "暂无该角色的任务进度记录",
                               _CR._find_font(20, bold=False), TEXT_MUTED, h_align="center")
    else:
        for idx, m in enumerate(missions):
            if idx % 2 == 1:
                draw.rounded_rectangle((M + 14, ry - 4, W - M - 14, ry + 42), radius=9, fill=PANEL_TINT)
            lbl = str(m.get("label") or "其他角色任务")
            f_ml, fitted_ml = _CR._fit_font(draw, lbl, 220, start_size=18, min_size=15, bold=True)
            _CR._draw_text_aligned(draw, M + PAD, ry + 19, fitted_ml, f_ml, TEXT_DARK, h_align="left")
            prog = int(m.get("progress") or 0)
            req = int(m.get("next_req") or 0)
            done_all = bool(m.get("done_all"))
            bar_x, bar_w = M + PAD + 240, 420
            ratio = 1.0 if done_all or req <= 0 else min(1.0, prog / req)
            bar_col = (64, 184, 114) if done_all else accent
            _QR._draw_progress_bar(draw, bar_x, ry + 11, bar_w, 16, ratio, bar_col, radius=8)
            val_txt = f"{_QR._fmt_int(prog)}（已满档）" if done_all else f"{_QR._fmt_int(prog)} / {_QR._fmt_int(req)}"
            _CR._draw_text_aligned(draw, bar_x + bar_w + 18, ry + 19, val_txt,
                                   _CR._find_font(16, bold=True), TEXT_BODY, h_align="left")
            rem_txt = "全部完成" if done_all else f"差 {_QR._fmt_int(max(0, req - prog))}"
            rem_col = (48, 152, 86) if done_all else TEXT_MUTED
            _CR._draw_text_aligned(draw, W - M - PAD, ry + 19, rem_txt,
                                   _CR._find_font(16, bold=True), rem_col, h_align="right")
            ry += 52

    _QR._draw_footer(canvas, y_body + body_h, footer_h, sync_time=str(data.get("sync_time") or ""))
    return _QR._save_or_bytes(canvas, out_path)


def _load_reward_icon(kind: str, size: int, icon_dir: Path | None = None) -> Image.Image | None:
    stem = "jewel" if kind == "rank_jewel" else kind
    if stem not in ("coin", "jewel", "piece"):
        return None
    dirs = (icon_dir,) if icon_dir is not None else (_CR.BASE_DIR.parent / "道具", _CR.BASE_DIR / "assets" / "icons")
    path: Path | None = None
    for d in dirs:
        if d is None or not d.is_dir():
            continue
        for ext in (".png", ".webp"):
            cand = d / f"{stem}{ext}"
            if cand.is_file():
                path = cand
                break
        if path is not None:
            break
    if path is None:
        return None
    try:
        st = path.stat()
        ckey = f"ricon:{path.resolve()}:{st.st_mtime_ns}:{size}"
        cached = _QR._THUMB_CACHE.get(ckey)
        if cached is not None:
            return cached
        with Image.open(path) as im:
            rgba = im.convert("RGBA")
        sw, sh = rgba.size
        scale = min(size / max(1, sw), size / max(1, sh))
        nw, nh = max(1, int(round(sw * scale))), max(1, int(round(sh * scale)))
        resized = rgba.resize((nw, nh), Image.Resampling.LANCZOS)
        out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        out.alpha_composite(resized, ((size - nw) // 2, (size - nh) // 2))
        _QR._THUMB_CACHE[ckey] = out
        return out
    except Exception:
        return None


def _draw_reward_icon(draw: ImageDraw.ImageDraw, kind: str, cx: float, cy: float, r: float = 13.0) -> None:
    if kind == "coin":
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(246, 200, 68), outline=(204, 144, 24), width=2)
        draw.ellipse((cx - r * 0.62, cy - r * 0.62, cx + r * 0.62, cy + r * 0.62), outline=(228, 170, 42), width=1)
    elif kind == "jewel":
        pts = [(cx, cy - r), (cx + r * 0.86, cy - r * 0.2), (cx, cy + r), (cx - r * 0.86, cy - r * 0.2)]
        draw.polygon(pts, fill=(92, 208, 240), outline=(36, 138, 198))
        inner = [(cx, cy - r * 0.55), (cx + r * 0.44, cy - r * 0.12), (cx, cy + r * 0.55), (cx - r * 0.44, cy - r * 0.12)]
        draw.polygon(inner, fill=(182, 238, 252))
    elif kind == "piece":
        draw.ellipse((cx - r, cy - r, cx + r, cy + r), fill=(240, 148, 192), outline=(198, 76, 134), width=2)
        draw.ellipse((cx - r * 0.42, cy - r * 0.52, cx + r * 0.08, cy - r * 0.02), fill=(255, 224, 238))
    else:  # rank_jewel
        pts = [(cx, cy - r), (cx + r * 0.9, cy), (cx, cy + r), (cx - r * 0.9, cy)]
        draw.polygon(pts, fill=(104, 210, 212), outline=(42, 146, 158))
        draw.ellipse((cx - 4, cy - 4, cx + 4, cy + 4), fill=(224, 250, 250))


def render_music_rewards_card(
    data: dict[str, Any],
    avatar_dir: str | Path | None = None,
    attr_dir: str | Path | None = None,
    out_path: str | Path | None = None,
    allow_remote: bool = False,
) -> bytes | Path:
    """Render 1080px CN remaining music achievement rewards card (4 KPIs + 3x2 grid)."""
    del attr_dir, allow_remote
    av_dir = Path(avatar_dir) if avatar_dir is not None else None
    icon_dir = Path(data["reward_icon_dir"]) if data.get("reward_icon_dir") else None
    accent = (232, 108, 162)
    totals = data.get("totals") or {}
    diffs = list(data.get("difficulties") or [])
    diffs_by_key = {str(d.get("difficulty") or "").lower(): d for d in diffs}

    # Precompute 3x2 grid layout heights
    row_groups = [("easy", "normal", "hard"), ("expert", "master", "append")]
    active_rows = [[diffs_by_key[k] for k in grp if k in diffs_by_key] for grp in row_groups]
    active_rows = [r for r in active_rows if r]
    if not active_rows and diffs:
        active_rows = [diffs[:3], diffs[3:6]] if len(diffs) > 3 else [diffs]

    row_h_item = 27
    panel_hdr_h = 40
    panel_tot_h = 32
    panel_pad_b = 8
    row_gap = 14
    col_gap = 14
    grid_inner_w = INNER_W - PAD * 2
    panel_w = (grid_inner_w - col_gap * 2) / 3.0

    row_heights = []
    for r_items in active_rows:
        max_lvls = max(1, max(len(d.get("levels") or ()) for d in r_items))
        row_heights.append(panel_hdr_h + max_lvls * row_h_item + panel_tot_h + panel_pad_b)

    header_h = 104
    summary_h = 122
    grid_title_h = 38
    grid_h = (PAD + grid_title_h + sum(row_heights) + max(0, len(row_heights) - 1) * row_gap + PAD) if row_heights else 140
    footer_h = 46

    y_hdr = M
    y_sum = y_hdr + header_h + 14
    y_grid = y_sum + summary_h + 14
    canvas = Image.new("RGBA", (W, y_grid + grid_h + footer_h), BG_COLOR)

    # Header card
    _CR._draw_shadow_card(canvas, (M, y_hdr, W - M, y_hdr + header_h), radius=18,
                          fill=(255, 255, 255), outline=accent, outline_width=3)
    _QR._draw_avatar_circle(canvas, data.get("leader_character_id"), M + PAD, y_hdr + 20, 64, av_dir,
                            fallback_label=str(data.get("name") or "国"), accent=accent)
    draw = ImageDraw.Draw(canvas)
    tx = M + PAD + 80
    _CR._draw_text_aligned(draw, tx, y_hdr + 38, f"{data.get('name') or '国服玩家'} · 打歌剩余奖励",
                           _CR._find_font(29, bold=True), TEXT_DARK, h_align="left")
    sub = f"已收录 {_QR._fmt_int(data.get('song_count', 0))} 首国服歌曲  ·  统计尚未领取的打歌成就奖励"
    _CR._draw_text_aligned(draw, tx, y_hdr + 72, sub, _CR._find_font(17, bold=False), TEXT_MUTED, h_align="left")
    _CR._draw_pill(draw, W - M - PAD - 134, y_hdr + 52, f"等级 {data.get('rank', 0)}",
                   _CR._find_font(18, bold=True), accent, fg=(255, 255, 255), height=34, radius=10, min_width=134)

    # Summary KPI card
    _CR._draw_shadow_card(canvas, (M, y_sum, W - M, y_sum + summary_h), radius=18, fill=(255, 255, 255))
    draw = ImageDraw.Draw(canvas)
    _CR._draw_text_aligned(draw, M + PAD, y_sum + 24, "剩余奖励总览",
                           _CR._find_font(19, bold=True), TEXT_DARK, h_align="left")
    kpi_specs = (
        ("coin", "硬币", "剩余总计", totals.get("coin", 0), (212, 146, 22), (255, 249, 234), (242, 222, 168)),
        ("jewel", "水晶", "剩余总计", totals.get("jewel", 0), (32, 146, 206), (236, 248, 255), (178, 222, 246)),
        ("piece", "心愿碎片", "剩余总计", totals.get("piece", 0), (206, 76, 132), (255, 240, 247), (244, 198, 220)),
        ("rank_jewel", "评级水晶", "分数评级", totals.get("rank_jewel", 0), (42, 152, 166), (236, 250, 250), (176, 226, 230)),
    )
    kpi_gap = 12
    kpi_w = (grid_inner_w - kpi_gap * 3) / 4.0
    ky0, ky1 = y_sum + 44, y_sum + summary_h - 18
    for idx, (kind, title, note, val, col, bg_col, bd_col) in enumerate(kpi_specs):
        kx0 = round(M + PAD + idx * (kpi_w + kpi_gap))
        kx1 = round(kx0 + kpi_w)
        draw.rounded_rectangle((kx0, ky0, kx1, ky1), radius=12, fill=bg_col, outline=bd_col, width=2)
        ic_kpi = _load_reward_icon(kind, 28, icon_dir)
        if ic_kpi is not None:
            canvas.alpha_composite(ic_kpi, (kx0 + 10, round((ky0 + ky1) / 2.0 - 14)))
            draw = ImageDraw.Draw(canvas)
        else:
            _draw_reward_icon(draw, kind, kx0 + 24, (ky0 + ky1) / 2.0 - 8, r=12)
        _CR._draw_text_aligned(draw, kx0 + 46, ky0 + 20, title,
                               _CR._find_font(16, bold=True), TEXT_DARK, h_align="left")
        _CR._draw_text_aligned(draw, kx0 + 46, ky0 + 42, note,
                               _CR._find_font(13, bold=False), TEXT_MUTED, h_align="left")
        f_val, fitted_val = _CR._fit_font(draw, _QR._fmt_int(val), int(kpi_w - 106),
                                          start_size=26, min_size=18, bold=True)
        _CR._draw_text_aligned(draw, kx1 - 14, (ky0 + ky1) / 2.0, fitted_val, f_val, col, h_align="right")

    # 3x2 Difficulty grid card
    _CR._draw_shadow_card(canvas, (M, y_grid, W - M, y_grid + grid_h), radius=18, fill=(255, 255, 255))
    draw = ImageDraw.Draw(canvas)
    _CR._draw_text_aligned(draw, M + PAD, y_grid + PAD + 14, "各难度等级奖励",
                           _CR._find_font(19, bold=True), TEXT_DARK, h_align="left")
    _CR._draw_text_aligned(draw, W - M - PAD, y_grid + PAD + 14, "按国服已实装曲目统计",
                           _CR._find_font(14, bold=False), TEXT_MUTED, h_align="right")

    if not active_rows:
        _CR._draw_text_aligned(draw, W / 2.0, y_grid + grid_h / 2.0, "暂无可统计的打歌奖励数据",
                               _CR._find_font(20, bold=False), TEXT_MUTED, h_align="center")
    else:
        cur_y = y_grid + PAD + grid_title_h
        f_col_hdr = _CR._find_font(12, bold=True)
        f_num = _CR._find_font(13, bold=True)
        f_lv = _CR._find_font(13, bold=True)
        f_fc = _CR._find_font(12, bold=True)
        for r_idx, r_items in enumerate(active_rows):
            ph = row_heights[r_idx]
            for c_idx, d_obj in enumerate(r_items):
                dk = str(d_obj.get("difficulty") or "master").lower()
                d_label, _, d_col = _QR.DIFF_META.get(dk, (dk.upper(), dk.upper(), (120, 130, 150)))
                px0 = round(M + PAD + c_idx * (panel_w + col_gap))
                px1 = round(px0 + panel_w)
                soft_bg = _CR._mix_color(d_col, (255, 255, 255), 0.92)
                soft_bd = _CR._mix_color(d_col, (255, 255, 255), 0.55)
                draw.rounded_rectangle((px0, cur_y, px1, cur_y + ph), radius=12, fill=soft_bg, outline=soft_bd, width=2)

                # Column X anchors inside panel (~316px wide)
                x_lv = px0 + 8
                x_coin = px0 + 132
                x_jewel = px0 + 186
                x_piece = px0 + 230
                fc_x0 = px0 + 240
                fc_x1 = px1 - 8
                fc_w = fc_x1 - fc_x0
                x_fc = (fc_x0 + fc_x1) / 2.0

                ic_coin = _load_reward_icon("coin", 18, icon_dir)
                ic_jewel = _load_reward_icon("jewel", 18, icon_dir)
                ic_piece = _load_reward_icon("piece", 18, icon_dir)
                _CR._draw_pill(draw, px0 + 8, cur_y + 20, d_label, _CR._find_font(13, bold=True),
                               d_col, fg=(255, 255, 255), pad_x=8, height=22, radius=6, min_width=64)
                if ic_coin is not None and ic_jewel is not None and ic_piece is not None:
                    canvas.alpha_composite(ic_coin, (px0 + 105, cur_y + 11))
                    canvas.alpha_composite(ic_jewel, (px0 + 165, cur_y + 11))
                    canvas.alpha_composite(ic_piece, (px0 + 211, cur_y + 11))
                    draw = ImageDraw.Draw(canvas)
                else:
                    _CR._draw_text_aligned(draw, x_coin, cur_y + 20, "硬币", f_col_hdr, (186, 132, 24), h_align="right")
                    _CR._draw_text_aligned(draw, x_jewel, cur_y + 20, "水晶", f_col_hdr, (36, 140, 198), h_align="right")
                    _CR._draw_text_aligned(draw, x_piece, cur_y + 20, "碎片", f_col_hdr, (192, 76, 128), h_align="right")
                _CR._draw_text_aligned(draw, x_fc, cur_y + 20, "FC", f_col_hdr, TEXT_MUTED, h_align="center")

                ry = cur_y + panel_hdr_h
                levels = list(d_obj.get("levels") or ())
                for l_idx, lv in enumerate(levels):
                    if l_idx % 2 == 0:
                        draw.rounded_rectangle((px0 + 6, ry, px1 - 6, ry + row_h_item - 3), radius=6, fill=(255, 255, 255))
                    cy_row = ry + (row_h_item - 3) / 2.0
                    _CR._draw_pill(draw, x_lv, cy_row, f"Lv.{lv.get('level', 0)}", f_lv,
                                   d_col, fg=(255, 255, 255), pad_x=6, height=20, radius=5, min_width=48)
                    c_v = int(lv.get("coin") or 0)
                    j_v = int(lv.get("jewel") or 0)
                    p_v = int(lv.get("piece") or 0)
                    fc_done = int(lv.get("fc") or 0)
                    fc_tot = int(lv.get("total") or 0)
                    _CR._draw_text_aligned(draw, x_coin, cy_row, _QR._fmt_int(c_v), f_num,
                                           (192, 128, 16) if c_v > 0 else (164, 172, 186), h_align="right")
                    _CR._draw_text_aligned(draw, x_jewel, cy_row, _QR._fmt_int(j_v), f_num,
                                           (28, 136, 198) if j_v > 0 else (164, 172, 186), h_align="right")
                    _CR._draw_text_aligned(draw, x_piece, cy_row, _QR._fmt_int(p_v), f_num,
                                           (198, 72, 126) if p_v > 0 else (164, 172, 186), h_align="right")
                    is_all_fc = fc_tot > 0 and fc_done >= fc_tot
                    fc_bg = (220, 246, 228) if is_all_fc else _CR._mix_color(d_col, (255, 255, 255), 0.84)
                    fc_fg = (36, 142, 74) if is_all_fc else _CR._darken_color(d_col, 0.72)
                    draw.rounded_rectangle((fc_x0, round(cy_row - 10), fc_x1, round(cy_row + 10)), radius=5, fill=fc_bg)
                    fc_txt = f"{fc_done}/{fc_tot}"
                    f_fc_fit, fc_fitted = _CR._fit_font(draw, fc_txt, max(36, fc_w - 8),
                                                        start_size=12, min_size=10, bold=True)
                    _CR._draw_text_aligned(draw, x_fc, cy_row, fc_fitted, f_fc_fit, fc_fg, h_align="center")
                    ry += row_h_item

                # Panel total row
                dtot = d_obj.get("totals") or {}
                ty = cur_y + ph - panel_tot_h - panel_pad_b + 4
                draw.rounded_rectangle((px0 + 6, ty, px1 - 6, ty + 26), radius=6,
                                       fill=_CR._mix_color(d_col, (255, 255, 255), 0.78))
                cy_t = ty + 13
                _CR._draw_pill(draw, x_lv, cy_t, "总计", f_lv, d_col, fg=(255, 255, 255),
                               pad_x=6, height=20, radius=5, min_width=48)
                coin_tot_txt = _QR._fmt_int(dtot.get("coin", 0))
                f_ctot, fitted_ctot = _CR._fit_font(draw, coin_tot_txt, 74, start_size=13, min_size=10, bold=True)
                _CR._draw_text_aligned(draw, x_coin, cy_t, fitted_ctot, f_ctot,
                                       (170, 110, 12), h_align="right")
                _CR._draw_text_aligned(draw, x_jewel, cy_t, _QR._fmt_int(dtot.get("jewel", 0)), f_num,
                                       (22, 118, 176), h_align="right")
                _CR._draw_text_aligned(draw, x_piece, cy_t, _QR._fmt_int(dtot.get("piece", 0)), f_num,
                                       (176, 56, 108), h_align="right")
                fc_tot_txt = f"{dtot.get('fc', 0)}/{dtot.get('total', 0)}"
                f_fctot, fitted_fctot = _CR._fit_font(draw, fc_tot_txt, max(36, fc_w - 4),
                                                      start_size=12, min_size=10, bold=True)
                _CR._draw_text_aligned(draw, x_fc, cy_t, fitted_fctot, f_fctot,
                                       _CR._darken_color(d_col, 0.72), h_align="center")
            cur_y += ph + row_gap

    _QR._draw_footer(canvas, y_grid + grid_h, footer_h, sync_time=str(data.get("sync_time") or ""))
    return _QR._save_or_bytes(canvas, out_path)

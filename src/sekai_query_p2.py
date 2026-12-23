# -*- coding: utf-8 -*-
"""CN-only PJSK Phase 2 query handlers (box, honors, border forecast, cultivation).

Command ergonomics referenced from Team-Haruki/HarukiBot-Docs & Team-Haruki/Haruki-Cloud (MIT).
"""
from __future__ import annotations

import threading
import time
from typing import Any

if __package__:
    from . import query_render_p2 as _QR2
else:
    import query_render_p2 as _QR2

MISSION_TYPE_CN: dict[str, str] = {
    "play_live": "队长演出",
    "play_live_ex": "队长演出（进阶）",
    "collect_member": "收集卡牌",
    "collect_costume_3d": "收集服装",
    "collect_stamp": "收集表情包",
    "read_area_talk": "阅读区域对话",
    "read_card_episode_first": "阅读卡牌前篇",
    "read_card_episode_second": "阅读卡牌后篇",
    "collect_another_vocal": "收集别版人声",
    "area_item_level_up_character": "升级角色区域道具",
    "area_item_level_up_unit": "升级团体区域道具",
    "area_item_level_up_reality_world": "升级现实世界道具",
    "skill_level_up_rare": "提升高星技能等级",
    "skill_level_up_standard": "提升低星技能等级",
    "master_rank_up_rare": "提升高星突破等级",
    "master_rank_up_standard": "提升低星突破等级",
    "waiting_room": "休息室兑换",
    "waiting_room_ex": "休息室兑换（进阶）",
    "collect_character_archive_voice": "收集档案语音",
    "collect_mysekai_fixture": "收集烤森家具",
    "collect_mysekai_canvas": "收集烤森画布",
    "read_mysekai_fixture_unique_character_talk": "阅读烤森对话",
}
HONOR_TYPE_CN: dict[str, str] = {
    "character": "角色",
    "event": "活动",
    "limitevent": "限定活动",
    "limitevent_v2": "限定活动",
    "sekai_echo": "世界回响",
    "achievement": "成就",
    "bonds": "羁绊",
    "birthday": "生日",
    "rank_match": "排位",
}
HONOR_RARITY_CN: dict[str, str] = {
    "low": "铜",
    "middle": "银",
    "high": "金",
    "highest": "彩",
}
_HONOR_RARITY_ORDER = {"highest": 4, "high": 3, "middle": 2, "low": 1}
_FC_AP_MISSION_MAP: dict[str, tuple[str, bool]] = {
    "easy_full_combo": ("easy", False),
    "normal_full_combo": ("normal", False),
    "hard_full_combo": ("hard", False),
    "expert_full_combo": ("expert", False),
    "master_full_combo": ("master", False),
    "master_full_perfect": ("master", True),
    "append_full_combo": ("append", False),
    "append_full_perfect": ("append", True),
}
_HONOR_MISSION_LOCK = threading.Lock()
_HONOR_MISSION_CACHE: dict[str, tuple[tuple[Any, ...], dict[tuple[int, int], str], dict[str, list[str]]]] = {}


def _clean_desc(text: Any) -> str:
    return "".join(part.strip() for part in str(text or "").splitlines() if part.strip())


def _file_sig(store, name: str) -> tuple[int, int] | None:
    md = getattr(store, "master_dir", None)
    if md is None:
        return None
    p = md / f"{name}.json"
    if not p.is_file():
        return None
    st = p.stat()
    return (st.st_mtime_ns, st.st_size)


def _get_honor_mission_index(store) -> tuple[dict[tuple[int, int], str], dict[str, list[str]]]:
    """Build cached lookup tables to recover CN honors.json collapsed per-level wording."""
    cache_key = str(getattr(store, "master_dir", id(store)))
    sig = (_file_sig(store, "honorMissions"), _file_sig(store, "compactResourceBoxDetails"), _file_sig(store, "resourceBoxes"))
    if any(s is not None for s in sig):
        with _HONOR_MISSION_LOCK:
            hit = _HONOR_MISSION_CACHE.get(cache_key)
            if hit is not None and hit[0] == sig:
                return hit[1], hit[2]

    hm = store.get_table("honorMissions", required=False) or []
    grouped: dict[str, list[dict[str, Any]]] = {}
    for m in hm:
        if isinstance(m, dict) and m.get("honorMissionType"):
            grouped.setdefault(str(m["honorMissionType"]), []).append(m)
    by_type: dict[str, list[str]] = {}
    for mt, lst in grouped.items():
        lst.sort(key=lambda x: (int(x.get("seq") or 0), int(x.get("requirement") or 0)))
        by_type[mt] = [_clean_desc(x.get("sentence")) for x in lst]

    box_to_honor: dict[int, tuple[int, int]] = {}
    rb = store.get_json("compactResourceBoxDetails", required=False) if hasattr(store, "get_json") else None
    if isinstance(rb, dict):
        enums = rb.get("__ENUM__") or rb.get("enums") or {}
        purp_list = enums.get("resourceBoxPurpose") or []
        type_list = enums.get("resourceType") or []
        if "mission_reward" in purp_list and "honor" in type_list:
            p_mission = purp_list.index("mission_reward")
            t_honor = type_list.index("honor")
            r_bid = rb.get("resourceBoxId") or ()
            r_rid = rb.get("resourceId") or ()
            r_purp = rb.get("resourceBoxPurpose") or ()
            r_lvl = rb.get("resourceLevel") or ()
            r_typ = rb.get("resourceType") or ()
            n_rows = min(len(r_bid), len(r_rid), len(r_purp), len(r_typ))
            for i in range(n_rows):
                if r_purp[i] == p_mission and r_typ[i] == t_honor and r_rid[i] is not None:
                    lv_val = r_lvl[i] if i < len(r_lvl) else None
                    box_to_honor[int(r_bid[i])] = (int(r_rid[i]), int(lv_val or 1))
    else:
        rb_list = store.get_table("resourceBoxes", required=False) or []
        for b in rb_list:
            if not isinstance(b, dict):
                continue
            if b.get("resourceBoxPurpose") not in ("mission_reward", "honor_mission_reward"):
                continue
            bid = b.get("id")
            if bid is None:
                continue
            for d in b.get("details") or ():
                if isinstance(d, dict) and d.get("resourceType") == "honor" and d.get("resourceId") is not None:
                    box_to_honor[int(bid)] = (int(d["resourceId"]), int(d.get("resourceLevel") or 1))

    exact_map: dict[tuple[int, int], str] = {}
    for m in hm:
        if not isinstance(m, dict):
            continue
        sent = _clean_desc(m.get("sentence"))
        if not sent:
            continue
        for rw in m.get("rewards") or ():
            if not isinstance(rw, dict) or rw.get("resourceBoxId") is None:
                continue
            key = box_to_honor.get(int(rw["resourceBoxId"]))
            if key is not None:
                exact_map[key] = sent

    new_sig = (_file_sig(store, "honorMissions"), _file_sig(store, "compactResourceBoxDetails"), _file_sig(store, "resourceBoxes"))
    if any(s is not None for s in new_sig):
        with _HONOR_MISSION_LOCK:
            _HONOR_MISSION_CACHE[cache_key] = (new_sig, exact_map, by_type)
    return exact_map, by_type


def resolve_honor_display(
    honor_id: int,
    level: int,
    honors_map: dict[int, dict[str, Any]],
    groups_map: dict[int, dict[str, Any]],
    mission_index: tuple[dict[tuple[int, int], str], dict[str, list[str]]],
    sq,
    *,
    allow_remote: bool = False,
    sub: bool = False,
    best_music_status: dict[tuple[int, str], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Resolve one honor with CN per-level wording recovery, rarity, assets, and FC/AP count."""
    hid = int(honor_id)
    lv = max(1, int(level or 1))
    h = honors_map.get(hid) or {}
    g = groups_map.get(int(h.get("groupId") or 0)) or {}
    levels = [r for r in (h.get("levels") or ()) if isinstance(r, dict)]
    lv_row = next((r for r in levels if int(r.get("level") or 0) == lv), None)
    if lv_row is None and levels:
        lv_row = levels[-1]

    r_raw = str((lv_row or {}).get("honorRarity") or h.get("honorRarity") or "low").lower()
    r_lbl = HONOR_RARITY_CN.get(r_raw, "铜")
    t_raw = str(g.get("honorType") or "achievement").lower()
    t_lbl = HONOR_TYPE_CN.get(t_raw, "其他")

    lv_ab = str((lv_row or {}).get("assetbundleName") or h.get("assetbundleName") or "").strip()
    g_bg = str(g.get("backgroundAssetbundleName") or "").strip()
    bg_ab = g_bg or lv_ab
    rank_ab = lv_ab if (g_bg and lv_ab) else ""

    raw_descs = {_clean_desc(r.get("description")) for r in levels}
    is_collapsed = len(levels) > 1 and len(raw_descs) <= 1
    exact_map, by_type = mission_index
    desc = ""
    mtype = str(h.get("honorMissionType") or "")
    if is_collapsed:
        desc = exact_map.get((hid, lv), "")
        if not desc and mtype and mtype in by_type:
            seq_list = by_type[mtype]
            if 1 <= lv <= len(seq_list):
                desc = seq_list[lv - 1]
    if not desc:
        desc = _clean_desc((lv_row or {}).get("description"))
    if not desc and levels:
        desc = _clean_desc(levels[-1].get("description"))

    fc_ap_count: int | None = None
    fc_ap_tag = ""
    if best_music_status is not None and mtype in _FC_AP_MISSION_MAP:
        want_diff, want_ap = _FC_AP_MISSION_MAP[mtype]
        fc_ap_tag = "AP" if want_ap else "FC"
        if want_ap:
            fc_ap_count = sum(1 for (_, dk), rec in best_music_status.items() if dk == want_diff and rec.get("status") == "ap")
        else:
            fc_ap_count = sum(1 for (_, dk), rec in best_music_status.items() if dk == want_diff and rec.get("status") in ("fc", "ap"))

    return {
        "id": hid,
        "name": str(h.get("name") or f"称号 #{hid}").strip(),
        "level": lv,
        "max_level": len(levels) or lv,
        "rarity": r_raw,
        "rarity_label": r_lbl,
        "type": t_raw,
        "type_label": t_lbl,
        "description": desc,
        "is_bonds": False,
        "is_sub": bool(sub),
        "bg_urls": sq.honor_bg_urls(bg_ab, sub=sub) if (allow_remote and bg_ab) else (),
        "rank_urls": sq.honor_rank_urls(rank_ab, sub=sub) if (allow_remote and rank_ab) else (),
        "fc_ap_count": fc_ap_count,
        "fc_ap_tag": fc_ap_tag,
    }


def resolve_profile_honors(
    suite: dict[str, Any],
    store,
    conf: dict[str, Any],
    sq,
    *,
    best_music_status: dict[tuple[int, str], dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Resolve up to 3 equipped userProfileHonors slots (normal & bonds)."""
    raw_slots = [r for r in (suite.get("userProfileHonors") or ()) if isinstance(r, dict) and r.get("honorId") is not None]
    if not raw_slots:
        return []
    raw_slots.sort(key=lambda r: int(r.get("seq") or 99))
    raw_slots = raw_slots[:3]

    allow_remote = bool(conf.get("query_remote_assets", False))
    honors_map = {int(h["id"]): h for h in store.get_table("honors", required=False) if isinstance(h, dict) and h.get("id") is not None}
    groups_map = {int(g["id"]): g for g in store.get_table("honorGroups", required=False) if isinstance(g, dict) and g.get("id") is not None}
    mission_index = _get_honor_mission_index(store)

    has_bonds = any(str(r.get("profileHonorType") or "").lower() == "bonds" for r in raw_slots)
    bonds_map: dict[int, dict[str, Any]] = {}
    words_map: dict[int, tuple[str, str]] = {}
    cu_info: dict[int, tuple[int, str]] = {}
    if has_bonds:
        for bh in store.get_table("bondsHonors", required=False) or ():
            if isinstance(bh, dict) and bh.get("id") is not None:
                bonds_map[int(bh["id"])] = bh
        for bw in store.get_table("bondsHonorWords", required=False) or ():
            if isinstance(bw, dict) and bw.get("id") is not None:
                words_map[int(bw["id"])] = (str(bw.get("name") or ""), str(bw.get("assetbundleName") or ""))
        for cu in store.get_table("gameCharacterUnits", required=False) or ():
            if isinstance(cu, dict) and cu.get("id") is not None and cu.get("gameCharacterId") is not None:
                cu_info[int(cu["id"])] = (int(cu["gameCharacterId"]), str(cu.get("unit") or "").strip().lower())

    def _resolve_unit_vs(cand_uid: int, pair_uid: int) -> int:
        c_info = cu_info.get(cand_uid)
        p_info = cu_info.get(pair_uid)
        if not c_info or not p_info or c_info[0] < 21 or not p_info[1] or p_info[1] == "piapro":
            return cand_uid
        for uid, (gcid, u_name) in cu_info.items():
            if 27 <= uid <= 56 and gcid == c_info[0] and u_name == p_info[1]:
                return uid
        return cand_uid

    out: list[dict[str, Any]] = []
    for idx, row in enumerate(raw_slots):
        is_sub = idx > 0
        hid = int(row["honorId"])
        lv = max(1, int(row.get("honorLevel") or row.get("level") or 1))
        ptype = str(row.get("profileHonorType") or "normal").lower()
        if ptype == "bonds":
            bh = bonds_map.get(hid) or {}
            r_raw = str(bh.get("honorRarity") or "low").lower()
            cu1 = int(bh.get("gameCharacterUnitId1") or 0)
            cu2 = int(bh.get("gameCharacterUnitId2") or 0)
            view_type = str(row.get("bondsHonorViewType") or "").strip().lower()
            if bh.get("configurableUnitVirtualSinger") and "unit_virtual_singer" in view_type:
                cu1, cu2 = _resolve_unit_vs(cu1, cu2), _resolve_unit_vs(cu2, cu1)
            if view_type.startswith("reverse"):
                cu1, cu2 = cu2, cu1
            cid1 = cu_info[cu1][0] if cu1 in cu_info else (cu1 if 1 <= cu1 <= 26 else 0)
            cid2 = cu_info[cu2][0] if cu2 in cu_info else (cu2 if 1 <= cu2 <= 26 else 0)
            wid = int(row.get("bondsHonorWordId") or 0)
            w_pair = words_map.get(wid) or ("", "")
            b_name = w_pair[0] or str(bh.get("name") or f"羁绊称号 #{hid}")
            w_ab = w_pair[1]
            lv_rows = [lr for lr in (bh.get("levels") or ()) if isinstance(lr, dict)]
            lv_desc = ""
            for lr in lv_rows:
                if int(lr.get("level") or 0) == lv:
                    lv_desc = _clean_desc(lr.get("description"))
                    break
            out.append({
                "id": hid,
                "name": b_name,
                "level": lv,
                "max_level": len(lv_rows) or lv,
                "rarity": r_raw,
                "rarity_label": HONOR_RARITY_CN.get(r_raw, "铜"),
                "type": "bonds",
                "type_label": "羁绊",
                "description": lv_desc or _clean_desc(bh.get("description")),
                "is_bonds": True,
                "is_sub": is_sub,
                "cid1": cid1 or None,
                "cid2": cid2 or None,
                "chara1_urls": sq.bonds_chara_urls(cu1) if (allow_remote and cu1 > 0 and hasattr(sq, "bonds_chara_urls")) else (),
                "chara2_urls": sq.bonds_chara_urls(cu2) if (allow_remote and cu2 > 0 and hasattr(sq, "bonds_chara_urls")) else (),
                "word_urls": sq.bonds_word_urls(w_ab, hid) if (allow_remote and not is_sub and w_ab and hasattr(sq, "bonds_word_urls")) else (),
                "bg_urls": (),
                "rank_urls": (),
                "fc_ap_count": None,
                "fc_ap_tag": "",
            })
        else:
            out.append(resolve_honor_display(
                hid, lv, honors_map, groups_map, mission_index, sq,
                allow_remote=allow_remote, sub=is_sub, best_music_status=best_music_status,
            ))
    return out


def _extract_user_honors(suite: dict[str, Any]) -> list[tuple[int, int]]:
    out: list[tuple[int, int]] = []
    for row in suite.get("userHonors") or ():
        if isinstance(row, dict) and row.get("honorId") is not None:
            out.append((int(row["honorId"]), int(row.get("level") or 1)))
        elif isinstance(row, list) and len(row) >= 2:
            try:
                out.append((int(row[0]), int(row[1] or 1)))
            except (TypeError, ValueError):
                continue
    return out


def _extract_challenge_stages(suite: dict[str, Any]) -> dict[int, int]:
    """Return {characterId: max stageRank} supporting dict & CN 6.4.0 compact list rows."""
    ranks: dict[int, int] = {}
    for row in suite.get("userChallengeLiveSoloStages") or ():
        cid = rk = None
        if isinstance(row, dict) and row.get("characterId") is not None:
            cid = int(row["characterId"])
            rk = int(row.get("rank") or 0)
        elif isinstance(row, list) and len(row) >= 4:
            try:
                cid = int(row[1])
                rk = int(row[3] or 0)
            except (TypeError, ValueError):
                continue
        if cid is not None and rk is not None and rk > ranks.get(cid, 0):
            ranks[cid] = rk
    return ranks


def _extract_user_area_items(suite: dict[str, Any]) -> dict[int, int]:
    """Merge flat userAreaItems and nested userAreas[].areaItems into {areaItemId: max_level}."""
    levels: dict[int, int] = {}
    for row in suite.get("userAreaItems") or ():
        if isinstance(row, dict) and row.get("areaItemId") is not None:
            aid, lv = int(row["areaItemId"]), int(row.get("level") or 0)
            if lv > levels.get(aid, 0):
                levels[aid] = lv
    for area in suite.get("userAreas") or ():
        if not isinstance(area, dict):
            continue
        for row in area.get("areaItems") or ():
            if isinstance(row, dict) and row.get("areaItemId") is not None:
                aid, lv = int(row["areaItemId"]), int(row.get("level") or 0)
                if lv > levels.get(aid, 0):
                    levels[aid] = lv
    return levels


def handle_box(arg: str, store, conf: dict[str, Any], av_dir, at_dir, sq) -> dict[str, Any]:
    suite, sync_time = sq.load_cn_suite(
        conf.get("query_suite_path"),
        aes_config_path=conf.get("query_suite_aes_config_path"),
        schema_path=conf.get("query_schema_path"),
    )
    gd = suite.get("userGamedata") or {}
    name = str(gd.get("name") or "国服玩家")
    user_cards: dict[int, dict[str, Any]] = {}
    for uc in suite.get("userCards") or ():
        if isinstance(uc, dict) and uc.get("cardId") is not None:
            user_cards[int(uc["cardId"])] = uc

    want_char = want_unit = want_attr = want_rarity = None
    want_owned: bool | None = None
    filter_parts: list[str] = []
    for t in sq._parse_tokens(arg):
        tl = t.lower()
        if tl in ("已持有", "持有", "拥有", "owned"):
            want_owned = True
            filter_parts.append("已持有")
        elif tl in ("未持有", "缺少", "缺失", "unowned"):
            want_owned = False
            filter_parts.append("未持有")
        elif tl in sq.RARITY_ALIASES and want_rarity is None:
            want_rarity = sq.RARITY_ALIASES[tl]
            filter_parts.append(sq.RARITY_DISPLAY.get(want_rarity, t))
        elif tl in sq.ATTR_ALIASES and want_attr is None:
            want_attr = sq.ATTR_ALIASES[tl]
            filter_parts.append(sq.ATTR_DISPLAY.get(want_attr, t))
        elif tl in sq.UNIT_ALIASES and want_unit is None:
            want_unit = sq.UNIT_ALIASES[tl]
            filter_parts.append(sq.UNIT_DISPLAY.get(want_unit, t))
        elif tl in sq.CHARACTER_ALIASES and want_char is None:
            want_char = sq.CHARACTER_ALIASES[tl]
            filter_parts.append(sq.CHARACTER_INFO[want_char][1])

    allow_remote = bool(conf.get("query_remote_assets", False))
    cards = sorted(store.get_table("cards"), key=lambda c: (int(c.get("releaseAt") or 0), int(c.get("id") or 0)), reverse=True)
    matched = []
    owned_cnt = 0
    for c in cards:
        cid = int(c.get("characterId") or 0)
        card_id = int(c.get("id") or 0)
        if want_char is not None and cid != want_char:
            continue
        if want_unit is not None and sq._card_unit(c) != want_unit:
            continue
        if want_attr is not None and str(c.get("attr") or "").lower() != want_attr:
            continue
        if want_rarity is not None and str(c.get("cardRarityType") or "") != want_rarity:
            continue
        uc = user_cards.get(card_id)
        is_owned = uc is not None
        if want_owned is not None and is_owned != want_owned:
            continue
        if is_owned:
            owned_cnt += 1
        rarity = str(c.get("cardRarityType") or "")
        has_trained = rarity in ("rarity_3", "rarity_4")
        ab = str(c.get("assetbundleName") or "").strip()
        matched.append({
            "id": card_id,
            "character_id": cid,
            "character": sq.CHARACTER_INFO.get(cid, ("", "", ""))[1],
            "title": str(c.get("prefix") or "未命名"),
            "rarity": rarity,
            "attr": str(c.get("attr") or ""),
            "owned": is_owned,
            "level": (uc or {}).get("level") or "-",
            "master_rank": int((uc or {}).get("masterRank") or 0),
            "has_trained": has_trained,
            "normal_thumb": sq.card_thumb_urls(ab, trained=False) if (allow_remote and ab) else None,
            "trained_thumb": sq.card_thumb_urls(ab, trained=True) if (allow_remote and ab and has_trained) else None,
        })

    payload = {
        "name": name,
        "filter_label": " ".join(filter_parts) if filter_parts else "全部卡牌",
        "cards": matched[:40],
        "owned_count": owned_cnt,
        "total_count": len(matched),
        "sync_time": sync_time,
        "thumb_cache_dir": sq._thumb_cache_dir(conf),
    }
    img = _QR2.render_card_box(payload, avatar_dir=av_dir, attr_dir=at_dir, allow_remote=allow_remote)
    return {"image_bytes": img, "image_name": "card_box.png",
            "text": f"{name} 查箱（{payload['filter_label']}）：持有 {owned_cnt}/{len(matched)}"}


def handle_honors(arg: str, store, conf: dict[str, Any], av_dir, at_dir, sq) -> dict[str, Any]:
    suite, sync_time = sq.load_cn_suite(
        conf.get("query_suite_path"),
        aes_config_path=conf.get("query_suite_aes_config_path"),
        schema_path=conf.get("query_schema_path"),
    )
    gd = suite.get("userGamedata") or {}
    name = str(gd.get("name") or "国服玩家")
    rank = int(gd.get("rank") or 0)
    owned = _extract_user_honors(suite)

    honors_map = {int(h["id"]): h for h in store.get_table("honors", required=False) if isinstance(h, dict) and h.get("id") is not None}
    groups_map = {int(g["id"]): g for g in store.get_table("honorGroups", required=False) if isinstance(g, dict) and g.get("id") is not None}
    mission_index = _get_honor_mission_index(store)
    allow_remote = bool(conf.get("query_remote_assets", False))
    try:
        best_music = sq._build_best_music_status(suite)
    except Exception:
        best_music = None

    rarity_counts = {"彩": 0, "金": 0, "银": 0, "铜": 0}
    type_counts: dict[str, int] = {}
    kw = arg.strip().lower()
    rows = []
    for hid, lv in owned:
        item = resolve_honor_display(
            hid, lv, honors_map, groups_map, mission_index, sq,
            allow_remote=allow_remote, sub=False, best_music_status=best_music,
        )
        r_lbl = item["rarity_label"]
        t_lbl = item["type_label"]
        rarity_counts[r_lbl] = rarity_counts.get(r_lbl, 0) + 1
        type_counts[t_lbl] = type_counts.get(t_lbl, 0) + 1

        if kw and kw not in item["name"].lower() and kw not in item["description"].lower() and kw not in t_lbl and kw not in r_lbl:
            continue
        rows.append(item)

    rows.sort(key=lambda x: (-_HONOR_RARITY_ORDER.get(x["rarity"], 0), -x["level"], -x["id"]))
    payload = {
        "name": name,
        "rank": rank,
        "total_owned": len(owned),
        "filter_label": arg.strip() or "全部称号",
        "rarity_counts": rarity_counts,
        "type_counts": type_counts,
        "items": rows[:16],
        "sync_time": sync_time,
        "thumb_cache_dir": sq._thumb_cache_dir(conf),
    }
    img = _QR2.render_honors_card(payload, avatar_dir=av_dir, attr_dir=at_dir, allow_remote=allow_remote)
    return {"image_bytes": img, "image_name": "honors.png",
            "text": f"{name} 共持有 {len(owned)} 枚称号"}


def handle_border_predict(
    arg: str,
    store,
    border_client,
    conf: dict[str, Any],
    av_dir,
    at_dir,
    sq,
) -> dict[str, Any]:
    del conf
    event_id: int | None = None
    want_ranks: list[int] = []
    for tok in sq._parse_tokens(arg):
        tl = tok.lower()
        if tl.startswith("event") and tl[5:].isdigit():
            event_id = int(tl[5:])
        elif tl.isdigit():
            val = int(tl)
            if val > 0 and val not in want_ranks:
                want_ranks.append(val)

    events = store.get_table("events", required=False)
    cur_ev = None
    if event_id is None:
        cur_ev = sq._pick_current_event(events, int(time.time() * 1000))
        if cur_ev is None:
            return {"text": "暂未获取到当前国服活动信息，请稍后再试或指定活动编号。"}
        event_id = int(cur_ev["id"])
    else:
        cur_ev = next((e for e in events if int(e.get("id") or 0) == event_id), None)
    event_name = str((cur_ev or {}).get("name") or f"活动 #{event_id}")

    try:
        data = border_client.fetch(event_id)
    except RuntimeError as exc:
        return {"text": str(exc)}

    all_items = data["items"]
    rset = set(want_ranks) if want_ranks else set(sq.DEFAULT_BORDER_RANKS)
    chosen = [it for it in all_items if it["rank"] in rset] or all_items[:10]

    pred_rows = []
    for it in chosen:
        if it.get("prediction"):
            p_val = int(it["prediction"])
            pred_rows.append({
                "rank": it["rank"],
                "score": it["score"],
                "prediction": p_val,
                "delta": p_val - int(it["score"]),
            })
    if not pred_rows:
        if want_ranks:
            return {"text": f"国服活动 #{event_id}（{event_name}）所选档位暂无预测，请稍后再试。"}
        return {"text": f"国服活动 #{event_id}（{event_name}）暂无预测，请稍后再试。"}

    payload = {
        "event_id": event_id,
        "event_name": event_name,
        "updated_at": data["updated_at"],
        "source": data["source"],
        "window_label": "社区预测值",
        "items": pred_rows,
    }
    img = _QR2.render_border_predict_card(payload, avatar_dir=av_dir, attr_dir=at_dir)
    return {"image_bytes": img, "image_name": f"predict_{event_id}.png", "text": f"国服活动 #{event_id} 结活预测"}


def handle_challenge(store, conf: dict[str, Any], av_dir, at_dir, sq) -> dict[str, Any]:
    suite, sync_time = sq.load_cn_suite(
        conf.get("query_suite_path"),
        aes_config_path=conf.get("query_suite_aes_config_path"),
        schema_path=conf.get("query_schema_path"),
    )
    gd = suite.get("userGamedata") or {}
    name = str(gd.get("name") or "国服玩家")
    scores = {int(r["characterId"]): int(r.get("highScore") or 0)
              for r in (suite.get("userChallengeLiveSoloResults") or ())
              if isinstance(r, dict) and r.get("characterId") is not None}
    stage_ranks = _extract_challenge_stages(suite)

    rewards_by_char: dict[int, list[int]] = {}
    for rw in store.get_table("challengeLiveHighScoreRewards", required=False):
        if isinstance(rw, dict) and rw.get("characterId") is not None and rw.get("highScore") is not None:
            rewards_by_char.setdefault(int(rw["characterId"]), []).append(int(rw["highScore"]))

    rows = []
    total_score = 0
    total_rem = 0
    for cid in range(1, 27):
        hs = scores.get(cid, 0)
        total_score += hs
        thresholds = sorted(rewards_by_char.get(cid) or ())
        if thresholds:
            cap = thresholds[-1]
            rem = sum(1 for t in thresholds if t > hs)
        else:
            cap = 1000000
            rem = 0 if hs >= cap else 1
        total_rem += rem
        rows.append({
            "character_id": cid,
            "name": sq.CHARACTER_INFO[cid][1],
            "high_score": hs,
            "stage_rank": stage_ranks.get(cid, 0),
            "cap_score": cap,
            "remaining_tiers": rem,
        })
    rows.sort(key=lambda x: (-x["high_score"], x["character_id"]))
    payload = {
        "name": name,
        "total_score": total_score,
        "remaining_rewards": total_rem,
        "characters": rows,
        "sync_time": sync_time,
    }
    img = _QR2.render_challenge_card(payload, avatar_dir=av_dir, attr_dir=at_dir)
    return {"image_bytes": img, "image_name": "challenge_live.png",
            "text": f"{name} 每日挑战总最高分 {total_score:,}"}


def handle_power_bonus(store, conf: dict[str, Any], av_dir, at_dir, sq) -> dict[str, Any]:
    suite, sync_time = sq.load_cn_suite(
        conf.get("query_suite_path"),
        aes_config_path=conf.get("query_suite_aes_config_path"),
        schema_path=conf.get("query_schema_path"),
    )
    gd = suite.get("userGamedata") or {}
    name = str(gd.get("name") or "国服玩家")
    item_levels = _extract_user_area_items(suite)
    level_rows = {
        (int(r["areaItemId"]), int(r["level"])): r
        for r in store.get_table("areaItemLevels", required=False)
        if isinstance(r, dict) and r.get("areaItemId") is not None and r.get("level") is not None
    }
    char_ranks = {
        int(r["characterId"]): int(r.get("characterRank") or 0)
        for r in (suite.get("userCharacters") or ())
        if isinstance(r, dict) and r.get("characterId") is not None
    }

    attr_b = {k: 0.0 for k in ("cute", "cool", "pure", "happy", "mysterious")}
    unit_b = {k: 0.0 for k in ("light_sound", "idol", "street", "theme_park", "school_refusal", "piapro")}
    char_item_b = {cid: 0.0 for cid in range(1, 27)}

    for aid, lv in item_levels.items():
        row = level_rows.get((aid, lv))
        if not row:
            continue
        bonus = float(row.get("power1BonusRate") or 0.0)
        t_attr = str(row.get("targetCardAttr") or "any").lower()
        t_unit = sq.normalize_unit(row.get("targetUnit") or "any")
        t_cid = row.get("targetGameCharacterId")
        if t_attr in attr_b:
            attr_b[t_attr] += bonus
        elif t_unit in unit_b:
            unit_b[t_unit] += bonus
        elif t_cid is not None and int(t_cid) in char_item_b:
            char_item_b[int(t_cid)] += bonus

    chars = []
    for cid in range(1, 27):
        full_name, short_name, ukey = sq.CHARACTER_INFO[cid]
        cr = char_ranks.get(cid, 0)
        ib = char_item_b[cid] + unit_b.get(ukey, 0.0)
        rb = cr * 0.1
        chars.append({
            "character_id": cid,
            "name": short_name,
            "full_name": full_name,
            "char_rank": cr,
            "item_bonus": ib,
            "rank_bonus": rb,
            "total_bonus": ib + rb,
        })
    avg_rank = sum(c["char_rank"] for c in chars) / 26.0
    payload = {
        "name": name,
        "area_item_count": len(item_levels),
        "avg_char_rank": avg_rank,
        "attr_bonuses": attr_b,
        "unit_bonuses": unit_b,
        "characters": chars,
        "sync_time": sync_time,
    }
    img = _QR2.render_power_bonus_card(payload, avatar_dir=av_dir, attr_dir=at_dir)
    return {"image_bytes": img, "image_name": "power_bonus.png", "text": f"{name} 综合力加成一览"}


def handle_bonds(arg: str, store, conf: dict[str, Any], av_dir, at_dir, sq) -> dict[str, Any]:
    suite, sync_time = sq.load_cn_suite(
        conf.get("query_suite_path"),
        aes_config_path=conf.get("query_suite_aes_config_path"),
        schema_path=conf.get("query_schema_path"),
    )
    gd = suite.get("userGamedata") or {}
    name = str(gd.get("name") or "国服玩家")
    bonds_map = {
        int(b["groupId"]): (int(b["characterId1"]), int(b["characterId2"]))
        for b in store.get_table("bonds", required=False)
        if isinstance(b, dict) and b.get("groupId") is not None and b.get("characterId1") and b.get("characterId2")
    }
    want_char = None
    filter_lbl = "全部组合"
    for t in sq._parse_tokens(arg):
        tl = t.lower()
        if tl in sq.CHARACTER_ALIASES:
            want_char = sq.CHARACTER_ALIASES[tl]
            filter_lbl = sq.CHARACTER_INFO[want_char][1]
            break

    pairs = []
    for row in suite.get("userBonds") or ():
        if not isinstance(row, dict) or row.get("bondsGroupId") is None:
            continue
        gid = int(row["bondsGroupId"])
        pair = bonds_map.get(gid)
        if pair is None:
            c1 = (gid // 100) % 100
            c2 = gid % 100
            if 1 <= c1 <= 26 and 1 <= c2 <= 26:
                pair = (c1, c2)
            else:
                continue
        c1, c2 = pair
        if want_char is not None and want_char not in (c1, c2):
            continue
        pairs.append({
            "group_id": gid,
            "cid1": c1,
            "cid2": c2,
            "name1": sq.CHARACTER_INFO.get(c1, ("?", "?", ""))[1],
            "name2": sq.CHARACTER_INFO.get(c2, ("?", "?", ""))[1],
            "rank": int(row.get("rank") or 0),
        })
    pairs.sort(key=lambda x: (-x["rank"], x["cid1"], x["cid2"]))
    payload = {
        "name": name,
        "filter_label": filter_lbl,
        "total_pairs": len(pairs),
        "pairs": pairs[:24],
        "sync_time": sync_time,
    }
    img = _QR2.render_bonds_card(payload, avatar_dir=av_dir, attr_dir=at_dir)
    return {"image_bytes": img, "image_name": "bonds.png", "text": f"{name} 角色羁绊等级（{filter_lbl}）"}


def handle_leader_count(store, conf: dict[str, Any], av_dir, at_dir, sq) -> dict[str, Any]:
    del store
    suite, sync_time = sq.load_cn_suite(
        conf.get("query_suite_path"),
        aes_config_path=conf.get("query_suite_aes_config_path"),
        schema_path=conf.get("query_schema_path"),
    )
    gd = suite.get("userGamedata") or {}
    name = str(gd.get("name") or "国服玩家")
    counts = {cid: 0 for cid in range(1, 27)}
    for row in suite.get("userCharacterMissionV2s") or ():
        if not isinstance(row, dict):
            continue
        if str(row.get("characterMissionType") or "") == "play_live":
            cid = row.get("characterId")
            if cid is not None and int(cid) in counts:
                counts[int(cid)] = max(counts[int(cid)], int(row.get("progress") or 0))
    rows = [
        {"character_id": cid, "name": sq.CHARACTER_INFO[cid][1], "count": counts[cid]}
        for cid in range(1, 27)
    ]
    rows.sort(key=lambda x: (-x["count"], x["character_id"]))
    total_plays = sum(r["count"] for r in rows)
    payload = {"name": name, "total_plays": total_plays, "characters": rows, "sync_time": sync_time}
    img = _QR2.render_leader_count_card(payload, avatar_dir=av_dir, attr_dir=at_dir)
    return {"image_bytes": img, "image_name": "leader_count.png",
            "text": f"{name} 角色队长演出累计 {total_plays:,} 次"}


def handle_cr_missions(arg: str, store, conf: dict[str, Any], av_dir, at_dir, sq) -> dict[str, Any]:
    tokens = sq._parse_tokens(arg)
    want_char = None
    for t in tokens:
        tl = t.lower()
        if tl in sq.CHARACTER_ALIASES:
            want_char = sq.CHARACTER_ALIASES[tl]
            break
    if want_char is None:
        return {"text": "请指定要查询的角色，例如：cr任务 miku 或 角色等级任务 瑞希"}

    suite, sync_time = sq.load_cn_suite(
        conf.get("query_suite_path"),
        aes_config_path=conf.get("query_suite_aes_config_path"),
        schema_path=conf.get("query_schema_path"),
    )
    gd = suite.get("userGamedata") or {}
    name = str(gd.get("name") or "国服玩家")
    char_rank = 0
    for row in suite.get("userCharacters") or ():
        if isinstance(row, dict) and int(row.get("characterId") or 0) == want_char:
            char_rank = int(row.get("characterRank") or 0)
            break

    pg_reqs: dict[int, list[int]] = {}
    for pg in store.get_table("characterMissionV2ParameterGroups", required=False):
        if isinstance(pg, dict) and pg.get("id") is not None and pg.get("requirement") is not None:
            pg_reqs.setdefault(int(pg["id"]), []).append(int(pg["requirement"]))
    for k in pg_reqs:
        pg_reqs[k].sort()

    # Map (characterId, missionType) -> parameterGroupId
    meta_pg: dict[tuple[int, str], int] = {}
    for cm in store.get_table("characterMissionV2s", required=False):
        if not isinstance(cm, dict) or cm.get("characterId") is None:
            continue
        key = (int(cm["characterId"]), str(cm.get("characterMissionType") or ""))
        if cm.get("parameterGroupId") is not None:
            meta_pg[key] = int(cm["parameterGroupId"])

    missions_out = []
    seen_types: set[str] = set()
    for row in suite.get("userCharacterMissionV2s") or ():
        if not isinstance(row, dict) or int(row.get("characterId") or 0) != want_char:
            continue
        mtype = str(row.get("characterMissionType") or "")
        if not mtype or mtype in seen_types:
            continue
        seen_types.add(mtype)
        prog = int(row.get("progress") or 0)
        pg_id = meta_pg.get((want_char, mtype))
        reqs = pg_reqs.get(pg_id, []) if pg_id is not None else []
        next_req = next((r for r in reqs if r > prog), 0)
        done_all = bool(reqs) and next_req == 0
        missions_out.append({
            "label": MISSION_TYPE_CN.get(mtype, "其他角色任务"),
            "progress": prog,
            "next_req": next_req,
            "done_all": done_all,
        })

    payload = {
        "name": name,
        "character_id": want_char,
        "character": sq.CHARACTER_INFO[want_char][0],
        "char_rank": char_rank,
        "missions": missions_out,
        "sync_time": sync_time,
    }
    img = _QR2.render_cr_mission_card(payload, avatar_dir=av_dir, attr_dir=at_dir)
    return {"image_bytes": img, "image_name": f"cr_{want_char}.png",
            "text": f"{payload['character']} 角色等级任务（Lv.{char_rank}）"}


# Verified against CN haruki-sekai-sc-master compactResourceBoxDetails.json (IDs 1..28):
# 1..4 = score_rank (C/B/A/S); 5..28 = combo tiers 1..4 per difficulty.
SCORE_RANK_ACHIEVEMENTS: tuple[tuple[int, int], ...] = (
    (1, 10), (2, 20), (3, 30), (4, 50),
)
COMBO_ACHIEVEMENTS_BY_DIFF: dict[str, tuple[tuple[int, str, int], ...]] = {
    "easy": ((5, "coin", 500), (6, "coin", 1000), (7, "coin", 2000), (8, "coin", 5000)),
    "normal": ((9, "coin", 1000), (10, "coin", 2000), (11, "coin", 4000), (12, "coin", 10000)),
    "hard": ((13, "coin", 1500), (14, "coin", 3000), (15, "coin", 6000), (16, "jewel", 50)),
    "expert": ((17, "coin", 2000), (18, "coin", 4000), (19, "jewel", 20), (20, "jewel", 50)),
    "master": ((21, "coin", 3000), (22, "coin", 6000), (23, "jewel", 20), (24, "jewel", 50)),
    "append": ((25, "coin", 3000), (26, "coin", 6000), (27, "piece", 5), (28, "piece", 10)),
}
_REWARD_DIFF_ORDER = ("easy", "normal", "hard", "expert", "master", "append")


def _extract_music_achievements(suite: dict[str, Any]) -> set[tuple[int, int]]:
    done: set[tuple[int, int]] = set()
    cma = suite.get("compactUserMusicAchievements")
    if isinstance(cma, dict):
        mids = cma.get("musicId") or ()
        aids = cma.get("musicAchievementId") or ()
        for mid, aid in zip(mids, aids):
            if mid is not None and aid is not None:
                try:
                    done.add((int(mid), int(aid)))
                except (TypeError, ValueError):
                    continue
    for row in suite.get("userMusicAchievements") or ():
        if isinstance(row, dict) and row.get("musicId") is not None and row.get("musicAchievementId") is not None:
            try:
                done.add((int(row["musicId"]), int(row["musicAchievementId"])))
            except (TypeError, ValueError):
                continue
    return done


def handle_music_rewards(store, conf: dict[str, Any], av_dir, at_dir, sq) -> dict[str, Any]:
    suite, sync_time = sq.load_cn_suite(
        conf.get("query_suite_path"),
        aes_config_path=conf.get("query_suite_aes_config_path"),
        schema_path=conf.get("query_schema_path"),
    )
    gd = suite.get("userGamedata") or {}
    name = str(gd.get("name") or "国服玩家")
    rank = int(gd.get("rank") or 0)

    # Active deck leader avatar
    leader_cid = None
    active_deck_id = gd.get("deck")
    decks = suite.get("userDecks") or ()
    deck_obj = next((d for d in decks if isinstance(d, dict) and d.get("deckId") == active_deck_id), None)
    if deck_obj is None and decks:
        deck_obj = decks[0]
    if isinstance(deck_obj, dict):
        first_card_id = deck_obj.get("leader") or deck_obj.get("member1")
        if first_card_id:
            cards_map = {int(c["id"]): c for c in store.get_table("cards", required=False) if isinstance(c, dict) and c.get("id") is not None}
            cm = cards_map.get(int(first_card_id))
            if cm and cm.get("characterId") is not None:
                leader_cid = int(cm["characterId"])

    musics = store.get_table("musics", required=False)
    diffs = store.get_table("musicDifficulties", required=False)
    now_ms = int(time.time() * 1000)
    released_ids = {
        int(m["id"]) for m in musics
        if isinstance(m, dict) and m.get("id") is not None and int(m.get("publishedAt") or 0) <= now_ms
    }
    done_pairs = _extract_music_achievements(suite)

    playable_music_ids: set[int] = set()
    by_diff_lvl: dict[str, dict[int, dict[str, int]]] = {dk: {} for dk in _REWARD_DIFF_ORDER}
    tot_coin = tot_jewel = tot_piece = 0

    for df in diffs:
        if not isinstance(df, dict) or df.get("musicId") is None:
            continue
        mid = int(df["musicId"])
        if mid not in released_ids:
            continue
        dk = str(df.get("musicDifficulty") or "").strip().lower()
        achs = COMBO_ACHIEVEMENTS_BY_DIFF.get(dk)
        if not achs:
            continue
        playable_music_ids.add(mid)
        lvl = int(df.get("playLevel") or 0)
        bucket = by_diff_lvl[dk].setdefault(lvl, {"level": lvl, "coin": 0, "jewel": 0, "piece": 0, "fc": 0, "total": 0})
        bucket["total"] += 1
        for aid, rtype, qty in achs:
            if (mid, aid) not in done_pairs:
                bucket[rtype] += qty
                if rtype == "coin":
                    tot_coin += qty
                elif rtype == "jewel":
                    tot_jewel += qty
                elif rtype == "piece":
                    tot_piece += qty
        if (mid, achs[-1][0]) in done_pairs:
            bucket["fc"] += 1

    rank_jewel = 0
    for mid in playable_music_ids:
        for aid, qty in SCORE_RANK_ACHIEVEMENTS:
            if (mid, aid) not in done_pairs:
                rank_jewel += qty

    difficulties_out = []
    for dk in _REWARD_DIFF_ORDER:
        lvl_map = by_diff_lvl[dk]
        levels = [lvl_map[k] for k in sorted(lvl_map)]
        if not levels:
            continue
        difficulties_out.append({
            "difficulty": dk,
            "levels": levels,
            "totals": {
                "coin": sum(x["coin"] for x in levels),
                "jewel": sum(x["jewel"] for x in levels),
                "piece": sum(x["piece"] for x in levels),
                "fc": sum(x["fc"] for x in levels),
                "total": sum(x["total"] for x in levels),
            },
        })

    payload = {
        "name": name,
        "rank": rank,
        "leader_character_id": leader_cid,
        "song_count": len(playable_music_ids),
        "totals": {
            "coin": tot_coin,
            "jewel": tot_jewel,
            "piece": tot_piece,
            "rank_jewel": rank_jewel,
        },
        "difficulties": difficulties_out,
        "sync_time": sync_time,
    }
    if conf.get("reward_icon_dir"):
        payload["reward_icon_dir"] = conf["reward_icon_dir"]
    img = _QR2.render_music_rewards_card(payload, avatar_dir=av_dir, attr_dir=at_dir)
    return {
        "image_bytes": img,
        "image_name": "music_rewards.png",
        "text": (
            f"{name} 打歌剩余奖励：硬币 {tot_coin:,} · 水晶 {tot_jewel:,}"
            f" · 心愿碎片 {tot_piece:,} · 评级水晶 {rank_jewel:,}"
        ),
    }

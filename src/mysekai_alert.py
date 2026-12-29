# -*- coding: utf-8 -*-
"""MySekai rare material & birthday delivery QQ alert watcher (V1)."""
from __future__ import annotations

import argparse
import json
import logging
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

if __package__:
    from . import _common as C
else:
    import _common as C

BASE_DIR = Path(__file__).resolve().parent.parent
STATE_PATH = BASE_DIR / "mysekai_alert_state.json"
STATUS_PATH = BASE_DIR / "mysekai_alert_status.json"
CONFIG_PATH = BASE_DIR / "config.json"
DEFAULT_SOURCE_PATH = BASE_DIR / "data" / "mysekai-state.json"
DEFAULT_MASTER_PATH = BASE_DIR / "data" / "master.json"
DEFAULT_POLL_SEC = 2
DEFAULT_WATCH_IDS = (12, 5, 20)

SITE_NAMES = {5: "初始空地", 6: "心愿沙滩", 7: "烂漫花田", 8: "忘却之所"}
DEFAULT_MATERIAL_NAMES = {12: "钻石", 5: "夕桐", 20: "四叶草"}
FIXTURE_TYPE_LABELS = {
    "wood": "🌲木材", "mineral": "🪨矿石", "plant": "🌸植物", "birthday_plant": "💐生日祝福花",
    "toolbox": "🧰工具箱", "treasure_box_transport": "🎁宝箱·运输", "treasure_box_fixed": "🎁宝箱·固定",
    "driftage": "🍃漂流物", "tone": "🎵音色", "other": "✨其他",
}
UNCOLLECTED_DROP_STATUSES = frozenset({"before_drop", "spawned", "", None})
_CMD_RE = re.compile(r"^/?烤森监听(?:\s+(.*))?$", flags=re.IGNORECASE)
_TOKEN_SPLIT_RE = re.compile(r"[\s,，、]+")
_TOGGLE_ACTIONS = {
    "开": ("paused", False, "已开启监听 ✅"), "开启": ("paused", False, "已开启监听 ✅"), "on": ("paused", False, "已开启监听 ✅"),
    "关": ("paused", True, "已暂停监听 ⏸️"), "关闭": ("paused", True, "已暂停监听 ⏸️"),
    "off": ("paused", True, "已暂停监听 ⏸️"), "暂停": ("paused", True, "已暂停监听 ⏸️"),
    "回执开": ("notify_empty", True, "已开启生日浇水空回执 ✅"), "空结果开": ("notify_empty", True, "已开启生日浇水空回执 ✅"),
    "回执关": ("notify_empty", False, "已关闭生日浇水空回执"), "空结果关": ("notify_empty", False, "已关闭生日浇水空回执"),
}

log = logging.getLogger("allegro.mysekai_alert")
load_json = C.load_json
atomic_write = C.atomic_write
_MASTER_CACHE = {"key": None, "mats": None, "fixes": None, "labels": None}


def _get_qqbot():
    if __package__:
        from . import qqbot
        return qqbot
    import qqbot
    return qqbot


def load_master_lookup(master_path=None):
    """Load material names and harvest fixture types from master.json with stat caching."""
    path = Path(master_path or DEFAULT_MASTER_PATH)
    if not path.is_file():
        return dict(DEFAULT_MATERIAL_NAMES), {}
    try:
        st = path.stat()
        key = (str(path.resolve()), st.st_mtime_ns, st.st_size)
        if _MASTER_CACHE["key"] == key:
            return dict(_MASTER_CACHE["mats"]), dict(_MASTER_CACHE["fixes"])
        data = json.loads(path.read_text(encoding="utf-8"))
        mats = dict(DEFAULT_MATERIAL_NAMES)
        for row in data.get("mysekaiMaterials") or ():
            if isinstance(row, dict) and row.get("id") is not None and row.get("name"):
                mats[int(row["id"])] = str(row["name"])
        fixes, labels = {}, {}
        for row in data.get("mysekaiSiteHarvestFixtures") or ():
            if isinstance(row, dict) and row.get("id") is not None and row.get("mysekaiSiteHarvestFixtureType"):
                fid, ft = int(row["id"]), str(row["mysekaiSiteHarvestFixtureType"])
                fixes[fid] = ft
                labels[fid] = FIXTURE_TYPE_LABELS.get(ft, ft)
        _MASTER_CACHE.update(key=key, mats=mats, fixes=fixes, labels=labels)
        return dict(mats), dict(fixes)
    except Exception as exc:  # noqa: BLE001
        log.warning("读取烤森 master.json 失败，使用内置名称回退: %s", exc)
        return dict(DEFAULT_MATERIAL_NAMES), {}


def _normalize_watch_ids(raw):
    out, seen = [], set()
    for x in raw or ():
        try:
            v = int(x)
        except (TypeError, ValueError):
            continue
        if v > 0 and v not in seen:
            seen.add(v)
            out.append(v)
    return out


def resolve_watch_ids(config, state):
    for src in ((state or {}).get("watch_ids"), (config or {}).get("mysekai_watch_material_ids")):
        ids = _normalize_watch_ids(src)
        if ids:
            return ids
    return list(DEFAULT_WATCH_IDS)


def _resolve_fixture_labels(fix_map):
    if not fix_map:
        return {}
    cached = _MASTER_CACHE.get("fixes")
    if cached is not None and len(fix_map) == len(cached) and fix_map == cached:
        return _MASTER_CACHE["labels"]
    return {fid: FIXTURE_TYPE_LABELS.get(ft, ft) for fid, ft in fix_map.items() if ft}


def _site_fixture_coords(site_map, fix_labels):
    coords = {}
    if not fix_labels:
        return coords
    for fix in site_map.get("userMysekaiSiteHarvestFixtures") or ():
        if not isinstance(fix, dict):
            continue
        try:
            label = fix_labels.get(int(fix.get("mysekaiSiteHarvestFixtureId")))
            if label:
                coords[(int(fix.get("positionX")), int(fix.get("positionZ")))] = label
        except (TypeError, ValueError):
            continue
    return coords


def extract_rare_hits(state_doc, watch_ids, material_names=None, fixture_types=None):
    """Extract uncollected target material drops from normalized mysekai-state.json."""
    if not isinstance(state_doc, dict):
        return []
    watch_set = set(watch_ids) if isinstance(watch_ids, (set, frozenset)) else set(_normalize_watch_ids(watch_ids))
    if not watch_set:
        return []
    ur = state_doc.get("updatedResources")
    harvest_maps = ur.get("userMysekaiHarvestMaps") if isinstance(ur, dict) else None
    if not isinstance(harvest_maps, list):
        return []

    mat_map = material_names or DEFAULT_MATERIAL_NAMES
    fix_labels = _resolve_fixture_labels(fixture_types)
    hits = []

    for site_map in harvest_maps:
        if not isinstance(site_map, dict):
            continue
        try:
            site_id = int(site_map.get("mysekaiSiteId"))
        except (TypeError, ValueError):
            continue
        site_name = SITE_NAMES.get(site_id, "地图%d" % site_id)
        coord_fixture = None

        for drop in site_map.get("userMysekaiSiteHarvestResourceDrops") or ():
            if not isinstance(drop, dict) or (drop.get("resourceType") or "mysekai_material") != "mysekai_material":
                continue
            if drop.get("mysekaiSiteHarvestResourceDropStatus") not in UNCOLLECTED_DROP_STATUSES:
                continue
            try:
                res_id = int(drop.get("resourceId"))
                if res_id not in watch_set:
                    continue
                x, z = int(drop.get("positionX")), int(drop.get("positionZ"))
            except (TypeError, ValueError):
                continue
            if coord_fixture is None:
                coord_fixture = _site_fixture_coords(site_map, fix_labels)
            try:
                seq = int(drop.get("seq") or 0)
            except (TypeError, ValueError):
                seq = 0
            try:
                qty = max(1, int(drop.get("quantity") if drop.get("quantity") is not None else 1))
            except (TypeError, ValueError):
                qty = 1
            hits.append({
                "key": "%d:%d:%d:%d:%d:%d" % (site_id, x, z, res_id, seq, qty),
                "site_id": site_id, "site_name": site_name, "resource_id": res_id,
                "material_name": mat_map.get(res_id, "材料#%d" % res_id),
                "quantity": qty, "x": x, "z": z, "seq": seq,
                "fixture_label": coord_fixture.get((x, z), ""),
            })

    hits.sort(key=lambda h: (h["site_id"], h["resource_id"], h["x"], h["z"], h["seq"]))
    return hits


def format_alert_text(new_hits, harvest_source=None, harvest_updated_at="", is_empty_birthday=False):
    if is_empty_birthday:
        return "🎂 烤森生日浇水已刷新，本轮未发现监听的稀有材料。"
    kind = (harvest_source or {}).get("kind") if isinstance(harvest_source, dict) else ""
    header = "🎂 烤森生日浇水刷出稀有材料！" if kind == "birthday_delivery" else "🌿 烤森发现稀有材料！"

    grouped, totals = {}, {}
    for h in new_hits:
        qty = int(h["quantity"])
        agg_key = (h["site_id"], h["x"], h["z"], h["resource_id"], h["material_name"], h["fixture_label"])
        bucket = grouped.setdefault(h["site_name"], {})
        bucket[agg_key] = bucket.get(agg_key, 0) + qty
        totals[h["material_name"]] = totals.get(h["material_name"], 0) + qty

    lines = [header]
    for sname, items in grouped.items():
        lines.append("【%s】" % sname)
        for (_, x, z, _, mname, flabel), qty in items.items():
            lines.append("- %s ×%d  (x=%d, z=%d)%s" % (mname, qty, x, z, (" [%s]" % flabel) if flabel else ""))
    lines.append("合计：%s" % "、".join("%s ×%d" % (k, v) for k, v in totals.items()))
    if harvest_updated_at:
        lines.append("更新时间：%s" % C.format_beijing_time(harvest_updated_at))
    lines.append("可在「烤森资源工具」地图查看具体点位。")
    return "\n".join(lines)


def _split_bark_title_body(text: str) -> tuple[str, str]:
    lines = [line.strip() for line in str(text or "").splitlines() if line.strip()]
    if len(lines) > 1:
        return lines[0], "\n".join(lines[1:])
    return ("烤森提醒", lines[0]) if lines else ("烤森提醒", "")


def send_bark(config, text, title=None):
    url = str((config or {}).get("mysekai_bark_url") or "").strip()
    if not url:
        return False
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        log.warning("无效的 Bark 推送地址（仅支持 http/https）: %s", url)
        return False
    default_title, body = _split_bark_title_body(text)
    payload = {"title": str(title or default_title), "body": body,
               "group": str((config or {}).get("mysekai_bark_group") or "MySekai")}
    if (sound := str((config or {}).get("mysekai_bark_sound") or "").strip()):
        payload["sound"] = sound
    req = urllib.request.Request(
        url.rstrip("/"), data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8", "User-Agent": "allegro-bot-mysekai-alert/1.0"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=max(1, int((config or {}).get("mysekai_bark_timeout_sec", 10)))) as resp:
            status = getattr(resp, "status", None) or resp.getcode()
            if not (200 <= int(status) < 300):
                return False
            raw = resp.read().decode("utf-8", errors="replace").strip()
            if raw:
                try:
                    parsed_resp = json.loads(raw)
                except ValueError:
                    parsed_resp = None
                if isinstance(parsed_resp, dict) and "code" in parsed_resp and int(parsed_resp["code"]) != 200:
                    return False
            return True
    except Exception as exc:  # noqa: BLE001
        log.warning("Bark 推送失败: %s", exc)
        return False


def send_alert(config, text):
    if not (config or {}).get("deliver_to_phone", True):
        return False
    delivered = False
    try:
        qqbot = _get_qqbot()
        openid = qqbot.state().get("user_openid")
        if openid and qqbot.send_text(openid, text)[0]:
            delivered = True
    except Exception as exc:  # noqa: BLE001
        log.warning("QQ 推送烤森提醒异常: %s", exc)
    if str((config or {}).get("mysekai_bark_url") or "").strip():
        try:
            delivered = bool(send_bark(config, text)) or delivered
        except Exception as exc:  # noqa: BLE001
            log.warning("Bark 推送烤森提醒异常: %s", exc)
    return delivered


def flush_pending(config, state, state_path=None):
    if not config.get("deliver_to_phone", True):
        return False
    sp = Path(state_path or STATE_PATH)
    pending = list(state.get("pending_messages") or ())
    sent_any = False
    while pending:
        if not send_alert(config, pending[0]):
            raise RuntimeError("烤森稀有材料提醒投递失败，保留待发队列")
        pending.pop(0)
        state["pending_messages"] = list(pending)
        state["last_alert_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        atomic_write(sp, state)
        sent_any = True
    return sent_any


def _write_status(state, watch_ids, material_names, interval, error="",
                  waiting_file=False, tracked_count=None, status_path=None):
    atomic_write(Path(status_path or STATUS_PATH), {
        "last_check": time.strftime("%Y-%m-%d %H:%M:%S"),
        "check_interval": int(interval),
        "paused": bool(state.get("paused", False)),
        "notify_empty": bool(state.get("notify_empty", False)),
        "watch_ids": list(watch_ids),
        "watch_names": [material_names.get(i, "材料#%d" % i) for i in watch_ids],
        "waiting_file": bool(waiting_file),
        "tracked_count": state.get("tracked_count", 0) if tracked_count is None else int(tracked_count),
        "pending_count": len(state.get("pending_messages") or ()),
        "last_alert_at": state.get("last_alert_at") or "",
        "last_error": str(error or ""),
    })


def _sync_user_controls(state, state_path):
    disk = load_json(state_path, None)
    if not isinstance(disk, dict):
        return
    for key in ("paused", "watch_ids", "notify_empty"):
        if key in disk:
            state[key] = disk[key]


def run_once(config, state, source_path=None, master_path=None, state_path=None, status_path=None):
    sp, stp = Path(state_path or STATE_PATH), Path(status_path or STATUS_PATH)
    _sync_user_controls(state, sp)
    interval = max(1, int((config or {}).get("mysekai_alert_poll_sec", DEFAULT_POLL_SEC)))
    mat_names, fix_types = load_master_lookup(master_path or (config or {}).get("mysekai_master_path") or DEFAULT_MASTER_PATH)
    watch_ids = resolve_watch_ids(config, state)
    src = Path(source_path or (config or {}).get("mysekai_state_path") or DEFAULT_SOURCE_PATH)
    sent_any = False
    st_err, waiting, tracked = "", False, None

    if not state.get("paused", False) and state.get("pending_messages"):
        try:
            sent_any = flush_pending(config, state, state_path=sp)
        except RuntimeError as exc:
            st_err = f"补发失败: {exc}"
            log.warning("%s，继续检查烤森材料", st_err)

    try:
        if not src.is_file():
            waiting = True
            return sent_any
        st = src.stat()
        if (st.st_mtime_ns, st.st_size) == (state.get("last_mtime_ns"), state.get("last_size")):
            return sent_any
        try:
            doc = json.loads(src.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            log.warning("mysekai-state.json 暂不可解析，下轮重试: %s", exc)
            st_err = "JSON解析重试中"
            return sent_any
        ur = doc.get("updatedResources") if isinstance(doc, dict) else None
        if not isinstance(ur.get("userMysekaiHarvestMaps") if isinstance(ur, dict) else None, list):
            state.update(last_mtime_ns=st.st_mtime_ns, last_size=st.st_size)
            atomic_write(sp, state)
            return sent_any

        hits = extract_rare_hits(doc, watch_ids, material_names=mat_names, fixture_types=fix_types)
        tracked = len(hits)
        harvest_src = (doc.get("harvestSource") if isinstance(doc, dict) else None) or {}
        harvest_at = str((doc.get("harvestUpdatedAt") if isinstance(doc, dict) else None) or "")
        if not state.get("initialized"):
            state.update(initialized=True, seen_keys=[h["key"] for h in hits], last_harvest_updated_at=harvest_at,
                         last_mtime_ns=st.st_mtime_ns, last_size=st.st_size, tracked_count=tracked)
            state.setdefault("pending_messages", [])
            atomic_write(sp, state)
            return sent_any

        seen = set(state.get("seen_keys") or ())
        new_hits = [h for h in hits if h["key"] not in seen]
        is_new_birthday = (isinstance(harvest_src, dict) and harvest_src.get("kind") == "birthday_delivery"
                           and bool(harvest_at) and harvest_at != str(state.get("last_harvest_updated_at") or ""))
        state.update(seen_keys=[h["key"] for h in hits], last_mtime_ns=st.st_mtime_ns, last_size=st.st_size, tracked_count=tracked)
        if harvest_at:
            state["last_harvest_updated_at"] = harvest_at
        notify_empty = bool(state["notify_empty"] if "notify_empty" in state else (config or {}).get("mysekai_alert_notify_empty", False))
        if not state.get("paused", False):
            if new_hits:
                state.setdefault("pending_messages", []).append(format_alert_text(new_hits, harvest_src, harvest_at))
            elif is_new_birthday and notify_empty:
                state.setdefault("pending_messages", []).append(format_alert_text([], harvest_src, harvest_at, is_empty_birthday=True))
        atomic_write(sp, state)
        if not st_err and not state.get("paused", False) and state.get("pending_messages"):
            sent_any = flush_pending(config, state, state_path=sp) or sent_any
        return sent_any
    finally:
        _write_status(state, watch_ids, mat_names, interval, error=st_err, waiting_file=waiting, tracked_count=tracked, status_path=stp)


def handle_command(text, config, state_path=None, master_path=None):
    m = _CMD_RE.match(str(text or "").strip())
    if not m:
        return None
    sp = Path(state_path or STATE_PATH)
    arg_str = (m.group(1) or "").strip()
    state = load_json(sp, {}) or {}
    mat_names, _ = load_master_lookup(master_path or (config or {}).get("mysekai_master_path") or DEFAULT_MASTER_PATH)
    name_to_id = {v: k for k, v in mat_names.items()}
    for k, v in DEFAULT_MATERIAL_NAMES.items():
        name_to_id.setdefault(v, k)

    if not arg_str:
        watch_ids = resolve_watch_ids(config, state)
        notify_empty = bool(state["notify_empty"] if "notify_empty" in state else (config or {}).get("mysekai_alert_notify_empty", False))
        return "\n".join([
            "烤森稀有材料监听：%s" % ("已暂停 ⏸️" if state.get("paused") else "运行中 ✅"),
            "· 当前材料：%s" % "、".join("%s(%d)" % (mat_names.get(i, "#%d" % i), i) for i in watch_ids),
            "· 生日空回执：%s" % ("开启" if notify_empty else "关闭"),
            "用法：烤森监听 开|关 / 烤森监听 钻石 夕桐 四叶草 / 烤森监听 回执开|回执关",
        ])

    parsed_ids, unknown, toggled = [], [], []
    for tok in (t.strip() for t in _TOKEN_SPLIT_RE.split(arg_str) if t.strip()):
        action = _TOGGLE_ACTIONS.get(tok.lower())
        if action:
            field, val, msg = action
            state[field] = val
            toggled.append(msg)
        elif tok.isdigit() and int(tok) > 0:
            parsed_ids.append(int(tok))
        elif tok in name_to_id:
            parsed_ids.append(int(name_to_id[tok]))
        else:
            unknown.append(tok)

    if unknown and not parsed_ids and not toggled:
        return "未识别的材料或指令：%s\n可选：开/关、回执开/回执关、钻石、夕桐、四叶草或材料 ID" % "、".join(unknown)
    if parsed_ids:
        dedup = _normalize_watch_ids(parsed_ids)
        state.update(watch_ids=dedup, paused=False)
        toggled.append("监听材料已更新为：%s" % "、".join("%s(%d)" % (mat_names.get(i, "#%d" % i), i) for i in dedup))
    atomic_write(sp, state)
    if unknown:
        toggled.append("已忽略未知项：%s" % "、".join(unknown))
    return "\n".join(toggled)


def main(argv=None):
    ap = argparse.ArgumentParser(description="Allegro-bot MySekai rare drop alert watcher")
    ap.add_argument("--once", action="store_true", help="Run a single check cycle and exit")
    args = ap.parse_args(argv)
    if not log.handlers:
        logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname).1s | %(message)s", datefmt="%Y-%m-%d %H:%M:%S")
    state = load_json(STATE_PATH, {}) or {}
    if args.once:
        run_once(load_json(CONFIG_PATH, {}) or {}, state)
        return
    while True:
        config = load_json(CONFIG_PATH, {}) or {}
        interval = max(1, int(config.get("mysekai_alert_poll_sec", DEFAULT_POLL_SEC)))
        try:
            run_once(config, state)
        except Exception as exc:  # noqa: BLE001
            log.exception("烤森稀有材料监听检查异常，保留状态与待发队列")
            mat_names, _ = load_master_lookup(config.get("mysekai_master_path") or DEFAULT_MASTER_PATH)
            _write_status(state, resolve_watch_ids(config, state), mat_names, interval, error=str(exc))
        time.sleep(interval)


if __name__ == "__main__":
    main()

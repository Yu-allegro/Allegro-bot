# -*- coding: utf-8 -*-
"""CN-only PJSK personal query engine for QQ official C2C bot (Phase 1).

Command ergonomics and filter aliases referenced from:
- Team-Haruki/HarukiBot-Docs (https://neo.haruki.seiunx.com/bot-help/)
- Team-Haruki/Haruki-Cloud (MIT, internal/pjsk/filteralias & render/sk/forecast_provider)
Masterdata mirrors:
- Team-Haruki/haruki-sekai-sc-master (MIT)
"""
from __future__ import annotations

import copy
import gzip
import importlib.util
import json
import logging
import os
import re
import stat
import tempfile
import threading
import time
import urllib.error
import urllib.request
import weakref
from collections import OrderedDict, deque
from concurrent.futures import Future
from concurrent.futures import TimeoutError as FutureTimeoutError
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, NamedTuple

if __package__:
    from . import query_render as _QR
else:
    import query_render as _QR

BASE_DIR = Path(__file__).resolve().parent.parent
CN_TZ = timezone(timedelta(hours=8))

DEFAULT_MASTER_URLS = (
    "https://cdn.jsdelivr.net/gh/Team-Haruki/haruki-sekai-sc-master@main/master/{table}.json",
    "https://fastly.jsdelivr.net/gh/Team-Haruki/haruki-sekai-sc-master@main/master/{table}.json",
    "https://raw.githubusercontent.com/Team-Haruki/haruki-sekai-sc-master/main/master/{table}.json",
)
DEFAULT_BORDER_URLS = (
    ("社区公开榜线", "https://rk.exmeaning.com/public/event/{event_id}/latest?region=cn"),
    ("社区备用榜线", "https://sekaibangdan.exmeaning.com/api/public/v1/cndata/{event_id}"),
)
DEFAULT_ASSET_BASES = (
    "https://storage.exmeaning.com/sekai-cn-assets",
    "https://storage.exmeaning.com/sekai-jp-assets",
)


def card_thumb_urls(assetbundle: str, trained: bool = False) -> tuple[str, ...]:
    ab = str(assetbundle or "").strip()
    if not ab:
        return ()
    suffix = "after_training" if trained else "normal"
    return tuple(f"{b}/thumbnail/chara/{ab}_{suffix}.webp" for b in DEFAULT_ASSET_BASES)


def card_art_urls(assetbundle: str, trained: bool = False) -> tuple[str, ...]:
    ab = str(assetbundle or "").strip()
    if not ab:
        return ()
    fname = "card_after_training" if trained else "card_normal"
    return tuple(f"{b}/character/member/{ab}/{fname}.webp" for b in DEFAULT_ASSET_BASES)


def honor_bg_urls(assetbundle: str, sub: bool = False) -> tuple[str, ...]:
    ab = str(assetbundle or "").strip()
    if not ab:
        return ()
    fname = "degree_sub" if sub else "degree_main"
    return tuple(f"{b}/honor/{ab}/{fname}.webp" for b in DEFAULT_ASSET_BASES)


def honor_rank_urls(assetbundle: str, sub: bool = False) -> tuple[str, ...]:
    ab = str(assetbundle or "").strip()
    if not ab:
        return ()
    fname = "rank_sub" if sub else "rank_main"
    return tuple(f"{b}/honor/{ab}/{fname}.webp" for b in DEFAULT_ASSET_BASES)


def bonds_chara_urls(unit_id: int) -> tuple[str, ...]:
    uid = int(unit_id or 0)
    if uid <= 0:
        return ()
    stem = f"chr_sd_{uid:02d}_01"
    return tuple(f"{b}/bonds_honor/character/{stem}/{stem}.webp" for b in DEFAULT_ASSET_BASES)


def bonds_word_urls(assetbundle: str, honor_id: int) -> tuple[str, ...]:
    ab = str(assetbundle or "").strip()
    if not ab:
        return ()
    var = max(1, int(honor_id or 1) % 100)
    stems = [f"{ab}_{var:02d}"]
    if var != 1:
        stems.append(f"{ab}_01")
    urls: list[str] = []
    for st in stems:
        for b in DEFAULT_ASSET_BASES:
            urls.append(f"{b}/bonds_honor/word/{st}/{st}.webp")
    return tuple(urls)


def _thumb_cache_dir(conf: dict[str, Any]) -> str:
    if not conf.get("query_remote_assets", False):
        return ""
    base = conf.get("query_master_dir") or (BASE_DIR / "data" / "cn_master")
    return str(Path(base) / "thumbs")
DEFAULT_BORDER_RANKS = (100, 200, 500, 1000, 2000, 5000, 10000)

CHARACTER_INFO: dict[int, tuple[str, str, str]] = {
    1: ("星乃一歌", "一歌", "light_sound"),
    2: ("天马咲希", "咲希", "light_sound"),
    3: ("望月穗波", "穗波", "light_sound"),
    4: ("日野森志步", "志步", "light_sound"),
    5: ("花里实乃理", "实乃理", "idol"),
    6: ("桐谷遥", "遥", "idol"),
    7: ("桃井爱莉", "爱莉", "idol"),
    8: ("日野森雫", "雫", "idol"),
    9: ("小豆泽心羽", "心羽", "street"),
    10: ("白石杏", "杏", "street"),
    11: ("东云彰人", "彰人", "street"),
    12: ("青柳冬弥", "冬弥", "street"),
    13: ("天马司", "司", "theme_park"),
    14: ("凤笑梦", "笑梦", "theme_park"),
    15: ("草薙宁宁", "宁宁", "theme_park"),
    16: ("神代类", "类", "theme_park"),
    17: ("宵崎奏", "奏", "school_refusal"),
    18: ("朝比奈真冬", "真冬", "school_refusal"),
    19: ("东云绘名", "绘名", "school_refusal"),
    20: ("晓山瑞希", "瑞希", "school_refusal"),
    21: ("初音未来", "初音", "piapro"),
    22: ("镜音铃", "铃", "piapro"),
    23: ("镜音连", "连", "piapro"),
    24: ("巡音流歌", "流歌", "piapro"),
    25: ("MEIKO", "MEIKO", "piapro"),
    26: ("KAITO", "KAITO", "piapro"),
}

_CHAR_ALIAS_GROUPS: tuple[tuple[int, tuple[str, ...]], ...] = (
    (1, ("ick", "ichika", "一歌", "星乃一歌", "星乃")),
    (2, ("saki", "sk", "咲希", "天马咲希", "天馬咲希")),
    (3, ("hnm", "honami", "穗波", "望月穗波", "望月穂波", "穂波")),
    (4, ("sbh", "shiho", "志步", "日野森志步")),
    (5, ("mnr", "minori", "实乃理", "花里实乃理", "花里みのり", "みのり")),
    (6, ("hrk", "haruka", "遥", "桐谷遥")),
    (7, ("ari", "airi", "爱莉", "桃井爱莉")),
    (8, ("szk", "shizuku", "雫", "日野森雫")),
    (9, ("khn", "kohane", "心羽", "小豆泽心羽", "小豆沢こはね", "こはね")),
    (10, ("an", "杏", "白石杏")),
    (11, ("akt", "akito", "彰人", "东云彰人", "東雲彰人")),
    (12, ("ty", "toya", "冬弥", "青柳冬弥")),
    (13, ("tks", "tsukasa", "司", "天马司", "天馬司")),
    (14, ("em", "emu", "笑梦", "凤笑梦", "鳳えむ", "えむ")),
    (15, ("nn", "nene", "宁宁", "草薙宁宁", "草薙寧々", "寧々")),
    (16, ("rui", "类", "神代类", "神代類")),
    (17, ("knd", "kanade", "奏", "宵崎奏")),
    (18, ("mfy", "mafuyu", "真冬", "朝比奈真冬", "朝比奈まふゆ", "まふゆ")),
    (19, ("ena", "绘名", "东云绘名", "東雲絵名", "絵名")),
    (20, ("mzk", "mizuki", "瑞希", "晓山瑞希", "暁山瑞希")),
    (21, ("miku", "初音", "初音未来", "初音ミク", "ミク", "葱")),
    (22, ("rin", "铃", "镜音铃", "鏡音リン", "リン")),
    (23, ("len", "连", "镜音连", "鏡音レン", "レン")),
    (24, ("luka", "流歌", "巡音", "巡音流歌", "巡音ルカ", "ルカ")),
    (25, ("meiko", "大姐")),
    (26, ("kaito", "大哥")),
)
CHARACTER_ALIASES: dict[str, int] = {
    alias.lower(): cid for cid, aliases in _CHAR_ALIAS_GROUPS for alias in aliases
}

# Aligned with Team-Haruki/Haruki-Cloud/internal/pjsk/filteralias/aliases.go (MIT)
UNIT_ALIASES: dict[str, str] = {
    "l/n": "light_sound", "ln": "light_sound", "leoneed": "light_sound",
    "leo/need": "light_sound", "light_sound": "light_sound", "light_sound_club": "light_sound",
    "mmj": "idol", "moremorejump": "idol", "more_more_jump": "idol", "idol": "idol",
    "vbs": "street", "vividbadsquad": "street", "vivid_bad_squad": "street", "street": "street",
    "ws": "theme_park", "wxs": "theme_park", "wonderlands": "theme_park",
    "wonderlandsxshowtime": "theme_park", "wonderlands_x_showtime": "theme_park", "theme_park": "theme_park",
    "25": "school_refusal", "25h": "school_refusal", "25时": "school_refusal",
    "25時": "school_refusal", "25ji": "school_refusal", "25_ji_night_cord_de": "school_refusal",
    "niigo": "school_refusal", "nightcord": "school_refusal", "school_refusal": "school_refusal",
    "vs": "piapro", "v": "piapro", "piapro": "piapro", "virtualsinger": "piapro", "vocaloid": "piapro",
    "虚拟歌手": "piapro",
}
UNIT_DISPLAY: dict[str, str] = {
    "light_sound": "Leo/need",
    "idol": "MMJ",
    "street": "VBS",
    "theme_park": "WxS",
    "school_refusal": "25时",
    "piapro": "虚拟歌手",
}
ATTR_ALIASES: dict[str, str] = {
    "cute": "cute", "可爱": "cute", "粉花": "cute", "粉": "cute", "pink": "cute",
    "cool": "cool", "帅气": "cool", "蓝星": "cool", "蓝": "cool", "blue": "cool",
    "pure": "pure", "纯真": "pure", "纯洁": "pure", "绿草": "pure", "草": "pure", "绿": "pure", "green": "pure",
    "happy": "happy", "快乐": "happy", "橙心": "happy", "橙": "happy", "黄": "happy", "orange": "happy",
    "mysterious": "mysterious", "神秘": "mysterious", "紫月": "mysterious", "紫": "mysterious", "purple": "mysterious",
}
ATTR_DISPLAY: dict[str, str] = {
    "cute": "可爱", "cool": "帅气", "pure": "纯真", "happy": "快乐", "mysterious": "神秘",
}
RARITY_ALIASES: dict[str, str] = {
    "1": "rarity_1", "1星": "rarity_1", "一星": "rarity_1", "1★": "rarity_1",
    "2": "rarity_2", "2星": "rarity_2", "二星": "rarity_2", "2★": "rarity_2",
    "3": "rarity_3", "3星": "rarity_3", "三星": "rarity_3", "3★": "rarity_3",
    "4": "rarity_4", "4星": "rarity_4", "四星": "rarity_4", "4★": "rarity_4",
    "生日": "rarity_birthday", "bd": "rarity_birthday", "birthday": "rarity_birthday",
}
RARITY_DISPLAY: dict[str, str] = {
    "rarity_1": "1★", "rarity_2": "2★", "rarity_3": "3★", "rarity_4": "4★", "rarity_birthday": "生日",
}
DIFFICULTY_ALIASES: dict[str, str] = {
    "easy": "easy", "ez": "easy",
    "normal": "normal", "nm": "normal",
    "hard": "hard", "hd": "hard",
    "expert": "expert", "ex": "expert",
    "master": "master", "ma": "master", "mas": "master",
    "append": "append", "apd": "append",
}
SUPPLY_ALIASES: dict[str, str] = {
    "fes": "festival",
    "cfes限定": "colorful_festival_limited", "cfes": "colorful_festival_limited",
    "bfes限定": "bloom_festival_limited", "bfes": "bloom_festival_limited",
    "wl限定": "unit_event_limited", "worldlink限定": "unit_event_limited",
    "联动限定": "collaboration_limited", "联动": "collaboration_limited", "collab": "collaboration_limited",
    "期间限定": "limited", "限定": "limited", "limit": "limited",
    "非限定": "normal", "常驻": "normal", "非限": "normal",
    "生日": "birthday",
}
SUPPLY_LABELS: dict[int, str] = {
    1: "常驻",
    2: "生日",
    3: "期间限定",
    4: "庆典限定",
    5: "联动限定",
    6: "花开庆典限定",
    7: "世界链接限定",
}
EVENT_TYPE_LABELS: dict[str, str] = {
    "marathon": "马拉松",
    "cheerful_carnival": "嘉年华",
    "world_bloom": "世界链接",
}
_STATUS_RANK = {"none": 0, "clear": 1, "fc": 2, "ap": 3}
_RE_BRACES = re.compile(r"\{\{(\d+(?:,\d+)*);([a-z]+)\}\}")
_RE_CHAR_REL = re.compile(r"^([a-zA-Z\u4e00-\u9fff]+)-(\d+)$")
_RE_LEVEL_RANGE = re.compile(r"^(\d{1,2})(?:-(\d{1,2}))?$")


def normalize_unit(raw: str | None) -> str:
    v = str(raw or "").strip().lower()
    if v in UNIT_ALIASES:
        return UNIT_ALIASES[v]
    return v


def _fmt_ts_ms(ms: Any) -> str:
    try:
        val = int(ms)
        if val <= 0:
            return "-"
        return datetime.fromtimestamp(val / 1000.0, tz=CN_TZ).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError, OSError):
        return "-"


def _fmt_date_ms(ms: Any) -> str:
    try:
        val = int(ms)
        if val <= 0:
            return ""
        return datetime.fromtimestamp(val / 1000.0, tz=CN_TZ).strftime("%Y-%m-%d")
    except (TypeError, ValueError, OSError):
        return ""


def _fmt_countdown(target_ms: int, now_ms: int) -> str:
    diff_sec = (target_ms - now_ms) // 1000
    if diff_sec <= 0:
        return ""
    days, rem = divmod(diff_sec, 86400)
    hours, rem = divmod(rem, 3600)
    mins = rem // 60
    if days > 0:
        return f"剩余 {days}天{hours}小时"
    if hours > 0:
        return f"剩余 {hours}小时{mins}分"
    return f"剩余 {max(1, mins)}分钟"


def _fmt_num(val: Any) -> str:
    try:
        fv = float(val)
        return str(int(fv)) if fv == int(fv) else f"{fv:g}"
    except (TypeError, ValueError):
        return str(val)


def format_skill_description(skill: dict[str, Any] | None, level: int = 4) -> str:
    """Format CN skill description placeholders using effect details at the target level."""
    if not isinstance(skill, dict):
        return "暂无技能描述"
    desc = str(skill.get("description") or "").strip()
    if not desc:
        return "暂无技能描述"
    if "{{" not in desc:
        return desc
    effects: dict[int, tuple[Any, Any]] = {}
    for eff in skill.get("skillEffects") or ():
        if not isinstance(eff, dict):
            continue
        details = eff.get("skillEffectDetails") or ()
        if not details:
            continue
        pick = details[-1]
        for d in details:
            if d.get("level") == level:
                pick = d
                break
        effects[int(eff["id"])] = (pick.get("activateEffectDuration"), pick.get("activateEffectValue"))

    def _sub(m: re.Match[str]) -> str:
        ids_part, kind = m.group(1), m.group(2)
        if "," not in ids_part and kind in ("d", "v"):
            got = effects.get(int(ids_part))
            if got is None:
                return "对应数值"
            return _fmt_num(got[0] if kind == "d" else got[1])
        vals = [effects[int(x)][1] for x in ids_part.split(",") if int(x) in effects]
        if vals:
            try:
                nums = [float(v) for v in vals]
                return _fmt_num(max(nums)) if kind in ("m", "u", "o") else _fmt_num(sum(nums))
            except (TypeError, ValueError):
                pass
        return "对应数值"

    return _RE_BRACES.sub(_sub, desc)


def _download(url: str, timeout: float, etag: str = "") -> tuple[bytes | None, str]:
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "Allegro-bot-CNQuery/1.0", "Accept": "application/json", "Accept-Encoding": "gzip"},
    )
    if etag:
        req.add_header("If-None-Match", etag)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            tag = resp.headers.get("ETag", "")
    except urllib.error.HTTPError as exc:
        exc.close()
        if exc.code == 304 and etag:
            return None, etag
        raise
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    return raw, tag


def _default_http_get(url: str, timeout: float = 12.0) -> bytes:
    raw, _ = _download(url, timeout)
    return raw


_BUILTIN_GET = _default_http_get
_LOGGER = logging.getLogger(__name__)
_CONFIG_REGISTRY_MAXSIZE = 8
_CACHE_MAXSIZE = 64
_MISSING = object()


def _safe_stat(path: Path) -> os.stat_result | None:
    try:
        st = path.stat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(st.st_mode):
        return None
    return st


def _normalize_master_dir(master_dir: str | Path) -> tuple[Path, str]:
    resolved = Path(master_dir).expanduser().resolve()
    return resolved, os.path.normcase(str(resolved))


def _callable_key(fn: Callable[..., Any]) -> tuple[str, Any]:
    try:
        hash(fn)
        return ("fn", fn)
    except TypeError:
        return ("id", id(fn))


def _identity(st: os.stat_result | None):
    return (st.st_mtime_ns, st.st_size, st.st_ino) if st else None


class _Validation(NamedTuple):
    identity: tuple[int, int, int]
    url: str
    etag: str
    checked: float


class CnMasterStore:
    """Stat-cached CN masterdata loader with optional lazy mirror fetch."""

    def __init__(
        self,
        master_dir: str | Path,
        ttl_sec: int = 1800,
        mirror_urls: tuple[str, ...] = DEFAULT_MASTER_URLS,
        allow_network: bool = True,
        http_get: Callable[[str, float], bytes] | None = None,
        stale_while_revalidate: bool = False,
    ) -> None:
        self.master_dir = Path(master_dir)
        self.ttl_sec = max(60, int(ttl_sec))
        self.mirror_urls = tuple(mirror_urls)
        self.allow_network = bool(allow_network)
        self.http_get = http_get or _default_http_get
        self.stale_while_revalidate = bool(stale_while_revalidate)
        self._lock = threading.Lock()
        self._cache_maxsize = _CACHE_MAXSIZE
        self._cache: OrderedDict[str, tuple[tuple[int, int, int], Any, float]] = OrderedDict()
        self._inflight: dict[str, Future[Any]] = {}
        # Never share ETag validators across mirrors; bounded to _CACHE_MAXSIZE.
        self._validated: OrderedDict[str, _Validation] = OrderedDict()
        self._next_refresh: dict[str, float] = {}
        self._swr_queue: deque[tuple[str, bool, float]] = deque()
        self._swr_queued: set[str] = set()
        self._swr_active = 0

    def _wait_timeout(self, http_timeout: float) -> float:
        mirrors = max(1, len(self.mirror_urls)) if self.allow_network else 1
        return min(120.0, max(15.0, float(http_timeout) * mirrors + 5.0))

    def _put_cache_locked(self, cache_key: str, entry: tuple[tuple[int, int, int], Any, float]) -> None:
        self._cache[cache_key] = entry
        self._cache.move_to_end(cache_key)
        while len(self._cache) > self._cache_maxsize:
            self._cache.popitem(last=False)

    def _put_validated_locked(self, name: str, entry: _Validation) -> None:
        self._validated[name] = entry
        self._validated.move_to_end(name)
        while len(self._validated) > self._cache_maxsize:
            self._validated.popitem(last=False)

    def _cached_locked(self, cache_key: str, st: os.stat_result | None) -> Any:
        cached = self._cache.get(cache_key)
        if cached is not None and st and cached[0] == _identity(st):
            self._cache.move_to_end(cache_key)
            return cached[1]
        return _MISSING

    def _remember(self, path: Path, st: os.stat_result, data: Any, retry_at: float = 0.0) -> None:
        with self._lock:
            self._put_cache_locked(str(path), (_identity(st), data, retry_at))

    def _read_local_raw(self, path: Path, st: os.stat_result | None) -> Any:
        if st is None:
            with self._lock:
                self._cache.pop(str(path), None)
            return _MISSING
        with self._lock:
            cached = self._cached_locked(str(path), st)
        if cached is not _MISSING:
            return cached
        try:
            raw_text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return _MISSING
        data = json.loads(raw_text)
        self._remember(path, st, data)
        return data

    def _schedule_background_refresh(
        self, name: str, cache_key: str, *, list_only: bool, http_timeout: float
    ) -> None:
        if not self.allow_network:
            return
        start_worker = False
        with self._lock:
            if (
                cache_key in self._inflight
                or name in self._swr_queued
                or time.monotonic() < self._next_refresh.get(name, 0)
                or len(self._swr_queue) >= _CACHE_MAXSIZE
            ):
                return
            self._swr_queued.add(name)
            self._swr_queue.append((name, list_only, http_timeout))
            if self._swr_active < 2:
                self._swr_active += 1
                start_worker = True
        if start_worker:
            try:
                threading.Thread(target=self._swr_worker, name="cn-master-swr", daemon=True).start()
            except Exception as exc:
                with self._lock:
                    self._swr_active -= 1
                _LOGGER.warning("master swr start %s error=%s", name, type(exc).__name__)

    def _swr_worker(self) -> None:
        exited = False
        try:
            while True:
                with self._lock:
                    if not self._swr_queue:
                        self._swr_active -= 1
                        exited = True
                        return
                    name, list_only, http_timeout = self._swr_queue.popleft()
                    self._swr_queued.discard(name)
                    self._next_refresh[name] = time.monotonic() + min(300, self.ttl_sec / 2)
                try:
                    self._load(name, list_only=list_only, http_timeout=http_timeout, background=True)
                    path = self.master_dir / f"{name}.json"
                    current = _safe_stat(path)
                    refreshed = not self._due(name, current)
                    if refreshed:
                        with self._lock:
                            self._next_refresh.pop(name, None)
                except Exception as exc:
                    _LOGGER.warning("master swr %s error=%s", name, type(exc).__name__)
        finally:
            if not exited:
                with self._lock:
                    self._swr_active -= 1

    def _validator(self, name, st):
        with self._lock:
            item = self._validated.get(name)
            if item and item.identity == _identity(st):
                self._validated.move_to_end(name)
                return item
        return None

    def _due(self, name, st):
        if not self.allow_network or st is None:
            return self.allow_network
        item = self._validator(name, st)
        checked = item.checked if item else st.st_mtime
        return time.time() - checked > self.ttl_sec

    def _load(self, name: str, *, list_only: bool, http_timeout: float,
              background: bool = False) -> Any:
        path = self.master_dir / f"{name}.json"
        cache_key = str(path)
        t0 = time.monotonic()

        st = _safe_stat(path)
        due = self._due(name, st)
        valid_types = (list,) if list_only else (list, dict)
        if self.stale_while_revalidate and not background and due and st is not None:
            try:
                stale_val = self._read_local_raw(path, st)
            except (OSError, ValueError):
                stale_val = _MISSING
            if isinstance(stale_val, valid_types):
                self._schedule_background_refresh(name, cache_key, list_only=list_only, http_timeout=http_timeout)
                return stale_val
        with self._lock:
            cached_val = self._cached_locked(cache_key, st)
            if cached_val is not _MISSING and due and t0 >= self._cache[cache_key][2]:
                cached_val = _MISSING
            if cached_val is _MISSING:
                fut = self._inflight.get(cache_key)
                is_leader = fut is None
                if is_leader:
                    if len(self._inflight) >= _CACHE_MAXSIZE:
                        return _MISSING
                    fut = Future()
                    self._inflight[cache_key] = fut
        if cached_val is not _MISSING:
            return cached_val

        if not is_leader:
            try:
                result = fut.result(timeout=self._wait_timeout(http_timeout))
            except FutureTimeoutError:
                return _MISSING
            return result

        try:
            # Another flight may have refreshed the file since our first stat.
            st = _safe_stat(path)
            loaded = _MISSING
            if self._due(name, st):
                validator = self._validator(name, st)
                for tmpl in self.mirror_urls:
                    try:
                        url = tmpl.format(table=name)
                        tag = ""
                        if self.http_get is _BUILTIN_GET:
                            tag = validator.etag if validator and validator.url == url else ""
                            raw, tag = _download(url, http_timeout, tag)
                        else:
                            raw = self.http_get(url, http_timeout)
                        if background and _identity(_safe_stat(path)) != _identity(st):
                            break
                        if raw is None and tag and st:
                            if not self._validator(name, _safe_stat(path)):
                                break
                            loaded = self._read_local_raw(path, st)
                            if isinstance(loaded, valid_types):
                                with self._lock:
                                    self._put_validated_locked(name, _Validation(_identity(st), url, tag, time.time()))
                                break
                            loaded = _MISSING
                            continue
                        parsed = json.loads(raw.decode("utf-8"))
                        if isinstance(parsed, valid_types):
                            written = _atomic_write_bytes(path, raw)
                            self._remember(path, written, parsed)
                            if tag:
                                with self._lock:
                                    self._put_validated_locked(name, _Validation(_identity(written), url, tag, written.st_mtime))
                            loaded = parsed
                            break
                    except Exception:
                        continue
                if loaded is _MISSING:
                    st = _safe_stat(path)
            if loaded is _MISSING:
                loaded = self._read_local_raw(path, st)
                if loaded is not _MISSING and st is not None and self._due(name, st) and not background:
                    # Back off only for this stale file identity. A replacement bypasses it.
                    self._remember(path, st, loaded, time.monotonic() + 30)
        except BaseException as exc:
            fut.set_exception(exc)
            raise
        else:
            fut.set_result(loaded)
            return loaded
        finally:
            with self._lock:
                del self._inflight[cache_key]

    def get_table(self, name: str, required: bool = True) -> list[dict[str, Any]]:
        data = self._load(name, list_only=True, http_timeout=15.0)
        if isinstance(data, list):
            return copy.deepcopy(data)
        if required:
            raise RuntimeError(f"暂未获取到国服基础数据（{name}），请稍后重试。")
        return []

    def get_json(self, name: str, required: bool = False) -> Any:
        """Load a master JSON file that may be either a list or a columnar dict."""
        data = self._load(name, list_only=False, http_timeout=18.0)
        if isinstance(data, (list, dict)):
            return copy.deepcopy(data)
        if required:
            raise RuntimeError(f"暂未获取到国服基础数据（{name}），请稍后重试。")
        return None


def _atomic_write_bytes(path: Path, raw: bytes) -> os.stat_result:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
        # A competing writer can replace the destination immediately after our rename.
        written = os.stat(tmp_name)
        os.replace(tmp_name, str(path))
        return written
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


class _BoundedLruRegistry:
    """Thread-safe bounded LRU registry keeping weak refs to actively used objects."""

    def __init__(self, maxsize: int = _CONFIG_REGISTRY_MAXSIZE) -> None:
        self._maxsize = max(1, int(maxsize))
        self._lock = threading.Lock()
        self._strong: OrderedDict[Any, Any] = OrderedDict()
        self._weak: weakref.WeakValueDictionary[Any, Any] = weakref.WeakValueDictionary()

    def get_or_create(self, key: Any, factory: Callable[[], Any]) -> Any:
        with self._lock:
            obj = self._weak.get(key)
            if obj is None:
                obj = factory()
                self._weak[key] = obj
            self._strong[key] = obj
            self._strong.move_to_end(key)
            if len(self._strong) > self._maxsize:
                self._strong.popitem(last=False)
            return obj


_MASTER_STORE_REGISTRY = _BoundedLruRegistry()


def _get_shared_master_store(
    master_dir: str | Path,
    *,
    ttl_sec: int = 1800,
    mirror_urls: tuple[str, ...] | None = None,
    allow_network: bool = True,
    http_get: Callable[[str, float], bytes] | None = None,
    stale_while_revalidate: bool = False,
) -> CnMasterStore:
    resolved_dir, dir_key = _normalize_master_dir(master_dir)
    eff_ttl = max(60, int(ttl_sec))
    eff_allow = bool(allow_network)
    eff_urls = tuple(str(u) for u in (DEFAULT_MASTER_URLS if mirror_urls is None else mirror_urls))
    eff_http = _default_http_get if http_get is None else http_get
    eff_swr = bool(stale_while_revalidate)
    key = (dir_key, eff_ttl, eff_allow, eff_urls, _callable_key(eff_http), eff_swr)
    return _MASTER_STORE_REGISTRY.get_or_create(
        key,
        lambda: CnMasterStore(
            resolved_dir,
            ttl_sec=eff_ttl,
            mirror_urls=eff_urls,
            allow_network=eff_allow,
            http_get=eff_http,
            stale_while_revalidate=eff_swr,
        ),
    )


def _configured_store(conf: dict[str, Any]) -> CnMasterStore:
    return _get_shared_master_store(
        conf.get("query_master_dir") or (BASE_DIR / "data" / "cn_master"),
        ttl_sec=int(conf.get("query_master_ttl_sec") or 1800),
        allow_network=bool(conf.get("query_allow_network", True)),
        stale_while_revalidate=bool(conf.get("query_master_swr", True)),
    )


def _parse_aes_key(val: str) -> bytes:
    s = str(val or "").strip()
    if len(s) in (32, 64):
        try:
            return bytes.fromhex(s)
        except ValueError:
            pass
    return s.encode("utf-8")


def _aes_cbc_decrypt(data: bytes, key: bytes, iv: bytes) -> bytes:
    if not data or len(data) % 16 != 0:
        return b""
    padded = b""
    try:
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        dec = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
        padded = dec.update(data) + dec.finalize()
    except ImportError:
        try:
            from Crypto.Cipher import AES
            padded = AES.new(key, AES.MODE_CBC, iv).decrypt(data)
        except Exception:
            return b""
    except Exception:
        return b""
    if not padded:
        return b""
    pad = padded[-1]
    if pad < 1 or pad > 16 or pad > len(padded) or padded[-pad:] != bytes([pad]) * pad:
        return b""
    return padded[:-pad]


_SCHEMA_LOCK = threading.Lock()
_SCHEMA_CACHE: dict[tuple[str, str], Any] = {}


def _load_schema_restorer(schema_path: str | Path | None = None):
    candidates: list[Path] = []
    if schema_path:
        candidates.append(Path(schema_path))
    candidates.extend([
        BASE_DIR / "schemas" / "suite_user_cn_6.4.0.avsc",
    ])
    avsc = next((p for p in candidates if p.is_file()), None)
    if avsc is None:
        return None
    mod_candidates = [
        BASE_DIR / "nuverse_schema.py",
    ]
    mod_path = next((p for p in mod_candidates if p.is_file()), None)
    if mod_path is None:
        return None
    key = (str(mod_path), str(avsc))
    with _SCHEMA_LOCK:
        if key in _SCHEMA_CACHE:
            return _SCHEMA_CACHE[key]
        try:
            import sys
            spec = importlib.util.spec_from_file_location("_cn_nuverse_schema", mod_path)
            if spec is None or spec.loader is None:
                return None
            mod = importlib.util.module_from_spec(spec)
            sys.modules[spec.name] = mod
            spec.loader.exec_module(mod)
            _SCHEMA_CACHE[key] = mod.get_default_restorer(avsc)
            return _SCHEMA_CACHE[key]
        except Exception:
            return None


_SUITE_CACHE: dict[str, tuple[tuple[str, int, int], dict[str, Any], str]] = {}
_SUITE_LOCK = threading.Lock()


class SuiteLoadError(RuntimeError):
    """User-facing CN personal snapshot error without leaking paths or field names."""


def _read_aes_pair(aes_config_path: str | Path | None, env: dict[str, str] | None) -> tuple[str, str]:
    src = env if env is not None else os.environ
    key_hex = str(src.get("CN_SEKAI_AES_KEY") or "").strip()
    iv_hex = str(src.get("CN_SEKAI_AES_IV") or "").strip()
    if key_hex and iv_hex:
        return key_hex, iv_hex
    if aes_config_path:
        p = Path(aes_config_path)
        if p.is_file():
            try:
                cfg = json.loads(p.read_text(encoding="utf-8"))
                if isinstance(cfg, dict):
                    key_hex = key_hex or str(cfg.get("aes_key_hex") or "").strip()
                    iv_hex = iv_hex or str(cfg.get("aes_iv_hex") or "").strip()
            except Exception:
                pass
    return key_hex, iv_hex


def _needs_schema_restore(obj: Any) -> bool:
    if isinstance(obj, list):
        return True
    if isinstance(obj, dict):
        if any(isinstance(k, int) for k in obj):
            return True
        cards = obj.get("userCards")
        return isinstance(cards, list) and bool(cards) and isinstance(cards[0], list)
    return False


def load_cn_suite(
    suite_path: str | Path | None,
    aes_config_path: str | Path | None = None,
    schema_path: str | Path | None = None,
    env: dict[str, str] | None = None,
) -> tuple[dict[str, Any], str]:
    """Load CN personal snapshot from JSON, plain MessagePack, or AES-CBC MessagePack.

    Returns (suite_dict, sync_time_beijing_str).
    """
    raw_path = str(suite_path or "").strip()
    if not raw_path:
        raise SuiteLoadError("还没配置国服个人数据源，暂时无法查询个人名片与成绩。请先完成本地数据同步后再试。")
    p = Path(raw_path)
    if not p.is_file():
        raise SuiteLoadError("还没找到你最新的国服个人数据，请先登录国服刷新一次本地同步后再查询。")
    st = p.stat()
    ckey = (str(p.resolve()), st.st_mtime_ns, st.st_size)
    with _SUITE_LOCK:
        hit = _SUITE_CACHE.get(str(p.resolve()))
        if hit is not None and hit[0] == ckey:
            return hit[1], hit[2]

    raw = p.read_bytes()
    sync_time = datetime.fromtimestamp(st.st_mtime, tz=CN_TZ).strftime("%Y-%m-%d %H:%M:%S")
    decoded: Any = None

    # 1. Plain UTF-8 JSON (direct or capture wrapper with "decoded")
    stripped = raw.lstrip()
    if stripped.startswith(b"{"):
        try:
            obj = json.loads(raw.decode("utf-8"))
            if isinstance(obj, dict) and isinstance(obj.get("decoded"), (dict, list)):
                decoded = obj["decoded"]
            else:
                decoded = obj
        except Exception:
            decoded = None

    # 2. Plain MessagePack
    if decoded is None:
        try:
            import msgpack
            decoded = msgpack.unpackb(raw, raw=False, strict_map_key=False)
        except Exception:
            decoded = None

    # 3. AES-128-CBC encrypted MessagePack
    if decoded is None:
        key_hex, iv_hex = _read_aes_pair(aes_config_path, env)
        if not key_hex or not iv_hex:
            raise SuiteLoadError("当前个人数据为加密格式，但尚未配置解密参数。补齐配置后再试即可。")
        plain = _aes_cbc_decrypt(raw, _parse_aes_key(key_hex), _parse_aes_key(iv_hex))
        if not plain:
            raise SuiteLoadError("国服个人数据解密失败，请确认解密参数匹配或重新登录国服刷新。")
        try:
            import msgpack
            decoded = msgpack.unpackb(plain, raw=False, strict_map_key=False)
        except Exception as exc:
            raise SuiteLoadError("国服个人数据内容无法识别，请重新登录国服刷新后再试。") from exc

    if _needs_schema_restore(decoded):
        restorer = _load_schema_restorer(schema_path)
        if restorer is not None:
            if isinstance(decoded, list) or (isinstance(decoded, dict) and any(isinstance(k, int) for k in decoded)):
                decoded = restorer.restore_record(decoded, "Sekai.SuiteUser")
            elif isinstance(decoded, dict):
                decoded = dict(decoded)
                if isinstance(decoded.get("userCards"), list) and decoded["userCards"] and isinstance(decoded["userCards"][0], list):
                    decoded["userCards"] = restorer._restore_value(decoded["userCards"], restorer.get_suite_field_schema("userCards"))

    if not isinstance(decoded, dict):
        raise SuiteLoadError("国服个人数据格式不符合预期，请重新登录国服刷新后再试。")
    gd = decoded.get("userGamedata")
    if not isinstance(gd, dict) or not gd:
        raise SuiteLoadError("当前同步到的个人数据不完整（仅包含局部信息），请重新登录国服触发完整同步后再查询。")

    with _SUITE_LOCK:
        _SUITE_CACHE[str(p.resolve())] = (ckey, decoded, sync_time)
    return decoded, sync_time


def _normalize_border_payload(payload: Any, event_id: int, source_label: str) -> dict[str, Any] | None:
    if not isinstance(payload, dict):
        return None
    items: list[dict[str, Any]] = []
    updated_at = str(payload.get("updated_at") or payload.get("updatedAt") or "")
    raw_items = payload.get("items")
    if isinstance(raw_items, list):
        for row in raw_items:
            if not isinstance(row, dict) or row.get("rank") is None or row.get("score") is None:
                continue
            try:
                pred = row.get("prediction")
                items.append({
                    "rank": int(row["rank"]),
                    "score": int(row["score"]),
                    "prediction": int(pred) if pred is not None and int(pred) > 0 else None,
                })
            except (TypeError, ValueError):
                continue
    else:
        raw_data = payload.get("data")
        if isinstance(raw_data, list):
            for row in raw_data:
                if not isinstance(row, dict):
                    continue
                rk = row.get("rank")
                sc = row.get("score")
                if rk is None or sc is None:
                    continue
                try:
                    pred = row.get("prediction") or row.get("predict")
                    items.append({
                        "rank": int(rk),
                        "score": int(sc),
                        "prediction": int(pred) if pred is not None and int(pred) > 0 else None,
                    })
                except (TypeError, ValueError):
                    continue
        elif isinstance(raw_data, dict):
            for k, v in raw_data.items():
                if not str(k).isdigit():
                    continue
                try:
                    items.append({"rank": int(k), "score": int(v), "prediction": None})
                except (TypeError, ValueError):
                    continue

    if not items:
        return None
    # Format ISO UTC timestamp into Beijing time
    if updated_at:
        cand = updated_at[:-1] + "+00:00" if updated_at.endswith(("Z", "z")) else updated_at
        try:
            dt = datetime.fromisoformat(cand)
            updated_at = dt.astimezone(CN_TZ).strftime("%Y-%m-%d %H:%M:%S") if dt.tzinfo else updated_at
        except ValueError:
            pass
    else:
        updated_at = datetime.now(tz=CN_TZ).strftime("%Y-%m-%d %H:%M:%S")

    items.sort(key=lambda x: x["rank"])
    return {"event_id": int(event_id), "updated_at": updated_at, "source": source_label, "items": items}


class CnBorderClient:
    """In-memory TTL-cached client for public CN event border endpoints."""

    def __init__(
        self,
        ttl_sec: int = 90,
        sources: tuple[tuple[str, str], ...] = DEFAULT_BORDER_URLS,
        http_get: Callable[[str, float], bytes] | None = None,
    ) -> None:
        self.ttl_sec = max(15, int(ttl_sec))
        self.sources = sources
        self.http_get = http_get or _default_http_get
        self._lock = threading.Lock()
        self._cache: dict[int, tuple[float, dict[str, Any]]] = {}

    def fetch(self, event_id: int) -> dict[str, Any]:
        eid = int(event_id)
        now = time.time()
        with self._lock:
            hit = self._cache.get(eid)
            if hit is not None and (now - hit[0]) < self.ttl_sec:
                return hit[1]
        for label, tmpl in self.sources:
            url = tmpl.format(event_id=eid)
            try:
                raw = self.http_get(url, 8.0)
                payload = json.loads(raw.decode("utf-8"))
                norm = _normalize_border_payload(payload, eid, label)
                if norm is not None:
                    with self._lock:
                        self._cache[eid] = (now, norm)
                    return norm
            except Exception:
                continue
        raise RuntimeError("公开档线服务暂时无法访问或暂无本期国服数据，请稍后再试。")


def _parse_tokens(text: str) -> list[str]:
    return [t.strip() for t in str(text or "").split() if t.strip()]


def _card_unit(card: dict[str, Any]) -> str:
    cid = int(card.get("characterId") or 0)
    sup = normalize_unit(card.get("supportUnit"))
    if cid >= 21 and sup and sup != "none":
        return sup
    info = CHARACTER_INFO.get(cid)
    return info[2] if info else "piapro"


def _card_stats(card: dict[str, Any]) -> dict[str, int]:
    params = card.get("cardParameters")
    p1 = p2 = p3 = 0
    if isinstance(params, list) and params:
        for row in params:
            if not isinstance(row, dict):
                continue
            pt = row.get("cardParameterType")
            val = int(row.get("power") or 0)
            if pt == "param1":
                p1 = max(p1, val)
            elif pt == "param2":
                p2 = max(p2, val)
            elif pt == "param3":
                p3 = max(p3, val)
    elif isinstance(params, dict):
        for k, target in (("param1", "p1"), ("param2", "p2"), ("param3", "p3")):
            arr = params.get(k)
            if isinstance(arr, list) and arr:
                v = int(arr[-1] or 0)
                if target == "p1":
                    p1 = v
                elif target == "p2":
                    p2 = v
                else:
                    p3 = v
    if p1 or p2 or p3:
        # Include trained special bonus if present
        p1 += int(card.get("specialTrainingPower1BonusFixed") or 0)
        p2 += int(card.get("specialTrainingPower2BonusFixed") or 0)
        p3 += int(card.get("specialTrainingPower3BonusFixed") or 0)
        return {"performance": p1, "technique": p2, "stamina": p3, "total": p1 + p2 + p3}
    return {}


def _iter_music_results(suite: dict[str, Any]):
    """Yield normalized (music_id, difficulty, play_result, high_score, fc, ap) rows.

    Supports both legacy dict-list ``userMusicResults`` and CN 6.4.0 columnar
    ``compactUserMusicResults`` (with ``__ENUM__`` or ``enums`` lookup tables).
    """
    for row in suite.get("userMusicResults") or ():
        if not isinstance(row, dict):
            continue
        mid = row.get("musicId")
        diff = str(row.get("musicDifficultyType") or row.get("musicDifficulty") or "").strip().lower()
        if mid is None or not diff:
            continue
        yield (
            int(mid),
            diff,
            str(row.get("playResult") or "").strip().lower(),
            int(row.get("highScore") or 0),
            bool(row.get("fullComboFlg")),
            bool(row.get("fullPerfectFlg")),
        )

    compact = suite.get("compactUserMusicResults")
    if isinstance(compact, dict):
        enums = compact.get("__ENUM__") or compact.get("enums") or {}
        if not isinstance(enums, dict):
            enums = {}
        diff_enum = enums.get("musicDifficultyType") or ()
        pr_enum = enums.get("playResult") or ()
        mids = compact.get("musicId") or ()
        diffs = compact.get("musicDifficultyType") or ()
        prs = compact.get("playResult") or ()
        scores = compact.get("highScore") or ()
        fcs = compact.get("fullComboFlg") or ()
        aps = compact.get("fullPerfectFlg") or ()
        n = min(len(mids), len(diffs))
        for i in range(n):
            mid = mids[i]
            if mid is None:
                continue
            d_raw = diffs[i]
            if isinstance(d_raw, int) and not isinstance(d_raw, bool) and 0 <= d_raw < len(diff_enum):
                diff = str(diff_enum[d_raw] or "").strip().lower()
            else:
                diff = str(d_raw or "").strip().lower()
            if not diff:
                continue
            pr_raw = prs[i] if i < len(prs) else ""
            if isinstance(pr_raw, int) and not isinstance(pr_raw, bool) and 0 <= pr_raw < len(pr_enum):
                pr = str(pr_enum[pr_raw] or "").strip().lower()
            else:
                pr = str(pr_raw or "").strip().lower()
            hs = int(scores[i] or 0) if i < len(scores) else 0
            fc = bool(fcs[i]) if i < len(fcs) else False
            ap = bool(aps[i]) if i < len(aps) else False
            yield (int(mid), diff, pr, hs, fc, ap)


def _build_best_music_status(suite: dict[str, Any]) -> dict[tuple[int, str], dict[str, Any]]:
    """Deduplicate music results across playTypes keeping the best status and score."""
    best: dict[tuple[int, str], dict[str, Any]] = {}
    for mid, diff, pr, hs, fc, ap in _iter_music_results(suite):
        key = (mid, diff)
        if ap or pr == "full_perfect":
            st = "ap"
        elif fc or pr == "full_combo":
            st = "fc"
        elif pr == "clear" or (hs > 0 and pr != "not_clear"):
            st = "clear"
        else:
            st = "none"
        prev = best.get(key)
        if prev is None:
            best[key] = {"status": st, "high_score": hs}
        else:
            if _STATUS_RANK[st] > _STATUS_RANK[prev["status"]]:
                prev["status"] = st
            if hs > prev["high_score"]:
                prev["high_score"] = hs
    return best


def _extract_command(content: str) -> tuple[str, str] | None:
    """Match leading query command (optional /) and return (canonical_cmd, rest)."""
    raw = str(content or "").strip()
    if not raw:
        return None
    if raw.startswith("/"):
        raw = raw[1:].strip()
    low = raw.lower()
    if low.startswith("pjsk "):
        raw = raw[5:].strip()
        low = raw.lower()
    elif low.startswith("pjsk") and len(raw) > 4 and raw[4] in ("进", "卡", "歌", "活"):
        raw = raw[4:].strip()
        low = raw.lower()

    command_table: tuple[tuple[str, tuple[str, ...]], ...] = (
        ("help", ("帮助", "指令", "查指令", "菜单", "help")),
        ("box", ("卡牌一览", "卡面一览", "卡一览", "查箱", "card-box", "box")),
        ("card", ("查卡牌", "查卡", "查牌", "卡面", "card")),
        ("rank", ("难度排行", "歌曲列表", "songs", "musiclist")),
        ("music_rewards", ("打歌奖励", "歌曲奖励", "剩余奖励", "打歌水晶", "挖矿", "rewards", "reward", "mr")),
        ("music", ("查曲", "查歌", "歌曲", "song", "music")),
        ("event_list", ("活动列表", "活动一览", "events")),
        ("event", ("查活动", "活动", "event")),
        ("honors", ("称号进度", "牌子进度", "称号", "牌子", "honors", "honor")),
        ("arrest", ("逮捕",)),
        ("profile", ("个人信息", "名片", "profile")),
        ("progress", ("歌曲进度", "打歌进度", "进度")),
        ("b30", ("b30",)),
        ("border_predict", ("榜线预测", "sk预测", "skp", "预测")),
        ("border", ("sk线", "skl", "榜线", "档线", "sk")),
        ("challenge", ("每日挑战", "挑战信息", "挑战一览", "挑战进度", "challenge")),
        ("power_bonus", ("角色加成", "加成信息", "加成一览", "加成进度", "power", "bonus")),
        ("bonds", ("羁绊等级", "羁绊信息", "角色羁绊", "牵绊等级", "羁绊", "牵绊", "bonds", "bond")),
        ("leader_count", ("队长次数", "角色次数", "队长统计", "领队统计", "队长游玩次数", "leader")),
        ("cr_missions", ("角色等级任务", "cr任务", "cr")),
    )
    for canonical, aliases in command_table:
        for al in sorted(aliases, key=len, reverse=True):
            if low == al:
                return canonical, ""
            if low.startswith(al):
                nxt = raw[len(al):]
                # Require whitespace or digit/dash boundary for ASCII aliases to avoid false hits
                if al.isascii() and nxt and nxt[0].isalpha():
                    continue
                return canonical, nxt.strip()
    return None


def _help_text() -> str:
    return "\n".join([
        "国服查询指令速查（加不加斜杠都可以）：",
        "1. 帮助 / help — 查看这份指令说明",
        "2. 查卡 <编号或条件> — 例如：查卡 190、查卡 -1、查卡 mnr-1、查卡 25时 4星",
        "3. 查箱 [条件] — 卡牌一览（灰色为未持有），例如：查箱 25时 4星",
        "4. 查曲 <歌名或编号> — 例如：查曲 112；另有 难度排行 master 31",
        "5. 活动 [编号或条件] — 不填看当期活动；另有 活动列表 mmj 橙",
        "6. 个人信息 / 逮捕 / 牌子 [关键词] — 名片、打歌统计与称号总览",
        "7. 进度 [难度] / b30 [难度] / 打歌奖励 — 通关进度、B30 成绩单与剩余挖矿奖励",
        "8. 榜线 / 榜线预测 — 例如：榜线 100 1000、sk预测",
        "9. 养成：每日挑战 / 角色加成 / 羁绊 [角色] / 队长次数 / cr任务 <角色>",
        "",
        "提示：原有「状态」与「烤森监听」指令保持不变。",
    ])


def _handle_card(arg: str, store: CnMasterStore, conf: dict[str, Any], av_dir, at_dir) -> dict[str, Any]:
    cards = store.get_table("cards")
    if not cards:
        return {"text": "暂未获取到国服卡牌数据，请稍后重试。"}
    skills_by_id = {int(s["id"]): s for s in store.get_table("skills", required=False) if isinstance(s, dict) and s.get("id") is not None}

    def _to_card_reply(card: dict[str, Any]) -> dict[str, Any]:
        cid = int(card.get("characterId") or 0)
        ch_name = CHARACTER_INFO.get(cid, (f"角色 #{cid}", "", "piapro"))[0]
        sk = skills_by_id.get(int(card.get("skillId") or 0))
        sid = card.get("cardSupplyId")
        sup_lbl = SUPPLY_LABELS.get(int(sid), "") if sid is not None else ""
        rarity = str(card.get("cardRarityType") or "")
        has_trained = rarity in ("rarity_3", "rarity_4")
        allow_remote = bool(conf.get("query_remote_assets", False))
        ab = str(card.get("assetbundleName") or "").strip()
        payload = {
            "card_id": card.get("id"),
            "character_id": cid,
            "character": ch_name,
            "unit": _card_unit(card),
            "title": str(card.get("prefix") or "未命名卡牌"),
            "rarity": rarity,
            "attr": str(card.get("attr") or ""),
            "release_date": _fmt_date_ms(card.get("releaseAt")),
            "supply_label": sup_lbl,
            "stats": _card_stats(card),
            "skill_name": str((sk or {}).get("name") or card.get("gachaPhrase") or "暂无技能名称"),
            "skill_desc": format_skill_description(sk, level=4),
            "has_trained": has_trained,
            "normal_img": card_art_urls(ab, trained=False) if (allow_remote and ab) else None,
            "trained_img": card_art_urls(ab, trained=True) if (allow_remote and ab and has_trained) else None,
            "thumb_cache_dir": _thumb_cache_dir(conf),
        }
        img = _QR.render_card_detail(payload, avatar_dir=av_dir, attr_dir=at_dir,
                                     allow_remote=allow_remote)
        caption = f"#{payload['card_id']} {payload['title']}（{ch_name} · {RARITY_DISPLAY.get(rarity, rarity)}）"
        return {"image_bytes": img, "image_name": f"card_{payload['card_id']}.png", "text": caption}

    if not arg:
        return {"text": "请输入卡牌编号或筛选条件，例如：查卡 190、查卡 -1、查卡 mnr-1、查卡 25时 4星"}

    tokens = _parse_tokens(arg)
    sorted_cards = sorted(cards, key=lambda c: (int(c.get("releaseAt") or 0), int(c.get("id") or 0)))

    # Exact ID
    if len(tokens) == 1 and tokens[0].isdigit():
        target_id = int(tokens[0])
        hit = next((c for c in cards if int(c.get("id") or 0) == target_id), None)
        return _to_card_reply(hit) if hit else {"text": f"没有找到编号为 {target_id} 的国服卡牌。"}

    # Latest card: -1, -2...
    if len(tokens) == 1 and re.match(r"^-\d+$", tokens[0]):
        idx = int(tokens[0])
        if 1 <= abs(idx) <= len(sorted_cards):
            return _to_card_reply(sorted_cards[idx])
        return {"text": "超出当前国服卡牌数量范围，请换个序号试试。"}

    # Character relative latest: mnr-1, 瑞希-2...
    if len(tokens) == 1 and (m := _RE_CHAR_REL.match(tokens[0])):
        ch_key, n_str = m.group(1).lower(), m.group(2)
        cid = CHARACTER_ALIASES.get(ch_key)
        if cid is not None:
            ch_cards = [c for c in sorted_cards if int(c.get("characterId") or 0) == cid]
            n = int(n_str)
            if 1 <= n <= len(ch_cards):
                return _to_card_reply(ch_cards[-n])
            return {"text": f"该角色当前共有 {len(ch_cards)} 张卡牌，请输入 1 到 {len(ch_cards)} 之间的序号。"}

    # Multi-token filter
    want_char: int | None = None
    want_unit: str | None = None
    want_attr: str | None = None
    want_rarity: str | None = None
    want_supply: str | None = None
    keywords: list[str] = []
    for t in tokens:
        tl = t.lower()
        if tl in RARITY_ALIASES and want_rarity is None:
            want_rarity = RARITY_ALIASES[tl]
        elif tl in ATTR_ALIASES and want_attr is None:
            want_attr = ATTR_ALIASES[tl]
        elif tl in UNIT_ALIASES and want_unit is None:
            want_unit = UNIT_ALIASES[tl]
        elif tl in CHARACTER_ALIASES and want_char is None:
            want_char = CHARACTER_ALIASES[tl]
        elif tl in SUPPLY_ALIASES and want_supply is None:
            want_supply = SUPPLY_ALIASES[tl]
        else:
            keywords.append(tl)

    matches: list[dict[str, Any]] = []
    for c in reversed(sorted_cards):
        cid = int(c.get("characterId") or 0)
        if want_char is not None and cid != want_char:
            continue
        if want_unit is not None and _card_unit(c) != want_unit:
            continue
        if want_attr is not None and str(c.get("attr") or "").lower() != want_attr:
            continue
        if want_rarity is not None and str(c.get("cardRarityType") or "") != want_rarity:
            continue
        if want_supply is not None:
            sid = int(c.get("cardSupplyId") or 0)
            lbl = SUPPLY_LABELS.get(sid, "")
            if want_supply == "limited" and sid not in (3, 4, 5, 6, 7):
                continue
            if want_supply == "normal" and sid not in (0, 1):
                continue
            if want_supply == "birthday" and str(c.get("cardRarityType") or "") != "rarity_birthday" and sid != 2:
                continue
            if want_supply in ("festival", "colorful_festival_limited") and sid != 4:
                continue
            if want_supply == "bloom_festival_limited" and sid != 6:
                continue
            if want_supply == "collaboration_limited" and sid != 5:
                continue
            if want_supply == "unit_event_limited" and sid != 7:
                continue
            _ = lbl
        if keywords:
            ch_name = CHARACTER_INFO.get(cid, ("", "", ""))[0].lower()
            hay = f"{c.get('prefix', '')} {ch_name}".lower()
            if not all(kw in hay for kw in keywords):
                continue
        matches.append(c)

    if not matches:
        return {"text": "没有找到符合条件的国服卡牌，可以减少筛选条件后再试。"}
    if len(matches) == 1:
        return _to_card_reply(matches[0])

    lines = [f"共找到 {len(matches)} 张符合条件的卡牌（展示最新前 15 张）："]
    for c in matches[:15]:
        cid = int(c.get("characterId") or 0)
        ch_short = CHARACTER_INFO.get(cid, ("?", "?", ""))[1]
        r_lbl = RARITY_DISPLAY.get(str(c.get("cardRarityType") or ""), "")
        a_lbl = ATTR_DISPLAY.get(str(c.get("attr") or "").lower(), "")
        lines.append(f"· #{c.get('id')} [{r_lbl}·{a_lbl}] {ch_short} — {c.get('prefix', '未命名')}")
    lines.append("发送「查卡 编号」即可查看单卡详情图。")
    return {"text": "\n".join(lines)}


def _handle_music(arg: str, store: CnMasterStore, conf: dict[str, Any], av_dir, at_dir) -> dict[str, Any]:
    if not arg:
        return {"text": "请输入歌名关键词或歌曲编号，例如：查曲 112 或 查曲 群青"}
    musics = store.get_table("musics")
    diffs_all = store.get_table("musicDifficulties", required=False)
    by_mid: dict[int, list[dict[str, Any]]] = {}
    for d in diffs_all:
        if isinstance(d, dict) and d.get("musicId") is not None:
            by_mid.setdefault(int(d["musicId"]), []).append(d)

    q = arg.strip()
    if q.lower().startswith("music") and q[5:].isdigit():
        q = q[5:]
    matches: list[dict[str, Any]] = []
    if q.isdigit():
        mid = int(q)
        hit = next((m for m in musics if int(m.get("id") or 0) == mid), None)
        if hit:
            matches = [hit]
    else:
        ql = q.lower()
        exact = [m for m in musics if str(m.get("title") or "").lower() == ql]
        if exact:
            matches = exact
        else:
            matches = [
                m for m in musics
                if ql in str(m.get("title") or "").lower()
                or ql in str(m.get("pronunciation") or "").lower()
            ]
    if not matches:
        return {"text": f"没有找到与「{arg}」匹配的国服歌曲，请换个关键词或歌曲编号试试。"}
    if len(matches) > 1:
        lines = [f"找到 {len(matches)} 首候选歌曲（前 15 首）："]
        for m in matches[:15]:
            lines.append(f"· #{m.get('id')} {m.get('title', '未命名')}")
        lines.append("发送「查曲 编号」即可查看该曲详情图。")
        return {"text": "\n".join(lines)}

    m = matches[0]
    mid = int(m["id"])
    # Optional merge with local Suite scores (silent skip if unavailable)
    user_best: dict[tuple[int, str], dict[str, Any]] = {}
    sync_time = ""
    try:
        suite, sync_time = load_cn_suite(
            conf.get("query_suite_path"),
            aes_config_path=conf.get("query_suite_aes_config_path"),
            schema_path=conf.get("query_schema_path"),
        )
        user_best = _build_best_music_status(suite)
    except SuiteLoadError:
        pass

    diff_rows = []
    d_map = {str(d.get("musicDifficulty") or "").lower(): d for d in by_mid.get(mid, ())}
    for dk in _QR.DIFF_ORDER:
        if dk not in d_map:
            continue
        d = d_map[dk]
        rec = user_best.get((mid, dk))
        diff_rows.append({
            "difficulty": dk,
            "level": d.get("playLevel"),
            "note_count": d.get("totalNoteCount"),
            "status": rec["status"] if rec else ("none" if user_best else ""),
            "high_score": rec["high_score"] if rec else 0,
        })
    payload = {
        "music_id": mid,
        "title": str(m.get("title") or "未命名歌曲"),
        "release_date": _fmt_date_ms(m.get("publishedAt")),
        "lyricist": m.get("lyricist") or "-",
        "composer": m.get("composer") or "-",
        "arranger": m.get("arranger") or "-",
        "categories": list(m.get("categories") or ()),
        "difficulties": diff_rows,
        "sync_time": sync_time,
    }
    img = _QR.render_music_detail(payload, avatar_dir=av_dir, attr_dir=at_dir,
                                  allow_remote=bool(conf.get("query_remote_assets", False)))
    return {"image_bytes": img, "image_name": f"music_{mid}.png", "text": f"#{mid} {payload['title']}"}


def _handle_rank(arg: str, store: CnMasterStore, conf: dict[str, Any]) -> dict[str, Any]:
    tokens = _parse_tokens(arg)
    diff = "master"
    lo = hi = None
    filter_status = ""
    for t in tokens:
        tl = t.lower()
        if tl in DIFFICULTY_ALIASES:
            diff = DIFFICULTY_ALIASES[tl]
        elif (m := _RE_LEVEL_RANGE.match(tl)):
            lo = int(m.group(1))
            hi = int(m.group(2) or m.group(1))
            if lo > hi:
                lo, hi = hi, lo
        elif tl in ("未ap", "noap"):
            filter_status = "not_ap"
        elif tl in ("未fc", "nofc"):
            filter_status = "not_fc"
        elif tl in ("未通关", "未打", "未完成", "noclear"):
            filter_status = "not_clear"

    user_best: dict[tuple[int, str], dict[str, Any]] = {}
    if filter_status:
        suite, _ = load_cn_suite(
            conf.get("query_suite_path"),
            aes_config_path=conf.get("query_suite_aes_config_path"),
            schema_path=conf.get("query_schema_path"),
        )
        user_best = _build_best_music_status(suite)

    musics = {int(m["id"]): m for m in store.get_table("musics") if m.get("id") is not None}
    diffs = store.get_table("musicDifficulties")
    rows = []
    for d in diffs:
        if str(d.get("musicDifficulty") or "").lower() != diff:
            continue
        lvl = int(d.get("playLevel") or 0)
        if lo is not None and hi is not None and not (lo <= lvl <= hi):
            continue
        mid = int(d.get("musicId") or 0)
        st = user_best.get((mid, diff), {}).get("status", "none")
        if filter_status == "not_ap" and st == "ap":
            continue
        if filter_status == "not_fc" and st in ("fc", "ap"):
            continue
        if filter_status == "not_clear" and st in ("clear", "fc", "ap"):
            continue
        rows.append((lvl, mid, musics.get(mid, {}).get("title") or f"歌曲 #{mid}", st))

    rows.sort(key=lambda x: (-x[0], x[1]))
    if not rows:
        return {"text": "没有找到符合条件的谱面，可以调整等级或难度后再试。"}
    lbl_map = {"ap": "全完美", "fc": "全连", "clear": "通关", "none": "未打"}
    head = f"{diff.upper()} 谱面列表" + (f" Lv.{lo}" if lo == hi and lo is not None else (f" Lv.{lo}-{hi}" if lo is not None else ""))
    lines = [f"{head}（共 {len(rows)} 首，展示前 20 首）："]
    for lvl, mid, title, st in rows[:20]:
        st_txt = f" [{lbl_map[st]}]" if filter_status else ""
        lines.append(f"· Lv.{lvl} #{mid} {title}{st_txt}")
    return {"text": "\n".join(lines)}


def _pick_current_event(events: list[dict[str, Any]], now_ms: int) -> dict[str, Any] | None:
    if not events:
        return None
    active = [e for e in events if int(e.get("startAt") or 0) <= now_ms <= int(e.get("aggregateAt") or e.get("closedAt") or 0)]
    if active:
        return sorted(active, key=lambda e: int(e.get("startAt") or 0))[-1]
    upcoming = [e for e in events if int(e.get("startAt") or 0) > now_ms]
    if upcoming:
        return sorted(upcoming, key=lambda e: int(e.get("startAt") or 0))[0]
    return sorted(events, key=lambda e: int(e.get("id") or 0))[-1]


def _handle_event(arg: str, store: CnMasterStore, conf: dict[str, Any], av_dir, at_dir, list_mode: bool = False) -> dict[str, Any]:
    events = store.get_table("events")
    if not events:
        return {"text": "暂未获取到国服活动数据，请稍后重试。"}
    now_ms = int(time.time() * 1000)

    def _render_single(ev: dict[str, Any]) -> dict[str, Any]:
        eid = int(ev.get("id") or 0)
        start_ms = int(ev.get("startAt") or 0)
        end_ms = int(ev.get("aggregateAt") or ev.get("closedAt") or 0)
        if start_ms <= now_ms <= end_ms:
            st_lbl, cd = "进行中", _fmt_countdown(end_ms, now_ms)
        elif now_ms < start_ms:
            st_lbl, cd = "即将开启", f"距离开启：{_fmt_countdown(start_ms, now_ms).replace('剩余 ', '')}"
        else:
            st_lbl, cd = "已结束", ""

        # Bonus attribute & characters
        bonus_attr = ""
        bonus_cids: list[int] = []
        char_units = {int(u["id"]): u for u in store.get_table("gameCharacterUnits", required=False) if isinstance(u, dict) and u.get("id") is not None}
        for eb in store.get_table("eventDeckBonuses", required=False):
            if int(eb.get("eventId") or 0) != eid:
                continue
            if not bonus_attr and eb.get("cardAttr"):
                bonus_attr = str(eb["cardAttr"]).lower()
            cuid = eb.get("gameCharacterUnitId")
            if cuid is not None and int(cuid) in char_units:
                cid = int(char_units[int(cuid)].get("gameCharacterId") or 0)
                if cid and cid not in bonus_cids:
                    bonus_cids.append(cid)
        bonus_chars = [{"id": cid, "short": CHARACTER_INFO.get(cid, ("", "", ""))[1]} for cid in sorted(bonus_cids)]

        # Related event cards
        cards_by_id = {int(c["id"]): c for c in store.get_table("cards", required=False) if isinstance(c, dict) and c.get("id") is not None}
        ev_cards = []
        for ec in store.get_table("eventCards", required=False):
            if int(ec.get("eventId") or 0) != eid:
                continue
            c = cards_by_id.get(int(ec.get("cardId") or 0))
            if c:
                cid = int(c.get("characterId") or 0)
                ev_cards.append({
                    "id": c.get("id"),
                    "rarity": c.get("cardRarityType"),
                    "character": CHARACTER_INFO.get(cid, ("", "", ""))[0],
                    "title": c.get("prefix") or "未命名卡牌",
                })

        # Overlapping gachas
        gachas = []
        for g in store.get_table("gachas", required=False):
            gs, ge = int(g.get("startAt") or 0), int(g.get("endAt") or 0)
            if gs and ge and gs <= end_ms and ge >= start_ms:
                gachas.append({"name": g.get("name") or "未命名卡池", "end_text": _fmt_ts_ms(ge)})
        gachas = gachas[:4]

        payload = {
            "event_id": eid,
            "name": str(ev.get("name") or f"活动 #{eid}"),
            "event_type": str(ev.get("eventType") or ""),
            "status_label": st_lbl,
            "start_text": _fmt_ts_ms(start_ms),
            "end_text": _fmt_ts_ms(end_ms),
            "countdown_text": cd,
            "bonus_attr": bonus_attr,
            "bonus_characters": bonus_chars,
            "event_cards": ev_cards,
            "gachas": gachas,
        }
        img = _QR.render_event_detail(payload, avatar_dir=av_dir, attr_dir=at_dir,
                                      allow_remote=bool(conf.get("query_remote_assets", False)))
        return {"image_bytes": img, "image_name": f"event_{eid}.png", "text": f"活动 #{eid} {payload['name']}"}

    if not list_mode and not arg:
        cur = _pick_current_event(events, now_ms)
        return _render_single(cur) if cur else {"text": "当前没有可展示的活动信息。"}

    tokens = _parse_tokens(arg)
    if not list_mode and len(tokens) == 1 and tokens[0].isdigit():
        eid = int(tokens[0])
        hit = next((e for e in events if int(e.get("id") or 0) == eid), None)
        return _render_single(hit) if hit else {"text": f"没有找到编号为 {eid} 的国服活动。"}

    # Filter list
    want_attr: str | None = None
    want_unit: str | None = None
    kws: list[str] = []
    for t in tokens:
        tl = t.lower()
        if tl in ATTR_ALIASES:
            want_attr = ATTR_ALIASES[tl]
        elif tl in UNIT_ALIASES:
            want_unit = UNIT_ALIASES[tl]
        else:
            kws.append(tl)

    eb_by_event: dict[int, tuple[set[str], set[str]]] = {}
    if want_attr or want_unit:
        cu_map = {int(u["id"]): normalize_unit(u.get("unit")) for u in store.get_table("gameCharacterUnits", required=False) if u.get("id") is not None}
        for eb in store.get_table("eventDeckBonuses", required=False):
            eid = int(eb.get("eventId") or 0)
            attrs, units = eb_by_event.setdefault(eid, (set(), set()))
            if eb.get("cardAttr"):
                attrs.add(str(eb["cardAttr"]).lower())
            cuid = eb.get("gameCharacterUnitId")
            if cuid is not None and int(cuid) in cu_map:
                units.add(cu_map[int(cuid)])

    matched = []
    for ev in sorted(events, key=lambda e: int(e.get("id") or 0), reverse=True):
        eid = int(ev.get("id") or 0)
        if want_attr and want_attr not in eb_by_event.get(eid, (set(), set()))[0]:
            continue
        if want_unit and want_unit not in eb_by_event.get(eid, (set(), set()))[1]:
            continue
        if kws and not all(k in str(ev.get("name") or "").lower() for k in kws):
            continue
        matched.append(ev)

    if not matched:
        return {"text": "没有找到符合条件的国服活动，可以换个关键词试试。"}
    if not list_mode and len(matched) == 1:
        return _render_single(matched[0])
    lines = [f"共找到 {len(matched)} 期国服活动（最新前 12 期）："]
    for ev in matched[:12]:
        et = EVENT_TYPE_LABELS.get(str(ev.get("eventType") or ""), "活动")
        lines.append(f"· #{ev.get('id')} [{et}] {ev.get('name', '未命名')}（{_fmt_date_ms(ev.get('startAt'))}）")
    lines.append("发送「活动 编号」即可查看详情图。")
    return {"text": "\n".join(lines)}


def _build_profile_payload(
    suite: dict[str, Any],
    sync_time: str,
    store: CnMasterStore,
    mode: str,
    conf: dict[str, Any] | None = None,
) -> dict[str, Any]:
    gd = suite.get("userGamedata") or {}
    prof = suite.get("userProfile") or {}
    if not prof and isinstance(suite.get("user"), dict):
        prof = suite["user"].get("userProfile") or {}
    name = str(gd.get("name") or "国服玩家")
    rank = int(gd.get("rank") or 0)
    uid = str(gd.get("userId") or "")
    word = str(prof.get("word") or "")

    # Active deck
    allow_remote = bool((conf or {}).get("query_remote_assets", False))
    deck_cards_out: list[dict[str, Any]] = []
    cards_master = {int(c["id"]): c for c in store.get_table("cards", required=False) if isinstance(c, dict) and c.get("id") is not None}
    user_cards_map = {int(uc["cardId"]): uc for uc in (suite.get("userCards") or ()) if isinstance(uc, dict) and uc.get("cardId") is not None}
    active_deck_id = gd.get("deck")
    deck_obj = next((d for d in (suite.get("userDecks") or ()) if isinstance(d, dict) and d.get("deckId") == active_deck_id), None)
    if deck_obj is None and suite.get("userDecks"):
        deck_obj = suite["userDecks"][0]
    if isinstance(deck_obj, dict):
        for slot in ("member1", "member2", "member3", "member4", "member5"):
            card_id = deck_obj.get(slot)
            if not card_id:
                continue
            cm = cards_master.get(int(card_id), {})
            uc = user_cards_map.get(int(card_id), {})
            cid = int(cm.get("characterId") or 0)
            rarity = str(cm.get("cardRarityType") or "rarity_3")
            def_img = str(uc.get("defaultImage") or "").lower()
            sp_st = str(uc.get("specialTrainingStatus") or "").lower()
            can_train = rarity in ("rarity_3", "rarity_4")
            if def_img == "special_training":
                is_trained = True
            elif def_img == "original":
                is_trained = False
            else:
                is_trained = can_train and sp_st == "done"
            ab = str(cm.get("assetbundleName") or "").strip()
            if allow_remote and ab:
                thumb_urls = (
                    card_thumb_urls(ab, trained=True) + card_thumb_urls(ab, trained=False)
                    if is_trained
                    else card_thumb_urls(ab, trained=False)
                )
            else:
                thumb_urls = ()
            deck_cards_out.append({
                "card_id": int(card_id),
                "character_id": cid or None,
                "character": CHARACTER_INFO.get(cid, ("", "", ""))[1],
                "rarity": rarity,
                "attr": str(cm.get("attr") or "").lower(),
                "trained": is_trained,
                "thumb_urls": thumb_urls,
                "level": uc.get("level") or "-",
                "master_rank": int(uc.get("masterRank") or 0),
            })

    # Per-difficulty totals
    best = _build_best_music_status(suite)
    master_totals: dict[str, int] = {}
    for d in store.get_table("musicDifficulties", required=False):
        dk = str(d.get("musicDifficulty") or "").lower()
        if dk:
            master_totals[dk] = master_totals.get(dk, 0) + 1

    diff_stats = []
    for dk in _QR.DIFF_ORDER:
        clr = fc = ap = 0
        for (_, d_key), rec in best.items():
            if d_key != dk:
                continue
            if rec["status"] in ("clear", "fc", "ap"):
                clr += 1
            if rec["status"] in ("fc", "ap"):
                fc += 1
            if rec["status"] == "ap":
                ap += 1
        tot = master_totals.get(dk, 0)
        if tot == 0 and clr == 0:
            continue
        diff_stats.append({"difficulty": dk, "clear": clr, "fc": fc, "ap": ap, "total": tot})

    # Challenge Live solo top 5
    ch_rows = []
    for row in suite.get("userChallengeLiveSoloResults") or ():
        if not isinstance(row, dict) or row.get("characterId") is None:
            continue
        cid = int(row["characterId"])
        ch_rows.append({
            "character_id": cid,
            "name": CHARACTER_INFO.get(cid, (f"#{cid}", f"#{cid}", ""))[1],
            "high_score": int(row.get("highScore") or 0),
        })
    ch_rows.sort(key=lambda x: -x["high_score"])

    profile_honors: list[dict[str, Any]] = []
    if mode == "profile":
        try:
            import sys
            profile_honors = _get_p2().resolve_profile_honors(
                suite, store, conf or {}, sys.modules[__name__], best_music_status=best,
            )
        except Exception:
            profile_honors = []

    return {
        "mode": mode,
        "name": name,
        "rank": rank,
        "uid": uid,
        "word": word,
        "leader_character_id": deck_cards_out[0]["character_id"] if deck_cards_out else None,
        "deck": deck_cards_out,
        "profile_honors": profile_honors,
        "thumb_cache_dir": _thumb_cache_dir(conf or {}),
        "difficulty_stats": diff_stats,
        "challenge_top": ch_rows[:5],
        "sync_time": sync_time,
    }


def _handle_profile(store: CnMasterStore, conf: dict[str, Any], av_dir, at_dir, mode: str = "profile") -> dict[str, Any]:
    suite, sync_time = load_cn_suite(
        conf.get("query_suite_path"),
        aes_config_path=conf.get("query_suite_aes_config_path"),
        schema_path=conf.get("query_schema_path"),
    )
    payload = _build_profile_payload(suite, sync_time, store, mode=mode, conf=conf)
    img = _QR.render_profile_card(
        payload,
        avatar_dir=av_dir,
        attr_dir=at_dir,
        allow_remote=bool(conf.get("query_remote_assets", False)),
    )
    return {"image_bytes": img, "image_name": f"{mode}.png", "text": f"{payload['name']}（等级 {payload['rank']}）"}


def _handle_progress_or_b30(arg: str, store: CnMasterStore, conf: dict[str, Any], av_dir, at_dir, kind: str) -> dict[str, Any]:
    suite, sync_time = load_cn_suite(
        conf.get("query_suite_path"),
        aes_config_path=conf.get("query_suite_aes_config_path"),
        schema_path=conf.get("query_schema_path"),
    )
    gd = suite.get("userGamedata") or {}
    name = str(gd.get("name") or "国服玩家")
    rank = int(gd.get("rank") or 0)
    best = _build_best_music_status(suite)
    musics = {int(m["id"]): m for m in store.get_table("musics", required=False) if isinstance(m, dict) and m.get("id") is not None}
    diffs = store.get_table("musicDifficulties", required=False)

    target_diff: str | None = None
    for tok in _parse_tokens(arg):
        tl = tok.lower()
        if tl in DIFFICULTY_ALIASES:
            target_diff = DIFFICULTY_ALIASES[tl]
            break

    if kind == "progress":
        dk = target_diff or "master"
        by_lvl: dict[int, dict[str, int]] = {}
        for d in diffs:
            if str(d.get("musicDifficulty") or "").lower() != dk:
                continue
            lvl = int(d.get("playLevel") or 0)
            mid = int(d.get("musicId") or 0)
            bucket = by_lvl.setdefault(lvl, {"level": lvl, "total": 0, "clear": 0, "fc": 0, "ap": 0})
            bucket["total"] += 1
            st = best.get((mid, dk), {}).get("status", "none")
            if st in ("clear", "fc", "ap"):
                bucket["clear"] += 1
            if st in ("fc", "ap"):
                bucket["fc"] += 1
            if st == "ap":
                bucket["ap"] += 1
        levels = [by_lvl[k] for k in sorted(by_lvl)]
        totals = {
            "total": sum(x["total"] for x in levels),
            "clear": sum(x["clear"] for x in levels),
            "fc": sum(x["fc"] for x in levels),
            "ap": sum(x["ap"] for x in levels),
        }
        payload = {
            "kind": "progress",
            "name": name,
            "rank": rank,
            "difficulty": dk,
            "levels": levels,
            "totals": totals,
            "sync_time": sync_time,
        }
        img = _QR.render_progress_b30_card(payload, avatar_dir=av_dir, attr_dir=at_dir)
        return {"image_bytes": img, "image_name": f"progress_{dk}.png", "text": f"{name} {dk.upper()} 歌曲进度"}

    # kind == "b30"
    lvl_lookup: dict[tuple[int, str], int] = {}
    for d in diffs:
        mid = d.get("musicId")
        dk = str(d.get("musicDifficulty") or "").lower()
        if mid is not None and dk:
            lvl_lookup[(int(mid), dk)] = int(d.get("playLevel") or 0)

    entries = []
    for (mid, dk), rec in best.items():
        if target_diff and dk != target_diff:
            continue
        st = rec["status"]
        if st == "none":
            continue
        lvl = lvl_lookup.get((mid, dk), 0)
        bonus = 1.0 if st == "ap" else (0.5 if st == "fc" else 0.0)
        rating = float(lvl) + bonus
        entries.append({
            "music_id": mid,
            "title": str(musics.get(mid, {}).get("title") or f"歌曲 #{mid}"),
            "difficulty": dk,
            "level": lvl,
            "status": st,
            "high_score": rec["high_score"],
            "rating": rating,
        })
    entries.sort(key=lambda e: (-e["rating"], -e["level"], -e["high_score"], e["music_id"]))
    top30 = entries[:30]
    avg_rating = (sum(e["rating"] for e in top30) / len(top30)) if top30 else 0.0
    payload = {
        "kind": "b30",
        "name": name,
        "rank": rank,
        "scope_label": target_diff.upper() if target_diff else "全部难度",
        "entries": top30,
        "summary": {
            "avg_rating": avg_rating,
            "ap_count": sum(1 for e in top30 if e["status"] == "ap"),
            "fc_count": sum(1 for e in top30 if e["status"] in ("fc", "ap")),
        },
        "sync_time": sync_time,
    }
    img = _QR.render_progress_b30_card(payload, avatar_dir=av_dir, attr_dir=at_dir)
    return {"image_bytes": img, "image_name": "b30.png", "text": f"{name} B30 成绩单（参考均定 {avg_rating:.2f}）"}


def _handle_border(
    arg: str,
    store: CnMasterStore,
    border_client: CnBorderClient,
    av_dir,
    at_dir,
) -> dict[str, Any]:
    event_id: int | None = None
    want_ranks: list[int] = []
    for tok in _parse_tokens(arg):
        tl = tok.lower()
        if tl.startswith("event") and tl[5:].isdigit():
            event_id = int(tl[5:])
        elif tl.isdigit():
            rk = int(tl)
            if rk > 0 and rk not in want_ranks:
                want_ranks.append(rk)

    events = store.get_table("events", required=False)
    event_name = ""
    if event_id is None:
        cur = _pick_current_event(events, int(time.time() * 1000))
        if cur is None:
            return {"text": "暂未获取到当前国服活动信息，请稍后再试或指定活动编号。"}
        event_id = int(cur["id"])
        event_name = str(cur.get("name") or "")
    else:
        hit = next((e for e in events if int(e.get("id") or 0) == event_id), None)
        if hit:
            event_name = str(hit.get("name") or "")

    try:
        data = border_client.fetch(event_id)
    except RuntimeError as exc:
        return {"text": str(exc)}

    all_items = data["items"]
    if want_ranks:
        rank_set = set(want_ranks)
        chosen = [it for it in all_items if it["rank"] in rank_set]
    else:
        default_set = set(DEFAULT_BORDER_RANKS)
        chosen = [it for it in all_items if it["rank"] in default_set]
    if not chosen:
        chosen = all_items[:10]

    payload = {
        "event_id": event_id,
        "event_name": event_name or f"活动 #{event_id}",
        "updated_at": data["updated_at"],
        "source": data["source"],
        "items": chosen,
    }
    img = _QR.render_border_card(payload, avatar_dir=av_dir, attr_dir=at_dir)
    return {"image_bytes": img, "image_name": f"border_{event_id}.png", "text": f"国服活动 #{event_id} 实时档线"}


def _get_p2():
    if __package__:
        from . import sekai_query_p2
        return sekai_query_p2
    import sekai_query_p2
    return sekai_query_p2


def handle_command(
    content: str,
    config: dict[str, Any] | None = None,
    *,
    store: CnMasterStore | None = None,
    border_client: CnBorderClient | None = None,
    avatar_dir: str | Path | None = None,
    attr_dir: str | Path | None = None,
) -> dict[str, Any] | None:
    """Route one incoming QQ C2C message. Returns None if not a query command."""
    parsed = _extract_command(content)
    if parsed is None:
        return None
    cmd, arg = parsed
    conf = config or {}

    if cmd == "help":
        return {"text": _help_text()}

    master_store = store or _configured_store(conf)
    b_client = border_client or CnBorderClient(ttl_sec=int(conf.get("query_border_ttl_sec") or 90))
    av_dir = avatar_dir if avatar_dir is not None else conf.get("avatar_dir")
    at_dir = attr_dir if attr_dir is not None else conf.get("attr_dir")

    try:
        if cmd == "card":
            return _handle_card(arg, master_store, conf, av_dir, at_dir)
        if cmd == "music":
            return _handle_music(arg, master_store, conf, av_dir, at_dir)
        if cmd == "rank":
            return _handle_rank(arg, master_store, conf)
        if cmd == "event":
            return _handle_event(arg, master_store, conf, av_dir, at_dir, list_mode=False)
        if cmd == "event_list":
            return _handle_event(arg, master_store, conf, av_dir, at_dir, list_mode=True)
        if cmd == "profile":
            return _handle_profile(master_store, conf, av_dir, at_dir, mode="profile")
        if cmd == "arrest":
            return _handle_profile(master_store, conf, av_dir, at_dir, mode="arrest")
        if cmd == "progress":
            return _handle_progress_or_b30(arg, master_store, conf, av_dir, at_dir, kind="progress")
        if cmd == "b30":
            return _handle_progress_or_b30(arg, master_store, conf, av_dir, at_dir, kind="b30")
        if cmd == "border":
            return _handle_border(arg, master_store, b_client, av_dir, at_dir)

        p2 = _get_p2()
        import sys
        sq = sys.modules[__name__]
        if cmd == "box":
            return p2.handle_box(arg, master_store, conf, av_dir, at_dir, sq)
        if cmd == "honors":
            return p2.handle_honors(arg, master_store, conf, av_dir, at_dir, sq)
        if cmd == "border_predict":
            return p2.handle_border_predict(arg, master_store, b_client, conf, av_dir, at_dir, sq)
        if cmd == "challenge":
            return p2.handle_challenge(master_store, conf, av_dir, at_dir, sq)
        if cmd == "power_bonus":
            return p2.handle_power_bonus(master_store, conf, av_dir, at_dir, sq)
        if cmd == "bonds":
            return p2.handle_bonds(arg, master_store, conf, av_dir, at_dir, sq)
        if cmd == "leader_count":
            return p2.handle_leader_count(master_store, conf, av_dir, at_dir, sq)
        if cmd == "cr_missions":
            return p2.handle_cr_missions(arg, master_store, conf, av_dir, at_dir, sq)
        if cmd == "music_rewards":
            return p2.handle_music_rewards(master_store, conf, av_dir, at_dir, sq)
    except SuiteLoadError as exc:
        return {"text": str(exc)}
    except RuntimeError as exc:
        return {"text": str(exc)}
    return None

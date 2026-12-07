# -*- coding: utf-8 -*-
"""
Allegro-bot · QQ 官方机器人单聊推送与网关（隶属于 pjsek-tracker）
===================================================================
依据 QQ 开放平台 API v2（https://api.bot.qq.com）：

  · 凭证：AppID + AppSecret → POST /app/getAppAccessToken（2 小时有效，本地自动缓存刷新）
  · 鉴权头：Authorization: QQBot {access_token}
  · 网关：WebSocket 长连接（intents = GROUP_AND_C2C_EVENT = 1<<25），
          收到 C2C_MESSAGE_CREATE 口令绑定后保存 user_openid
  · 发消息：POST /v2/users/{user_openid}/messages
          msg_type 0=文本, 7=富媒体（先分片上传拿 file_info）
  · 上传：分片三步（upload_prepare → PUT 分片 → upload_part_finish → files 合并）
          图片软限 20MB / 普通文件 200MB

用法：
  python qqbot.py --check               # 检查凭据与取 token（不发消息）
  python qqbot.py --gateway             # 常驻：接收绑定口令 + 状态查询 + 心跳保活
  python qqbot.py --status              # 查看当前绑定状态与口令
  python qqbot.py --test                # 已绑定后，给自己发一条测试消息
  python qqbot.py --send-text "你好"    # 发送自定义文本消息
  python qqbot.py --send-image a.png    # 上传并发送本地图片
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import secrets
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
CRED_PATH = BASE_DIR / "qqbot_credentials.json"
STATE_PATH = BASE_DIR / "qqbot_state.json"
TOKEN_PATH = BASE_DIR / "qqbot_token.json"
CONFIG_PATH = BASE_DIR / "config.json"
STATUS_PATH = BASE_DIR / "status.json"
TMP_DIR = BASE_DIR / "_deliver_tmp"
LOG_PATH = BASE_DIR / "qqbot.log"

API = "https://api.bot.qq.com"
INTENT_C2C = 1 << 25  # GROUP_AND_C2C_EVENT

IMAGE_SOFT = 20 * 1024 * 1024
IMAGE_HARD = 200 * 1024 * 1024
FILE_HARD = 200 * 1024 * 1024
FILE_MIN = 5
SEND_INTERVAL = 3.2  # 未认证单聊主动消息限频：20 条/分钟/用户
API_FAST = 0.3
CHUNK_FALLBACK = 5 * 1024 * 1024
MD5_10M = 10002432
BIND_CODE_TTL = 15 * 60
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
IMAGE_EXT_OK = {".png", ".jpg", ".jpeg"}
AUDIO_EXT = {".wav", ".mp3", ".ogg", ".m4a", ".flac"}

log = logging.getLogger("allegro.qqbot")


def _no_file_log() -> bool:
    return (
        "unittest" in sys.modules
        or os.environ.get("ALLEGRO_NO_FILE_LOG") == "1"
        or os.environ.get("PJSK_NO_FILE_LOG") == "1"
    )


def _attach_qq_file_handler(fmt: logging.Formatter) -> None:
    if _no_file_log():
        return
    has_file = any(
        isinstance(h, logging.FileHandler)
        and str(getattr(h, "baseFilename", "")).endswith("qqbot.log")
        for h in log.handlers
    )
    if not has_file:
        try:
            fh = logging.FileHandler(LOG_PATH, encoding="utf-8")
            fh.setFormatter(fmt)
            log.addHandler(fh)
        except Exception:
            pass


def setup_logging(verbose: bool = False) -> logging.Logger:
    log.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s | %(levelname).1s | %(message)s", "%Y-%m-%d %H:%M:%S")
    _attach_qq_file_handler(fmt)
    if verbose and not any(
        isinstance(h, logging.StreamHandler) and not isinstance(h, logging.FileHandler)
        for h in log.handlers
    ):
        sh = logging.StreamHandler()
        sh.setFormatter(fmt)
        log.addHandler(sh)
    return log


def load_json(path: Path, default):
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8")) or default
    except Exception as e:
        log.warning("读取 %s 失败: %s", path.name, e)
    return default


def save_json(path: Path, obj) -> None:
    try:
        path.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception as e:
        log.warning("写入 %s 失败: %s", path.name, e)


def credentials() -> tuple[str, str]:
    c = load_json(CRED_PATH, {})
    appid = str(c.get("appid") or "").strip()
    secret = str(c.get("app_secret") or "").strip()
    return appid, secret


def state() -> dict:
    st = load_json(STATE_PATH, {})
    if not st.get("user_openid") and (
        not st.get("bind_code")
        or float(st.get("bind_code_expires_at") or 0) <= time.time()
    ):
        st["bind_code"] = "ALLEGRO-" + secrets.token_urlsafe(24)
        st["bind_code_expires_at"] = time.time() + BIND_CODE_TTL
        save_json(STATE_PATH, st)
    return st


def _requests():
    import requests
    return requests


def get_token(force: bool = False) -> str:
    """获取并缓存 access_token（到期前 5 分钟自动刷新）。"""
    appid, secret = credentials()
    if not appid or not secret:
        raise RuntimeError("qqbot_credentials.json 里还没填 appid / app_secret")
    cache = load_json(TOKEN_PATH, {})
    if (
        not force
        and cache.get("access_token")
        and cache.get("appid") == appid
        and cache.get("expires_at", 0) > time.time() + 300
    ):
        return cache["access_token"]
    r = _requests().post(
        API + "/app/getAppAccessToken",
        json={"appId": appid, "clientSecret": secret},
        timeout=30,
    )
    j = r.json()
    tok = j.get("access_token")
    if not tok:
        raise RuntimeError("取 access_token 失败: %s" % json.dumps(j, ensure_ascii=False))
    exp = int(j.get("expires_in") or 7200)
    save_json(
        TOKEN_PATH,
        {"access_token": tok, "appid": appid, "expires_at": time.time() + exp - 60},
    )
    log.info("已获取 access_token（%d 秒有效）", exp)
    return tok


def headers() -> dict[str, str]:
    return {
        "Authorization": "QQBot %s" % get_token(),
        "Content-Type": "application/json",
    }


_last_send = [0.0]
_throttle_lock = threading.Lock()


def _throttle(min_interval: float = SEND_INTERVAL) -> None:
    with _throttle_lock:
        wait = _last_send[0] + min_interval - time.time()
        if wait > 0:
            time.sleep(wait)
        _last_send[0] = time.time()


def api(method: str, path: str, payload=None, retries: int = 3, throttle=True):
    """调用 QQ 开放平台 REST 接口；支持自动刷新 token 与限频退避。"""
    requests = _requests()
    last = None
    for i in range(retries + 1):
        if throttle:
            _throttle(throttle if isinstance(throttle, (int, float)) else SEND_INTERVAL)
        try:
            r = requests.request(
                method,
                API + path,
                headers=headers(),
                json=payload,
                timeout=60,
            )
            if r.status_code == 200:
                return True, r.json()
            txt = r.text[:400]
            last = {"http": r.status_code, "body": txt}
            if r.status_code in (401, 403) and i < retries:
                log.warning("鉴权失败(%s)，尝试刷新 access_token", r.status_code)
                get_token(force=True)
                continue
            if r.status_code in (429, 500, 502, 503, 504) and i < retries:
                time.sleep(3 * (i + 1))
                continue
            log.warning("QQ 接口返回 %s: %s %s -> %s", r.status_code, method, path, txt)
            return False, last
        except Exception as e:
            last = {"error": str(e)}
            log.warning("QQ 请求异常（第 %d 次）: %s %s -> %s", i + 1, method, path, e)
            time.sleep(2 * (i + 1))
    return False, last


def send_text(openid: str, content: str, kind: str = "users"):
    path = "/v2/users/%s/messages" % openid if kind == "users" else "/v2/groups/%s/messages" % openid
    return api("POST", path, {"msg_type": 0, "content": content})


def send_media(openid: str, file_info: str, kind: str = "users"):
    path = "/v2/users/%s/messages" % openid if kind == "users" else "/v2/groups/%s/messages" % openid
    return api("POST", path, {"msg_type": 7, "media": {"file_info": file_info}})


def _digests(path: Path) -> tuple[int, str, str, str]:
    md5 = hashlib.md5()
    sha1 = hashlib.sha1()
    md5_10m = hashlib.md5()
    got10 = 0
    size = 0
    with open(path, "rb") as f:
        while True:
            b = f.read(1024 * 1024)
            if not b:
                break
            md5.update(b)
            sha1.update(b)
            if got10 < MD5_10M:
                need = MD5_10M - got10
                md5_10m.update(b[:need])
                got10 += min(need, len(b))
            size += len(b)
    return size, md5.hexdigest(), sha1.hexdigest(), md5_10m.hexdigest()


def upload_local(openid: str, path: str | Path, file_type: int, file_name: str | None = None, kind: str = "users"):
    """把本地文件分片上传到 QQ，返回 file_info（失败返回 None）。"""
    path = Path(path)
    file_name = file_name or path.name
    try:
        size, md5, sha1, md5_10m = _digests(path)
    except Exception as e:
        log.warning("计算文件校验值失败 %s: %s", path.name, e)
        return None
    if size <= 0:
        log.warning("空文件跳过上传: %s", path.name)
        return None
    if size > FILE_HARD:
        log.warning("文件超过 200MB 硬限制，跳过: %s (%.1f MB)", path.name, size / 1048576)
        return None

    seg = "users" if kind == "users" else "groups"
    ok, j = api(
        "POST",
        "/v2/%s/%s/upload_prepare" % (seg, openid),
        {
            "file_type": file_type,
            "file_size": str(size),
            "file_name": file_name,
            "md5": md5,
            "sha1": sha1,
            "md5_10m": md5_10m,
        },
        throttle=API_FAST,
    )
    if not ok:
        return None
    upload_id = j.get("upload_id")
    parts = j.get("parts") or []
    block_size = int(j.get("block_size") or CHUNK_FALLBACK)
    if not upload_id or not parts:
        log.warning("预上传响应异常: %s", json.dumps(j, ensure_ascii=False)[:300])
        return None

    requests = _requests()
    parts = sorted(parts, key=lambda p: p.get("index", 0))
    with open(path, "rb") as f:
        offset = 0
        for p in parts:
            idx = p.get("index", 0)
            psize = int(p.get("block_size") or block_size)
            f.seek(offset)
            chunk = f.read(psize if psize > 0 else block_size)
            if not chunk:
                log.warning("分片 %s 读到空数据（offset=%d / 文件 %d 字节），中止", idx, offset, size)
                return None
            offset += len(chunk)
            try:
                r = requests.put(
                    p["presigned_url"],
                    data=chunk,
                    headers={"Content-Type": "application/octet-stream"},
                    timeout=300,
                )
                if r.status_code not in (200, 201, 204):
                    log.warning("分片 %s 上传失败 HTTP %s: %s", idx, r.status_code, r.text[:200])
                    return None
            except Exception as e:
                log.warning("分片 %s 上传异常: %s", idx, e)
                return None
            ok2, _ = api(
                "POST",
                "/v2/%s/%s/upload_part_finish" % (seg, openid),
                {
                    "upload_id": upload_id,
                    "part_index": idx,
                    "block_size": str(len(chunk)),
                    "md5": hashlib.md5(chunk).hexdigest(),
                },
                throttle=API_FAST,
            )
            if not ok2:
                return None

    ok, j = api(
        "POST",
        "/v2/%s/%s/files" % (seg, openid),
        {
            "file_type": file_type,
            "upload_id": upload_id,
            "file_name": file_name,
            "srv_send_msg": False,
        },
        throttle=API_FAST,
    )
    if ok and j.get("file_info"):
        return j["file_info"]
    log.warning("合并上传失败: %s", json.dumps(j, ensure_ascii=False)[:300] if j else "?")
    return None


def send_local_file(
    openid: str,
    path: str | Path,
    kind: str = "users",
    as_image: bool | None = None,
    file_name: str | None = None,
) -> bool:
    """上传并发送本地文件；as_image=None 时按扩展名自动判断。"""
    path = Path(path)
    if as_image is None:
        as_image = path.suffix.lower() in IMAGE_EXT_OK and path.stat().st_size <= IMAGE_SOFT
    file_type = 1 if as_image else 4
    info = upload_local(openid, path, file_type, file_name=file_name or path.name, kind=kind)
    if not info:
        return False
    ok, _ = send_media(openid, info, kind=kind)
    return ok


def _classify(path: Path) -> str | None:
    ext = path.suffix.lower()
    if ext in IMAGE_EXT:
        return "image"
    if ext in AUDIO_EXT:
        return "audio"
    if ext == ".md":
        return "file"
    return None


def _tmp_path(path: Path, ext: str) -> Path:
    TMP_DIR.mkdir(parents=True, exist_ok=True)
    tag = hashlib.md5(str(path).encode("utf-8")).hexdigest()[:6]
    return TMP_DIR / ("%s_%s%s" % (tag, path.stem, ext))


def _to_png(path: Path) -> Path | None:
    try:
        from PIL import Image
    except Exception:
        return None
    out = _tmp_path(path, ".png")
    try:
        with Image.open(path) as im:
            im.convert("RGBA").save(out, format="PNG", optimize=True)
        if out.exists() and out.stat().st_size > FILE_MIN:
            return out
    except Exception as e:
        log.warning("转 PNG 失败 %s: %s", path.name, e)
    return None


def _to_jpeg(path: Path) -> Path | None:
    try:
        from PIL import Image
    except Exception:
        return None
    out = _tmp_path(path, ".jpg")
    try:
        with Image.open(path) as im:
            im.convert("RGB").save(out, format="JPEG", quality=92, optimize=True)
        if out.exists() and out.stat().st_size > FILE_MIN:
            return out
    except Exception as e:
        log.warning("转 JPEG 失败 %s: %s", path.name, e)
    return None


def _to_mp3(path: Path) -> Path | None:
    exe = shutil.which("ffmpeg")
    if not exe:
        return None
    out = _tmp_path(path, ".mp3")
    try:
        subprocess.run(
            [exe, "-y", "-loglevel", "error", "-i", str(path), "-codec:a", "libmp3lame", "-b:a", "192k", str(out)],
            timeout=600,
            creationflags=CREATE_NO_WINDOW,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        if out.exists() and out.stat().st_size > FILE_MIN:
            return out
    except Exception as e:
        log.warning("转 MP3 失败 %s: %s", path.name, e)
    return None


def _delivery_priority(path: Path) -> tuple[int, str]:
    kind = _classify(path)
    if kind == "image":
        return (0, str(path))
    if kind == "audio":
        return (1, str(path))
    return (2, str(path))


def _ago(ts_text: str) -> str:
    try:
        dt = datetime.strptime(ts_text, "%Y-%m-%d %H:%M:%S")
        mins = int((datetime.now() - dt).total_seconds() // 60)
        if mins <= 0:
            return "%s（刚刚）" % ts_text
        return "%s（%d 分钟前）" % (ts_text, mins) if mins < 120 else "%s（%.1f 小时前）" % (ts_text, mins / 60.0)
    except Exception:
        return ts_text


def _get_mysekai_alert():
    if __package__:
        from . import mysekai_alert
        return mysekai_alert
    import mysekai_alert
    return mysekai_alert


def _status_text() -> str:
    st = state()
    conf = load_json(CONFIG_PATH, {})
    status = load_json(STATUS_PATH, {})
    lines = ["Allegro-bot (pjsek-tracker) · 运行状态"]
    if status.get("last_check"):
        lines.append("· 最近检查：" + _ago(status["last_check"]))
    if status.get("note"):
        lines.append("· 备注：" + str(status["note"]))
    if conf.get("mysekai_alert_enabled"):
        ms_st = load_json(BASE_DIR / "mysekai_alert_status.json", {})
        ms_state = load_json(BASE_DIR / "mysekai_alert_state.json", {})
        if ms_state.get("paused") or ms_st.get("paused"):
            ms_desc = "已暂停"
        else:
            wnames = ms_st.get("watch_names") or []
            ms_desc = "、".join(str(x) for x in wnames) if wnames else "待首次检查"
        ms_ago = _ago(ms_st["last_check"]) if ms_st.get("last_check") else "未知"
        ms_err = (" ⚠️ " + str(ms_st["last_error"])) if ms_st.get("last_error") else ""
        lines.append("· 烤森稀有监听：%s（%s）%s" % (ms_desc, ms_ago, ms_err))
    lines += [
        "· 绑定：" + ("已绑定" if st.get("user_openid") else "未绑定"),
        "· 当前时间：" + time.strftime("%Y-%m-%d %H:%M:%S"),
        "",
        "（收到这条回复说明 Allegro-bot 网关在线）",
    ]
    return "\n".join(lines)


def handle_event(t: str, d: dict, ws) -> None:
    st = state()
    if t != "C2C_MESSAGE_CREATE":
        return
    author = d.get("author") or {}
    openid = author.get("user_openid") or author.get("id")
    content = (d.get("content") or "").strip()
    if not openid:
        return
    code = (st.get("bind_code") or "").upper()
    code_valid = bool(code and float(st.get("bind_code_expires_at") or 0) > time.time())
    if (
        not st.get("user_openid")
        and code_valid
        and (content.upper() == code or content.upper().replace(" ", "") == code.replace("-", ""))
    ):
        st["user_openid"] = openid
        st["bound_at"] = time.strftime("%Y-%m-%d %H:%M:%S")
        st["last_seen"] = st["bound_at"]
        st.pop("bind_code", None)
        st.pop("bind_code_expires_at", None)
        save_json(STATE_PATH, st)
        log.info("QQ 单聊绑定成功")
        send_text(openid, "Allegro-bot 绑定成功 ✅\n以后有新推送会直接发到这里。\n发送「状态」可随时查看运行情况。")
        return
    if openid != st.get("user_openid"):
        log.info("收到未绑定用户消息，已忽略（%s）", openid[:8] + "…")
        send_text(openid, "这台机器人未对您开放。")
        return
    st["last_seen"] = time.strftime("%Y-%m-%d %H:%M:%S")
    save_json(STATE_PATH, st)
    try:
        mysekai_alert = _get_mysekai_alert()
        conf = load_json(CONFIG_PATH, {})
        reply = mysekai_alert.handle_command(content, conf)
        if reply:
            send_text(openid, reply)
            return
    except Exception:
        log.exception("处理烤森监听指令失败")
    send_text(openid, _status_text())


def _connect():
    import websocket
    ok, j = api("GET", "/gateway", throttle=False)
    if not ok:
        raise RuntimeError("取网关地址失败: %s" % j)
    url = j.get("url")
    if not url:
        raise RuntimeError("网关响应缺少 url: %s" % j)
    log.info("连接网关 %s", url)
    return websocket.create_connection(url, timeout=10)


def run_gateway(poll_forever: bool = True) -> None:
    """常驻网关：自动重连、心跳、Resume。"""
    import websocket
    st = state()
    log.info("Allegro-bot 网关启动，绑定状态：%s", "已绑定" if st.get("user_openid") else "等待首次绑定")
    backoff = 5
    while True:
        ws = None
        try:
            token = get_token()
            ws = _connect()
            hb = {"interval": 45.0, "last": time.time(), "seq": None}
            ws.send(
                json.dumps(
                    {
                        "op": 2,
                        "d": {
                            "token": "QQBot %s" % token,
                            "intents": INTENT_C2C,
                            "shard": [0, 1],
                            "properties": {
                                "$os": sys.platform,
                                "$browser": "Allegro-bot",
                                "$device": "Allegro-bot",
                            },
                        },
                    }
                )
            )
            ws.settimeout(1.0)
            backoff = 5
            while True:
                try:
                    raw = ws.recv()
                except websocket.WebSocketTimeoutException:
                    raw = None
                if raw:
                    try:
                        msg = json.loads(raw)
                    except Exception:
                        continue
                    op = msg.get("op")
                    if op == 10:
                        hb["interval"] = (msg.get("d") or {}).get("heartbeat_interval", 45000) / 1000.0
                        log.info("网关握手完成，心跳间隔 %.0f 秒", hb["interval"])
                    elif op == 0:
                        hb["seq"] = msg.get("s")
                        t = msg.get("t")
                        if t == "READY":
                            log.info("已上线（session=%s）", (msg.get("d") or {}).get("session_id", "")[:8])
                        elif t in ("C2C_MESSAGE_CREATE", "GROUP_AT_MESSAGE_CREATE", "GROUP_MESSAGE_CREATE"):
                            try:
                                handle_event(t, msg.get("d") or {}, ws)
                            except Exception as e:
                                log.warning("处理事件失败: %s", e)
                    elif op in (7, 9):
                        log.info("网关要求重连（op=%s）", op)
                        raise RuntimeError("reconnect op=%s" % op)
                if time.time() - hb["last"] >= hb["interval"]:
                    ws.send(json.dumps({"op": 1, "d": hb["seq"]}))
                    hb["last"] = time.time()
        except Exception as e:
            log.warning("网关断开（%s），%d 秒后重连", e, backoff)
        finally:
            try:
                if ws:
                    ws.close()
            except Exception:
                pass
            time.sleep(backoff)
            backoff = min(backoff * 2, 120)
            if not poll_forever:
                return


def deliver_c2c(
    config: dict,
    paths: list[str | Path],
    title: str,
    subtitle: str = "",
    quiet: bool = False,
    details: list[str] | None = None,
    cards: dict | None = None,
):
    """管线化把本地文件批量推送到已绑定的 QQ 单聊。"""
    res = {"sent": 0, "failed": [], "done": [], "skipped": 0, "enabled": False}
    st = state()
    openid = st.get("user_openid")
    if not openid:
        if not quiet:
            log.info("QQ 尚未绑定（qqbot_state.json 无 user_openid），跳过 QQ 投递")
        return res
    res["enabled"] = True

    items = []
    for p in paths:
        p = Path(p)
        if p.exists() and p.is_file() and _classify(p):
            items.append(p)
    items.sort(key=_delivery_priority)
    cap = int(config.get("deliver_max_files", 80))
    if len(items) > cap:
        res["skipped"] += len(items) - cap
        items = items[:cap]
    if not items:
        return res

    if cards and cards.get("n_cards"):
        head = "%s\n%s\n共 %d 张卡（%d 个文件），开始推送…" % (
            title,
            (subtitle + "\n") if subtitle else "",
            cards["n_cards"],
            cards.get("n_files") or len(items),
        )
    else:
        head = "%s\n%s\n共 %d 个文件，开始推送…" % (
            title,
            (subtitle + "\n") if subtitle else "",
            len(items),
        )
    send_text(openid, head)

    details_sent = False
    if details:
        try:
            ok, _ = send_text(openid, "\n".join(details))
            details_sent = bool(ok)
        except Exception as e:
            log.warning("文本详情发送异常: %s", e)

    def _prepare(orig: Path) -> dict:
        p = orig
        kind = _classify(orig)
        try:
            if kind == "audio" and orig.suffix.lower() != ".mp3":
                p = _to_mp3(orig) or orig
            elif kind == "image" and p.suffix.lower() not in IMAGE_EXT_OK:
                parts = str(orig).replace("\\", "/").split("/")
                if "表情包" in parts or "称号" in parts:
                    p = _to_png(p) or _to_jpeg(p) or p
                else:
                    p = _to_jpeg(p) or p
        except Exception as e:
            log.warning("转码失败 %s: %s", orig.name, e)
        try:
            size = p.stat().st_size
        except OSError:
            return {"orig": orig, "state": "error"}
        if size > IMAGE_HARD:
            return {"orig": orig, "state": "too_big", "name": p.name, "size": size}
        display = orig.name if p == orig else (orig.stem + p.suffix)
        as_image = p.suffix.lower() in IMAGE_EXT_OK and size <= IMAGE_SOFT
        try:
            info = upload_local(openid, p, 1 if as_image else 4, file_name=display)
        except Exception as e:
            log.warning("上传异常 %s: %s", p.name, e)
            info = None
        return {
            "orig": orig,
            "state": "uploaded" if info else "error",
            "info": info,
            "display": display,
            "size": size,
        }

    workers = max(1, min(int(config.get("qq_prepare_workers", 2)), 4))
    ahead = max(workers, min(int(config.get("qq_prepare_ahead", workers * 2)), 8))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {}
        next_index = 0
        while next_index < min(ahead, len(items)):
            futures[next_index] = pool.submit(_prepare, items[next_index])
            next_index += 1
        for i, orig in enumerate(items):
            try:
                r = futures.pop(i).result()
            except Exception as e:
                log.warning("准备失败 %s: %s", orig.name, e)
                r = {"orig": orig, "state": "error"}
            if next_index < len(items):
                futures[next_index] = pool.submit(_prepare, items[next_index])
                next_index += 1

            if r["state"] == "too_big":
                res["skipped"] += 1
                res["done"].append(str(r["orig"]))
                continue
            if r["state"] != "uploaded":
                res["failed"].append(str(r["orig"]))
                continue
            try:
                ok, _ = send_media(openid, r["info"])
            except Exception as e:
                log.warning("发送异常 %s: %s", r.get("display"), e)
                ok = False
            if ok:
                res["sent"] += 1
                res["done"].append(str(r["orig"]))
                log.info("已推送到 QQ: %s", r["display"])
            else:
                res["failed"].append(str(r["orig"]))

    if details and not details_sent:
        send_text(openid, "\n".join(details))
    tail = "推送完成：成功 %d 个" % res["sent"]
    if res["failed"]:
        tail += "，失败 %d 个" % len(res["failed"])
    send_text(openid, tail)
    return res


def _main() -> None:
    args = sys.argv[1:]
    setup_logging(verbose=True)
    if "--gateway" in args:
        run_gateway()
        return
    if "--check" in args:
        appid, secret = credentials()
        print("AppID:", appid or "(未填写)")
        print("AppSecret:", ("已填写（%d 位）" % len(secret)) if secret else "(未填写)")
        if not appid or not secret:
            print("→ 请先复制 example_config/qqbot_credentials.example.json 为 qqbot_credentials.json 并填写")
            return
        tok = get_token(force=True)
        print("access_token:", tok[:12] + "…（有效）")
        st = state()
        print("绑定口令:", st.get("bind_code"), "| 已绑定:", "是" if st.get("user_openid") else "否")
        return
    if "--status" in args:
        st = state()
        masked = dict(st)
        if masked.get("user_openid"):
            masked["user_openid"] = masked["user_openid"][:6] + "…"
        print(json.dumps(masked, ensure_ascii=False, indent=2))
        return
    if "--test" in args:
        st = state()
        openid = st.get("user_openid")
        if not openid:
            print("尚未绑定：先运行 --gateway，然后在 QQ 里给机器人发送绑定口令：", st.get("bind_code"))
            return
        ok, j = send_text(openid, "Allegro-bot 测试消息：QQ 通道正常 ✅")
        print("发送结果:", ok, j)
        return
    if "--send-text" in args:
        idx = args.index("--send-text")
        msg = args[idx + 1] if idx + 1 < len(args) else ""
        openid = state().get("user_openid")
        if not openid or not msg:
            print("用法: python qqbot.py --send-text \"消息内容\"（需先完成绑定）")
            return
        ok, j = send_text(openid, msg)
        print("发送结果:", ok, j)
        return
    if "--send-image" in args:
        idx = args.index("--send-image")
        img_path = Path(args[idx + 1]) if idx + 1 < len(args) else None
        openid = state().get("user_openid")
        if not openid or not img_path or not img_path.is_file():
            print("用法: python qqbot.py --send-image <图片路径>（需先完成绑定）")
            return
        ok = send_local_file(openid, img_path, as_image=True)
        print("发送图片结果:", ok)
        return
    print(__doc__)


if __name__ == "__main__":
    _main()

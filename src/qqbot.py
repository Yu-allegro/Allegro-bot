# -*- coding: utf-8 -*-
"""Allegro-bot · QQ 官方机器人单聊推送与网关（隶属于 pjsek-tracker）。"""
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
from pathlib import Path

if __package__:
    from . import _common as C
else:
    import _common as C

BASE_DIR = Path(__file__).resolve().parent.parent
CRED_PATH = BASE_DIR / "qqbot_credentials.json"
STATE_PATH = BASE_DIR / "qqbot_state.json"
TOKEN_PATH = BASE_DIR / "qqbot_token.json"
CONFIG_PATH = BASE_DIR / "config.json"
STATUS_PATH = BASE_DIR / "status.json"
TMP_DIR = BASE_DIR / "_deliver_tmp"
LOG_PATH = BASE_DIR / "qqbot.log"

API = "https://api.bot.qq.com"
INTENT_C2C = 1 << 25
IMAGE_SOFT, IMAGE_HARD, FILE_HARD, FILE_MIN = 20 * 1024 * 1024, 200 * 1024 * 1024, 200 * 1024 * 1024, 5
SEND_INTERVAL, API_FAST = 3.2, 0.3
CHUNK_FALLBACK, MD5_10M, BIND_CODE_TTL = 5 * 1024 * 1024, 10002432, 15 * 60
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
IMAGE_EXT_OK = {".png", ".jpg", ".jpeg"}
AUDIO_EXT = {".wav", ".mp3", ".ogg", ".m4a", ".flac"}

log = logging.getLogger("allegro.qqbot")
_last_send = [0.0]
_throttle_lock = threading.Lock()
_split_text_chunks = C.split_text_chunks


def setup_logging(verbose: bool = False) -> logging.Logger:
    log.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s | %(levelname).1s | %(message)s", "%Y-%m-%d %H:%M:%S")
    skip = ("unittest" in sys.modules or os.environ.get("ALLEGRO_NO_FILE_LOG") == "1"
            or os.environ.get("PJSK_NO_FILE_LOG") == "1")
    if not skip and not any(isinstance(h, logging.FileHandler) for h in log.handlers):
        try:
            fh = logging.FileHandler(LOG_PATH, encoding="utf-8")
            fh.setFormatter(fmt)
            log.addHandler(fh)
        except Exception:
            pass
    if verbose and not any(isinstance(h, logging.StreamHandler) and not isinstance(h, logging.FileHandler) for h in log.handlers):
        sh = logging.StreamHandler()
        sh.setFormatter(fmt)
        log.addHandler(sh)
    return log


load_json = lambda path, default: C.load_json(path, default, log=log)


def save_json(path: Path, obj) -> None:
    try:
        C.atomic_write(path, obj)
    except Exception as e:
        log.warning("写入 %s 失败: %s", path.name, e)


def credentials() -> tuple[str, str]:
    c = load_json(CRED_PATH, {})
    return str(c.get("appid") or "").strip(), str(c.get("app_secret") or "").strip()


def state() -> dict:
    st = load_json(STATE_PATH, {})
    if not st.get("user_openid") and (not st.get("bind_code") or float(st.get("bind_code_expires_at") or 0) <= time.time()):
        st["bind_code"] = "ALLEGRO-" + secrets.token_urlsafe(24)
        st["bind_code_expires_at"] = time.time() + BIND_CODE_TTL
        save_json(STATE_PATH, st)
    return st


def _requests():
    import requests
    return requests


def get_token(force: bool = False) -> str:
    appid, secret = credentials()
    if not appid or not secret:
        raise RuntimeError("qqbot_credentials.json 里还没填 appid / app_secret")
    cache = load_json(TOKEN_PATH, {})
    if not force and cache.get("access_token") and cache.get("appid") == appid and cache.get("expires_at", 0) > time.time() + 300:
        return cache["access_token"]
    j = _requests().post(API + "/app/getAppAccessToken", json={"appId": appid, "clientSecret": secret}, timeout=30).json()
    tok = j.get("access_token")
    if not tok:
        raise RuntimeError("取 access_token 失败: %s" % json.dumps(j, ensure_ascii=False))
    exp = int(j.get("expires_in") or 7200)
    save_json(TOKEN_PATH, {"access_token": tok, "appid": appid, "expires_at": time.time() + exp - 60})
    log.info("已获取 access_token（%d 秒有效）", exp)
    return tok


def headers() -> dict[str, str]:
    return {"Authorization": "QQBot %s" % get_token(), "Content-Type": "application/json"}


def _throttle(min_interval: float = SEND_INTERVAL) -> None:
    with _throttle_lock:
        wait = _last_send[0] + min_interval - time.time()
        if wait > 0:
            time.sleep(wait)
        _last_send[0] = time.time()


def api(method: str, path: str, payload=None, retries: int = 3, throttle=True):
    requests = _requests()
    last = None
    for i in range(retries + 1):
        if throttle:
            _throttle(throttle if isinstance(throttle, (int, float)) else SEND_INTERVAL)
        try:
            r = requests.request(method, API + path, headers=headers(), json=payload, timeout=60)
            if r.status_code == 200:
                return True, r.json()
            last = {"http": r.status_code, "body": r.text[:400]}
            if r.status_code in (401, 403) and i < retries:
                get_token(force=True)
                continue
            if r.status_code in (429, 500, 502, 503, 504) and i < retries:
                time.sleep(3 * (i + 1))
                continue
            log.warning("QQ 接口返回 %s: %s %s -> %s", r.status_code, method, path, last["body"])
            return False, last
        except Exception as e:
            last = {"error": str(e)}
            log.warning("QQ 请求异常（第 %d 次）: %s %s -> %s", i + 1, method, path, e)
            time.sleep(2 * (i + 1))
    return False, last


def _send_msg(openid: str, body: dict, kind: str = "users"):
    seg = "users" if kind == "users" else "groups"
    return api("POST", "/v2/%s/%s/messages" % (seg, openid), body)


def send_text(openid: str, content: str, kind: str = "users"):
    return _send_msg(openid, {"msg_type": 0, "content": content}, kind=kind)


def send_media(openid: str, file_info: str, kind: str = "users"):
    return _send_msg(openid, {"msg_type": 7, "media": {"file_info": file_info}}, kind=kind)


def _digests(path: Path) -> tuple[int, str, str, str]:
    md5, sha1, md5_10m = hashlib.md5(), hashlib.sha1(), hashlib.md5()
    got10 = size = 0
    with open(path, "rb") as f:
        while (b := f.read(1048576)):
            md5.update(b)
            sha1.update(b)
            if got10 < MD5_10M:
                need = MD5_10M - got10
                md5_10m.update(b[:need])
                got10 += min(need, len(b))
            size += len(b)
    return size, md5.hexdigest(), sha1.hexdigest(), md5_10m.hexdigest()


def upload_local(openid: str, path: str | Path, file_type: int, file_name: str | None = None, kind: str = "users"):
    path = Path(path)
    file_name = file_name or path.name
    try:
        size, md5, sha1, md5_10m = _digests(path)
    except Exception as e:
        log.warning("计算文件校验值失败 %s: %s", path.name, e)
        return None
    if size <= 0 or size > FILE_HARD:
        return None

    seg = "users" if kind == "users" else "groups"
    ok, j = api("POST", "/v2/%s/%s/upload_prepare" % (seg, openid), {
        "file_type": file_type, "file_size": str(size), "file_name": file_name,
        "md5": md5, "sha1": sha1, "md5_10m": md5_10m,
    }, throttle=API_FAST)
    upload_id, parts = (j.get("upload_id"), j.get("parts") or ()) if ok else (None, ())
    if not upload_id or not parts:
        return None

    requests = _requests()
    block_size = int(j.get("block_size") or CHUNK_FALLBACK)
    with open(path, "rb") as f:
        offset = 0
        for p in sorted(parts, key=lambda x: x.get("index", 0)):
            idx, psize = p.get("index", 0), int(p.get("block_size") or block_size)
            f.seek(offset)
            chunk = f.read(psize if psize > 0 else block_size)
            if not chunk:
                return None
            offset += len(chunk)
            try:
                r = requests.put(p["presigned_url"], data=chunk, headers={"Content-Type": "application/octet-stream"}, timeout=300)
                if r.status_code not in (200, 201, 204):
                    return None
            except Exception:
                return None
            if not api("POST", "/v2/%s/%s/upload_part_finish" % (seg, openid), {
                "upload_id": upload_id, "part_index": idx,
                "block_size": str(len(chunk)), "md5": hashlib.md5(chunk).hexdigest(),
            }, throttle=API_FAST)[0]:
                return None

    ok, j = api("POST", "/v2/%s/%s/files" % (seg, openid), {
        "file_type": file_type, "upload_id": upload_id, "file_name": file_name, "srv_send_msg": False,
    }, throttle=API_FAST)
    return j.get("file_info") if ok else None


def send_local_file(openid: str, path: str | Path, kind: str = "users", as_image: bool | None = None, file_name: str | None = None) -> bool:
    path = Path(path)
    if as_image is None:
        as_image = path.suffix.lower() in IMAGE_EXT_OK and path.stat().st_size <= IMAGE_SOFT
    info = upload_local(openid, path, 1 if as_image else 4, file_name=file_name or path.name, kind=kind)
    return send_media(openid, info, kind=kind)[0] if info else False


_classify = lambda p: ("image" if (e := p.suffix.lower()) in IMAGE_EXT
                           else ("audio" if e in AUDIO_EXT else ("file" if e == ".md" else None)))
_to_png = lambda path: _convert_image(path, ".png", "PNG", "RGBA", optimize=True)
_to_jpeg = lambda path: _convert_image(path, ".jpg", "JPEG", "RGB", quality=92, optimize=True)
_delivery_priority = lambda p: ({"image": 0, "audio": 1}.get(_classify(p), 2), str(p))


def _tmp_path(path: Path, ext: str) -> Path:
    TMP_DIR.mkdir(parents=True, exist_ok=True)
    return TMP_DIR / ("%s_%s%s" % (hashlib.md5(str(path).encode("utf-8")).hexdigest()[:6], path.stem, ext))


def _convert_image(path: Path, ext: str, fmt: str, mode: str, **save_kw) -> Path | None:
    try:
        from PIL import Image
        out = _tmp_path(path, ext)
        with Image.open(path) as im:
            im.convert(mode).save(out, format=fmt, **save_kw)
        return out if out.exists() and out.stat().st_size > FILE_MIN else None
    except Exception as e:
        log.warning("转 %s 失败 %s: %s", fmt, path.name, e)
        return None


def _to_mp3(path: Path) -> Path | None:
    if not (exe := shutil.which("ffmpeg")):
        return None
    out = _tmp_path(path, ".mp3")
    try:
        subprocess.run([exe, "-y", "-loglevel", "error", "-i", str(path), "-codec:a", "libmp3lame", "-b:a", "192k", str(out)],
                       timeout=600, creationflags=CREATE_NO_WINDOW, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return out if out.exists() and out.stat().st_size > FILE_MIN else None
    except Exception as e:
        log.warning("转 MP3 失败 %s: %s", path.name, e)
        return None


def _get_mysekai_alert():
    if __package__:
        from . import mysekai_alert
        return mysekai_alert
    import mysekai_alert
    return mysekai_alert


def _status_text() -> str:
    st = state()
    conf, status = load_json(CONFIG_PATH, {}), load_json(STATUS_PATH, {})
    lines = ["Allegro-bot (pjsek-tracker) · 运行状态"]
    if status.get("last_check"):
        lines.append("· 最近检查：" + C.ago(status["last_check"]))
    if status.get("note"):
        lines.append("· 备注：" + str(status["note"]))
    if conf.get("mysekai_alert_enabled"):
        ms_st = load_json(BASE_DIR / "mysekai_alert_status.json", {})
        ms_state = load_json(BASE_DIR / "mysekai_alert_state.json", {})
        ms_desc = "已暂停" if (ms_state.get("paused") or ms_st.get("paused")) else (
            "、".join(map(str, ms_st.get("watch_names") or ())) or "待首次检查")
        ms_err = (" ⚠️ " + str(ms_st["last_error"])) if ms_st.get("last_error") else ""
        lines.append("· 烤森稀有监听：%s（%s）%s" % (
            ms_desc, C.ago(ms_st["last_check"]) if ms_st.get("last_check") else "未知", ms_err))
    lines.extend([
        "· 绑定：" + ("已绑定" if st.get("user_openid") else "未绑定"),
        "· 当前时间：" + time.strftime("%Y-%m-%d %H:%M:%S"), "",
        "（收到这条回复说明 Allegro-bot 网关在线）",
    ])
    return "\n".join(lines)


def _get_sekai_query():
    if __package__:
        from . import sekai_query
        return sekai_query
    import sekai_query
    return sekai_query


def _send_query_reply(openid: str, qres: dict) -> bool:
    if qres.get("image_bytes"):
        TMP_DIR.mkdir(parents=True, exist_ok=True)
        fname = str(qres.get("image_name") or "query.png")
        tmp_path = TMP_DIR / ("q_%s_%s" % (secrets.token_hex(4), Path(fname).name))
        try:
            tmp_path.write_bytes(qres["image_bytes"])
            if send_local_file(openid, tmp_path, as_image=True, file_name=fname):
                return True
        except Exception:
            log.exception("发送查询图片失败")
        finally:
            try:
                tmp_path.unlink(missing_ok=True)
            except Exception:
                pass
        return bool(send_text(openid, qres.get("text") or "图片发送失败，请稍后重试。")[0])
    text = qres.get("text") or ""
    if text:
        for chunk in _split_text_chunks(text, max_chars=1500):
            send_text(openid, chunk)
        return True
    return False


def handle_event(t: str, d: dict, ws) -> None:
    if t != "C2C_MESSAGE_CREATE":
        return
    st = state()
    author = d.get("author") or {}
    openid = author.get("user_openid") or author.get("id")
    content = (d.get("content") or "").strip()
    if not openid:
        return
    code = (st.get("bind_code") or "").upper()
    code_valid = bool(code and float(st.get("bind_code_expires_at") or 0) > time.time())
    if not st.get("user_openid") and code_valid and (content.upper() == code or content.upper().replace(" ", "") == code.replace("-", "")):
        st["user_openid"] = openid
        st["bound_at"] = st["last_seen"] = time.strftime("%Y-%m-%d %H:%M:%S")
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
    conf = load_json(CONFIG_PATH, {})
    try:
        reply = _get_mysekai_alert().handle_command(content, conf)
        if reply:
            send_text(openid, reply)
            return
    except Exception:
        log.exception("处理烤森监听指令失败")
    if conf.get("query_enabled", True):
        try:
            qres = _get_sekai_query().handle_command(content, conf)
            if qres:
                _send_query_reply(openid, qres)
                return
        except Exception:
            log.exception("处理查询指令失败")
            send_text(openid, "查询处理遇到异常，请稍后再试；原有推送服务不受影响。")
            return
    send_text(openid, _status_text())


def _connect():
    import websocket
    ok, j = api("GET", "/gateway", throttle=False)
    url = j.get("url") if ok else None
    if not url:
        raise RuntimeError("取网关地址失败: %s" % j)
    log.info("连接网关 %s", url)
    return websocket.create_connection(url, timeout=10)


def run_gateway(poll_forever: bool = True) -> None:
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
            ws.send(json.dumps({"op": 2, "d": {
                "token": "QQBot %s" % token, "intents": INTENT_C2C, "shard": [0, 1],
                "properties": {"$os": sys.platform, "$browser": "Allegro-bot", "$device": "Allegro-bot"},
            }}))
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
                    elif op == 0:
                        hb["seq"], t = msg.get("s"), msg.get("t")
                        if t == "READY":
                            log.info("已上线（session=%s）", (msg.get("d") or {}).get("session_id", "")[:8])
                        elif t in ("C2C_MESSAGE_CREATE", "GROUP_AT_MESSAGE_CREATE", "GROUP_MESSAGE_CREATE"):
                            try:
                                handle_event(t, msg.get("d") or {}, ws)
                            except Exception as e:
                                log.warning("处理事件失败: %s", e)
                    elif op in (7, 9):
                        raise RuntimeError("reconnect op=%s" % op)
                if time.time() - hb["last"] >= hb["interval"]:
                    ws.send(json.dumps({"op": 1, "d": hb["seq"]}))
                    hb["last"] = time.time()
        except Exception as e:
            log.warning("网关断开（%s），%d 秒后重连", e, backoff)
        finally:
            if ws:
                try:
                    ws.close()
                except Exception:
                    pass
            time.sleep(backoff)
            backoff = min(backoff * 2, 120)
            if not poll_forever:
                return


def deliver_c2c(
    config: dict, paths: list[str | Path], title: str, subtitle: str = "",
    quiet: bool = False, details: list[str] | None = None, cards: dict | None = None,
):
    res = {"sent": 0, "failed": [], "done": [], "skipped": 0, "enabled": False}
    openid = state().get("user_openid")
    if not openid:
        if not quiet:
            log.info("QQ 尚未绑定（qqbot_state.json 无 user_openid），跳过 QQ 投递")
        return res
    res["enabled"] = True

    items = sorted((p for p in map(Path, paths) if p.exists() and p.is_file() and _classify(p)), key=_delivery_priority)
    cap = int(config.get("deliver_max_files", 80))
    if len(items) > cap:
        res["skipped"] += len(items) - cap
        items = items[:cap]
    if not items:
        return res

    sub_ln = (subtitle + "\n") if subtitle else ""
    body_txt = ("共 %d 张卡（%d 个文件），开始推送…" % (cards["n_cards"], cards.get("n_files") or len(items))
                if cards and cards.get("n_cards") else "共 %d 个文件，开始推送…" % len(items))
    send_text(openid, "%s\n%s%s" % (title, sub_ln, body_txt))

    unsent_chunks = []
    if details:
        for chunk in _split_text_chunks("\n".join(details), max_chars=1500):
            try:
                if not send_text(openid, chunk)[0]:
                    unsent_chunks.append(chunk)
            except Exception as e:
                log.warning("文本详情发送异常: %s", e)
                unsent_chunks.append(chunk)

    def _prepare(orig: Path) -> dict:
        p, kind = orig, _classify(orig)
        try:
            if kind == "audio" and orig.suffix.lower() != ".mp3":
                p = _to_mp3(orig) or orig
            elif kind == "image" and p.suffix.lower() not in IMAGE_EXT_OK:
                parts = str(orig).replace("\\", "/").split("/")
                p = (_to_png(p) or _to_jpeg(p) or p) if ("表情包" in parts or "称号" in parts) else (_to_jpeg(p) or p)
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
        return {"orig": orig, "state": "uploaded" if info else "error", "info": info, "display": display, "size": size}

    workers = max(1, min(int(config.get("qq_prepare_workers", 2)), 4))
    ahead = max(workers, min(int(config.get("qq_prepare_ahead", workers * 2)), 8))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        q = [pool.submit(_prepare, items[k]) for k in range(min(ahead, len(items)))]
        nxt = len(q)
        for i, orig in enumerate(items):
            try:
                r = q[i].result()
            except Exception as e:
                log.warning("准备失败 %s: %s", orig.name, e)
                r = {"orig": orig, "state": "error"}
            q[i] = None
            if nxt < len(items):
                q.append(pool.submit(_prepare, items[nxt]))
                nxt += 1
            if r["state"] == "too_big":
                res["skipped"] += 1
                res["done"].append(str(r["orig"]))
                continue
            if r["state"] == "uploaded":
                try:
                    ok = bool(send_media(openid, r["info"])[0])
                except Exception as e:
                    log.warning("发送异常 %s: %s", r.get("display"), e)
                    ok = False
                if ok:
                    res["sent"] += 1
                    res["done"].append(str(r["orig"]))
                    log.info("已推送到 QQ: %s", r["display"])
                    continue
            res["failed"].append(str(r["orig"]))

    for chunk in unsent_chunks:
        send_text(openid, chunk)
    send_text(openid, "推送完成：成功 %d 个%s" % (res["sent"], ("，失败 %d 个" % len(res["failed"])) if res["failed"] else ""))
    return res


def _main() -> None:
    args = sys.argv[1:]
    setup_logging(verbose=True)
    if "--gateway" in args:
        return run_gateway()
    if "--check" in args:
        appid, secret = credentials()
        print("AppID:", appid or "(未填写)", "| AppSecret:", ("已填写" if secret else "(未填写)"))
        if appid and secret:
            st = state()
            print("access_token:", get_token(force=True)[:12] + "… | 绑定:", st.get("user_openid") or st.get("bind_code"))
        return
    if "--status" in args:
        st = dict(state())
        if st.get("user_openid"):
            st["user_openid"] = st["user_openid"][:6] + "…"
        print(json.dumps(st, ensure_ascii=False, indent=2))
        return
    openid = state().get("user_openid")
    if "--test" in args and openid:
        print("发送结果:", *send_text(openid, "Allegro-bot 测试消息：QQ 通道正常 ✅"))
        return
    if "--send-text" in args and openid:
        idx = args.index("--send-text")
        if idx + 1 < len(args) and args[idx + 1]:
            print("发送结果:", *send_text(openid, args[idx + 1]))
        return
    if "--send-image" in args and openid:
        idx = args.index("--send-image")
        p = Path(args[idx + 1]) if idx + 1 < len(args) else None
        if p and p.is_file():
            print("发送图片结果:", send_local_file(openid, p, as_image=True))
        return
    print(__doc__)


if __name__ == "__main__":
    _main()

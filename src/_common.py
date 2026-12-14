# -*- coding: utf-8 -*-
"""Shared JSON/text/time helpers for Allegro-bot modules."""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path


def load_json(path: str | Path, default=None, log=None):
    p = Path(path)
    try:
        if p.exists():
            val = json.loads(p.read_text(encoding="utf-8"))
            return default if val is None else val
    except Exception as exc:  # noqa: BLE001
        if log is not None:
            log.warning("读取 %s 失败: %s", p.name, exc)
    return default


def atomic_write(path: str | Path, data) -> None:
    p = Path(path)
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(str(tmp), str(p))


def split_text_chunks(text: str, max_chars: int = 1500) -> list[str]:
    text = str(text or "")
    if len(text) <= max_chars:
        return [text]
    chunks, cur = [], []
    for para in text.split("\n\n"):
        if cur and len(para) <= max_chars:
            cand = "\n".join(cur + ["", para])
            if len(cand) <= max_chars:
                cur.extend(("", para))
                continue
        for ln in para.split("\n"):
            parts = [ln] if len(ln) <= max_chars else [ln[i:i + max_chars] for i in range(0, len(ln), max_chars)]
            for part in parts:
                cand = "\n".join(cur + [part]) if cur else part
                if cur and len(cand) > max_chars:
                    chunks.append("\n".join(cur))
                    cur = [part]
                else:
                    cur.append(part)
    if cur:
        chunks.append("\n".join(cur))
    return chunks


def ago(ts_text: str) -> str:
    try:
        mins = int((datetime.now() - datetime.strptime(ts_text, "%Y-%m-%d %H:%M:%S")).total_seconds() // 60)
        if mins <= 0:
            return "%s（刚刚）" % ts_text
        return "%s（%d 分钟前）" % (ts_text, mins) if mins < 120 else "%s（%.1f 小时前）" % (ts_text, mins / 60.0)
    except Exception:
        return ts_text

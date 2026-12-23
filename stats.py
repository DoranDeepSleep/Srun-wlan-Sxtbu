#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""在线时长与断线统计 —— %APPDATA%\\SrunWlan\\stats.json

不存任何密码。跨重启保留累计值; 「本次在线」用 online_since 推算。
状态名:
  online       已认证且能上网
  auth_only    已认证但外网不通
  offline      门户可达但未认证
  portal_down  门户都打不开(多半没连校园网 WiFi)
"""
import json
import os
import threading
import time

import appdir

_LOCK = threading.Lock()

_DEFAULT = {
    "online_since": None,          # unix 秒; 当前这段在线从何时开始
    "total_online_seconds": 0,     # 历史累计在线秒数(不含当前这段)
    "disconnect_count": 0,         # 从「在线/已认证」掉到离线/门户不可达的次数
    "reconnect_count": 0,          # 重新回到「可上网」的次数
    "last_disconnect_at": None,    # unix 秒
    "last_online_at": None,        # unix 秒
    "last_state": "unknown",
}


def _now():
    return int(time.time())


def _load_raw():
    path = appdir.STATS_PATH
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            return dict(_DEFAULT)
        out = dict(_DEFAULT)
        out.update(data)
        return out
    except (OSError, ValueError, TypeError):
        return dict(_DEFAULT)


def _save_raw(data):
    appdir.ensure()
    path = appdir.STATS_PATH
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, path)


def load():
    with _LOCK:
        return _load_raw()


def _close_online_segment(data, now):
    """把当前这段在线累加进 total, 清掉 online_since。"""
    since = data.get("online_since")
    if since is None:
        return
    try:
        since = int(since)
    except (TypeError, ValueError):
        data["online_since"] = None
        return
    if now > since:
        data["total_online_seconds"] = int(data.get("total_online_seconds") or 0) + (now - since)
    data["online_since"] = None


def note_state(state):
    """记录一次状态观测。只在状态变化时改累计数字; 同状态反复调用是空操作。

    返回 (changed, previous_state, new_state)。
    """
    if state not in ("online", "auth_only", "offline", "portal_down"):
        raise ValueError("unknown state: %r" % state)
    with _LOCK:
        data = _load_raw()
        prev = data.get("last_state") or "unknown"
        if prev == state:
            return False, prev, state

        now = _now()
        was_up = prev in ("online", "auth_only")
        is_up = state in ("online", "auth_only")
        was_net = prev == "online"
        is_net = state == "online"

        if was_up and not is_up:
            _close_online_segment(data, now)
            data["disconnect_count"] = int(data.get("disconnect_count") or 0) + 1
            data["last_disconnect_at"] = now
        elif (not was_up) and is_up:
            # 进入已认证: 若直接是可上网, 开一段在线; auth_only 先不开
            if is_net:
                data["online_since"] = now
                data["last_online_at"] = now
                if prev not in ("unknown", None):
                    data["reconnect_count"] = int(data.get("reconnect_count") or 0) + 1
        elif was_up and is_up:
            # auth_only <-> online
            if (not was_net) and is_net:
                data["online_since"] = now
                data["last_online_at"] = now
                if prev not in ("unknown", None):
                    data["reconnect_count"] = int(data.get("reconnect_count") or 0) + 1
            elif was_net and (not is_net):
                _close_online_segment(data, now)
                # 仍算已认证, 不算断线(还在门户里); 只是外网挂了

        data["last_state"] = state
        try:
            _save_raw(data)
        except OSError:
            pass
        return True, prev, state


def snapshot():
    """给界面/控制台看的汇总(秒数已算上当前这段)。"""
    with _LOCK:
        data = _load_raw()
        now = _now()
        total = int(data.get("total_online_seconds") or 0)
        since = data.get("online_since")
        current = 0
        if since is not None:
            try:
                since_i = int(since)
                if now > since_i:
                    current = now - since_i
                    total += current
            except (TypeError, ValueError):
                since = None
        return {
            "online_since": since,
            "current_online_seconds": current,
            "total_online_seconds": total,
            "disconnect_count": int(data.get("disconnect_count") or 0),
            "reconnect_count": int(data.get("reconnect_count") or 0),
            "last_disconnect_at": data.get("last_disconnect_at"),
            "last_online_at": data.get("last_online_at"),
            "last_state": data.get("last_state") or "unknown",
        }


def format_duration(secs):
    """把秒数写成「1 小时 23 分」这类中文。"""
    try:
        s = int(secs)
    except (TypeError, ValueError):
        return "-"
    if s < 0:
        s = 0
    if s < 60:
        return "%d 秒" % s
    m, sec = divmod(s, 60)
    if m < 60:
        return "%d 分 %d 秒" % (m, sec) if sec else "%d 分" % m
    h, m = divmod(m, 60)
    if h < 48:
        return "%d 小时 %d 分" % (h, m) if m else "%d 小时" % h
    d, h = divmod(h, 24)
    return "%d 天 %d 小时" % (d, h) if h else "%d 天" % d


def format_summary(snap=None):
    """一行给人看的摘要。"""
    snap = snap or snapshot()
    cur = snap.get("current_online_seconds") or 0
    total = snap.get("total_online_seconds") or 0
    disc = snap.get("disconnect_count") or 0
    parts = []
    if snap.get("online_since") is not None and cur >= 0:
        parts.append("本次在线 %s" % format_duration(cur))
    parts.append("累计在线 %s" % format_duration(total))
    parts.append("断线 %d 次" % disc)
    return " · ".join(parts)

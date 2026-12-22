#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""配置读写 —— %APPDATA%\\SrunWlan\\config.json

字段:
  portal_host     认证服务器地址, 默认 10.10.10.10
  ac_id           接入控制器编号, 默认 4
  username        账号(学号)
  password        密码 —— 只在内存里是明文; 写盘时加密成 password_dpapi
  password_dpapi  Windows DPAPI 密文(base64), 只有本机当前 Windows 用户能解开
  check_interval  自动连接的轮询秒数, 10-3600, 默认 30

DPAPI 密文和 Windows 用户绑定: 把 config.json 拷到别的电脑/别的用户 -> 解不开,
需要重新填一次密码(程序会当它没填过)。
"""
import base64
import ctypes
import json
import os

import appdir

VERSION = "1.1.0"

DEFAULTS = {
    "portal_host": "10.10.10.10",
    "ac_id": "4",
    "username": "",
    "password": "",
    "password_dpapi": "",
    "check_interval": 30,
}

# 给界面看的字段说明
LABELS = {
    "portal_host": "门户地址",
    "ac_id": "ac_id",
    "username": "账号",
    "password": "密码",
    "check_interval": "检查间隔(秒)",
}

CRYPTPROTECT_UI_FORBIDDEN = 0x1


class _DATA_BLOB(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32),
                ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi(data, protect=True):
    """调 Windows 的 CryptProtectData / CryptUnprotectData。失败返回 None。"""
    if os.name != "nt":
        return None
    try:
        crypt32 = ctypes.windll.crypt32
        kernel32 = ctypes.windll.kernel32
        buf = ctypes.create_string_buffer(data, len(data))
        blob_in = _DATA_BLOB(len(data),
                             ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
        blob_out = _DATA_BLOB()
        fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
        ok = fn(ctypes.byref(blob_in), None, None, None, None,
                CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(blob_out))
        if not ok:
            return None
        try:
            return ctypes.string_at(blob_out.pbData, blob_out.cbData)
        finally:
            kernel32.LocalFree(ctypes.cast(blob_out.pbData, ctypes.c_void_p))
    except Exception:
        return None


def encrypt_password(text):
    """明文 -> base64 的 DPAPI 密文; 失败(非 Windows 等)返回空串。"""
    if not text:
        return ""
    out = _dpapi(str(text).encode("utf-8"), True)
    return base64.b64encode(out).decode("ascii") if out else ""


def decrypt_password(b64):
    """base64 的 DPAPI 密文 -> 明文; 解不开(换电脑/换用户/文件坏)返回空串。"""
    try:
        out = _dpapi(base64.b64decode(str(b64)), False)
    except Exception:
        return ""
    return out.decode("utf-8", "replace") if out else ""


def load():
    """读配置, 缺字段用默认值补齐, 文件坏了也不抛异常。

    盘上是 DPAPI 密文(password_dpapi)时, 顺手解回内存里的 password。
    """
    cfg = dict(DEFAULTS)
    try:
        with open(appdir.CONFIG_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            for key in DEFAULTS:
                if key in data and data[key] is not None:
                    cfg[key] = data[key]
    except (OSError, ValueError):
        pass
    if not str(cfg.get("password") or "") and str(cfg.get("password_dpapi") or "").strip():
        cfg["password"] = decrypt_password(str(cfg["password_dpapi"]).strip())
    return cfg


def save(cfg):
    """原子写入, 避免写一半断电留下坏文件。

    盘上不存明文密码: 有密码就加密成 password_dpapi。
    返回值(内存副本)里 password 仍是明文, 方便调用方直接接着用。
    """
    appdir.ensure()
    merged = dict(DEFAULTS)
    merged.update({k: v for k, v in cfg.items() if k in DEFAULTS})
    pwd = str(merged.get("password") or "")
    enc = encrypt_password(pwd) if pwd else ""
    disk = dict(merged)
    if enc:
        disk["password"] = ""
        disk["password_dpapi"] = enc
    else:
        # 没有密码, 或 DPAPI 不可用(理论上只有非 Windows): 至少别把密码弄丢
        disk["password_dpapi"] = ""
    tmp = appdir.CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(disk, f, ensure_ascii=False, indent=2)
    os.replace(tmp, appdir.CONFIG_PATH)
    out = dict(disk)
    out["password"] = pwd
    return out


def has_credentials(cfg=None):
    cfg = cfg if cfg is not None else load()
    return bool(str(cfg.get("username", "")).strip()) and bool(str(cfg.get("password", "")))


def exists():
    return os.path.isfile(appdir.CONFIG_PATH)

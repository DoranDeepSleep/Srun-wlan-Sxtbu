#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""配置读写 —— %APPDATA%\\SrunWlan\\config.json

字段:
  portal_host     认证服务器地址, 默认 10.10.10.10
  ac_id           接入控制器编号, 默认 4
  username        账号(学号)
  password        密码 —— 只在内存里是明文; 写盘时加密成 password_dpapi
                  (旧版本/手动编辑留下的明文 password, 程序启动时会自动改成密文)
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

VERSION = "1.2.0"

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


# ---------------------------------------------------------------- 明文密码
# 盘上的明文密码状态, 给界面/控制台/守护看:
#   ""          盘上没有明文密码
#   "migrated"  发现了明文密码, 已自动改写成 DPAPI 密文
#   "failed"    发现了明文密码, 但 DPAPI 加密失败, 原文件原样保留(明文还在)
PLAINTEXT_NONE = ""
PLAINTEXT_MIGRATED = "migrated"
PLAINTEXT_FAILED = "failed"
_plaintext_state = PLAINTEXT_NONE


class PasswordEncryptError(Exception):
    """保存时有密码, 但 DPAPI 加密失败。此时没有写盘, 原 config.json 保持不变。"""


def plaintext_state():
    return _plaintext_state


_notice_shown = None


def take_startup_notice():
    """同 startup_notice(), 但同一种结果在本进程里只给一次。

    守护每轮都会重新 load(), 加密一直失败时不能每轮都刷一遍日志。
    """
    global _notice_shown
    if _plaintext_state == _notice_shown:
        return ""
    _notice_shown = _plaintext_state
    return startup_notice()


def startup_notice():
    """启动时给用户看的一句话; 盘上本来就没有明文密码时返回空串。不含密码本身。"""
    if _plaintext_state == PLAINTEXT_MIGRATED:
        return "已把 config.json 里原来的明文密码改成 DPAPI 加密保存。"
    if _plaintext_state == PLAINTEXT_FAILED:
        return ("config.json 里的密码还是明文, 但 DPAPI 加密失败, 没能改成密文。"
                "原文件保持不变, 密码没有丢, 程序照常使用这个密码。"
                "可以稍后重启程序再试, 或在界面里重新保存一次。")
    return ""


def _read_raw():
    """读盘上的原始 JSON 对象; 文件不存在/坏了/不是对象时返回 None。"""
    try:
        with open(appdir.CONFIG_PATH, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _plain_of(raw):
    """原始 JSON 里的明文密码; 没有则返回空串。"""
    if not raw:
        return ""
    v = raw.get("password")
    if v is None or isinstance(v, (dict, list, bool)):
        return ""
    return str(v)


def _write_raw(data):
    """原子写入(先写临时文件再替换), 避免写一半断电留下坏文件。"""
    appdir.ensure()
    tmp = appdir.CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, appdir.CONFIG_PATH)


def _encrypt_checked(pwd):
    """加密并马上解回来核对; 任何一步不对都返回空串。"""
    try:
        enc = encrypt_password(pwd)
    except Exception:
        return ""
    if not enc:
        return ""
    try:
        if decrypt_password(enc) != pwd:
            return ""
    except Exception:
        return ""
    return enc


def _migrate_plaintext(raw):
    """盘上有明文密码时, 尝试改写成 DPAPI 密文。返回迁移后的原始 JSON(失败时原样)。

    只在加密成功、且密文能解回原密码时才改文件; 失败就一个字节都不动,
    因为这份明文可能是密码唯一的一份。
    """
    global _plaintext_state
    pwd = _plain_of(raw)
    if not pwd:
        if _plaintext_state == PLAINTEXT_FAILED:
            _plaintext_state = PLAINTEXT_NONE      # 明文已经不在了(比如界面里重新保存过)
        return raw
    enc = _encrypt_checked(pwd)
    if not enc:
        _plaintext_state = PLAINTEXT_FAILED
        return raw
    disk = dict(raw)
    disk["password"] = ""
    disk["password_dpapi"] = enc
    try:
        # 加密要花一点时间, 写之前再确认文件没被别的进程(界面保存/另一个守护)改过
        if _read_raw() != raw:
            return raw
        _write_raw(disk)
    except OSError:
        _plaintext_state = PLAINTEXT_FAILED
        return raw
    _plaintext_state = PLAINTEXT_MIGRATED
    return disk


def load():
    """读配置, 缺字段用默认值补齐, 文件坏了也不抛异常。

    盘上是 DPAPI 密文(password_dpapi)时, 顺手解回内存里的 password。
    盘上还是明文 password(旧版本或手动编辑留下的)时, 自动改写成 DPAPI 密文;
    加密失败则原文件不动, 内存里照样拿到明文密码。结果见 plaintext_state()。
    """
    cfg = dict(DEFAULTS)
    raw = _read_raw()
    if raw is not None:
        raw = _migrate_plaintext(raw)
        for key in DEFAULTS:
            if key in raw and raw[key] is not None:
                cfg[key] = raw[key]
    if not str(cfg.get("password") or "") and str(cfg.get("password_dpapi") or "").strip():
        cfg["password"] = decrypt_password(str(cfg["password_dpapi"]).strip())
    return cfg


def save(cfg):
    """原子写入, 避免写一半断电留下坏文件。

    盘上不存明文密码: 有密码就加密成 password_dpapi。
    有密码但 DPAPI 加密失败时, 不写盘(绝不把明文密码写到盘上, 也不动原文件),
    抛 PasswordEncryptError, 由调用方提示用户。
    返回值(内存副本)里 password 仍是明文, 方便调用方直接接着用。
    """
    global _plaintext_state
    merged = dict(DEFAULTS)
    merged.update({k: v for k, v in cfg.items() if k in DEFAULTS})
    pwd = str(merged.get("password") or "")
    disk = dict(merged)
    if pwd:
        enc = _encrypt_checked(pwd)
        if not enc:
            raise PasswordEncryptError(
                "DPAPI 加密失败, 为避免把明文密码写到盘上, 这次没有保存; 原配置文件保持不变")
        disk["password"] = ""
        disk["password_dpapi"] = enc
    else:
        disk["password_dpapi"] = ""
    _write_raw(disk)
    if not _plain_of(_read_raw()):
        _plaintext_state = PLAINTEXT_NONE
    out = dict(disk)
    out["password"] = pwd
    return out


def has_credentials(cfg=None):
    cfg = cfg if cfg is not None else load()
    return bool(str(cfg.get("username", "")).strip()) and bool(str(cfg.get("password", "")))


def exists():
    return os.path.isfile(appdir.CONFIG_PATH)

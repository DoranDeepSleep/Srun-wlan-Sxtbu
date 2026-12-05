#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""配置读写 —— %APPDATA%\\SrunWlan\\config.json

字段:
  portal_host  认证服务器地址, 默认 10.10.10.10
  ac_id        接入控制器编号, 默认 4
  username     账号(学号)
  password     密码(明文, 这个文件别外传)
  check_interval  自动连接的轮询秒数
"""
import json
import os

import appdir

DEFAULTS = {
    "portal_host": "10.10.10.10",
    "ac_id": "4",
    "username": "",
    "password": "",
    "check_interval": 30,
}

# 给界面看的字段说明
LABELS = {
    "portal_host": "门户地址",
    "ac_id": "ac_id",
    "username": "账号",
    "password": "密码",
}


def load():
    """读配置, 缺字段用默认值补齐, 文件坏了也不抛异常。"""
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
    return cfg


def save(cfg):
    """原子写入, 避免写一半断电留下坏文件。"""
    appdir.ensure()
    merged = dict(DEFAULTS)
    merged.update({k: v for k, v in cfg.items() if k in DEFAULTS})
    tmp = appdir.CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(merged, f, ensure_ascii=False, indent=2)
    os.replace(tmp, appdir.CONFIG_PATH)
    return merged


def has_credentials(cfg=None):
    cfg = cfg if cfg is not None else load()
    return bool(str(cfg.get("username", "")).strip()) and bool(str(cfg.get("password", "")))


def exists():
    return os.path.isfile(appdir.CONFIG_PATH)

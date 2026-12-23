#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""统一的「可写目录」位置。

配置和日志都放在用户目录下, 不放在程序目录里:
  · 打包成 exe 后程序可能在只读目录, 写不进去
  · 压缩包发给别人时, 里面不含任何账号密码

位置: %APPDATA%\\SrunWlan\\
"""
import os

APP_NAME = "SrunWlan"


def _base():
    root = os.environ.get("APPDATA") or os.path.expanduser("~")
    return os.path.join(root, APP_NAME)


APP_DIR = _base()
CONFIG_PATH = os.path.join(APP_DIR, "config.json")
LOG_PATH = os.path.join(APP_DIR, "srun_watch.log")
STATS_PATH = os.path.join(APP_DIR, "stats.json")


def ensure():
    """确保目录存在, 返回 APP_DIR。"""
    try:
        os.makedirs(APP_DIR, exist_ok=True)
    except OSError:
        pass
    return APP_DIR

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
校园网自动重连守护进程

逻辑:
  每 30 秒一轮
    - 门户 10.10.10.10 打不开 -> 说明没连校园网, 等 60 秒再看
    - 能打开但 rad_user_info 显示未在线 -> 调用 srun_login 重新登录
    - 已在线 -> 什么都不做
  登录失败按 30s -> 60s -> 120s ... 最长 15 分钟 指数退避

单实例运行(占用 127.0.0.1:47777 当锁), 日志写 srun_watch.log
"""
import datetime
import os
import socket
import sys
import time
import traceback

import srun_login as L
import appdir

CHECK_INTERVAL = 30          # 正常轮询间隔(秒)
PORTAL_WAIT = 60             # 门户不可达时的等待
MAX_BACKOFF = 15 * 60
FATAL_SLEEP = 30 * 60        # 凭据类错误后长时间不再重试，避免触发账号锁定
# 这些错误重试也没用，反而可能把账号刷到锁定
FATAL_ERRORS = {
    "password_error", "account_locked", "vcode_error",
    "user_not_found", "user_must_modify_password",
    "sign_error", "auth_info_error",
}
LOCK_PORT = 47777
HERE = os.path.dirname(os.path.abspath(__file__))
# 日志放用户目录(打包成 exe 后程序目录可能只读), 与 config.json 同一个文件夹
LOG = appdir.LOG_PATH
appdir.ensure()


def _ensure_streams():
    """用 pythonw.exe 静默启动时 sys.stdout/stderr 是 None, print 会直接抛异常。"""
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = sys.stdout


_ensure_streams()


def log(msg):
    line = "[%s] %s" % (datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg)
    print(line, flush=True)
    try:
        if os.path.exists(LOG) and os.path.getsize(LOG) > 2 * 1024 * 1024:
            os.replace(LOG, LOG + ".1")
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line + "\n")
    except Exception:
        pass


def wait(secs, stop=None):
    """睡 secs 秒。传了 stop 时可以中途被立刻叫停; 返回 False 表示被叫停。"""
    if stop is None:
        time.sleep(secs)
        return True
    return not stop.wait(secs)


def single_instance():
    """绑定固定端口当互斥锁; 绑不上说明已有实例"""
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", LOCK_PORT))
        s.listen(1)
        return s
    except OSError:
        s.close()
        return None


def setup_console():
    """给双击启动的窗口一个像样的标题, 并说明怎么停"""
    try:
        import ctypes
        ctypes.windll.kernel32.SetConsoleTitleW("校园网自动连接 - 守护中(关闭本窗口即停止)")
    except Exception:
        pass
    print("=" * 58)
    print("  深澜 SRun 校园网自动登录  ·  守护中")
    print("  账号 : %s" % (L.USERNAME + L.DOMAIN))
    print("  日志 : %s" % LOG)
    print("  说明 : 每 %d 秒检查一次, 掉线自动重连。" % CHECK_INTERVAL)
    print("         关闭本窗口 = 停止自动重连。可最小化。")
    print("=" * 58, flush=True)


def main():
    if L.PASSWORD == "CHANGE_ME":
        log("PASSWORD 还没设置, 退出。请先编辑 srun_login.py")
        return

    lock = single_instance()
    if lock is None:
        log("已有守护实例在运行, 本次退出")
        return

    setup_console()
    username = L.USERNAME + L.DOMAIN
    op = L.new_opener()
    log("守护启动: 账号=%s  轮询=%ds  单实例端口=%d"
        % (username, CHECK_INTERVAL, LOCK_PORT))

    try:
        loop(username, op, CHECK_INTERVAL, None)
    except KeyboardInterrupt:
        log("收到 Ctrl+C, 守护已停止")


def loop(username, op, backoff, stop=None):
    """守护主循环。stop 是一个 threading.Event, set 之后尽快退出。"""
    while True:
        try:
            ip, acid, err = L.get_portal_ip(op)
            if err:
                log("门户不可达(可能没连校园网), %d 秒后再试" % PORTAL_WAIT)
                if not wait(PORTAL_WAIT, stop):
                    log("自动连接已取消")
                    return
                continue

            st = L.query_status(op, ip)
            if L.is_ok(st):
                if backoff != CHECK_INTERVAL:
                    log("网络已恢复在线")
                backoff = CHECK_INTERVAL
                if not wait(CHECK_INTERVAL, stop):
                    log("自动连接已取消")
                    return
                continue

            log("检测到未在线 (IP=%s), 开始登录 ..." % ip)
            res = L.do_login(op, username, L.PASSWORD, ip, acid)
            if L.is_ok(res) or L.already_online(res):
                log("登录成功 / 该 IP 已在线")
                backoff = CHECK_INTERVAL
                if not wait(CHECK_INTERVAL, stop):
                    log("自动连接已取消")
                    return
                continue

            reason = res.get("error_msg") or res.get("error") or res.get("suc_msg")
            code = str(res.get("error") or "")
            log("登录失败: %s" % reason)
            log("完整响应: %s" % str(res)[:300])
            if code in FATAL_ERRORS:
                log("这是凭据/状态类错误(%s), 重试无意义且可能刷到账号锁定;"
                    " %d 分钟内不再尝试" % (code, FATAL_SLEEP // 60))
                if not wait(FATAL_SLEEP, stop):
                    log("自动连接已取消")
                    return
                backoff = CHECK_INTERVAL
                continue
            log("%d 秒后重试" % backoff)
            if not wait(backoff, stop):
                log("自动连接已取消")
                return
            backoff = min(backoff * 2, MAX_BACKOFF)

        except Exception:
            log("异常:\n" + traceback.format_exc())
            if not wait(backoff, stop):
                log("自动连接已取消")
                return
            backoff = min(backoff * 2, MAX_BACKOFF)


if __name__ == "__main__":
    main()

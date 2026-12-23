#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
校园网自动重连守护进程

逻辑:
  每 check_interval 秒一轮(默认 30, 读 config.json; 每轮都重读, 改了配置立刻生效)
    - 门户 10.10.10.10 打不开 -> 说明没连校园网; 期间每几秒再探一次,
      WiFi 一连上就立刻继续(不再傻等满 60 秒)
    - 能打开但 rad_user_info 显示未在线 -> 调用 srun_login 重新登录
    - 已认证 -> 再做一次外网探测, 区分「已认证·可上网」和「已认证·外网不通」
      (外网不通不会触发重新登录)
  状态从在线/已认证掉到离线时发一次系统通知; 恢复可上网时再发一次。
  登录失败按 30s -> 60s -> 120s ... 最长 15 分钟 指数退避

单实例运行(占用 127.0.0.1:47777 当锁), 日志写 srun_watch.log
托盘图标可选: 创建失败不影响守护继续跑。
"""
import datetime
import os
import socket
import sys
import threading
import time
import traceback

import config
import srun_login as L
import appdir
import netcheck
import notify
import stats

CHECK_INTERVAL = 30          # 轮询间隔默认值(秒); 实际值读 config.json 的 check_interval
CHECK_MIN = 10
CHECK_MAX = 3600
PORTAL_WAIT = 60             # 门户不可达时的最长等待
PORTAL_PROBE = 3             # 门户不可达期间, 每隔几秒探一次(WiFi 重连后尽快发现)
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

# 最近一次对外公布的网络状态, 用来决定要不要发通知 / 更新统计
_last_state = "unknown"
_tray = None


def _set_tray_state(state):
    """换托盘图标颜色。托盘不可用时静默跳过。"""
    try:
        if _tray is not None:
            _tray.set_state(state)
    except Exception:
        pass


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


def _cfg_sig():
    """config.json 的 (mtime, size), 用来发现"配置被改了"。"""
    try:
        st = os.stat(appdir.CONFIG_PATH)
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def interval_of(cfg):
    """从配置里取轮询间隔, 夹到 10-3600 秒; 填得不对就退回默认 30。"""
    try:
        v = int(float(cfg.get("check_interval") or CHECK_INTERVAL))
    except (TypeError, ValueError):
        return CHECK_INTERVAL
    return max(CHECK_MIN, min(CHECK_MAX, v))


def wait(secs, stop=None, early=None, early_every=1.0):
    """等 secs 秒。返回 False 表示被 stop 叫停。

    切成 1 秒一片, 这样几件事能及时发现:
      · 有人改了 config.json -> 提前结束等待, 回去重读配置
      · 电脑刚睡醒 -> 墙钟一下子跳过很多, 提前结束等待, 立刻检查一次网络
      · early() 返回真 -> 提前结束(比如门户又可达了 = WiFi 刚连上)
    early_every: 每隔多少秒调用一次 early; 默认每秒都问。
    """
    deadline = time.time() + secs
    sig = _cfg_sig()
    next_early = time.time()
    while True:
        left = deadline - time.time()
        if left <= 0:
            return True
        chunk = min(left, 1.0)
        t0 = time.time()
        if stop is not None:
            if stop.wait(chunk):
                return False
        else:
            time.sleep(chunk)
        if time.time() - t0 > chunk + 5:
            return True          # 睡过一觉: 别等满, 马上回去查网络
        if _cfg_sig() != sig:
            return True          # 配置变了: 回去重读
        if early is not None and time.time() >= next_early:
            next_early = time.time() + max(0.5, float(early_every))
            try:
                if early():
                    return True
            except Exception:
                pass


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
    print("  说明 : 每 %d 秒检查一次, 掉线自动重连。" % interval_of(config.load()))
    print("         关闭本窗口 = 停止自动重连。可最小化。")
    print("=" * 58, flush=True)


def _log_password_notice():
    """明文密码迁移的结果写进日志(不含密码)。

    加密失败时守护不退出: 内存里仍有密码, 自动重连照常工作; 原文件也没动。
    同一种结果只记一次, 免得每轮都刷日志。
    """
    note = config.take_startup_notice()
    if note:
        log(note)


def _apply_state(state, detail=""):
    """更新统计 + 按需发通知 + 刷新托盘提示。state 见 stats.note_state。"""
    global _last_state, _tray
    changed, prev, new = stats.note_state(state)
    _last_state = new
    tip = {
        "online": "校园网 · 已认证 · 可上网",
        "auth_only": "校园网 · 已认证 · 外网不通",
        "offline": "校园网 · 未连接",
        "portal_down": "校园网 · 门户不可达",
    }.get(new, "校园网自动连接")
    if detail:
        tip = "%s (%s)" % (tip, detail[:40])
    try:
        if _tray is not None:
            _tray.set_tooltip(tip)
    except Exception:
        pass
    # 托盘图标颜色: 已认证且可上网=绿, 其余(未连接/门户不可达/已认证但外网不通)=红
    _set_tray_state("online" if new == "online" else "error")
    if not changed:
        return
    # 通知: 只在「掉线」和「恢复可上网」时发, 避免每轮轮询刷屏
    if prev in ("online", "auth_only") and new in ("offline", "portal_down"):
        reason = {"offline": "未认证", "portal_down": "门户不可达"}.get(new, new)
        notify.notify_disconnected(reason)
        log("状态 %s -> %s, 已发掉线通知" % (prev, new))
    elif new == "online" and prev not in ("online", "unknown"):
        notify.notify_reconnected(detail)
        log("状态 %s -> online, 已发恢复通知" % prev)
    elif new == "auth_only" and prev == "online":
        notify.notify_auth_only()
        log("状态 online -> auth_only: 已认证但外网不通")
    else:
        log("状态 %s -> %s" % (prev, new))


def _classify(op, ip):
    """在门户可达的前提下, 返回 (state, portal_status_dict_or_None, detail)。"""
    st = L.query_status(op, ip)
    if not L.is_ok(st):
        return "offline", st, "未认证"
    ok, detail = netcheck.check_internet()
    if ok:
        return "online", st, detail
    return "auth_only", st, detail


def main():
    global _tray
    cfg = config.load()
    _log_password_notice()
    if not config.has_credentials(cfg):
        log("还没配置账号密码, 退出。请打开界面填写 (或编辑 %s)" % appdir.CONFIG_PATH)
        return

    lock = single_instance()
    if lock is None:
        log("已有守护实例在运行, 本次退出")
        return

    setup_console()
    username = L.USERNAME + L.DOMAIN
    op = L.new_opener()
    log("守护启动: 账号=%s  轮询=%ds  单实例端口=%d"
        % (username, interval_of(cfg), LOCK_PORT))

    stop = threading.Event()
    try:
        import tray as tray_mod
        _tray = tray_mod.try_start_daemon_tray(stop_event=stop)
        if _tray is None:
            log("托盘图标未创建(可忽略, 守护照常运行)")
        else:
            log("托盘图标已就绪")
            _set_tray_state("checking")     # 第一轮结果出来前: 蓝色(检测中)
    except Exception as e:
        _tray = None
        log("托盘图标跳过: %s" % e)

    try:
        loop(username, op, CHECK_INTERVAL, stop)
    except KeyboardInterrupt:
        log("收到 Ctrl+C, 守护已停止")
    finally:
        try:
            if _tray is not None:
                _tray.stop()
        except Exception:
            pass


def loop(username, op, backoff, stop=None):
    """守护主循环。stop 是一个 threading.Event, set 之后尽快退出。

    每一轮开头都重新读 config.json: 账号 / 密码 / 门户 / 轮询间隔 改了都会生效,
    不用重启守护。
    """
    interval = interval_of(config.load())
    while True:
        try:
            if stop is not None and stop.is_set():
                log("自动连接已取消")
                return
            cfg = config.load()
            _log_password_notice()     # 运行中有人手动把明文密码写回文件时也会处理
            L.apply_config(cfg)
            username = L.USERNAME + L.DOMAIN
            interval = interval_of(cfg)
            if not username or not L.PASSWORD:
                log("账号或密码还没配置, %d 分钟后再看" % (FATAL_SLEEP // 60))
                if not wait(FATAL_SLEEP, stop):
                    log("自动连接已取消")
                    return
                continue

            ip, acid, err = L.get_portal_ip(op)
            if err:
                was_down = _last_state == "portal_down"
                _apply_state("portal_down", err[:60])
                if not was_down:
                    try:
                        import tray as tray_mod
                        tray_mod.open_gui()
                        log("门户不可达, 已打开主界面提醒")
                    except Exception as e:
                        log("门户不可达, 打开主界面失败: %s" % e)
                log("门户不可达(可能没连校园网), 每 %d 秒探一次, 最长等 %d 秒"
                    % (PORTAL_PROBE, PORTAL_WAIT))

                def _portal_back():
                    return netcheck.portal_reachable(L.get_portal_ip, op)

                if not wait(PORTAL_WAIT, stop, early=_portal_back,
                            early_every=PORTAL_PROBE):
                    log("自动连接已取消")
                    return
                continue

            state, st, detail = _classify(op, ip)
            if state == "online":
                _apply_state("online", detail)
                if backoff != interval:
                    log("网络已恢复在线 (外网探测: %s)" % detail)
                backoff = interval
                if not wait(interval, stop):
                    log("自动连接已取消")
                    return
                continue

            if state == "auth_only":
                # 已认证但外网不通: 不重新登录, 只缩短观察间隔
                _apply_state("auth_only", detail)
                log("已认证但外网不通 (%s), %d 秒后再看" % (detail, min(interval, 15)))
                if not wait(min(interval, 15), stop):
                    log("自动连接已取消")
                    return
                continue

            # offline: 门户说未在线 -> 登录
            _apply_state("offline")
            _set_tray_state("reconnecting")  # 正在重新登录: 橙色(重连中)
            log("检测到未在线 (IP=%s), 开始登录 ..." % ip)
            res = L.do_login(op, username, L.PASSWORD, ip, acid)
            if L.is_ok(res) or L.already_online(res):
                log("登录成功 / 该 IP 已在线, 检查外网 ...")
                state2, _, detail2 = _classify(op, ip)
                _apply_state(state2, detail2)
                backoff = interval
                if not wait(interval, stop):
                    log("自动连接已取消")
                    return
                continue

            _set_tray_state("error")         # 登录没成功: 红色(异常)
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
                backoff = interval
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

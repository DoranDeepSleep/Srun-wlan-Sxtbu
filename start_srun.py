#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
校园网一键工具 —— 带菜单的启动器

  1  开始连接      立即认证一次(不管有没有开自动连接)
  2  自动连接      后台常驻, 掉线自动重连
  0  取消自动连接  停掉上面那个后台守护
  4  打开自启动    登录 Windows 时自动在后台跑守护
  5  关闭自启动    取消开机自启
  9  断开连接      主动注销, 退出校园网认证
  q  退出          退出本窗口(会顺带停掉自动连接)
"""
import os
import socket
import subprocess
import sys
import threading
import time
import traceback
import winreg

import appdir
import config
import core
import srun_login as L
import srun_watch as W
import netcheck
import stats

HERE = os.path.dirname(os.path.abspath(__file__))

_lock = None          # 单实例锁(自动连接运行时才持有)
_thr = None           # 守护线程
_stop = None          # 停止信号

BAR = "-" * 58


def init_console():
    try:
        import ctypes
        ctypes.windll.kernel32.SetConsoleTitleW("校园网自动连接")
    except Exception:
        pass


def header():
    print()
    print("=" * 58)
    print("        深澜 SRun 校园网  一键连接")
    print("=" * 58)
    print("  账号 : %s" % (L.USERNAME + L.DOMAIN))
    print("  门户 : http://%s" % L.PORTAL_HOST)
    print(BAR)


def status_line():
    running = _thr is not None and _thr.is_alive()
    if running:
        print("  自动连接 : ● 运行中 (本窗口, 每 %d 秒检查一次)" % W.interval_of(config.load()))
    else:
        pid = _background_daemon_pid()
        if pid is not None:
            print("  自动连接 : ● 运行中 (后台守护进程 PID %d)" % pid)
        else:
            print("  自动连接 : ○ 未开启")
    where, on = startup_enabled()
    if on:
        print("  开机自启 : ● 已开启 (%s)" % where)
    else:
        print("  开机自启 : ○ 已关闭")
    # 认证 vs 外网 + 统计(失败不影响菜单)
    try:
        net_line = _net_status_line()
        if net_line:
            print("  网络状态 : %s" % net_line)
    except Exception as e:
        print("  网络状态 : (查询失败: %s)" % e)
    try:
        print("  统计     : %s" % stats.format_summary())
    except Exception:
        pass
    print(BAR)


def _net_status_line():
    """同步查一次门户 + 外网, 给菜单顶栏看。超时较短, 卡住也不超过几秒。"""
    if not config.has_credentials(config.load()):
        return "还没配置账号"
    op = L.new_opener()
    ip, acid, err = L.get_portal_ip(op)
    if err:
        try:
            stats.note_state("portal_down")
        except Exception:
            pass
        return "门户不可达"
    st = L.query_status(op, ip)
    if not L.is_ok(st):
        try:
            stats.note_state("offline")
        except Exception:
            pass
        return "未认证 (IP=%s)" % (ip or "?")
    ok, detail = netcheck.check_internet(timeout=2.5)
    try:
        stats.note_state("online" if ok else "auth_only")
    except Exception:
        pass
    if ok:
        return "已认证 · 可上网 (%s, IP=%s)" % (detail, ip or "?")
    return "已认证 · 无法上网 (%s, IP=%s)" % (detail[:40], ip or "?")


# ---------------------------------------------------------------- 自启动开关
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "SRunAutoLogin"


def startup_lnk_path():
    appdata = os.environ.get("APPDATA") or ""
    return os.path.join(appdata, "Microsoft", "Windows", "Start Menu",
                        "Programs", "Startup", "校园网自动连接.lnk")


def startup_target_cmd():
    r"""自启时执行的命令: pythonw.exe "…\srun_watch.py" """
    exe = sys.executable or "python.exe"
    pyw = os.path.join(os.path.dirname(exe), "pythonw.exe")
    if os.path.isfile(pyw):
        exe = pyw
    return '"%s" "%s"' % (exe, os.path.join(HERE, "srun_watch.py"))


def startup_enabled():
    """返回 (方式描述, 是否已开启)。注册表 Run 和启动文件夹任一存在就算开启。"""
    if os.path.isfile(startup_lnk_path()):
        return "启动文件夹", True
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            try:
                winreg.QueryValueEx(k, RUN_NAME)
                return "注册表 Run", True
            except FileNotFoundError:
                pass
    except OSError:
        pass
    return "", False


def _remove_startup_lnk():
    """True=删掉了  False=删失败  None=本来就没有"""
    p = startup_lnk_path()
    if not os.path.isfile(p):
        return None
    try:
        os.remove(p)
        return True
    except OSError:
        return False


def enable_startup():
    cmd = startup_target_cmd()
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, cmd)
    except OSError as e:
        print("\n[4] 打开自启动 —— 失败")
        print("✗ 写注册表出错: %s" % e)
        return

    print("\n[4] 打开自启动 —— 已开启")
    print("✓ 以后登录 Windows 会自动在后台连网")
    print("  位置: HKCU\\%s\\%s" % (RUN_KEY, RUN_NAME))
    print("  命令: %s" % cmd)
    r = _remove_startup_lnk()
    if r is True:
        print("  (顺手删掉了启动文件夹里的旧快捷方式, 避免两处重复)")
    elif r is False:
        print("  ⚠ 启动文件夹里那个旧快捷方式删不掉, 留着也只会有一个进程(有单实例锁)")


def disable_startup():
    touched = False
    key_err = None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            try:
                winreg.DeleteValue(k, RUN_NAME)
                touched = True
            except FileNotFoundError:
                pass
    except FileNotFoundError:
        pass
    except OSError as e:
        key_err = e

    lnk_res = _remove_startup_lnk()
    if lnk_res is True:
        touched = True

    if key_err is not None:
        print("\n[5] 关闭自启动 —— 失败")
        print("✗ 改注册表出错: %s" % key_err)
        return
    if lnk_res is False:
        print("\n[5] 关闭自启动 —— 只关了一半")
        print("✗ 启动文件夹里的快捷方式删不掉, 它下次登录还是会自启:")
        print("  %s" % startup_lnk_path())
        print('  手动删掉它: Remove-Item "%s"' % startup_lnk_path())
        return
    if not touched:
        print("\n[5] 关闭自启动 —— 当前本来就没开, 不用关")
        return
    print("\n[5] 关闭自启动 —— 已关闭")
    print("✓ 下次登录 Windows 不会再自动启动守护进程")
    print("  想恢复按 4")


# ---------------------------------------------------------------- 后台守护探测
def _port_busy():
    """47777 被别人占着 = 另有一个守护进程在跑(通常是开机自启那个)"""
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", W.LOCK_PORT))
        return False
    except OSError:
        return True
    finally:
        s.close()


def _print_kill_hint():
    print("  如果上面没关掉, 手动收拾一下:")
    print('  Get-CimInstance Win32_Process -Filter "Name=\'pythonw.exe\'" | '
          'Where-Object { $_.CommandLine -like \'*srun_watch.py*\' } | '
          'ForEach-Object { Stop-Process -Id $_.ProcessId -Force }')


def _background_daemon_pid():
    """后台守护进程的 PID, 没有(或占端口的不是我们的守护)则返回 None。

    和界面版共用 core.daemon_pid() 的识别: 先找监听锁端口 47777 的进程,
    再看它的命令行 —— 源码模式必须包含 srun_watch.py, exe 模式必须包含 --daemon。
    只看进程名是 python/pythonw 会把别的 python 程序误当成守护, 停的时候就误杀了;
    而且认不出 SrunWlan.exe --daemon 这种打包版守护。
    """
    return core.daemon_pid()


def _kill_pid(pid):
    try:
        subprocess.run(["taskkill", "/PID", str(pid), "/F"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
    except Exception:
        pass


# pythonw 子进程要脱离本窗口的约束, 否则菜单一关它就跟着死
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200


def _pythonw_path():
    """优先用同目录的 pythonw.exe, 后台进程就不会弹黑窗口。"""
    d, _ = os.path.split(sys.executable)
    cand = os.path.join(d, "pythonw.exe")
    return cand if os.path.isfile(cand) else sys.executable


def _spawn_daemon():
    """起一个独立的守护进程(srun_watch.py), 关掉菜单窗口它照样跑。返回 PID 或 None。"""
    script = os.path.join(HERE, "srun_watch.py")
    if not os.path.isfile(script):
        print("✗ 找不到 %s" % script)
        return None
    try:
        p = subprocess.Popen(
            [_pythonw_path(), script],
            cwd=HERE,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP,
            close_fds=True,
        )
    except Exception as e:
        print("✗ 启动后台进程失败: %s" % e)
        return None
    return p.pid


# ---------------------------------------------------------------- 动作 1
def do_connect_once():
    print("\n[1] 开始连接 —— 正在检查当前状态 ...")
    op = L.new_opener()
    try:
        ip, acid, err = L.get_portal_ip(op)
    except Exception:
        print("✗ 请求门户出错:\n" + traceback.format_exc())
        return
    if err:
        print("✗ 打不开门户 %s" % L.PORTAL_HOST)
        print("  原因: %s" % err)
        print("  多半是还没连上校园网 WiFi, 连上后再试。")
        return

    print("  门户可达  IP=%s  ac_id=%s" % (ip, acid))
    st = L.query_status(op, ip)
    if L.is_ok(st):
        print("✓ 你已经在线了, 不用重复登录")
        print("  账号: %s" % st.get("user_name"))
        return

    print("  当前未认证, 开始登录 ...")
    res = L.do_login(op, L.USERNAME + L.DOMAIN, L.PASSWORD, ip, acid)
    if L.is_ok(res):
        print("✓ 登录成功")
    elif L.already_online(res):
        print("✓ 该 IP 已经在线, 无需登录")
    else:
        reason = res.get("error_msg") or res.get("error") or res
        print("✗ 登录失败: %s" % reason)
        print("  完整响应: %s" % str(res)[:300])


# ---------------------------------------------------------------- 动作 2
def _watch_loop(stop):
    op = L.new_opener()
    try:
        W.loop(L.USERNAME + L.DOMAIN, op, W.CHECK_INTERVAL, stop)
    except Exception:
        W.log("守护线程异常:\n" + traceback.format_exc())


def start_auto():
    global _lock, _thr, _stop

    if _thr is not None and _thr.is_alive():
        print("\n[2] 自动连接 —— 已经在运行了, 无需重复开启")
        return
    if _port_busy():
        pid = _background_daemon_pid()
        if pid is None:
            print("\n[2] 自动连接 —— 启动不了")
            print("✗ 端口 %d 被别的程序占用, 不是我们的守护, 没有动它" % W.LOCK_PORT)
            return
        print("\n[2] 自动连接 —— 已经在运行了, 无需重复开启")
        print("● 后台守护进程正在工作 (PID %d)" % pid)
        print("  想停下来的话, 回到菜单按 0")
        return

    # 起一个独立进程: 关掉本窗口它也不受影响(这就是之前关窗口就丢自动连接的原因)
    print("\n[2] 自动连接 —— 正在启动后台守护进程 ...")
    pid = _spawn_daemon()
    if pid is not None:
        for _ in range(24):
            if _port_busy():
                break
            time.sleep(0.25)
        if _port_busy():
            print("✓ 后台守护已启动 (PID %s)" % (_background_daemon_pid() or pid))
            print("  每 %d 秒检查一次, 掉线自动重连" % W.interval_of(config.load()))
            print("  关掉本窗口它也不会停; 想停就回到菜单按 0")
            return
        print("  后台进程起来了但没拿到锁端口, 改用本窗口线程兜底")

    # 兜底: 本窗口内线程(关窗口就没了)
    lk = W.single_instance()
    if lk is None:
        print("✗ 启动失败: 端口 %d 被别的进程占用" % W.LOCK_PORT)
        _print_kill_hint()
        return
    _lock = lk
    _stop = threading.Event()
    _thr = threading.Thread(target=_watch_loop, args=(_stop,), daemon=True)
    _thr.start()
    print("✓ 已在本窗口内启动守护线程 (注意: 关掉窗口它就会停)")
    print("  想停就按 0")


# ---------------------------------------------------------------- 动作 0
def stop_auto(quiet=False):
    global _lock, _thr, _stop
    if _thr is None or not _thr.is_alive():
        if quiet:
            return
        if not _port_busy():
            print("\n[0] 取消自动连接 —— 当前本来就没在自动连接")
            return
        # 本窗口没在跑, 但锁端口被占着: 先确认占端口的确实是我们的守护, 再停它
        pid = _background_daemon_pid()
        if pid is None:
            print("\n[0] 取消自动连接 —— 没有停任何进程")
            print("✗ 端口 %d 被占用, 但占着它的不是我们的守护进程, 为避免误杀没有结束它" % W.LOCK_PORT)
            return
        print("\n[0] 取消自动连接 —— 本窗口没在跑, 但后台有一个守护进程, 正在停掉它 ...")
        _kill_pid(pid)
        for _ in range(20):
            if not _port_busy():
                break
            time.sleep(0.25)
        if _port_busy():
            print("✗ 结束 PID %d 之后端口仍被占用, 可能还有别的守护在跑" % pid)
            _print_kill_hint()
            return
        print("✓ 已停掉后台守护进程 (PID %d)" % pid)
        if startup_enabled()[1]:
            print("  注意: 开机自启还开着, 下次登录 Windows 它还会自己起来。")
            print("        想彻底不要自动连接, 就再按 5 关掉开机自启。")
        return

    if not quiet:
        print("\n[0] 取消自动连接 —— 正在停止 ...")
    _stop.set()
    _thr.join(timeout=8)
    if _thr.is_alive() and not quiet:
        print("  等待中的请求还没返回, 线程会在下一次检查时退出")
    _thr = None
    _stop = None
    if _lock is not None:
        try:
            _lock.close()
        except Exception:
            pass
        _lock = None
    if not quiet:
        print("✓ 已取消自动连接")


# ---------------------------------------------------------------- 动作 9
def do_disconnect():
    print("\n[9] 断开连接 —— 正在检查当前状态 ...")
    op = L.new_opener()
    try:
        ip, acid, err = L.get_portal_ip(op)
    except Exception:
        print("✗ 请求门户出错:\n" + traceback.format_exc())
        return
    if err:
        print("✗ 打不开门户 %s" % L.PORTAL_HOST)
        print("  原因: %s" % err)
        return

    if not ip:
        print("✗ 没从登录页读到本机 IP, 无法注销")
        return

    st = L.query_status(op, ip)
    if not L.is_ok(st):
        print("  当前本来就没有认证在线 (IP=%s), 没什么可断的" % ip)
        return

    print("  当前在线  IP=%s  账号=%s" % (ip, st.get("user_name")))

    # 自动连接可能在两个地方: 本窗口的线程, 或开机自启起的后台守护进程(占着锁端口)
    auto_in_window = _thr is not None and _thr.is_alive()
    auto_bg = False
    if not auto_in_window and _background_daemon_pid() is not None:
        auto_bg = True
    if auto_in_window or auto_bg:
        try:
            interval = W.interval_of(W.config.load())
        except Exception:
            interval = W.CHECK_INTERVAL
        if auto_bg:
            pid = _background_daemon_pid()
            print("  ⚠ 自动连接正在后台守护进程里运行%s, 断开后它 %d 秒内就会把你重新连上。"
                  % (" (PID %d)" % pid if pid else "", interval))
        else:
            print("  ⚠ 自动连接正在运行, 断开后它 %d 秒内就会把你重新连上。" % interval)
        ans = input("  要先停掉自动连接吗? (Y/n): ").strip().lower()
        if ans in ("", "y", "yes"):
            stop_auto()
        else:
            print("  保留自动连接, 那这次断开大概只能维持几秒。")

    ans = input("  确定断开吗? 断开后要按 1 (或等自动连接) 才能恢复 (y/N): ").strip().lower()
    if ans not in ("y", "yes"):
        print("已取消, 网络没动。")
        return

    print("  正在注销 ...")
    res = L.do_logout(op, L.USERNAME + L.DOMAIN, ip, acid)
    ok = L.is_ok(res) or str(res.get("res", "")).lower() == "ok"
    if not ok:
        print("✗ 注销失败: %s" % (res.get("error_msg") or res.get("error") or res))
        print("  完整响应: %s" % str(res)[:300])
        return

    print("✓ 已发送注销请求")
    time.sleep(1.5)
    st2 = L.query_status(op, ip)
    if L.is_ok(st2):
        print("⚠ 但你又自动上线了 (IP=%s)" % (st2.get("online_ip") or ip))
        print("  学校网络开了「无感知认证 / MAC 绑定」, 注销后会自动把你连回来。")
        print("  真要断网: 关掉 WiFi, 或去自助服务里解绑这台设备。")
    else:
        print("✓ 当前已离线, 认证已退出")
        print("  想上网就按 1 重新认证。")


# ---------------------------------------------------------------- 主循环
def main():
    init_console()
    note = config.take_startup_notice()
    if note:
        print(("⚠ " if config.plaintext_state() == config.PLAINTEXT_FAILED else "✓ ") + note)
    if not config.has_credentials():
        print("账号密码还没配置。请打开界面 (SrunWlan.exe / gui.py) 填写, 或编辑 %s"
              % appdir.CONFIG_PATH)
        return

    while True:
        header()
        status_line()
        print("  开始连接请按 1")
        print("  自动连接请按 2")
        print("  取消自动连接请按 0")
        print("  打开开机自启请按 4")
        print("  关闭开机自启请按 5")
        print("  断开连接请按 9")
        print("  退出请按 q")
        print(BAR)
        try:
            choice = input("请选择: ").strip().lower()
        except (EOFError, KeyboardInterrupt):
            choice = "q"

        if choice == "1":
            do_connect_once()
            input("\n回车继续 ...")
        elif choice == "2":
            start_auto()
            input("\n回车继续 ...")
        elif choice == "0":
            stop_auto()
            input("\n回车继续 ...")
        elif choice == "4":
            enable_startup()
            input("\n回车继续 ...")
        elif choice == "5":
            disable_startup()
            input("\n回车继续 ...")
        elif choice == "9":
            do_disconnect()
            input("\n回车继续 ...")
        elif choice == "q":
            stop_auto(quiet=True)
            print("\n已退出。")
            return
        elif choice == "":
            continue
        else:
            print("\n无效选项: %r (只能输 1 / 2 / 0 / 4 / 5 / 9 / q)" % choice)
            input("\n回车继续 ...")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n已中断退出。")

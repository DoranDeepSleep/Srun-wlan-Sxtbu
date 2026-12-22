#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""底层操作: 后台守护进程的探测/启停 + 开机自启注册表。

被 gui.py 和控制台版 start_srun.py 共用。
所有函数都返回结果而不是 print, 方便界面显示。

打包成 exe 后 (PyInstaller):
  · 守护进程 = 自己.exe --daemon
  · 自启注册表也指向 自己.exe --daemon
源码运行时:
  · 守护进程 = pythonw.exe srun_watch.py
"""
import os
import socket
import subprocess
import sys
import winreg

import srun_watch as W

FROZEN = bool(getattr(sys, "frozen", False))
HERE = os.path.dirname(os.path.abspath(__file__))

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "SRunAutoLogin"

# pythonw 子进程必须脱离本进程的控制台, 否则界面一关它就跟着死
DETACHED_PROCESS = 0x00000008
CREATE_NEW_PROCESS_GROUP = 0x00000200
# GUI 版没有控制台, 起 netstat/tasklist 这类控制台程序时必须加这个,
# 否则每调一次就弹一个黑框(用户看到的就是"命令提示符间歇性闪出")
CREATE_NO_WINDOW = 0x08000000

APP_EXE = os.path.abspath(sys.executable) if FROZEN else None


# ---------------------------------------------------------------- 进程/端口
def port_busy(port=None):
    """锁端口被占用 = 已经有一个守护在跑。"""
    s = socket.socket()
    try:
        s.bind(("127.0.0.1", port or W.LOCK_PORT))
        return False
    except OSError:
        return True
    finally:
        s.close()


def listen_pid(port=None):
    """从 netstat 里找出监听锁端口的 PID。"""
    port = port or W.LOCK_PORT
    try:
        p = subprocess.run(["netstat", "-ano", "-p", "TCP"],
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10,
                           creationflags=CREATE_NO_WINDOW)
    except Exception:
        return None
    text = p.stdout.decode("gbk", "replace")
    suffix = ":%d" % port
    for line in text.splitlines():
        parts = line.split()
        if len(parts) >= 5 and parts[1].endswith(suffix) and parts[3].upper() == "LISTENING":
            try:
                return int(parts[4])
            except ValueError:
                pass
    return None


def pid_image(pid):
    """进程映像名(小写), 查不到返回空串。"""
    try:
        p = subprocess.run(["tasklist", "/FI", "PID eq %d" % pid, "/FO", "CSV", "/NH"],
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=10,
                           creationflags=CREATE_NO_WINDOW)
    except Exception:
        return ""
    text = p.stdout.decode("gbk", "replace").strip()
    if not text.startswith('"'):
        return ""
    return text.split('","')[0].strip('"').lower()


def proc_cmdline(pid):
    """进程的完整命令行(用来确认占端口的是不是我们的守护), 查不到返回空串。"""
    ps = ("$p = Get-CimInstance Win32_Process -Filter 'ProcessId=%d' "
          "-ErrorAction SilentlyContinue; if ($p) { $p.CommandLine }" % pid)
    try:
        p = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=20,
                           creationflags=CREATE_NO_WINDOW)
    except Exception:
        return ""
    try:
        return p.stdout.decode("mbcs", "replace").strip()
    except Exception:
        return p.stdout.decode("utf-8", "replace").strip()


def _is_ours(image, pid=None):
    """占端口的进程是不是我们的守护(源码模式的 python 或打包后的 exe)。

    只看映像名不够: 别的 python 程序也可能占着这个端口, 误杀它就糟了。
    所以还要看命令行里有没有我们的脚本名 / --daemon; 查不到就当"不是"。
    """
    if image in ("python.exe", "pythonw.exe", "python3.exe"):
        if pid is None:
            return False
        return "srun_watch.py" in proc_cmdline(pid).lower()
    names = {"srunwlan.exe"}
    if APP_EXE:
        names.add(os.path.basename(APP_EXE).lower())
    if image not in names:
        return False
    if pid is None:
        return True
    cmd = proc_cmdline(pid).lower()
    return bool(cmd) and "--daemon" in cmd


def daemon_pid():
    """后台守护的 PID, 没有则 None。"""
    pid = listen_pid()
    if pid is None:
        return None
    return pid if _is_ours(pid_image(pid), pid) else None


def kill_pid(pid):
    try:
        subprocess.run(["taskkill", "/PID", str(pid), "/F"],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15,
                       creationflags=CREATE_NO_WINDOW)
    except Exception:
        pass


# ---------------------------------------------------------------- 启停
def pythonw_path():
    """源码模式优先用 pythonw.exe, 免得弹黑窗口。"""
    d, _ = os.path.split(sys.executable)
    cand = os.path.join(d, "pythonw.exe")
    return cand if os.path.isfile(cand) else sys.executable


def daemon_command():
    """后台守护进程的命令行。"""
    if FROZEN:
        return [APP_EXE, "--daemon"]
    return [pythonw_path(), os.path.join(HERE, "srun_watch.py")]


def spawn_daemon():
    """起一个独立的守护进程。返回 (pid, 错误信息)。"""
    cmd = daemon_command()
    if not FROZEN and not os.path.isfile(cmd[1]):
        return None, "找不到 %s" % cmd[1]
    try:
        p = subprocess.Popen(
            cmd,
            cwd=HERE if not FROZEN else os.path.dirname(APP_EXE),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP,
            close_fds=True,
        )
    except Exception as e:
        return None, str(e)
    return p.pid, None


def start_daemon(wait=6.0):
    """确保守护在跑。返回 (ok, 消息)。"""
    if port_busy():
        pid = daemon_pid()
        return True, "已经在运行了%s" % (" (PID %d)" % pid if pid else "")
    pid, err = spawn_daemon()
    if err:
        return False, "启动失败: %s" % err
    loop = max(1, int(wait / 0.25))
    for _ in range(loop):
        if port_busy():
            real = daemon_pid() or pid
            return True, "已启动 (PID %s)" % real
        import time
        time.sleep(0.25)
    return False, "进程起来了但没抢到锁端口"


def stop_daemon(wait=6.0):
    """停掉后台守护。返回 (ok, 消息)。"""
    if not port_busy():
        return True, "本来就没在自动连接"
    pid = daemon_pid()
    if pid is None:
        return False, "端口 %d 被别的程序占用, 不是我们的守护" % W.LOCK_PORT
    kill_pid(pid)
    import time
    loop = max(1, int(wait / 0.25))
    for _ in range(loop):
        if not port_busy():
            return True, "已停止 (PID %d)" % pid
        time.sleep(0.25)
    return False, "结束 PID %d 后端口仍被占用" % pid


# ---------------------------------------------------------------- 开机自启
def autostart_command():
    if FROZEN:
        return '"%s" --daemon' % APP_EXE
    return '"%s" "%s"' % (pythonw_path(), os.path.join(HERE, "srun_watch.py"))


def autostart_value():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            val, _ = winreg.QueryValueEx(k, RUN_NAME)
        return str(val)
    except OSError:
        return ""


def autostart_enabled():
    """返回 (方式, 是否开启)。"""
    val = autostart_value()
    return (("注册表 Run", True) if val else ("", False))


def autostart_stale():
    """注册表里存的命令对不上当前程序(换过目录/从源码版换成 exe 版)。"""
    val = autostart_value()
    if not val:
        return False
    return val.strip().lower() != autostart_command().strip().lower()


def enable_autostart():
    try:
        cmd = autostart_command()
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, cmd)
    except OSError as e:
        return False, "写注册表失败: %s" % e
    return True, "已开启, 下次登录 Windows 会自动在后台连网"


def disable_autostart():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, RUN_NAME)
    except FileNotFoundError:
        return True, "本来就没开, 不用关"
    except OSError as e:
        return False, "删注册表失败: %s" % e
    return True, "已关闭开机自启"

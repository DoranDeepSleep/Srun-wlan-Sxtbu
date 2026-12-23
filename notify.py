#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Windows 气泡通知(托盘 Balloon)。

用 Shell_NotifyIconW, 零第三方依赖。失败一律吞掉: 通知是锦上添花,
绝不能拖垮守护或界面。

非 Windows / 无桌面会话(比如某些服务账号)下直接空操作。
"""
import ctypes
import os
import sys
import threading
import time

_APP_TITLE = "校园网自动连接"
_last = {}  # key -> last fire time; 用来防抖
_MIN_GAP = 20.0  # 同一类通知至少隔这么多秒

def _bind_user32(user32):
    """64 位下必须声明参数类型, 否则 HWND_MESSAGE(-3) 传不进去, 窗口创建失败。"""
    from ctypes import wintypes
    user32.CreateWindowExW.restype = wintypes.HWND
    user32.CreateWindowExW.argtypes = [
        wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
    ]
    user32.DefWindowProcW.restype = ctypes.c_ssize_t
    user32.DefWindowProcW.argtypes = [
        wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
    ]




def _icon_path():
    here = os.path.dirname(os.path.abspath(__file__))
    p = os.path.join(here, "icon.ico")
    return p if os.path.isfile(p) else None


def _balloon(title, message, timeout_ms=5000):
    """发一条 NIF_INFO 气泡。自己建临时托盘图标, 显示完再拆掉。"""
    if os.name != "nt":
        return False
    try:
        import ctypes
        from ctypes import wintypes
    except Exception:
        return False

    try:
        user32 = ctypes.windll.user32
        shell32 = ctypes.windll.shell32
        kernel32 = ctypes.windll.kernel32
    except Exception:
        return False

    NIF_MESSAGE = 0x00000001
    NIF_ICON = 0x00000002
    NIF_TIP = 0x00000004
    NIF_INFO = 0x00000010
    NIM_ADD = 0x00000000
    NIM_MODIFY = 0x00000001
    NIM_DELETE = 0x00000002
    WM_USER = 0x0400
    NIIF_INFO = 0x00000001
    IMAGE_ICON = 1
    LR_LOADFROMFILE = 0x0010
    LR_DEFAULTSIZE = 0x0040

    class NOTIFYICONDATAW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("hWnd", wintypes.HWND),
            ("uID", wintypes.UINT),
            ("uFlags", wintypes.UINT),
            ("uCallbackMessage", wintypes.UINT),
            ("hIcon", wintypes.HICON),
            ("szTip", wintypes.WCHAR * 128),
            ("dwState", wintypes.DWORD),
            ("dwStateMask", wintypes.DWORD),
            ("szInfo", wintypes.WCHAR * 256),
            ("uTimeoutOrVersion", wintypes.UINT),
            ("szInfoTitle", wintypes.WCHAR * 64),
            ("dwInfoFlags", wintypes.DWORD),
            ("guidItem", ctypes.c_byte * 16),
            ("hBalloonIcon", wintypes.HICON),
        ]

    # 消息窗口: 不显示, 只用来挂托盘回调
    wc_name = "SrunWlanNotifyWC"
    WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT,
                                 wintypes.WPARAM, wintypes.LPARAM)

    @WNDPROC
    def _wndproc(hwnd, msg, wparam, lparam):
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    # 保持引用, 避免被 GC
    _balloon._wndproc_ref = _wndproc

    class WNDCLASSW(ctypes.Structure):
        _fields_ = [
            ("style", wintypes.UINT),
            ("lpfnWndProc", WNDPROC),
            ("cbClsExtra", ctypes.c_int),
            ("cbWndExtra", ctypes.c_int),
            ("hInstance", wintypes.HINSTANCE),
            ("hIcon", wintypes.HICON),
            ("hCursor", wintypes.HCURSOR),
            ("hbrBackground", wintypes.HBRUSH),
            ("lpszMenuName", wintypes.LPCWSTR),
            ("lpszClassName", wintypes.LPCWSTR),
        ]

    _bind_user32(user32)
    hinst = kernel32.GetModuleHandleW(None)
    wc = WNDCLASSW()
    wc.lpfnWndProc = _wndproc
    wc.hInstance = hinst
    wc.lpszClassName = wc_name
    try:
        user32.RegisterClassW(ctypes.byref(wc))
    except Exception:
        pass

    HWND_MESSAGE = -3
    hwnd = user32.CreateWindowExW(
        0, wc_name, "SrunWlanNotify", 0,
        0, 0, 0, 0, wintypes.HWND(HWND_MESSAGE), None, hinst, None)
    if not hwnd:
        return False

    hicon = None
    ipath = _icon_path()
    if ipath:
        hicon = user32.LoadImageW(None, ipath, IMAGE_ICON, 0, 0,
                                  LR_LOADFROMFILE | LR_DEFAULTSIZE)
    if not hicon:
        hicon = user32.LoadIconW(None, ctypes.cast(32512, ctypes.c_wchar_p))  # IDI_APPLICATION

    nid = NOTIFYICONDATAW()
    nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
    nid.hWnd = hwnd
    nid.uID = 1
    nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP | NIF_INFO
    nid.uCallbackMessage = WM_USER + 40
    nid.hIcon = hicon
    nid.szTip = _APP_TITLE[:127]
    nid.szInfo = (message or "")[:255]
    nid.szInfoTitle = (title or _APP_TITLE)[:63]
    nid.dwInfoFlags = NIIF_INFO
    nid.uTimeoutOrVersion = int(timeout_ms)

    ok = bool(shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)))
    if ok:
        # 再 modify 一次确保气泡弹出(部分系统 ADD 时不带 INFO)
        shell32.Shell_NotifyIconW(NIM_MODIFY, ctypes.byref(nid))
        time.sleep(max(0.8, min(timeout_ms / 1000.0, 6.0)))
        shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
    try:
        user32.DestroyWindow(hwnd)
    except Exception:
        pass
    return ok


def notify(title, message, key=None):
    """异步发通知。key 相同则在 _MIN_GAP 秒内去重。永远不抛异常。"""
    try:
        if key:
            now = time.time()
            last = _last.get(key, 0)
            if now - last < _MIN_GAP:
                return False
            _last[key] = now
        t = threading.Thread(
            target=_balloon, args=(title, message),
            kwargs={"timeout_ms": 5000}, daemon=True)
        t.start()
        return True
    except Exception:
        return False


def notify_disconnected(detail=""):
    msg = "校园网已断开"
    if detail:
        msg = "%s: %s" % (msg, detail)
    return notify("校园网自动连接", msg, key="disconnected")


def notify_reconnected(detail=""):
    msg = "校园网已恢复在线"
    if detail:
        msg = "%s (%s)" % (msg, detail)
    return notify("校园网自动连接", msg, key="reconnected")


def notify_auth_only():
    return notify("校园网自动连接",
                  "已认证, 但外网暂时不通(未重新登录)",
                  key="auth_only")

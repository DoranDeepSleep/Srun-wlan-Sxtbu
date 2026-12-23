#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""可选的系统托盘图标。

设计目标:
  · 守护进程跑起来时在托盘留一个图标, 方便确认「还在帮我看着」
  · 创建失败绝不影响守护/界面继续跑
  · 零第三方依赖(ctypes + Shell_NotifyIconW)
  · 右键菜单: 打开主界面(若可) / 退出（隐藏托盘图标并关掉主界面，后台守护继续运行）

GUI 也可以挂一个托盘: 关闭窗口时隐藏到托盘, 左键单击恢复。

限制:
  · 只在 Windows + 有交互桌面时有意义
  · 消息泵在后台线程; 退出时尽量 NIM_DELETE
"""
import os
import subprocess
import sys
import ctypes
import threading

_APP = "校园网自动连接"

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





# ------------------------------------------------------------ 按状态换颜色
# 托盘图标沿用 icon.ico 的 WiFi 图形, 只按状态换颜色:
#   online 绿(已认证·可上网)  checking 蓝(检测中)  reconnecting 橙(重连中)
#   error 红(异常)  stopped 灰(自动连接已停止)
# icon.ico 里各尺寸都是 PNG, 这里只用标准库(struct + zlib)解码, 不依赖 Pillow。
import struct
import zlib
import colorsys

def _paeth(a, b, c):
    p = a + b - c
    pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
    if pa <= pb and pa <= pc:
        return a
    return b if pb <= pc else c

def decode_png_rgba(data):
    """只解 8 位 RGBA、非隔行的 PNG(icon.ico 里的图都是这种)。返回 (w, h, bytearray RGBA)。"""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not png")
    pos = 8
    w = h = None
    idat = []
    while pos < len(data):
        ln, typ = struct.unpack_from(">I4s", data, pos)
        body = data[pos + 8: pos + 8 + ln]
        pos += 12 + ln
        if typ == b"IHDR":
            w, h, depth, ctype, comp, filt, inter = struct.unpack(">IIBBBBB", body)
            if depth != 8 or ctype != 6 or inter != 0:
                raise ValueError("unsupported png")
        elif typ == b"IDAT":
            idat.append(body)
        elif typ == b"IEND":
            break
    raw = zlib.decompress(b"".join(idat))
    bpp = 4
    stride = w * bpp
    out = bytearray(h * stride)
    prev = bytearray(stride)
    p = 0
    for y in range(h):
        f = raw[p]; p += 1
        line = bytearray(raw[p:p + stride]); p += stride
        if f == 1:
            for i in range(bpp, stride):
                line[i] = (line[i] + line[i - bpp]) & 255
        elif f == 2:
            for i in range(stride):
                line[i] = (line[i] + prev[i]) & 255
        elif f == 3:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + ((a + prev[i]) >> 1)) & 255
        elif f == 4:
            for i in range(stride):
                a = line[i - bpp] if i >= bpp else 0
                c = prev[i - bpp] if i >= bpp else 0
                line[i] = (line[i] + _paeth(a, prev[i], c)) & 255
        elif f != 0:
            raise ValueError("bad filter")
        out[y * stride:(y + 1) * stride] = line
        prev = line
    return w, h, out

def ico_images(path):
    with open(path, "rb") as f:
        d = f.read()
    n = struct.unpack_from("<H", d, 4)[0]
    imgs = []
    for i in range(n):
        w, h, cc, r, planes, bpp, size, off = struct.unpack_from("<BBBBHHII", d, 6 + 16 * i)
        imgs.append((w or 256, d[off:off + size]))
    return imgs

# 状态颜色(与 SZU 的配色接近, 但只借颜色, 图标仍是本项目的 WiFi 图形)
STATE_COLORS = {
    "online": (0x16, 0xA3, 0x4A),        # 绿: 已认证且可上网
    "checking": (0x25, 0x63, 0xEB),      # 蓝: 检测中
    "reconnecting": (0xD9, 0x77, 0x06),  # 橙: 重连中
    "error": (0xDC, 0x26, 0x26),         # 红: 异常
    "stopped": (0x94, 0xA3, 0xB8),       # 灰: 停止
}

def recolor(rgba, target):
    """把蓝色 WiFi 图形换成目标颜色: 保留每个像素的明暗和透明度, 只换色相/饱和度。"""
    th, tl, ts = colorsys.rgb_to_hls(*[c / 255 for c in target])
    # 原图主色的亮度, 用来把明暗按比例映射
    out = bytearray(rgba)
    cache = {}
    for i in range(0, len(out), 4):
        if out[i + 3] == 0:
            continue
        key = (out[i], out[i + 1], out[i + 2])
        v = cache.get(key)
        if v is None:
            hh, ll, ss = colorsys.rgb_to_hls(*[c / 255 for c in key])
            if ss < 0.15:
                # 接近白色/灰色的高光保持原样
                v = key
            else:
                # 以原主色亮度(~0.6)为基准调整目标亮度
                nl = tl + (ll - 0.60) * 0.9
                nl = max(0.0, min(1.0, nl))
                r, g, b = colorsys.hls_to_rgb(th, nl, ts)
                v = (int(round(r * 255)), int(round(g * 255)), int(round(b * 255)))
            cache[key] = v
        out[i], out[i + 1], out[i + 2] = v
    return out


def _load_base_images(path):
    """读 icon.ico, 返回 {尺寸: (w, h, RGBA)}。失败返回 {}。"""
    out = {}
    try:
        for size, data in ico_images(path):
            try:
                out[size] = decode_png_rgba(data)
            except Exception:
                pass
    except Exception:
        pass
    return out


def _hicon_from_rgba(user32, gdi32, w, h, rgba):
    """RGBA 像素 -> HICON(32 位带 alpha)。失败返回 None。"""
    from ctypes import wintypes

    class BITMAPINFOHEADER(ctypes.Structure):
        _fields_ = [
            ("biSize", wintypes.DWORD), ("biWidth", ctypes.c_long),
            ("biHeight", ctypes.c_long), ("biPlanes", wintypes.WORD),
            ("biBitCount", wintypes.WORD), ("biCompression", wintypes.DWORD),
            ("biSizeImage", wintypes.DWORD), ("biXPelsPerMeter", ctypes.c_long),
            ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", wintypes.DWORD),
            ("biClrImportant", wintypes.DWORD),
        ]

    class ICONINFO(ctypes.Structure):
        _fields_ = [
            ("fIcon", wintypes.BOOL), ("xHotspot", wintypes.DWORD),
            ("yHotspot", wintypes.DWORD), ("hbmMask", wintypes.HBITMAP),
            ("hbmColor", wintypes.HBITMAP),
        ]

    gdi32.CreateDIBSection.restype = wintypes.HBITMAP
    gdi32.CreateDIBSection.argtypes = [wintypes.HDC, ctypes.c_void_p, wintypes.UINT,
                                       ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE,
                                       wintypes.DWORD]
    gdi32.CreateBitmap.restype = wintypes.HBITMAP
    user32.CreateIconIndirect.restype = wintypes.HICON
    user32.CreateIconIndirect.argtypes = [ctypes.POINTER(ICONINFO)]

    bmi = BITMAPINFOHEADER()
    bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
    bmi.biWidth = w
    bmi.biHeight = -h          # 自上而下
    bmi.biPlanes = 1
    bmi.biBitCount = 32
    bits = ctypes.c_void_p()
    hbm_color = gdi32.CreateDIBSection(None, ctypes.byref(bmi), 0, ctypes.byref(bits), None, 0)
    if not hbm_color or not bits.value:
        return None
    bgra = bytearray(len(rgba))
    for i in range(0, len(rgba), 4):
        bgra[i] = rgba[i + 2]
        bgra[i + 1] = rgba[i + 1]
        bgra[i + 2] = rgba[i]
        bgra[i + 3] = rgba[i + 3]
    ctypes.memmove(bits, bytes(bgra), len(bgra))
    hbm_mask = gdi32.CreateBitmap(w, h, 1, 1, None)
    ii = ICONINFO()
    ii.fIcon = True
    ii.hbmMask = hbm_mask
    ii.hbmColor = hbm_color
    hicon = user32.CreateIconIndirect(ctypes.byref(ii))
    gdi32.DeleteObject(hbm_color)
    if hbm_mask:
        gdi32.DeleteObject(hbm_mask)
    return hicon or None


class TrayIcon:
    """极简托盘。start() 失败返回 False; 之后所有方法都吞异常。"""

    def __init__(self, tooltip=None, on_exit=None, on_show=None):
        self.tooltip = tooltip or _APP
        self.on_exit = on_exit          # 用户点「退出」
        self.on_show = on_show          # 用户点「打开界面」/左键
        self._thread = None
        self._hwnd = None
        self._nid = None
        self._alive = False
        self._ctypes = None
        self._user32 = None
        self._shell32 = None
        self._WM_TRAY = 0x0400 + 41
        self._WM_OPEN = 0x0400 + 42
        self._WM_QUIT_APP = 0x0400 + 43
        self._WM_TASKBAR_CHECK = 0x0400 + 44   # 内部定时: 看任务栏是否重建过
        self._WM_RECOLOR = 0x0400 + 45         # 内部: 按状态换图标颜色
        self._WM_RESTORE_ICON = 0x0400 + 46    # 内部: 主界面打开了, 图标要显示
        self._state = None              # 当前状态颜色名; None = 原图标
        self._icon_visible = True       # 图标当前是否应该显示
        self._hidden_by_user = False    # 用户右键「退出」藏起了图标
        self._taskbar_hwnd = None
        self._base_images = None
        self._hicons = {}
        self._orig_hicon = None
        self._watch_stop = None
        self._show_event = None         # 主界面打开时触发的命名事件
        self._listen_show_event = False  # 只有守护的托盘监听这个事件

    # ----------------------------------------------------------- 生命周期
    def start(self):
        if os.name != "nt":
            return False
        if self._alive:
            return True
        try:
            import ctypes
            from ctypes import wintypes  # noqa: F401
            self._ctypes = ctypes
        except Exception:
            return False
        self._thread = threading.Thread(target=self._run, name="srun-tray",
                                        daemon=True)
        self._thread.start()
        # 等一小会儿看窗口是否建起来
        for _ in range(50):
            if self._alive:
                return True
            threading.Event().wait(0.02)
        return False

    def hide(self, by_user=True):
        """从托盘去掉图标, 不结束进程, 也不关掉消息窗口。"""
        if by_user:
            self._hidden_by_user = True
        self._icon_visible = False
        if self._nid is None or self._shell32 is None:
            return
        try:
            self._shell32.Shell_NotifyIconW(0x00000002, self._ctypes.byref(self._nid))
        except Exception:
            pass
        self._icon_visible = False

    def stop(self):
        if not self._alive:
            return
        try:
            if self._watch_stop is not None:
                self._watch_stop.set()
        except Exception:
            pass
        try:
            ctypes = self._ctypes
            if ctypes and self._hwnd:
                self._user32.PostMessageW(self._hwnd, 0x0010, 0, 0)  # WM_CLOSE
        except Exception:
            pass
        self._alive = False

    def set_tooltip(self, text):
        self.tooltip = (text or _APP)[:127]
        try:
            self._modify_tip()
        except Exception:
            pass

    def set_state(self, state):
        """按状态换图标颜色。state: online / checking / reconnecting / error / stopped。

        只换颜色, 不改提示文字, 也不改变图标是否显示。
        """
        if state not in STATE_COLORS:
            return
        self._state = state
        try:
            if self._alive and self._hwnd and self._user32 is not None:
                self._user32.PostMessageW(self._hwnd, self._WM_RECOLOR, 0, 0)
        except Exception:
            pass

    def show(self):
        """把图标重新放回托盘(用于任务栏重建后补回)。用户主动藏起的不恢复。"""
        if self._hidden_by_user:
            return
        self._icon_visible = True
        try:
            if self._alive and self._hwnd and self._user32 is not None:
                self._user32.PostMessageW(self._hwnd, self._WM_TASKBAR_CHECK, 1, 0)
        except Exception:
            pass

    def restore_for_gui(self):
        """主界面打开 / 被唤到前面: 不管图标之前是被右键「退出」藏起, 还是被任务栏重建清掉,
        都重新显示出来。"""
        self._hidden_by_user = False
        self._icon_visible = True
        try:
            if self._alive and self._hwnd and self._user32 is not None:
                self._user32.PostMessageW(self._hwnd, self._WM_RESTORE_ICON, 0, 0)
        except Exception:
            pass

    def balloon(self, title, message):
        """在已有托盘图标上弹气泡; 没有图标就忽略。"""
        if not self._alive or self._nid is None:
            return False
        try:
            return self._show_info(title, message)
        except Exception:
            return False

    # ----------------------------------------------------------- 内部
    def _icon_path(self):
        here = os.path.dirname(os.path.abspath(__file__))
        p = os.path.join(here, "icon.ico")
        return p if os.path.isfile(p) else None

    def _run(self):
        ctypes = self._ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        shell32 = ctypes.windll.shell32
        kernel32 = ctypes.windll.kernel32
        self._user32 = user32
        self._shell32 = shell32
        _bind_user32(user32)

        NIF_MESSAGE = 0x00000001
        NIF_ICON = 0x00000002
        NIF_TIP = 0x00000004
        NIM_ADD = 0x00000000
        NIM_MODIFY = 0x00000001
        NIM_DELETE = 0x00000002
        WM_RBUTTONUP = 0x0205
        WM_LBUTTONUP = 0x0202
        WM_LBUTTONDBLCLK = 0x0203
        IMAGE_ICON = 1
        LR_LOADFROMFILE = 0x0010
        LR_DEFAULTSIZE = 0x0040
        MF_STRING = 0x0000
        MF_SEPARATOR = 0x0800
        TPM_RETURNCMD = 0x0100
        TPM_RIGHTBUTTON = 0x0002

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

        WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT,
                                     wintypes.WPARAM, wintypes.LPARAM)
        self._NOTIFYICONDATAW = NOTIFYICONDATAW

        def show_menu(hwnd):
            menu = user32.CreatePopupMenu()
            if self.on_show is not None:
                user32.AppendMenuW(menu, MF_STRING, 1, "打开主界面")
                user32.AppendMenuW(menu, MF_SEPARATOR, 0, None)
            user32.AppendMenuW(menu, MF_STRING, 2, "退出")
            pt = wintypes.POINT()
            user32.GetCursorPos(ctypes.byref(pt))
            user32.SetForegroundWindow(hwnd)
            cmd = user32.TrackPopupMenu(menu, TPM_RETURNCMD | TPM_RIGHTBUTTON,
                                        pt.x, pt.y, 0, hwnd, None)
            user32.DestroyMenu(menu)
            user32.PostMessageW(hwnd, 0, 0, 0)
            if cmd == 1 and self.on_show:
                try:
                    self.on_show()
                except Exception:
                    pass
            elif cmd == 2:
                # 藏起托盘图标, 并关掉主界面。后台守护继续运行。
                try:
                    self.hide(by_user=True)
                except Exception:
                    pass
                try:
                    request_gui_quit()
                except Exception:
                    pass

        @WNDPROC
        def wndproc(hwnd, msg, wparam, lparam):
            if msg == self._WM_TRAY:
                if lparam in (WM_RBUTTONUP,):
                    show_menu(hwnd)
                elif lparam in (WM_LBUTTONUP, WM_LBUTTONDBLCLK):
                    if self.on_show:
                        try:
                            self.on_show()
                        except Exception:
                            pass
                return 0
            if msg == self._WM_OPEN:
                if self.on_show:
                    try:
                        self.on_show()
                    except Exception:
                        pass
                return 0
            if msg == self._WM_QUIT_APP:
                if self.on_exit:
                    try:
                        self.on_exit()
                    except Exception:
                        pass
                return 0
            if msg == self._WM_RECOLOR:
                try:
                    self._apply_icon()
                except Exception:
                    pass
                return 0
            if msg == self._WM_TASKBAR_CHECK:
                try:
                    self._check_taskbar(force=bool(wparam))
                except Exception:
                    pass
                return 0
            if msg == self._WM_RESTORE_ICON:
                try:
                    self._restore_icon()
                except Exception:
                    pass
                return 0
            if msg == 0x0010:  # WM_CLOSE
                user32.PostQuitMessage(0)
                return 0
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        self._wndproc_ref = wndproc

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

        hinst = kernel32.GetModuleHandleW(None)
        cls = "SrunWlanTrayWC_%d" % os.getpid()
        wc = WNDCLASSW()
        wc.lpfnWndProc = wndproc
        wc.hInstance = hinst
        wc.lpszClassName = cls
        try:
            user32.RegisterClassW(ctypes.byref(wc))
        except Exception:
            pass

        HWND_MESSAGE = -3
        hwnd = user32.CreateWindowExW(
            0, cls, "SrunWlanTray", 0,
            0, 0, 0, 0, wintypes.HWND(HWND_MESSAGE), None, hinst, None)
        if not hwnd:
            return
        self._hwnd = hwnd

        hicon = None
        ipath = self._icon_path()
        if ipath:
            hicon = user32.LoadImageW(None, ipath, IMAGE_ICON, 0, 0,
                                      LR_LOADFROMFILE | LR_DEFAULTSIZE)
        if not hicon:
            hicon = user32.LoadIconW(None, ctypes.cast(32512, ctypes.c_wchar_p))

        nid = NOTIFYICONDATAW()
        nid.cbSize = ctypes.sizeof(NOTIFYICONDATAW)
        nid.hWnd = hwnd
        nid.uID = 1
        nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP
        nid.uCallbackMessage = self._WM_TRAY
        nid.hIcon = hicon
        nid.szTip = self.tooltip[:127]
        if not shell32.Shell_NotifyIconW(NIM_ADD, ctypes.byref(nid)):
            user32.DestroyWindow(hwnd)
            return
        self._nid = nid
        self._orig_hicon = hicon
        self._icon_visible = True
        try:
            self._taskbar_hwnd = user32.FindWindowW("Shell_TrayWnd", None)
        except Exception:
            self._taskbar_hwnd = None
        try:
            if self._state:
                self._apply_icon()
        except Exception:
            pass
        self._alive = True
        self._start_taskbar_watch()
        if self._listen_show_event:
            self._start_show_event_watch()

        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        try:
            shell32.Shell_NotifyIconW(NIM_DELETE, ctypes.byref(nid))
        except Exception:
            pass
        self._alive = False

    def _icon_for_state(self):
        """当前状态对应的 HICON; 没有状态或生成失败时用原图标。"""
        state = self._state
        if not state or state not in STATE_COLORS:
            return self._orig_hicon
        if state in self._hicons:
            return self._hicons[state]
        try:
            user32 = self._user32
            gdi32 = self._ctypes.windll.gdi32
            if self._base_images is None:
                p = self._icon_path()
                self._base_images = _load_base_images(p) if p else {}
            if not self._base_images:
                return self._orig_hicon
            want = 16
            try:
                user32.GetSystemMetricsForDpi.restype = ctypes.c_int
                dpi = user32.GetDpiForSystem()
                want = user32.GetSystemMetricsForDpi(49, dpi) or 16   # SM_CXSMICON
            except Exception:
                try:
                    want = user32.GetSystemMetrics(49) or 16
                except Exception:
                    want = 16
            sizes = sorted(self._base_images)
            pick = next((s for s in sizes if s >= want), sizes[-1])
            w, h, rgba = self._base_images[pick]
            colored = recolor(rgba, STATE_COLORS[state])
            hicon = _hicon_from_rgba(user32, gdi32, w, h, colored)
            if not hicon:
                return self._orig_hicon
            self._hicons[state] = hicon
            return hicon
        except Exception:
            return self._orig_hicon

    def _apply_icon(self):
        """把当前状态的图标写到托盘。图标被藏起时只记下, 不重新显示。"""
        if self._nid is None or self._shell32 is None:
            return
        hicon = self._icon_for_state()
        if not hicon:
            return
        self._nid.hIcon = hicon
        if not self._icon_visible:
            return
        self._nid.uFlags = 0x00000002 | 0x00000004   # NIF_ICON | NIF_TIP
        self._nid.szTip = self.tooltip[:127]
        self._shell32.Shell_NotifyIconW(0x00000001, self._ctypes.byref(self._nid))

    def _add_icon(self):
        """重新向任务栏登记图标(任务栏重建后原来的登记已经没了)。"""
        if self._nid is None or self._shell32 is None:
            return False
        hicon = self._icon_for_state()
        if hicon:
            self._nid.hIcon = hicon
        self._nid.uFlags = 0x00000001 | 0x00000002 | 0x00000004
        self._nid.uCallbackMessage = self._WM_TRAY
        self._nid.szTip = self.tooltip[:127]
        return bool(self._shell32.Shell_NotifyIconW(0x00000000, self._ctypes.byref(self._nid)))

    def _check_taskbar(self, force=False):
        """任务栏(explorer)重启后, 托盘图标会被系统清掉且不会自己回来。

        定时比较 Shell_TrayWnd 的窗口句柄; 变了就重新登记图标。
        用户右键「退出」藏起的图标不补回。
        """
        try:
            tb = self._user32.FindWindowW("Shell_TrayWnd", None)
        except Exception:
            return
        if not tb:
            return                      # 任务栏还没起来, 下次再看
        changed = tb != self._taskbar_hwnd
        self._taskbar_hwnd = tb
        if self._hidden_by_user or not self._icon_visible:
            return
        if changed or force:
            if not self._add_icon():
                # 已经登记过就只更新; 任务栏还没准备好则下次再试
                self._nid.uFlags = 0x00000002 | 0x00000004
                if not self._shell32.Shell_NotifyIconW(0x00000001, self._ctypes.byref(self._nid)):
                    self._taskbar_hwnd = None

    def _restore_icon(self):
        """主界面打开后把图标放回托盘。已经在托盘里时 NIM_ADD 失败, 改为更新一次。"""
        self._hidden_by_user = False
        self._icon_visible = True
        if self._nid is None or self._shell32 is None:
            return
        try:
            tb = self._user32.FindWindowW("Shell_TrayWnd", None)
            if tb:
                self._taskbar_hwnd = tb
        except Exception:
            pass
        if not self._add_icon():
            hicon = self._icon_for_state()
            if hicon:
                self._nid.hIcon = hicon
            self._nid.uFlags = 0x00000002 | 0x00000004
            self._nid.szTip = self.tooltip[:127]
            self._shell32.Shell_NotifyIconW(0x00000001, self._ctypes.byref(self._nid))

    def _start_show_event_watch(self):
        """等主界面发来的「显示托盘图标」事件, 收到就在托盘线程里补回图标。"""
        try:
            k = _kernel32()
            if not self._show_event:
                self._show_event = k.CreateEventW(None, False, False, _TRAY_SHOW_EVENT)
        except Exception:
            return
        if not self._show_event:
            return
        h = self._show_event

        def watch():
            while self._alive:
                try:
                    r = k.WaitForSingleObject(h, 500)
                except Exception:
                    return
                if r != _WAIT_OBJECT_0:
                    continue
                try:
                    if self._alive and self._hwnd and self._user32 is not None:
                        self._user32.PostMessageW(self._hwnd, self._WM_RESTORE_ICON, 0, 0)
                except Exception:
                    pass

        threading.Thread(target=watch, name="srun-tray-show", daemon=True).start()

    def _start_taskbar_watch(self):
        self._watch_stop = threading.Event()
        stop = self._watch_stop

        def watch():
            while not stop.wait(2.0):
                try:
                    if self._hwnd and self._user32 is not None:
                        self._user32.PostMessageW(self._hwnd, self._WM_TASKBAR_CHECK, 0, 0)
                except Exception:
                    pass

        threading.Thread(target=watch, name="srun-tray-watch", daemon=True).start()

    def _modify_tip(self):
        if not self._alive or self._nid is None:
            return
        NIF_TIP = 0x00000004
        NIM_MODIFY = 0x00000001
        self._nid.uFlags = NIF_TIP
        self._nid.szTip = self.tooltip[:127]
        self._shell32.Shell_NotifyIconW(NIM_MODIFY, self._ctypes.byref(self._nid))

    def _show_info(self, title, message):
        NIF_INFO = 0x00000010
        NIM_MODIFY = 0x00000001
        NIIF_INFO = 0x00000001
        self._nid.uFlags = NIF_INFO
        self._nid.szInfoTitle = (title or _APP)[:63]
        self._nid.szInfo = (message or "")[:255]
        self._nid.dwInfoFlags = NIIF_INFO
        self._nid.uTimeoutOrVersion = 5000
        return bool(self._shell32.Shell_NotifyIconW(
            NIM_MODIFY, self._ctypes.byref(self._nid)))


# 主界面单实例。第二个 gui.py 发现锁已存在时, 通知已有窗口显示自己, 然后退出。
_GUI_MUTEX = "Local\\SrunWlanGuiInstance"
_GUI_EVENT = "Local\\SrunWlanGuiShow"
_GUI_QUIT_EVENT = "Local\\SrunWlanGuiQuit"
# 主界面打开 / 显示时触发, 守护的托盘收到后清掉「用户藏起」标记并重新显示图标
_TRAY_SHOW_EVENT = "Local\\SrunWlanTrayShow"
_gui_mutex_handle = None
_gui_event_handle = None
_gui_quit_handle = None
_ERROR_ALREADY_EXISTS = 183
_EVENT_MODIFY_STATE = 0x0002
_SYNCHRONIZE = 0x00100000
_WAIT_OBJECT_0 = 0


def _kernel32():
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateMutexW.restype = wintypes.HANDLE
    k.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    k.OpenMutexW.restype = wintypes.HANDLE
    k.OpenMutexW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    k.CreateEventW.restype = wintypes.HANDLE
    k.CreateEventW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
    k.OpenEventW.restype = wintypes.HANDLE
    k.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
    k.SetEvent.argtypes = [wintypes.HANDLE]
    k.SetEvent.restype = wintypes.BOOL
    k.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k.WaitForSingleObject.restype = wintypes.DWORD
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    k.CloseHandle.restype = wintypes.BOOL
    return k


def gui_instance_running():
    """是否已有主界面进程持有单实例锁。"""
    if os.name != "nt":
        return False
    try:
        import ctypes
        k = _kernel32()
        h = k.OpenMutexW(_SYNCHRONIZE, False, _GUI_MUTEX)
        if h:
            k.CloseHandle(h)
            return True
        return False
    except Exception:
        return False


def signal_existing_gui():
    """让已经在跑的主界面把自己显示出来。成功返回 True。"""
    if os.name != "nt":
        return False
    try:
        import ctypes
        import time
        k = _kernel32()
        for _ in range(40):
            ev = k.OpenEventW(_EVENT_MODIFY_STATE, False, _GUI_EVENT)
            if ev:
                k.SetEvent(ev)
                k.CloseHandle(ev)
                return True
            time.sleep(0.05)
        return False
    except Exception:
        return False


def claim_gui_instance():
    """本进程成为唯一主界面时返回 True。

    已有主界面时通知它显示, 并返回 False, 调用方应直接退出。
    非 Windows 或创建锁失败时返回 True, 不挡住界面。
    """
    global _gui_mutex_handle, _gui_event_handle, _gui_quit_handle
    if os.name != "nt":
        return True
    try:
        import ctypes
        k = _kernel32()
        h = k.CreateMutexW(None, False, _GUI_MUTEX)
        if not h:
            return True
        if ctypes.get_last_error() == _ERROR_ALREADY_EXISTS:
            k.CloseHandle(h)
            signal_existing_gui()
            return False
        _gui_mutex_handle = h
        # 自动复位事件, 初始未触发
        _gui_event_handle = k.CreateEventW(None, False, False, _GUI_EVENT)
        _gui_quit_handle = k.CreateEventW(None, False, False, _GUI_QUIT_EVENT)
        return True
    except Exception:
        return True


def request_gui_quit():
    """通知正在运行的主界面退出。没有主界面时什么也不做。守护不受影响。"""
    if os.name != "nt":
        return False
    try:
        k = _kernel32()
        ev = k.OpenEventW(_EVENT_MODIFY_STATE, False, _GUI_QUIT_EVENT)
        if not ev:
            return False
        k.SetEvent(ev)
        k.CloseHandle(ev)
        return True
    except Exception:
        return False


def gui_quit_requested():
    """主界面是否收到了退出请求。读到后事件自动复位。"""
    if not _gui_quit_handle:
        return False
    try:
        k = _kernel32()
        return k.WaitForSingleObject(_gui_quit_handle, 0) == _WAIT_OBJECT_0
    except Exception:
        return False


def request_tray_show():
    """主界面告诉守护的托盘: 把图标显示出来。守护没在跑(事件不存在)时返回 False。"""
    if os.name != "nt":
        return False
    try:
        k = _kernel32()
        ev = k.OpenEventW(_EVENT_MODIFY_STATE, False, _TRAY_SHOW_EVENT)
        if not ev:
            return False
        k.SetEvent(ev)
        k.CloseHandle(ev)
        return True
    except Exception:
        return False


def gui_show_requested():
    """已有主界面是否收到了「显示自己」的请求。读到后事件自动复位。"""
    if not _gui_event_handle:
        return False
    try:
        k = _kernel32()
        return k.WaitForSingleObject(_gui_event_handle, 0) == _WAIT_OBJECT_0
    except Exception:
        return False


def open_gui():
    """打开主界面。已经有一个在跑时只把它唤到前面, 不再新开进程。失败静默。"""
    try:
        if gui_instance_running():
            signal_existing_gui()
            return
        here = os.path.dirname(os.path.abspath(__file__))
        if getattr(sys, "frozen", False):
            subprocess.Popen([sys.executable], cwd=os.path.dirname(sys.executable),
                             close_fds=True)
        else:
            gui = os.path.join(here, "gui.py")
            py = sys.executable
            # 托盘在 pythonw 下时, 用 pythonw 起 GUI 也行(tk 不需要控制台)
            subprocess.Popen([py, gui], cwd=here, close_fds=True)
    except Exception:
        pass


def try_start_daemon_tray(stop_event=None, get_tip=None):
    """给 srun_watch 用: 起托盘。右键「退出」隐藏图标并关掉主界面，不停止守护。

    返回 TrayIcon 或 None。
    """
    tip = get_tip() if get_tip else _APP

    def on_exit():
        if stop_event is not None:
            stop_event.set()

    # 先建好事件再起托盘, 主界面随后就能通知它显示图标
    show_ev = None
    try:
        show_ev = _kernel32().CreateEventW(None, False, False, _TRAY_SHOW_EVENT)
    except Exception:
        show_ev = None
    icon = TrayIcon(tooltip=tip, on_exit=on_exit, on_show=open_gui)
    icon._listen_show_event = True
    icon._show_event = show_ev
    if icon.start():
        return icon
    return None

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""校园网自动连接 —— 图形界面

  gui.py            打开界面
  gui.py --daemon   只跑后台守护(开机自启用的就是这条命令)

界面只是个遥控器: 自动连接跑在独立的守护进程里, 关掉窗口它也继续工作。
"""
import json
import os
import queue
import sys
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

import config
import core
import srun_login as L
import netcheck
import stats

FONT = "Microsoft YaHei UI"

# iOS 的取色板(Light 模式) —— 分组背景 + 白色卡片 + 系统强调色
C_BG = "#F2F2F7"        # 页面底色(分组表背景)
C_CARD = "#FFFFFF"      # 卡片
C_TEXT = "#1C1C1E"      # 主文字
C_MUTED = "#8E8E93"     # 次要文字
C_LINE = "#E5E5EA"      # 分隔线
C_FILL = "#EFEFF4"      # 输入框底色
C_BLUE = "#007AFF"
C_OK = "#34C759"
C_ERR = "#FF3B30"
C_WARN = "#FF9F0A"

# 「立即连接」连点保护: 学校侧对连续登录有冷却, 短时间狂点会被拒,
# 还会拖长恢复时间, 所以这里先自己拦一道。
CONNECT_WINDOW = 60     # 统计窗口(秒)
CONNECT_MAX = 5         # 窗口内最多允许点击几次


def enable_dpi():
    """不开这个, 高分屏下界面会糊。"""
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            import ctypes
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def parent_bg(w):
    """取父容器的底色, 让 Canvas 背景与它一致, 否则圆角外会露出方形色块。"""
    try:
        return w.cget("bg")
    except Exception:
        return C_BG


def round_rect(cv, x1, y1, x2, y2, r, fill, tags=None):
    """在 Canvas 上画圆角矩形。

    Tk 没有圆角图元, 只能用「2 个矩形 + 4 个 90 度扇形」拼出来,
    颜色一致时看不出接缝。
    """
    r = int(max(0, min(r, (x2 - x1) // 2, (y2 - y1) // 2)))
    if r <= 0:
        cv.create_rectangle(x1, y1, x2, y2, fill=fill, outline="", tags=tags)
        return
    cv.create_rectangle(x1 + r, y1, x2 - r, y2, fill=fill, outline="", tags=tags)
    cv.create_rectangle(x1, y1 + r, x2, y2 - r, fill=fill, outline="", tags=tags)
    for ax, ay, start in ((x1, y1, 90), (x2 - 2 * r, y1, 0),
                          (x1, y2 - 2 * r, 180), (x2 - 2 * r, y2 - 2 * r, 270)):
        cv.create_arc(ax, ay, ax + 2 * r, ay + 2 * r, start=start, extent=90,
                      fill=fill, outline="", style="pieslice", tags=tags)


def round_window(win):
    """Win11 上给窗口加系统圆角(DWMWA_WINDOW_CORNER_PREFERENCE)。旧系统静默失败。"""
    try:
        import ctypes
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
        pref = ctypes.c_int(2)                      # DWMWCP_ROUND
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            hwnd, 33, ctypes.byref(pref), ctypes.sizeof(pref))
    except Exception:
        pass


def mask_user(name):
    """界面上只露 前4位 + **** + 后2位, 免得截图/录屏/给人演示时把学号带出去。"""
    s = (name or "").strip()
    if not s:
        return ""
    if len(s) <= 6:                    # 太短的(非典型)只留首位
        return s[0] + "*" * (len(s) - 1)
    return s[:4] + "****" + s[-2:]


def fmt_gb(n):
    """按门户自己的流量进位显示已用流量。

    本门户配置 TrafficCarry = 1000, 成功页用 formatFlow(sum_bytes, 1000) 显示「已用流量」。
    按 1024 进位会把同一笔流量显示成更小的数, 例如门户的 2.04 TB 会显示成 1.86 TB。
    升到更大单位的门槛仍和门户一致: 当前单位的数值达到 1024 才进位。
    """
    try:
        flow = float(n)
    except (TypeError, ValueError):
        return "-"
    if flow != flow:  # NaN
        return "-"
    mode = 1000
    promotion = 1024
    units = ["B", "KB", "MB", "GB", "TB"]
    if not flow:
        return "0 B"
    sign = "-" if flow < 0 else ""
    flow = abs(flow)
    for i, unit in enumerate(units):
        low = mode ** i
        high = mode ** (i + 1)
        if low <= flow < high or i == len(units) - 1:
            if i < len(units) - 1 and flow / low >= promotion:
                return "%s%.2f %s" % (sign, flow / low / mode, units[i + 1])
            return "%s%.2f %s" % (sign, flow / low, unit)
    return "-"


class RoundButton(tk.Canvas):
    """圆角按钮。ttk.Button 画不出圆角, 只能自己在 Canvas 上画 + 绑鼠标事件。"""

    KINDS = {
        #              底色      文字      悬停      按下
        "primary":     ("#007AFF", "#FFFFFF", "#0A84FF", "#0063CE"),
        "secondary":   ("#E9E9EB", "#007AFF", "#DFDFE5", "#CFCFD8"),
        "danger":      ("#FF3B30", "#FFFFFF", "#FF5B52", "#D92B22"),
        "danger_soft": ("#FFE5E3", "#D70015", "#FFD8D5", "#FFCCC8"),
        "quiet":       ("#F2F2F7", "#007AFF", "#E8E8EE", "#DCDCE4"),
    }

    def __init__(self, master, text="", command=None, kind="primary",
                 font=None, height=None, width=None, radius=None, **kw):
        self._text = text
        self._command = command
        self._kind = kind
        self._font = font or (FONT, 10)
        self._hover = False
        self._press = False
        self._disabled = False
        self._spinning = False
        self._spin_angle = 0
        self._spin_job = None
        f = tkfont.Font(font=self._font)
        h = height or (f.metrics("linespace") + 16)
        # 必须给个够用的"请求宽度", 否则放进 grid 会被压得连字都放不下
        w = width if width is not None else (f.measure(text) + 36)
        # 大按钮不做成整颗胶囊, 13px 圆角更接近 iOS 的填充按钮
        self._radius = radius if radius is not None else min(h // 2, 13)
        super().__init__(master, width=w, height=h, bg=parent_bg(master),
                         highlightthickness=0, bd=0, **kw)
        self.bind("<Configure>", self._render)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)

    def _render(self, *_):
        w, h = self.winfo_width(), self.winfo_height()
        if w <= 1 or h <= 1:
            return
        self.delete("all")
        if self._disabled:
            fill, fg = "#C7C7CC", "#FFFFFF"
        else:
            base, fg, hover, active = self.KINDS[self._kind]
            fill = active if self._press else (hover if self._hover else base)
        round_rect(self, 0, 0, w, h, min(self._radius, h // 2), fill)
        if self._spinning:
            r = max(5, min(w, h) // 2 - 8)
            cx, cy = w / 2, h / 2
            self.create_oval(cx - r, cy - r, cx + r, cy + r, outline="#C7C7CC", width=2)
            self.create_arc(cx - r, cy - r, cx + r, cy + r,
                            start=self._spin_angle, extent=80,
                            style="arc", outline=fg, width=2)
        else:
            self.create_text(w / 2, h / 2, text=self._text, fill=fg, font=self._font)

    def _on_enter(self, _):
        self._hover = True
        try:
            self.configure(cursor="hand2")
        except tk.TclError:
            pass
        self._render()

    def _on_leave(self, _):
        self._hover = self._press = False
        self._render()

    def _on_press(self, _):
        if not self._disabled:
            self._press = True
            self._render()

    def _on_release(self, e):
        if self._disabled:
            return
        inside = 0 <= e.x <= self.winfo_width() and 0 <= e.y <= self.winfo_height()
        was = self._press
        self._press = False
        self._render()
        if was and inside and self._command:
            self._command()

    def start_spin(self):
        if self._spinning:
            return
        self._spinning = True
        self._spin_angle = 90
        self._render()
        self._spin_job = self.after(60, self._tick_spin)

    def _tick_spin(self):
        self._spin_job = None
        if not self._spinning:
            return
        self._spin_angle = (self._spin_angle - 30) % 360
        self._render()
        self._spin_job = self.after(60, self._tick_spin)

    def stop_spin(self):
        self._spinning = False
        if self._spin_job is not None:
            try:
                self.after_cancel(self._spin_job)
            except Exception:
                pass
            self._spin_job = None
        self._render()

    # 让现有代码里的 btn.configure(text=.../state=...) 继续可用
    def configure(self, **kw):
        dirty = False
        if "text" in kw:
            self._text = kw.pop("text")
            need = tkfont.Font(font=self._font).measure(self._text) + 36
            if need > int(self.cget("width")):
                super().configure(width=need)
            dirty = True
        if "state" in kw:
            self._disabled = (kw.pop("state") == "disabled")
            dirty = True
        if "kind" in kw:
            self._kind = kw.pop("kind")
            dirty = True
        if kw:
            super().configure(**kw)
        if dirty:
            self._render()

    config = configure


class Card(tk.Canvas):
    """圆角卡片。内容放进 .body(普通 Frame), 所以内部逻辑不用改。

    autosize=True 时卡片高度跟着内容走; 需要撑满剩余空间(比如日志区)就传 False。
    """

    def __init__(self, master, radius=16, fill=C_CARD, pad=16, autosize=True, **kw):
        self._radius = radius
        self._fill = fill
        self._pad = pad
        self._autosize = autosize
        kw.setdefault("height", 40 if autosize else 160)
        super().__init__(master, bg=parent_bg(master), highlightthickness=0, bd=0, **kw)
        self.body = tk.Frame(self, bg=fill)
        self._win = self.create_window(pad, pad, anchor="nw", window=self.body)
        self.bind("<Configure>", self._on_config)
        if autosize:
            self.body.bind("<Configure>", self._sync_height)

    def _sync_height(self, _=None):
        h = self.body.winfo_reqheight() + self._pad * 2
        if h > 10 and int(self.cget("height")) != h:
            self.configure(height=h)

    def _on_config(self, e):
        self.delete("bg")
        round_rect(self, 0, 0, e.width, e.height, self._radius, self._fill, tags="bg")
        self.tag_lower("bg")
        self.itemconfigure(self._win, width=max(1, e.width - self._pad * 2))


class RoundEntry(tk.Canvas):
    """圆角输入框: 底下画圆角填充, 上面盖一个无边框 Entry。"""

    def __init__(self, master, textvariable=None, width=260, font=None,
                 show="", fill=C_FILL, radius=10):
        f = tkfont.Font(font=font or (FONT, 10))
        h = f.metrics("linespace") + 16
        super().__init__(master, width=width, height=h, bg=parent_bg(master),
                         highlightthickness=0, bd=0)
        self._fill = fill
        self._radius = radius
        self.entry = tk.Entry(self, textvariable=textvariable, font=font or (FONT, 10),
                              relief="flat", bd=0, bg=fill, fg=C_TEXT,
                              insertbackground=C_TEXT, show=show,
                              highlightthickness=0)
        self._win = self.create_window(12, h // 2, anchor="w", window=self.entry)
        self.bind("<Configure>", self._on_config)
        self.bind("<Button-1>", lambda e: self.entry.focus_set())

    def _on_config(self, e):
        self.delete("bg")
        round_rect(self, 0, 0, e.width, e.height, self._radius, self._fill, tags="bg")
        self.tag_lower("bg")
        self.itemconfigure(self._win, width=max(20, e.width - 24))


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("校园网自动连接 v%s" % config.VERSION)
        self.configure(bg=C_BG)
        self.minsize(520, 600)
        self.geometry("576x692")

        self.cfg = config.load()
        # 启动时若把明文密码改成了密文/加密失败, 等界面画好后再提示(见 _show_password_notice)
        self._pwd_notice = config.take_startup_notice()
        self.q = queue.Queue()
        self.busy = False
        self.auto_state = False
        self.auto_pid = None
        # 守护 PID 的缓存: 查它要起 netstat/tasklist 子进程(几十到几百毫秒),
        # 绝不能在主线程里每秒做一次, 否则界面会不停"未响应"
        self._dpid = None
        self._dpid_ts = 0.0
        self._dpid_pending = False
        # 「立即连接」最近几次点击的时间戳, 用来做连点保护
        self._click_ts = []
        self._portal_alerted = False
        self._portal_dialog = None

        self._build_style()
        self.setup_frame = tk.Frame(self, bg=C_BG)
        self.main_frame = tk.Frame(self, bg=C_BG)
        self._build_setup()
        self._build_main()

        if config.has_credentials(self.cfg):
            self._enter_main()
            self._show_cached_state()
        else:
            self._show_setup(first_time=True)

        self.after(150, self._drain)
        self.after(600, self._tick)
        self.after(400, self._poll_status)
        self.after(120, lambda: round_window(self))
        if self._pwd_notice:
            self.after(300, self._show_password_notice)
        self._tray = None
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(300, self._poll_show_request)
        # 打开主界面时托盘要有图标; 之前被右键「退出」藏起的也要重新出现
        self.after(200, self._ensure_tray_visible)

    # ------------------------------------------------------------ 样式
    def _build_style(self):
        style = ttk.Style(self)
        for name in ("vista", "winnative", "clam"):
            try:
                style.theme_use(name)
                break
            except tk.TclError:
                continue
        # 圆角都自己画了, ttk 只留给滚动条
        style.configure("Vertical.TScrollbar", width=10, arrowsize=10,
                        background=C_BG, troughcolor=C_BG,
                        bordercolor=C_BG, lightcolor=C_BG, darkcolor=C_BG)

    # ------------------------------------------------------------ 设置页
    def _build_setup(self):
        f = self.setup_frame

        head = tk.Frame(f, bg=C_BG)
        head.pack(fill="x", padx=24, pady=(24, 16))
        tk.Label(head, text="校园网自动连接", font=(FONT, 18, "bold"),
                 bg=C_BG, fg=C_TEXT).pack(anchor="w")
        tk.Label(head, text="第一次使用, 填一次就好。", font=(FONT, 10),
                 bg=C_BG, fg=C_MUTED).pack(anchor="w", pady=(5, 0))

        self.v_user = tk.StringVar()
        self.v_pass = tk.StringVar()
        self.v_host = tk.StringVar(value=self.cfg.get("portal_host") or "10.10.10.10")
        self.v_acid = tk.StringVar(value=str(self.cfg.get("ac_id") or "4"))
        self.v_interval = tk.StringVar(value=str(self.cfg.get("check_interval") or 30))
        self.v_show = tk.BooleanVar(value=False)

        self.v_user.set(self.cfg.get("username") or "")
        self.v_pass.set(self.cfg.get("password") or "")

        card = Card(f, pad=16)
        card.pack(fill="x", padx=24)
        form = card.body
        form.columnconfigure(1, weight=1)
        row = [0]

        def add_row(label, var, secret=False, w=7):
            tk.Label(form, text=label, font=(FONT, 10), bg=C_CARD, fg=C_TEXT,
                     width=w, anchor="w").grid(row=row[0], column=0,
                                               padx=(14, 8), pady=(11, 11), sticky="w")
            ent = RoundEntry(form, textvariable=var, show="●" if secret else "")
            ent.grid(row=row[0], column=1, padx=(0, 14), pady=(11, 11), sticky="ew")
            row[0] += 1
            return ent

        def add_sep():
            tk.Frame(form, bg=C_LINE, height=1).grid(
                row=row[0], column=0, columnspan=2, sticky="ew", padx=(14, 0))
            row[0] += 1

        self.e_user = add_row("账号", self.v_user).entry
        add_sep()
        self.e_pass = add_row("密码", self.v_pass, secret=True).entry
        self.chk_show = tk.Checkbutton(form, text="显示密码", variable=self.v_show,
                                       command=self._toggle_show, font=(FONT, 9),
                                       bg=C_CARD, fg=C_MUTED, activebackground=C_CARD,
                                       activeforeground=C_TEXT, bd=0,
                                       highlightthickness=0, cursor="hand2")
        self.chk_show.grid(row=row[0], column=1, sticky="w", padx=(0, 14), pady=(0, 10))
        row[0] += 1
        add_sep()
        add_row("门户地址", self.v_host)
        add_sep()
        add_row("ac_id", self.v_acid)
        add_sep()
        add_row("检查间隔(秒)", self.v_interval, w=11)

        tk.Label(f, text="密码加密存在这台电脑上, 不会上传。", font=(FONT, 9),
                 bg=C_BG, fg=C_MUTED).pack(side="bottom", anchor="w",
                                           padx=26, pady=(0, 12))

        bar = tk.Frame(f, bg=C_BG)
        bar.pack(side="bottom", fill="x", padx=24, pady=(0, 22))
        RoundButton(bar, text="保存并开始", command=self._save_setup,
                    kind="primary", font=(FONT, 11, "bold")).pack(fill="x")
        self.btn_setup_cancel = RoundButton(bar, text="退出", command=self._cancel_setup,
                                            kind="secondary", font=(FONT, 10))
        self.btn_setup_cancel.pack(fill="x", pady=(10, 0))

    def _toggle_show(self):
        self.e_pass.configure(show="" if self.v_show.get() else "●")

    def _save_setup(self):
        user = self.v_user.get().strip()
        pwd = self.v_pass.get()
        if not user or not pwd:
            self._toast("账号和密码都要填", "err")
            return
        try:
            ival = int(str(self.v_interval.get()).strip() or "30")
        except ValueError:
            self._toast("检查间隔要填整数秒, 比如 30", "err")
            return
        if ival < 10 or ival > 3600:
            self._toast("检查间隔要在 10 - 3600 秒之间", "err")
            return
        cfg = dict(self.cfg)
        cfg.update(username=user, password=pwd,
                   portal_host=self.v_host.get().strip() or "10.10.10.10",
                   ac_id=self.v_acid.get().strip() or "4",
                   check_interval=ival)
        try:
            self.cfg = config.save(cfg)
        except config.PasswordEncryptError as e:
            # 没写盘, 原配置不变; 设置页上没有提示条, 所以用弹窗告诉用户
            from tkinter import messagebox
            messagebox.showerror(
                "保存失败",
                "%s。\n\n请稍后重试; 如果一直失败, 检查当前 Windows 用户是否能正常使用 DPAPI。" % e,
                parent=self)
            return
        except OSError as e:
            self._toast("保存失败: %s" % e, "err")
            return
        L.apply_config(self.cfg)
        self._enter_main()
        self._poll_status(force=True)
        # 守护在等待期间每秒都会看 config.json 有没有变, 包括 30 分钟的错误冷却,
        # 发现变化就提前醒来重读, 所以保存后不用重启它。
        if core.port_busy():
            self._toast("配置已保存, 后台自动连接会在几秒内用上新配置", "ok")
        else:
            self._toast("配置已保存", "ok")

    def _show_password_notice(self):
        """启动时明文密码的处理结果。失败用弹窗, 因为这时可能停在设置页, 看不到主界面的提示条。"""
        note, self._pwd_notice = self._pwd_notice, ""
        if not note:
            return
        if config.plaintext_state() == config.PLAINTEXT_FAILED:
            from tkinter import messagebox
            messagebox.showwarning("密码仍是明文", note, parent=self)
        else:
            self._toast(note, "ok")

    def _cancel_setup(self):
        if config.has_credentials(self.cfg):
            self.setup_frame.pack_forget()
            self.main_frame.pack(fill="both", expand=True)
        else:
            self.destroy()

    # ------------------------------------------------------------ 主界面
    def _build_main(self):
        f = self.main_frame

        top = tk.Frame(f, bg=C_BG)
        top.pack(fill="x", padx=24, pady=(20, 14))
        left = tk.Frame(top, bg=C_BG)
        left.pack(side="left")
        tk.Label(left, text="校园网自动连接", font=(FONT, 17, "bold"),
                 bg=C_BG, fg=C_TEXT).pack(anchor="w")
        self.lbl_user = tk.Label(left, text="", font=(FONT, 10), bg=C_BG, fg=C_MUTED)
        self.lbl_user.pack(anchor="w", pady=(3, 0))
        RoundButton(top, text="设置", command=self._show_setup, kind="secondary",
                    font=(FONT, 9), height=30, width=64).pack(side="right", pady=(4, 0))

        # 状态卡
        card = Card(f, pad=16)
        card.pack(fill="x", padx=24)
        row = tk.Frame(card.body, bg=C_CARD)
        row.pack(fill="x")
        self.lbl_dot = tk.Label(row, text="●", font=(FONT, 13), bg=C_CARD, fg=C_MUTED)
        self.lbl_dot.pack(side="left")
        self.lbl_state = tk.Label(row, text="检测中 ...", font=(FONT, 15, "bold"),
                                  bg=C_CARD, fg=C_TEXT)
        self.lbl_state.pack(side="left", padx=(8, 0))
        self.lbl_ip = tk.Label(row, text="", font=(FONT, 10), bg=C_CARD, fg=C_MUTED)
        self.lbl_ip.pack(side="right")
        self.lbl_detail = tk.Label(card.body, text=" ", font=(FONT, 10), bg=C_CARD,
                                   fg="#3C3C43", anchor="w", justify="left")
        self.lbl_detail.pack(fill="x", pady=(6, 0))
        ping_row = tk.Frame(card.body, bg=C_CARD)
        ping_row.pack(fill="x", pady=(4, 0))
        self.lbl_ping = tk.Label(ping_row, text=" ", font=(FONT, 9), bg=C_CARD,
                                 fg=C_MUTED, anchor="w", justify="left")
        self.lbl_ping.pack(side="left")
        self.lbl_ping_mark = tk.Label(ping_row, text="", font=(FONT, 9), bg=C_CARD,
                                      fg=C_MUTED, anchor="w")
        self.lbl_ping_mark.pack(side="left", padx=(6, 0))
        self.lbl_stats = tk.Label(card.body, text="", font=(FONT, 9), bg=C_CARD,
                                  fg=C_MUTED, anchor="w", justify="left")
        self.lbl_stats.pack(fill="x", pady=(4, 0))

        # 两个开关(iOS 列表风格: 左标题 / 中间状态 / 右边小按钮)
        sw_card = Card(f, pad=16)
        sw_card.pack(fill="x", padx=24, pady=(12, 0))
        sw = sw_card.body
        sw.columnconfigure(1, weight=1)

        def switch_row(r, label, text, fg, btn_text, cmd):
            tk.Label(sw, text=label, font=(FONT, 10), bg=C_CARD, fg=C_TEXT,
                     anchor="w").grid(row=r, column=0, sticky="w", pady=(11, 11))
            lbl = tk.Label(sw, text=text, font=(FONT, 10), bg=C_CARD, fg=fg, anchor="w")
            lbl.grid(row=r, column=1, sticky="w", padx=(10, 0), pady=(11, 11))
            btn = RoundButton(sw, text=btn_text, command=cmd, kind="secondary",
                              font=(FONT, 9), height=30, width=66)
            btn.grid(row=r, column=2, sticky="e", pady=(11, 11))
            return lbl, btn

        self.lbl_auto, self.btn_auto = switch_row(
            0, "自动连接", "○ 未开启", C_MUTED, "开启", self.toggle_auto)
        tk.Frame(sw, bg=C_LINE, height=1).grid(row=1, column=0, columnspan=2, sticky="ew")
        self.lbl_boot, self.btn_boot = switch_row(
            2, "开机自启", "○ 已关闭", C_MUTED, "开启", self.toggle_boot)

        # 主按钮
        bar = tk.Frame(f, bg=C_BG)
        bar.pack(fill="x", padx=24, pady=(14, 0))
        bar.columnconfigure(0, weight=4, uniform="btn")
        bar.columnconfigure(1, weight=3, uniform="btn")
        bar.columnconfigure(2, weight=2, uniform="btn")
        self.btn_conn = RoundButton(bar, text="立即连接", command=self.do_connect,
                                    kind="primary", font=(FONT, 10, "bold"))
        self.btn_conn.grid(row=0, column=0, sticky="ew")
        self.btn_disc = RoundButton(bar, text="断开连接", command=self.do_disconnect,
                                    kind="danger_soft", font=(FONT, 10))
        self.btn_disc.grid(row=0, column=1, sticky="ew", padx=(8, 0))
        self.btn_refresh = RoundButton(bar, text="刷新", command=self._manual_refresh,
                                       kind="secondary", font=(FONT, 10))
        self.btn_refresh.grid(row=0, column=2, sticky="ew", padx=(8, 0))
        self._refreshing = False
        self._refresh_started = 0.0

        # 提示条
        self.lbl_toast = tk.Label(f, text="", font=(FONT, 9), bg=C_BG, fg=C_MUTED, anchor="w")
        self.lbl_toast.pack(fill="x", padx=26, pady=(8, 0))

        # 日志(占满剩余空间)
        box_card = Card(f, pad=16, autosize=False)
        box_card.pack(fill="both", expand=True, padx=24, pady=(6, 18))
        box = box_card.body
        box.columnconfigure(0, weight=1)
        box.rowconfigure(1, weight=1)
        tk.Label(box, text="日志", font=(FONT, 9, "bold"), bg=C_CARD,
                 fg=C_MUTED).grid(row=0, column=0, sticky="w", pady=(0, 6))
        RoundButton(box, text="导出诊断包", command=self.export_diag, kind="quiet",
                    font=(FONT, 9), height=26, width=90).grid(
            row=0, column=1, sticky="e", pady=(0, 6))
        self.txt = tk.Text(box, height=8, font=("Consolas", 9), bg=C_CARD, fg="#3C3C43",
                           relief="flat", bd=0, wrap="char", state="disabled",
                           highlightthickness=0, insertbackground=C_TEXT)
        self.txt.grid(row=1, column=0, sticky="nsew")
        sb = ttk.Scrollbar(box, command=self.txt.yview)
        sb.grid(row=1, column=1, sticky="ns", padx=(6, 0))
        self.txt.configure(yscrollcommand=sb.set)
        self.txt.configure(state="normal")
        self.txt.insert("end", "暂无日志。开启「自动连接」后, 每次连网记录都会显示在这里。")
        self.txt.configure(state="disabled")

        self._log_loaded = None

    def _enter_main(self):
        self.setup_frame.pack_forget()
        self.main_frame.pack(fill="both", expand=True)
        self.lbl_user.configure(text=mask_user(self.cfg.get("username", "")))
        self._update_boot_label()

    def _show_setup(self, first_time=False):
        self.main_frame.pack_forget()
        self.setup_frame.pack(fill="both", expand=True)
        self.v_user.set(self.cfg.get("username") or "")
        self.v_pass.set(self.cfg.get("password") or "")
        self.v_host.set(self.cfg.get("portal_host") or "10.10.10.10")
        self.v_acid.set(str(self.cfg.get("ac_id") or "4"))
        self.v_interval.set(str(self.cfg.get("check_interval") or 30))
        self.btn_setup_cancel.configure(text="取消" if not first_time else "退出")

    # ------------------------------------------------------------ 提示
    def _toast(self, msg, kind="info"):
        color = {"ok": C_OK, "err": C_ERR, "warn": C_WARN}.get(kind, C_MUTED)
        self.lbl_toast.configure(text=msg, fg=color)
        self.after(6000, lambda: self.lbl_toast.configure(text=""))

    # ------------------------------------------------------------ 状态
    def _set_state(self, text, color, ip="", detail=" ", stats_line="", ping="", ping_ok=None, alert=False):
        self.lbl_state.configure(text=text, fg=color)
        self.lbl_dot.configure(fg=color)
        self.lbl_ip.configure(text=ip)
        self.lbl_detail.configure(text=detail)
        if alert:
            self.lbl_detail.configure(fg=C_ERR, font=(FONT, 10, "bold"))
        else:
            self.lbl_detail.configure(fg="#3C3C43", font=(FONT, 10))
        if hasattr(self, "lbl_ping"):
            self.lbl_ping.configure(text=ping or " ")
        if hasattr(self, "lbl_ping_mark"):
            if ping_ok is True:
                self.lbl_ping_mark.configure(text="✓", fg=C_OK)
            elif ping_ok is False:
                self.lbl_ping_mark.configure(text="✗", fg=C_ERR)
            else:
                self.lbl_ping_mark.configure(text="", fg=C_MUTED)
        if hasattr(self, "lbl_stats"):
            self.lbl_stats.configure(text=stats_line or stats.format_summary())

    def _manual_refresh(self):
        """手动刷新: 按钮转圈, 查完再恢复, 让点击有反馈。"""
        if self._refreshing:
            return
        self._refreshing = True
        self._refresh_started = time.time()
        try:
            self.btn_refresh.start_spin()
        except Exception:
            pass
        self._toast("正在刷新…", "info")
        if not config.has_credentials(self.cfg):
            self.after(600, lambda: self._finish_refresh(False))
            return
        self._run(self._work_status, "refresh")

    def _finish_refresh(self, ok=True):
        if not self._refreshing:
            return
        elapsed = time.time() - self._refresh_started
        if elapsed < 0.6:
            self.after(int((0.6 - elapsed) * 1000) + 20,
                       lambda: self._finish_refresh(ok))
            return
        self._refreshing = False
        try:
            self.btn_refresh.stop_spin()
        except Exception:
            pass
        if ok:
            self._toast("已刷新", "ok")

    def _show_cached_state(self):
        """打开界面时先显示上次记下的状态, 不要每次都先闪「检测中」。

        随后的状态查询只是读取门户状态, 不会登录, 也不计入「立即连接」的连点次数。
        """
        try:
            state = stats.snapshot().get("last_state") or "unknown"
        except Exception:
            return
        summary = ""
        try:
            summary = stats.format_summary()
        except Exception:
            pass
        if state == "online":
            self._set_state("已认证 · 可上网", C_OK, "", "", summary, "ping hao123", True)
        elif state == "auth_only":
            self._set_state("已认证 · 无法上网", C_WARN, "", "", summary, "ping hao123", False)
        elif state == "portal_down":
            self._set_state("门户不可达", C_ERR, "", "请检查WLAN或网线连接", summary, alert=True)
        elif state == "offline":
            self._set_state("未连接", C_MUTED, "", "", summary)

    def _poll_status(self, force=False):
        if not config.has_credentials(self.cfg):
            return
        if self.busy and not force:
            self.after(1500, self._poll_status)
            return
        self._run(self._work_status, "status")
        self.after(4000, self._poll_status)

    def _work_status(self):
        """查门户认证状态, 再查外网。返回 (kind, st, ip, err, net_detail)。

        kind: online / auth_only / offline / portal_down
        """
        op = L.new_opener()
        ip, acid, err = L.get_portal_ip(op)
        if err:
            try:
                stats.note_state("portal_down")
            except Exception:
                pass
            return ("portal_down", None, None, err, None)
        st = L.query_status(op, ip)
        if not L.is_ok(st):
            try:
                stats.note_state("offline")
            except Exception:
                pass
            return ("offline", st, ip, None, None)
        ok, detail = netcheck.check_internet()
        try:
            stats.note_state("online" if ok else "auth_only")
        except Exception:
            pass
        if ok:
            return ("online", st, ip, None, detail)
        return ("auth_only", st, ip, None, detail)

    def _on_status(self, res):
        if not res or res[0] == "error":
            msg = res[1] if res and len(res) > 1 else "状态查询失败"
            self._toast("状态查询失败: %s" % msg, "err")
            return
        kind, st, ip, err, net_detail = (list(res) + [None, None, None, None, None])[:5]
        snap_line = stats.format_summary()
        if kind == "online":
            name = (st.get("billing_name") or st.get("product_name")
                    or st.get("products_name") or "")
            used = fmt_gb(st.get("sum_bytes"))
            bal = st.get("balance") or st.get("user_balance") or ""
            det = "已用 %s" % used
            if name:
                det = "%s   %s" % (name, det)
            if bal:
                det += "   余额 %s" % bal
            ping = "ping %s" % (net_detail or "hao123")
            self._set_state("已认证 · 可上网", C_OK,
                            ip or st.get("online_ip") or "", det, snap_line, ping, True)
        elif kind == "auth_only":
            det = "门户已认证, 但打不开外网"
            if net_detail:
                det += " (%s)" % net_detail[:80]
            self._set_state("已认证 · 无法上网", C_WARN,
                            ip or (st.get("online_ip") if st else "") or "",
                            det, snap_line, "ping hao123", False)
        elif kind == "portal_down":
            self._set_state("门户不可达", C_ERR, "", "请检查WLAN或网线连接", snap_line,
                            "ping hao123", False, alert=True)
            if not self._portal_alerted:
                self._portal_alerted = True
                self._alert_portal_down()
            return
        else:
            self._set_state("未连接", C_MUTED, ip or "",
                            "点「立即连接」开始认证", snap_line, "ping hao123", False)
        self._portal_alerted = False

    # ------------------------------------------------------------ 动作
    def _run(self, fn, tag):
        def go():
            try:
                self.q.put((tag, fn()))
            except Exception as e:
                self.q.put((tag, ("error", str(e))))
        threading.Thread(target=go, daemon=True).start()

    def _drain(self):
        try:
            while True:
                tag, payload = self.q.get_nowait()
                self._handle(tag, payload)
        except queue.Empty:
            pass
        self.after(150, self._drain)

    def _handle(self, tag, payload):
        if tag == "status":
            self._on_status(payload)
        elif tag == "refresh":
            failed = (not payload) or (isinstance(payload, tuple) and payload and payload[0] == "error")
            self._on_status(payload)
            self._finish_refresh(not failed)
        elif tag == "connect":
            self.busy = False
            self.btn_conn.configure(state="normal")
            kind, msg = payload
            self._toast(msg, "ok" if kind == "ok" else ("err" if kind == "err" else "info"))
            self._poll_status(force=True)
        elif tag == "disconnect":
            self.busy = False
            self.btn_disc.configure(state="normal")
            kind, msg = payload
            self._toast(msg, "ok" if kind == "ok" else "err")
            # 断开时可能顺手停了守护, 让下一拍 tick 立刻重新判断并重查 PID
            self._dpid = None
            self._dpid_ts = 0.0
            self._poll_status(force=True)
        elif tag == "auto":
            ok, msg = payload
            self._toast(("✓ " if ok else "✗ ") + msg, "ok" if ok else "err")
            self._dpid_ts = 0.0          # 让下一次 tick 立刻重查 PID
            self._tick()
        elif tag == "dpid":
            self._dpid_pending = False
            self._dpid = payload if isinstance(payload, int) else None
            self._dpid_ts = time.time()
        elif tag == "error":
            self.busy = False
            self.btn_conn.configure(state="normal")
            self.btn_disc.configure(state="normal")
            self._toast("出错了: %s" % payload[1] if len(payload) > 1 else "出错了", "err")

    def _click_allowed(self):
        """连点保护。返回 (能不能点, 还要等几秒)。

        窗口内已经点了 CONNECT_MAX 次就拒绝, 并算出最早那次还要多久滑出窗口。
        被拒的点击不计数, 所以干等着就能自动恢复。
        """
        now = time.time()
        self._click_ts = [t for t in self._click_ts if now - t < CONNECT_WINDOW]
        if len(self._click_ts) >= CONNECT_MAX:
            wait = CONNECT_WINDOW - (now - self._click_ts[0])
            return False, max(1, int(wait + 0.999))     # 向上取整, 不显示 0 秒
        self._click_ts.append(now)
        return True, 0

    def do_connect(self):
        if self.busy:                 # 上一次还没回来, 这次点击直接忽略, 不占配额
            return
        ok, wait = self._click_allowed()
        if not ok:
            from tkinter import messagebox
            messagebox.showwarning(
                "点得太快了",
                "「立即连接」%d 秒内最多点 %d 次。\n\n"
                "学校那边对连续登录有冷却, 点得越急恢复得越慢。\n"
                "请等 %d 秒后再试。" % (CONNECT_WINDOW, CONNECT_MAX, wait),
                parent=self)
            self._toast("别急, 等 %d 秒再点" % wait, "warn")
            return
        self.busy = True
        self.btn_conn.configure(state="disabled")
        self._toast("正在认证 ...", "info")
        self._run(self._work_connect, "connect")

    def _work_connect(self):
        op = L.new_opener()
        ip, acid, err = L.get_portal_ip(op)
        if err:
            return ("err", err)
        st = L.query_status(op, ip)
        if L.is_ok(st):
            return ("info", "你已经在线了 (IP=%s)" % ip)
        try:
            res = L.do_login(op, L.USERNAME + L.DOMAIN, L.PASSWORD, ip, acid)
        except Exception as e:
            return ("err", "登录异常: %s" % e)
        if L.is_ok(res):
            return ("ok", "登录成功")
        if L.already_online(res):
            return ("info", "这台设备已经在线, 不用重复登录")
        msg = res.get("error_msg") or res.get("error") or "未知错误"
        if msg == "password_error":
            msg = "密码不对, 点右上角「设置」改一下"
        elif any(k in str(msg).lower() for k in
                 ("lock", "frequen", "too fast", "too many", "频繁", "锁定")):
            msg = "学校端触发了冷却/锁定, 等几分钟再试"
        return ("err", "登录失败: %s" % msg)

    def do_disconnect(self):
        from tkinter import messagebox
        auto_on = core.port_busy()
        if auto_on:
            tip = ("确定要断开校园网吗?\n\n"
                   "会先关掉「自动连接」, 再注销当前登录。")
        else:
            tip = "确定要断开校园网吗?\n断开后需要重新认证才能上网。"
        if not messagebox.askyesno("断开连接", tip, parent=self):
            return
        self.btn_disc.configure(state="disabled")
        self._run(self._work_disconnect, "disconnect")

    def _work_disconnect(self):
        # 先停自动连接: 守护每 30 秒查一次, 不停掉的话注销完立刻被它连回去
        stopped = False
        if core.port_busy():
            ok, msg = core.stop_daemon()
            if not ok:
                return ("err", "先停「自动连接」失败了: %s" % msg)
            stopped = True

        op = L.new_opener()
        ip, acid, err = L.get_portal_ip(op)
        if err:
            return ("err", ("已停止自动连接, 但" if stopped else "") + err)
        st = L.query_status(op, ip)
        if not L.is_ok(st):
            return ("ok", "已取消自动连接, 当前本来也没在线")
        res = L.do_logout(op, L.USERNAME + L.DOMAIN, ip, acid)
        if not (L.is_ok(res) or res.get("res") == "ok"):
            return ("err", "注销失败: %s" % (res.get("error") or res))
        time.sleep(1.5)
        again = L.query_status(op, ip)
        if L.is_ok(again):
            return ("ok", "已注销, 但学校开了无感知认证, 1 秒后又自动连回来了")
        if core.autostart_enabled()[1]:
            return ("ok", "已断开 (开机自启还开着, 下次登录会自动连)")
        return ("ok", "已断开")

    # ------------------------------------------------------------ 自动连接/自启
    def toggle_auto(self):
        if self.auto_state:
            self.btn_auto.configure(state="disabled")
            self._run(core.stop_daemon, "auto")
        else:
            self.btn_auto.configure(state="disabled")
            self._run(core.start_daemon, "auto")

    def toggle_boot(self):
        where, on = core.autostart_enabled()
        if on:
            ok, msg = core.disable_autostart()
        else:
            ok, msg = core.enable_autostart()
        self._toast(("✓ " if ok else "✗ ") + msg, "ok" if ok else "err")
        self._update_boot_label()

    def _update_boot_label(self):
        where, on = core.autostart_enabled()
        if on:
            # 只在 exe 版里关心"指向旧位置": 源码调试时注册表本来就指向 exe,
            # 报出来是假阳性, 会让人以为出了问题
            if core.FROZEN and core.autostart_stale():
                self.lbl_boot.configure(text="● 已开启 (指向旧位置)", fg=C_WARN)
            else:
                self.lbl_boot.configure(text="● 已开启 (%s)" % where, fg=C_OK)
            self.btn_boot.configure(text="关闭")
        else:
            self.lbl_boot.configure(text="○ 已关闭", fg=C_MUTED)
            self.btn_boot.configure(text="开启")

    def _tick(self):
        # 主线程只做 socket 探测(微秒级); 拿 PID 要起 netstat/tasklist, 放后台线程
        busy = core.port_busy()
        now = time.time()
        if busy:
            if not self._dpid_pending and now - self._dpid_ts > 5:
                self._dpid_pending = True
                self._run(core.daemon_pid, "dpid")
        else:
            self._dpid = None
            self._dpid_ts = now

        pid = self._dpid
        self.auto_state = busy and (pid is not None or self._dpid_pending)
        self.auto_pid = pid
        if self.auto_state:
            text = "● 运行中" + (" (PID %d)" % pid if pid else "")
            self.lbl_auto.configure(text=text, fg=C_OK)
            self.btn_auto.configure(text="停止", state="normal")
        else:
            self.lbl_auto.configure(text="○ 未开启", fg=C_MUTED)
            self.btn_auto.configure(text="开启", state="normal")
        self._load_log()
        self._sync_own_tray(busy)
        self.after(1000, self._tick)

    def _sync_own_tray(self, daemon):
        """界面自己挂的托盘图标只在守护没在跑时保留, 避免和守护的图标重复。

        守护停掉后, 如果界面还开着(或藏着), 由界面补一个灰色图标。
        """
        try:
            if daemon:
                if self._tray is not None:
                    self._tray.stop()
                    self._tray = None
            elif self._tray is None:
                self._ensure_tray()
        except Exception:
            pass

    # ------------------------------------------------------------ 日志
    def _load_log(self):
        # 新日志在 %APPDATA%, 老版本写在程序目录, 两个都认
        path, mtime = None, 0
        for cand in (core.W.LOG, os.path.join(core.HERE, "srun_watch.log")):
            try:
                m = os.path.getmtime(cand)
            except OSError:
                continue
            if m > mtime:
                path, mtime = cand, m
        if path is None or (path, mtime) == self._log_loaded:
            return
        self._log_loaded = (path, mtime)
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                lines = f.readlines()[-60:]
        except OSError:
            return
        self.txt.configure(state="normal")
        self.txt.delete("1.0", "end")
        # 日志里也带着学号, 显示时一并遮住(日志文件本身不动, 排错时仍能看全文)
        text = "".join(lines).strip()
        u = (self.cfg.get("username") or "").strip()
        if u:
            text = text.replace(u, mask_user(u))
        self.txt.insert("end", text)
        self.txt.see("end")
        self.txt.configure(state="disabled")


    # ------------------------------------------------------------ 诊断包
    def export_diag(self):
        """把日志(学号打码) + 去密码的配置 + 运行状态打成一个 zip, 方便发给别人排查。"""
        from tkinter import filedialog, messagebox
        ts = time.strftime("%Y%m%d_%H%M")
        desk = os.path.expanduser("~")
        d = os.path.join(desk, "Desktop")
        if os.path.isdir(d):
            desk = d
        path = filedialog.asksaveasfilename(
            parent=self, title="导出诊断包",
            initialdir=desk, initialfile="校园网诊断_%s.zip" % ts,
            defaultextension=".zip", filetypes=[("ZIP 压缩包", "*.zip")])
        if not path:
            return
        try:
            self._write_diag_zip(path)
        except Exception as e:
            messagebox.showerror("导出失败", str(e), parent=self)
            return
        self._toast("✓ 诊断包已导出: %s" % path, "ok")

    def _write_diag_zip(self, path):
        """写入诊断包。日志里的学号、配置里的密码都要清掉再收进去。"""
        import zipfile
        import appdir
        u = (self.cfg.get("username") or "").strip()

        def scrub(t):
            return t.replace(u, mask_user(u)) if u else t

        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
            for cand in (core.W.LOG, core.W.LOG + ".1"):
                try:
                    with open(cand, "r", encoding="utf-8", errors="replace") as f:
                        lines = f.readlines()[-2000:]
                except OSError:
                    continue
                z.writestr(os.path.basename(cand), scrub("".join(lines)))
            safe = dict(self.cfg)
            safe["password"] = ""
            safe["password_dpapi"] = ""
            if u:
                safe["username"] = mask_user(u)
            z.writestr("config.json", json.dumps(safe, ensure_ascii=False, indent=2))
            info = [
                "version       = %s" % config.VERSION,
                "frozen        = %s" % core.FROZEN,
                "python        = %s" % sys.version.replace("\n", " "),
                "platform      = %s" % sys.platform,
                "HERE          = %s" % core.HERE,
                "config        = %s" % appdir.CONFIG_PATH,
                "log           = %s" % core.W.LOG,
                "port_busy     = %s" % core.port_busy(),
                "daemon_pid    = %s" % core.daemon_pid(),
                "autostart     = %s" % (core.autostart_enabled(),),
                "autostart_cmd = %s" % core.autostart_command(),
                "check_interval= %s" % self.cfg.get("check_interval"),
            ]
            z.writestr("diag.txt", "\n".join(info) + "\n")


    def _on_close(self):
        """关窗口: 守护在跑时只隐藏, 由守护的托盘图标再打开。

        守护没在跑时, 才给这个界面自己加一个托盘图标。
        以前每次关窗口都会再加一个图标, 托盘点开又会新起一个界面, 图标会越来越多。
        守护进程不受影响。
        """
        if self._tray is not None:
            self.withdraw()
            return
        daemon = False
        try:
            daemon = core.port_busy()
        except Exception:
            daemon = False
        if daemon:
            self.withdraw()
            return
        if self._ensure_tray():
            self.withdraw()
            try:
                self._tray.set_tooltip("校园网自动连接(点图标打开)")
            except Exception:
                pass
            return
        self._quit_app()

    def _ensure_tray_visible(self):
        """主界面打开或被唤到前面时, 保证托盘里有图标。

        守护在跑: 让守护的托盘清掉「用户藏起」标记并重新显示图标, 界面自己不再挂图标。
        守护没在跑: 界面自己挂一个托盘图标(窗口开着也显示)。
        """
        try:
            import tray as tray_mod
        except Exception:
            return
        daemon = False
        try:
            daemon = core.port_busy()
        except Exception:
            daemon = False
        if daemon:
            if self._tray is not None:
                # 守护后来又起来了: 去掉界面自己的图标, 避免托盘里出现两个
                try:
                    self._tray.stop()
                except Exception:
                    pass
                self._tray = None
            if not tray_mod.request_tray_show():
                # 守护刚启动、托盘还没建好事件时稍后再试一次
                self.after(1000, self._retry_tray_show)
            return
        if self._tray is not None:
            try:
                self._tray.restore_for_gui()
            except Exception:
                pass
            return
        self._ensure_tray()

    def _retry_tray_show(self):
        try:
            import tray as tray_mod
            if core.port_busy():
                tray_mod.request_tray_show()
        except Exception:
            pass

    def _poll_show_request(self):
        """托盘或第二次启动要求显示主界面时, 把隐藏的窗口唤回来。"""
        try:
            import tray as tray_mod
            if tray_mod.gui_quit_requested():
                self._quit_app()
                return
            if tray_mod.gui_show_requested():
                self._restore_from_tray()
        except Exception:
            pass
        try:
            self.after(300, self._poll_show_request)
        except Exception:
            pass

    def _ensure_tray(self):
        if self._tray is not None:
            return True
        try:
            import tray as tray_mod
        except Exception:
            return False

        def on_show():
            self.after(0, self._restore_from_tray)

        def on_exit():
            self.after(0, self._quit_app)

        icon = tray_mod.TrayIcon(tooltip="校园网自动连接",
                                 on_show=on_show, on_exit=on_exit)
        if not icon.start():
            return False
        self._tray = icon
        try:
            icon.set_state("stopped")   # 只有自动连接没在跑时界面才自己挂托盘: 灰色
        except Exception:
            pass
        return True

    def _alert_portal_down(self):
        """门户不可达: 把主界面弹到前面, 再弹出带「知道了」的提醒。"""
        self._restore_from_tray()
        try:
            self.attributes("-topmost", True)
            self.lift()
            self.after(800, lambda: self.attributes("-topmost", False))
        except Exception:
            pass
        dlg = getattr(self, "_portal_dialog", None)
        if dlg is not None:
            try:
                if dlg.winfo_exists():
                    dlg.lift()
                    dlg.focus_force()
                    return
            except Exception:
                pass
        dlg = tk.Toplevel(self)
        self._portal_dialog = dlg
        dlg.title("门户不可达")
        dlg.configure(bg=C_CARD)
        dlg.resizable(False, False)
        dlg.transient(self)
        tk.Label(dlg, text="门户不可达", font=(FONT, 14, "bold"),
                 bg=C_CARD, fg=C_ERR).pack(padx=32, pady=(24, 8))
        tk.Label(dlg, text="请检查WLAN或网线连接", font=(FONT, 11, "bold"),
                 bg=C_CARD, fg=C_ERR).pack(padx=32, pady=(0, 18))

        def close():
            self._portal_dialog = None
            try:
                dlg.destroy()
            except Exception:
                pass

        RoundButton(dlg, text="知道了", command=close, kind="primary",
                    font=(FONT, 10), height=34, width=96).pack(pady=(0, 22))
        dlg.protocol("WM_DELETE_WINDOW", close)
        dlg.update_idletasks()
        try:
            self.update_idletasks()
            x = self.winfo_rootx() + (self.winfo_width() - dlg.winfo_width()) // 2
            y = self.winfo_rooty() + (self.winfo_height() - dlg.winfo_height()) // 3
            dlg.geometry("+%d+%d" % (max(x, 0), max(y, 0)))
        except Exception:
            pass
        try:
            dlg.attributes("-topmost", True)
            dlg.lift()
            dlg.focus_force()
        except Exception:
            pass

    def _restore_from_tray(self):
        try:
            self.deiconify()
            self.lift()
            self.focus_force()
        except Exception:
            pass
        try:
            self._ensure_tray_visible()
        except Exception:
            pass

    def _quit_app(self):
        try:
            if self._tray is not None:
                self._tray.stop()
        except Exception:
            pass
        self._tray = None
        self.destroy()



def write_diag():
    """--diag: 把运行时关键信息写到 %APPDATA%\\SrunWlan\\diag.txt (打包后无控制台, 排错用)。"""
    import appdir
    lines = [
        "version     = %s" % config.VERSION,
        "frozen      = %s" % core.FROZEN,
        "sys.executable = %s" % sys.executable,
        "APP_EXE     = %s" % core.APP_EXE,
        "HERE        = %s" % core.HERE,
        "config      = %s" % appdir.CONFIG_PATH,
        "log         = %s" % core.W.LOG,
        "daemon_cmd  = %s" % core.daemon_command(),
        "autostart_cmd = %s" % core.autostart_command(),
        "port_busy   = %s" % core.port_busy(),
        "daemon_pid  = %s" % core.daemon_pid(),
        "autostart   = %s" % (core.autostart_enabled(),),
    ]
    path = os.path.join(appdir.ensure(), "diag.txt")
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines) + "\n")
    return path


def main():
    if "--daemon" in sys.argv:
        import srun_watch
        srun_watch.main()
        return
    if "--diag" in sys.argv:
        write_diag()
        return
    try:
        import tray as tray_mod
        if not tray_mod.claim_gui_instance():
            return
    except Exception:
        pass
    enable_dpi()
    App().mainloop()


if __name__ == "__main__":
    main()

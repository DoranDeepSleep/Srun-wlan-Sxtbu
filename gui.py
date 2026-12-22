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
    try:
        v = float(n) / (1024 ** 3)
    except (TypeError, ValueError):
        return "-"
    if v >= 1024:
        return "%.2f TB" % (v / 1024)
    return "%.2f GB" % v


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

        self._build_style()
        self.setup_frame = tk.Frame(self, bg=C_BG)
        self.main_frame = tk.Frame(self, bg=C_BG)
        self._build_setup()
        self._build_main()

        if config.has_credentials(self.cfg):
            self._enter_main()
        else:
            self._show_setup(first_time=True)

        self.after(150, self._drain)
        self.after(600, self._tick)
        self.after(400, self._poll_status)
        self.after(120, lambda: round_window(self))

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
        except OSError as e:
            self._toast("保存失败: %s" % e, "err")
            return
        L.apply_config(self.cfg)
        self._enter_main()
        self._poll_status(force=True)
        if core.port_busy():
            # 守护虽然会自己重读配置, 但它可能正睡在 30 分钟的错误冷却里,
            # 所以这里直接把它重启一遍, 新密码马上生效
            self._toast("配置已保存, 正在重启自动连接 ...", "ok")
            self._run(self._restart_daemon_for_config, "cfgsaved")

    def _restart_daemon_for_config(self):
        """让正在跑的守护换上新配置: 停掉再起。"""
        ok, msg = core.stop_daemon()
        if not ok:
            return False, "重启自动连接失败: %s" % msg
        ok, msg = core.start_daemon()
        if not ok:
            return False, "自动连接重启失败: %s" % msg
        return True, "自动连接已用新配置重启"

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
        RoundButton(bar, text="刷新", command=lambda: self._poll_status(force=True),
                    kind="secondary", font=(FONT, 10)).grid(
            row=0, column=2, sticky="ew", padx=(8, 0))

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
    def _set_state(self, text, color, ip="", detail=" "):
        self.lbl_state.configure(text=text, fg=color)
        self.lbl_dot.configure(fg=color)
        self.lbl_ip.configure(text=ip)
        self.lbl_detail.configure(text=detail)

    def _poll_status(self, force=False):
        if not config.has_credentials(self.cfg):
            return
        if self.busy and not force:
            self.after(1500, self._poll_status)
            return
        self._run(self._work_status, "status")
        self.after(4000, self._poll_status)

    def _work_status(self):
        op = L.new_opener()
        ip, acid, err = L.get_portal_ip(op)
        if err:
            return ("offline", None, None, err)
        st = L.query_status(op, ip)
        if L.is_ok(st):
            return ("online", st, ip, None)
        return ("offline", None, ip, None)

    def _on_status(self, res):
        kind, st, ip, err = res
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
            self._set_state("在线", C_OK, ip or st.get("online_ip") or "", det)
        elif kind == "offline":
            if err:
                self._set_state("门户不可达", C_ERR, "", err[:60])
            else:
                self._set_state("未连接", C_MUTED, ip or "", "点「立即连接」开始认证")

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
        elif tag == "cfgsaved":
            ok, msg = payload
            self._toast(("✓ " if ok else "✗ ") + msg, "ok" if ok else "err")
            self._dpid_ts = 0.0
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
        self.after(1000, self._tick)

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
    enable_dpi()
    App().mainloop()


if __name__ == "__main__":
    main()

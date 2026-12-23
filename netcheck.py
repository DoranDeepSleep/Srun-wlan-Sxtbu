#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""外网可达性检查 —— 和门户「已认证」分开。

校园网常出现: rad_user_info 显示已在线, 但 DNS/出口其实不通, 或被强制门户劫持。
本模块不看门户, 直接对公网探测点发短超时 HTTP 请求。

探测顺序(任一成功即判定可上网):
  1. http://www.hao123.com/
     期望最终仍在 hao123.com, 且返回网页
  2. http://connect.rom.miui.com/generate_204
     期望 HTTP 204
  3. http://www.msftconnecttest.com/connecttest.txt
     期望正文恰好是 Microsoft Connect Test(Windows 自带连通性检测同款)
  4. http://connectivitycheck.gstatic.com/generate_204
     期望 HTTP 204 且几乎无正文
  5. http://captive.apple.com/hotspot-detect.html
     期望正文含 Success

失败模式:
  · 超时 / 连接被拒 / DNS 失败 -> 外网不通(或当前网络隔离)
  · 被重定向到校园网登录页(最终 URL 含门户地址或 srun_portal) -> 未真正出网
  · 探测点本身挂了 -> 三个都失败才判不通; 误判为「不通」时守护不会因此重新登录
    (已认证时只继续观察, 不会拿「外网不通」当「未认证」)

零第三方依赖: urllib。
"""
import http.client
import socket
import urllib.error
import urllib.parse
import urllib.request

# 短超时: 守护每轮都可能跑一次, 别卡太久
TIMEOUT = 3.0

# (url, kind)  kind: text / status204 / contains
_PROBES = (
    ("http://www.hao123.com/", "hao123"),
    ("http://connect.rom.miui.com/generate_204", "miui"),
    ("http://www.msftconnecttest.com/connecttest.txt", "msft"),
    ("http://connectivitycheck.gstatic.com/generate_204", "g204"),
    ("http://captive.apple.com/hotspot-detect.html", "apple"),
)

# 最终落到这些域名/路径上, 多半是被强制门户抓走了
_CAPTIVE_HINTS = (
    "srun_portal",
    "10.10.10.10",
    "/cgi-bin/srun",
    "user_login",
    "captive",
)


def _looks_captive(url, body=""):
    u = (url or "").lower()
    b = (body or "")[:500].lower()
    for h in _CAPTIVE_HINTS:
        if h in u:
            # captive.apple.com 自己的路径含 captive, 排除
            if h == "captive" and "captive.apple.com" in u:
                continue
            return True
    if "srun" in b and "login" in b:
        return True
    return False


def _open(url):
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; SrunWlan netcheck)",
            "Accept": "*/*",
            "Connection": "close",
        },
        method="GET",
    )
    # 不用门户的 opener/cookie, 避免沾上认证会话干扰判断
    return urllib.request.urlopen(req, timeout=TIMEOUT)


def _check_one(url, kind):
    try:
        with _open(url) as r:
            status = getattr(r, "status", None) or r.getcode()
            final = r.geturl()
            raw = r.read(2048 if kind == "hao123" else 256)
            try:
                body = raw.decode("utf-8", "ignore")
            except Exception:
                body = ""
    except urllib.error.HTTPError as e:
        # generate_204 在个别环境会以 HTTPError 形式带 204; 也有的返回 302 到登录页
        status = e.code
        final = e.geturl() if hasattr(e, "geturl") else url
        try:
            body = e.read(256).decode("utf-8", "ignore")
        except Exception:
            body = ""
        if _looks_captive(final, body):
            return False, "被重定向到登录页"
        if kind == "g204" and status == 204:
            return True, "connectivitycheck.gstatic.com"
        return False, "HTTP %s" % status
    except (urllib.error.URLError, socket.timeout, TimeoutError,
            ConnectionError, OSError, http.client.HTTPException) as e:
        return False, "%s: %s" % (type(e).__name__, e)

    if _looks_captive(final, body):
        return False, "被重定向到登录页"

    if kind == "msft":
        if "Microsoft Connect Test" in body:
            return True, "www.msftconnecttest.com"
        return False, "正文不匹配"
    if kind in ("g204", "miui"):
        name = "connect.rom.miui.com" if kind == "miui" else "connectivitycheck.gstatic.com"
        if status == 204:
            return True, name
        # 少数代理把 204 改成 200 空正文, 也勉强算通
        if status == 200 and not body.strip():
            return True, name
        return False, "HTTP %s" % status
    if kind == "hao123":
        host = ""
        try:
            host = urllib.parse.urlparse(final).hostname or ""
        except Exception:
            host = ""
        if status == 200 and host.endswith("hao123.com") and "<html" in body.lower():
            return True, "hao123"
        return False, "hao123 响应不匹配"
    if kind == "apple":
        if "Success" in body:
            return True, "captive.apple"
        return False, "正文无 Success"
    return False, "unknown kind"


def check_internet(timeout=None):
    """返回 (ok: bool, detail: str)。

    ok=True  表示至少有一个公网探测点按预期响应。
    detail   成功时是探测点名; 失败时是简短原因(可给界面/日志看)。
    """
    global TIMEOUT
    old = TIMEOUT
    if timeout is not None:
        TIMEOUT = float(timeout)
    errors = []
    try:
        for url, kind in _PROBES:
            ok, detail = _check_one(url, kind)
            if ok:
                return True, detail
            errors.append("%s:%s" % (kind, detail))
        return False, "; ".join(errors) if errors else "全部探测失败"
    finally:
        TIMEOUT = old


def portal_reachable(get_portal_ip_fn, opener):
    """薄包装: 调 srun_login.get_portal_ip, 看门户能不能打开。

    给守护在「等 WiFi」期间做短间隔探测用。返回 True=门户已可达。
    """
    try:
        ip, acid, err = get_portal_ip_fn(opener)
    except Exception:
        return False
    return err is None

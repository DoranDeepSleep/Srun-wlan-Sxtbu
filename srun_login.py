#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
深澜(SRun)校园网自动登录  —— 已按 10.10.10.10 门户实际 JS 校准
主题: themes/pro  认证类型: Portal 账号认证

实际算法 (来自 Portal.js + all.min.js 逆向):
  token  = GET /cgi-bin/get_challenge?username=&ip=            -> {"challenge": "..."}
  hmd5   = HMAC-MD5(key=token, msg=明文密码)  的小写 hex      <- js-md5 的 md5(msg, key) 就是 HMAC
  info   = '{SRBX1}' + 自定义字母表base64( xencode(JSON, token) )
           JSON = {"username","password","ip","acid","enc_ver":"srun_bx1"}
           自定义字母表 = LVoJPiCN2R8G90yg+hmFHuacZ1OWMnrsSTXkYpUq/3dlbfKwv6xztjI7DeBE45QA
  chksum = SHA1( token+user + token+hmd5 + token+acid + token+ip
                 + token+n + token+type + token+info )  的小写 hex  (无 {MD5} 前缀!)
  认证   = GET /cgi-bin/srun_portal?action=login&...&password={MD5}<hmd5>&info=&chksum=&...
  成功   = 返回 JSON 里 error == 'ok'  (或 code == 0)

用法:
  python srun_login.py            登录
  python srun_login.py --check    只查询是否在线
  python srun_login.py --debug    打印全部计算值与原始响应
  python srun_login.py --test     用假账号自检加密链路(不碰你的真实账号)

账号密码不在本文件里: 打开界面 (SrunWlan.exe / gui.py) 填写, 或编辑
%APPDATA%\\SrunWlan\\config.json 。
"""
import base64
import hashlib
import hmac
import http.cookiejar
import json
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

import config

# Windows 控制台中文不乱码
try:
    sys.stdout.reconfigure(encoding="utf-8")
except Exception:
    pass


# ==================== 配置区 ====================
# 账号 / 密码 / 门户地址 / ac_id 都存在 %APPDATA%\SrunWlan\config.json
# 第一次运行时由图形界面(或控制台菜单)引导填写; 代码里不再硬编码任何凭据。
_CFG = config.load()

PORTAL_HOST = str(_CFG["portal_host"] or "10.10.10.10")   # 认证服务器
AC_ID       = str(_CFG["ac_id"] or "4")                   # ac_id
USERNAME    = str(_CFG["username"] or "")                 # 账号
DOMAIN      = ""                                          # 账号后缀(域名)，一般留空
PASSWORD    = str(_CFG["password"] or "")                 # 密码(存在 config.json 里)
THEME       = "pro"
OS_NAME     = "Windows 10"      # 上报的设备(os)
PLATFORM    = "Windows"         # 上报的平台(name)
# ===============================================

BASE       = f"http://{PORTAL_HOST}"
LOGIN_PAGE = f"{BASE}/srun_portal_pc?ac_id={AC_ID}&theme={THEME}"
API_CHALLENGE = f"{BASE}/cgi-bin/get_challenge"
API_AUTH      = f"{BASE}/cgi-bin/srun_portal"
API_INFO      = f"{BASE}/cgi-bin/rad_user_info"

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")

STD_ALPHABET    = "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/"
SRUN_ALPHABET   = "LVoJPiCN2R8G90yg+hmFHuacZ1OWMnrsSTXkYpUq/3dlbfKwv6xztjI7DeBE45QA"
assert len(SRUN_ALPHABET) == 64, "SRUN base64 字母表长度必须为 64"

ARGS = sys.argv[1:]
DEBUG = "--debug" in ARGS


def apply_config(cfg):
    """界面里改完账号密码后重新套用, 不用重启进程。"""
    global _CFG, PORTAL_HOST, AC_ID, USERNAME, PASSWORD
    global BASE, LOGIN_PAGE, API_CHALLENGE, API_AUTH, API_INFO
    _CFG = dict(cfg)
    PORTAL_HOST = str(cfg.get("portal_host") or "10.10.10.10")
    AC_ID = str(cfg.get("ac_id") or "4")
    USERNAME = str(cfg.get("username") or "")
    PASSWORD = str(cfg.get("password") or "")
    BASE = "http://%s" % PORTAL_HOST
    LOGIN_PAGE = "%s/srun_portal_pc?ac_id=%s&theme=%s" % (BASE, AC_ID, THEME)
    API_CHALLENGE = BASE + "/cgi-bin/get_challenge"
    API_AUTH = BASE + "/cgi-bin/srun_portal"
    API_INFO = BASE + "/cgi-bin/rad_user_info"


# ---------------- xencode (Portal.js 里 encode() 的移植) ----------------
def _s(a, b):
    v = []
    for i in range(0, len(a), 4):
        v.append((ord(a[i]) if len(a) > i else 0)
                 | (ord(a[i + 1]) if len(a) > i + 1 else 0) << 8
                 | (ord(a[i + 2]) if len(a) > i + 2 else 0) << 16
                 | (ord(a[i + 3]) if len(a) > i + 3 else 0) << 24)
    if b:
        v.append(len(a))
    return v


def _l(a, b):
    d = len(a)
    c = (d - 1) << 2
    if b:
        m = a[d - 1]
        if m < c - 3 or m > c:
            return None
        c = m
    for i in range(d):
        a[i] = chr(a[i] & 0xFF) + chr(a[i] >> 8 & 0xFF) + \
               chr(a[i] >> 16 & 0xFF) + chr(a[i] >> 24 & 0xFF)
    return "".join(a)[:c] if b else "".join(a)


def xencode(s, key):
    if s == "":
        return ""
    v = _s(s, True)
    k = _s(key, False)
    if len(k) < 4:
        k = k + [0] * (4 - len(k))
    n = len(v) - 1
    z = v[n]
    y = v[0]
    c = 0x86014019 | 0x183639A0
    q = int(6 + 52 / (n + 1))
    d = 0
    while q > 0:
        d = (d + c) & (0x8CE0D9BF | 0x731F2640)
        e = (d >> 2) & 3
        p = 0
        while p < n:
            y = v[p + 1]
            m = (z >> 5) ^ (y << 2)
            m = m + (((y >> 3) ^ (z << 4)) ^ (d ^ y))
            m = m + (k[(p & 3) ^ e] ^ z)
            z = v[p] = (v[p] + m) & (0xEFB8D130 | 0x10472ECF)
            p += 1
        y = v[0]
        m = (z >> 5) ^ (y << 2)
        m = m + (((y >> 3) ^ (z << 4)) ^ (d ^ y))
        m = m + (k[(p & 3) ^ e] ^ z)
        z = v[n] = (v[n] + m) & (0xBB390742 | 0x44C6F8BD)
        q -= 1
    return _l(v, False)


def srun_b64(text):
    """按深澜自定义字母表做 base64 (字符按 latin-1 当字节)"""
    raw = base64.b64encode(text.encode("latin-1"))
    return raw.decode().translate(str.maketrans(STD_ALPHABET, SRUN_ALPHABET))


# ---------------- 三个关键字段 ----------------
def make_hmd5(password, token):
    """js-md5 的 md5(msg, key) == HMAC-MD5(key, msg)，返回小写 hex"""
    return hmac.new(token.encode(), password.encode(), hashlib.md5).hexdigest()


def make_info(username, password, ip, acid, token):
    data = collections_ordered(username, password, ip, acid)
    return "{SRBX1}" + srun_b64(xencode(data, token))


def collections_ordered(username, password, ip, acid):
    # 保持和前端 JSON.stringify 相同的字段顺序
    return ('{"username":"%s","password":"%s","ip":"%s","acid":"%s",'
            '"enc_ver":"srun_bx1"}' % (username, password, ip, acid))


def make_chksum(token, username, hmd5, acid, ip, n, typ, info):
    s = token + username
    s += token + hmd5
    s += token + str(acid)
    s += token + str(ip)
    s += token + str(n)
    s += token + str(typ)
    s += token + info
    return hashlib.sha1(s.encode()).hexdigest()


# ---------------- HTTP ----------------
def new_opener():
    return urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))


def fetch(op, url, params=None, timeout=10):
    if params:
        url = url + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Referer": LOGIN_PAGE})
    r = op.open(req, timeout=timeout)
    return r.read().decode("utf-8", "ignore"), r.geturl()


def parse_jsonp(text):
    t = text.strip()
    m = re.match(r"^[^({]*\((.*)\)\s*;?\s*$", t, re.S)
    if m:
        t = m.group(1)
    return json.loads(t)


def cb():
    return "jsonp_%d" % int(time.time() * 1000)


# ---------------- 业务 ----------------
def get_portal_ip(op):
    """从登录页 CONFIG 里读当前 IP / acid"""
    try:
        html, _ = fetch(op, LOGIN_PAGE)
    except Exception as e:
        return None, None, f"打不开登录页: {e}"
    ip = re.search(r'ip\s*:\s*"([\d.]+)"', html) or re.search(r'ip\s*:\s*"([0-9a-fA-F:]+)"', html)
    acid = re.search(r'acid\s*:\s*"?(\d+)"?', html)
    return (ip.group(1) if ip else None), (acid.group(1) if acid else AC_ID), None


def get_challenge(op, username, ip):
    body, _ = fetch(op, API_CHALLENGE, {
        "callback": cb(), "username": username, "ip": ip, "double_stack": 0,
    })
    if DEBUG:
        print("      [debug] get_challenge 返回:", body[:300])
    data = parse_jsonp(body)
    return data.get("challenge") or data.get("token")


def query_status(op, ip):
    body, _ = fetch(op, API_INFO, {"callback": cb(), "ip": ip})
    if DEBUG:
        print("      [debug] rad_user_info 返回:", body[:300])
    try:
        return parse_jsonp(body)
    except Exception:
        return {}


def do_login(op, username, password, ip, acid):
    n, typ = 200, 1
    token = get_challenge(op, username, ip)
    if not token:
        raise RuntimeError("拿不到 challenge/token，接口可能变了")

    hmd5 = make_hmd5(password, token)
    info = make_info(username, password, ip, acid, token)
    chksum = make_chksum(token, username, hmd5, acid, ip, n, typ, info)

    params = {
        "callback": cb(),
        "action": "login",
        "username": username,
        "password": "{MD5}" + hmd5,
        "ac_id": acid,
        "ip": ip,
        "chksum": chksum,
        "info": info,
        "n": n,
        "type": typ,
        "os": OS_NAME,
        "name": PLATFORM,
        "double_stack": 0,
        "captchaId": "",
        "captchaVal": "",
        "ap_id": "",
        "ap_ip": "",
        "mac": "",
    }
    if DEBUG:
        print("      [debug] token  =", token)
        print("      [debug] hmd5   =", hmd5)
        print("      [debug] info   =", info)
        print("      [debug] chksum =", chksum)

    body, _ = fetch(op, API_AUTH, params)
    if DEBUG:
        print("      [debug] srun_portal 返回:", body[:500])
    return parse_jsonp(body)


def already_online(res):
    """当前 IP 已在线上时服务端会提前返回 ok + 这个 suc_msg，并不会校验密码"""
    return isinstance(res, dict) and res.get("suc_msg") == "ip_already_online_error"


def do_logout(op, username, ip, acid):
    """门户「注销」按钮走的就是这个：action=logout，只要 username/ip/ac_id"""
    body, _ = fetch(op, API_AUTH, {
        "callback": cb(),
        "action": "logout",
        "username": username,
        "ip": ip,
        "ac_id": acid,
    })
    if DEBUG:
        print("      [debug] logout 返回:", body[:400])
    try:
        return parse_jsonp(body)
    except Exception:
        return {"raw": body}


def is_ok(res):
    if not isinstance(res, dict) or already_online(res):
        return False
    if res.get("error") == "ok":
        return True
    if res.get("code") == 0 and "error" not in res:
        return True
    return False


def main():
    note = config.take_startup_notice()
    if note:
        print(("⚠ " if config.plaintext_state() == config.PLAINTEXT_FAILED else "✓ ") + note)
    if not config.has_credentials() and "--test" not in ARGS:
        sys.exit("还没有配置账号密码。\n"
                 "  请双击 gui.py(或 exe) 在界面里填写, 或手动创建:\n"
                 "  %s" % config.appdir.CONFIG_PATH)
    op = new_opener()

    print(f"[0/3] 读取门户配置 ({LOGIN_PAGE}) ...")
    ip, acid, err = get_portal_ip(op)
    if err:
        sys.exit("  " + err)
    print(f"      当前 IP = {ip or '(未取到)'}   ac_id = {acid}")

    if "--logout" in ARGS:
        username = USERNAME + DOMAIN
        print(f"[注销] 账号 {username} (ip={ip}) ...")
        res = do_logout(op, username, ip, acid)
        print("      返回:", json.dumps(res, ensure_ascii=False)[:400])
        print("      ✅ 已注销" if is_ok(res) else "      ❌ 注销失败")
        return

    if "--check" in ARGS:
        st = query_status(op, ip)
        print("      在线状态:", "在线 ✅" if is_ok(st) else "未在线 ❌")
        if is_ok(st):
            for k in ("user_name", "online_ip", "sum_bytes", "sum_seconds", "balance"):
                if k in st:
                    print(f"        {k} = {st[k]}")
        return

    if "--test" in ARGS:
        print("\n[自检] 用不存在账号 99999999999 测试加密链路(不影响你的真实账号)...")
        fake = "99999999999"
        try:
            res = do_login(op, fake, "not_a_real_pwd", ip, acid)
        except Exception as e:
            sys.exit(f"  自检请求失败: {e}")
        print("  服务器返回:", json.dumps(res, ensure_ascii=False)[:400])
        if already_online(res):
            print("  ⚠ 当前 IP 已在线，服务端提前返回，并没有校验账号密码。")
            print("    想真正验证加密链路: 先在门户点【注销】，再跑一次 --test。")
            return
        e = (str(res.get("error", "")) + " " + str(res.get("error_msg", ""))).lower()
        if "chksum" in e or "info" in e or "enc" in e:
            print("  ❌ 加密链路可能不对(报的是 chksum/info 类错误)")
        elif is_ok(res):
            print("  ⚠ 用假账号居然登录成功？请确认这个账号是否真的不存在")
        else:
            print("  ✅ 加密链路通过(报的是账号/密码类错误，而不是校验错)")
        return

    if not str(PASSWORD or ""):
        sys.exit("密码是空的。请打开界面 (SrunWlan.exe / gui.py) 填写, 或编辑 %s"
                 % config.appdir.CONFIG_PATH)

    username = USERNAME + DOMAIN
    st = query_status(op, ip)
    if is_ok(st):
        print("      已在线，无需登录。")
        return

    print(f"[1/3] 登录账号 {username} ...")
    try:
        res = do_login(op, username, PASSWORD, ip, acid)
    except Exception as e:
        sys.exit(f"  登录请求失败: {e}")

    print("[2/3] 服务器返回:", json.dumps(res, ensure_ascii=False)[:400])

    if already_online(res):
        print("[3/3] ℹ 该 IP 已经在线（suc_msg=ip_already_online_error），无需重复登录。")
        return

    if is_ok(res):
        print("[3/3] ✅ 登录成功")
        for k in ("suc_msg", "planname", "online_ip", "add_bytes"):
            if k in res:
                print(f"        {k} = {res[k]}")
    else:
        print("[3/3] ❌ 登录失败")
        for k in ("error", "error_msg", "ecode", "suc_msg"):
            if k in res:
                print(f"        {k} = {res[k]}")
        sys.exit(1)


if __name__ == "__main__":
    main()

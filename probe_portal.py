# -*- coding: utf-8 -*-
"""探测校园网认证页面：确认能否访问、是否有 token/ip、是否新版深澜接口。"""
import http.cookiejar
import re
import socket
import urllib.error
import urllib.request

socket.setdefaulttimeout(6)

URL = "http://10.10.10.10/srun_portal_pc?ac_id=4&theme=pro"
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/124.0 Safari/537.36"

cj = http.cookiejar.CookieJar()
op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))

try:
    req = urllib.request.Request(URL, headers={"User-Agent": UA})
    r = op.open(req)
    html = r.read().decode("utf-8", "ignore")
    print("OK  status:", r.status)
    print("OK  final :", r.geturl())
    print("OK  length:", len(html))
    for name, rx in [
        ("var ip", r"""var\s+ip\s*=\s*['"]([\d.]+)['"]"""),
        ("var token", r"""var\s+_?token\s*=\s*['"]([^'"]+)['"]"""),
        ("hidden token", r"""name\s*=\s*['"]token['"][^>]*?value\s*=\s*['"]([^'"]+)['"]"""),
        ("js file", r"""src\s*=\s*['"]([^'"]*\.js[^'"]*)['"]"""),
    ]:
        m = re.search(rx, html, re.I | re.S)
        print(f"    {name:14s}: {m.group(1) if m else None}")

    with open("probe_page.html", "w", encoding="utf-8") as f:
        f.write(html)
    print("saved probe_page.html")

    # 页面里出现的所有 url 端点，帮助识别接口版本
    eps = sorted(set(re.findall(r"""['"](/[a-zA-Z0-9_/\.]*srun[a-zA-Z0-9_/\.]*)['"]""", html)))
    print("endpoints:", eps[:20])
    print("---- 前 600 字符 ----")
    print(html[:600])
except urllib.error.HTTPError as e:
    print("HTTPError:", e.code, e.reason)
except urllib.error.URLError as e:
    print("URLError:", e.reason)
except Exception as e:
    print("ERROR:", type(e).__name__, e)

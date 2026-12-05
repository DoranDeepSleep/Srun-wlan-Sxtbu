# -*- coding: utf-8 -*-
"""自助服务(self.sxtbu.edu.cn:37921) 登录 —— 仅用于独立校验账号密码是否匹配。
不触碰校园网准入会话，因此不会造成断网。
用法: python self_login.py <验证码>
"""
import sys, json, ssl, base64, os, re, urllib.request, urllib.parse, http.cookiejar

BASE = "https://self.sxtbu.edu.cn:37921"

# 凭据不写死在代码里(本项目要公开), 统一从 %APPDATA%\SrunWlan\config.json 读
import config
_CFG = config.load()
USERNAME = _CFG.get("username", "")
PASSWORD = _CFG.get("password", "")


def read_tlv(b, i):
    tag = b[i]; i += 1
    ln = b[i]; i += 1
    if ln & 0x80:
        n = ln & 0x7F
        ln = int.from_bytes(b[i:i + n], "big")
        i += n
    return tag, b[i:i + ln], i + ln


def parse_rsa_pubkey(pem):
    body = "".join(l for l in pem.strip().splitlines() if not l.startswith("-----"))
    der = base64.b64decode(body)
    _, spki, _ = read_tlv(der, 0)          # SEQUENCE (SubjectPublicKeyInfo)
    _, _, i = read_tlv(spki, 0)            # SEQUENCE (AlgorithmIdentifier)
    _, bits, _ = read_tlv(spki, i)         # BIT STRING
    bits = bits[1:]                        # 去掉 unused-bits 字节
    _, pkcs1, _ = read_tlv(bits, 0)        # SEQUENCE (RSAPublicKey)
    _, n_b, i = read_tlv(pkcs1, 0)         # INTEGER n
    _, e_b, _ = read_tlv(pkcs1, i)         # INTEGER e
    return int.from_bytes(n_b, "big"), int.from_bytes(e_b, "big")


def rsa_encrypt(text, pem):
    """PKCS#1 v1.5 加密，与前端 jsencrypt 等价。"""
    n, e = parse_rsa_pubkey(pem)
    k = (n.bit_length() + 7) // 8
    msg = text.encode("utf-8")
    ps_len = k - 3 - len(msg)
    if ps_len < 8:
        raise ValueError("明文过长")
    ps = bytes(c or 1 for c in os.urandom(ps_len))
    ps = bytes((c if c != 0 else 1) for c in ps)
    em = b"\x00\x02" + ps + b"\x00" + msg
    c = pow(int.from_bytes(em, "big"), e, n)
    return base64.b64encode(c.to_bytes(k, "big")).decode()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def main():
    code = sys.argv[1] if len(sys.argv) > 1 else ""
    if not (os.path.isfile("self_state.json") and os.path.isfile("self_cookies.txt")):
        print("这个脚本是开发期用来单独校验账号密码的，需要先抓取登录页的 csrf 和 RSA 公钥。")
        print("那些临时文件已经清理掉了，所以现在跑不了 —— 想确认密码对不对，")
        print("直接用浏览器打开 https://self.sxtbu.edu.cn:37921 登录一次即可，不影响上网。")
        return
    state = json.load(open("self_state.json", encoding="utf-8"))

    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    cj = http.cookiejar.MozillaCookieJar("self_cookies.txt")
    cj.load(ignore_discard=True, ignore_expires=True)
    op = urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(cj),
        urllib.request.HTTPSHandler(context=ctx),
        NoRedirect,
    )
    op.addheaders = [
        ("User-Agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"),
        ("Referer", BASE + "/"),
        ("Accept", "text/html,application/xhtml+xml"),
    ]

    enc = rsa_encrypt(PASSWORD, state["pub"])
    form = {
        "_csrf-8800": state["csrf"],
        "LoginForm[username]": USERNAME,
        "LoginForm[password]": enc,
        "LoginForm[smsCode]": "",
        "LoginForm[verifyCode]": code,
    }
    data = urllib.parse.urlencode(form).encode()
    req = urllib.request.Request(BASE + "/", data=data, method="POST")
    try:
        resp = op.open(req, timeout=15)
        status, headers, body = resp.status, resp.headers, resp.read()
    except urllib.error.HTTPError as he:
        status, headers, body = he.code, he.headers, he.read()

    print("HTTP", status)
    loc = headers.get("Location")
    if loc:
        print("Location:", loc)
    html = body.decode("utf-8", "replace")
    errs = re.findall(r'help-block[^>]*>([^<]{1,80})<', html)
    errs = [e.strip() for e in errs if e.strip()]
    if errs:
        print("表单错误:", errs[:5])
    m = re.search(r'class="alert[^"]*"[^>]*>\s*([^<]{1,120})', html)
    if m:
        print("提示:", m.group(1).strip())
    print("body 长度", len(html))
    open("self_login_result.html", "w", encoding="utf-8").write(html)

    if loc:
        # 登录似乎成功：保存会话并打开目标页确认
        cj.save(ignore_discard=True, ignore_expires=True)
        try:
            r2 = op.open(loc, timeout=15)
            h2 = r2.read().decode("utf-8", "replace")
            print("\n打开", loc, "->", r2.status, len(h2))
            open("self_home.html", "w", encoding="utf-8").write(h2)
            txt = re.sub(r"<script.*?</script>|<style.*?</style>", " ", h2, flags=re.S)
            txt = re.sub(r"<[^>]+>", " ", txt)
            txt = re.sub(r"\s+", " ", txt).strip()
            print("页面文本:", txt[:500])
        except urllib.error.HTTPError as he2:
            print("打开", loc, "失败", he2.code)


if __name__ == "__main__":
    main()

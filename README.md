# 校园网自动登录（深澜 SRun 门户）

当前版本 **1.2.0**（改动见 [CHANGELOG.md](CHANGELOG.md)，协议 [MIT](LICENSE)）。

这是一个 Windows 小工具：连上校内 WiFi 或网线后，自动登录校园网；掉线了会自动重新登录。平时在后台运行，右下角托盘有一个 WiFi 小图标。

## 快速上手

1. **打开程序**：双击桌面上的 **「校园网自动连接」**。
2. **第一次使用**：窗口里会直接出现填写账号密码的页面，输入学号和密码，点「保存并开始」。以后不用再填。
3. **看状态**：窗口上方显示当前网络状态。看到绿色的 **「已认证 · 可上网」** 就说明已经连上了。
4. **以后不用管**：打开「自动连接」后，程序每隔一段时间检查一次（默认 30 秒），掉线会自动重连。打开「开机自启」后，每次登录 Windows 都会在后台自动运行。

### 窗口上的按钮

| 按钮 | 作用 |
|---|---|
| 立即连接 | 马上登录一次校园网 |
| 断开连接 | 注销校园网登录。如果自动连接开着，会先把它停掉，再注销 |
| 刷新 | 马上重新检查一次网络状态 |
| 「自动连接」那一行的「停止 / 开启」 | 停止或开启后台自动重连 |
| 「开机自启」那一行的「关闭 / 开启」 | 关闭或开启开机自启 |
| 设置 | 修改账号、密码、门户地址、检查间隔 |
| 导出诊断包 | 把日志和配置打包成 zip，方便排查。学号会打码，不含密码 |

### 关闭窗口和托盘图标

- 点窗口右上角的 **×**：窗口藏起来，后台自动连接继续运行。点托盘图标可以再打开窗口。
- 托盘图标 **右键 →「退出」**：隐藏托盘图标，并关掉主界面。后台自动连接仍然继续运行。再打开主界面时，托盘图标会重新出现。
- 想真正停止自动连接：在主界面「自动连接」那一行点「停止」。

### 状态含义

| 显示 | 含义 |
|---|---|
| 已认证 · 可上网 | 已经登录，并且可以上网 |
| 已认证 · 无法上网 | 已经登录，但外网不通。不会因此重新登录 |
| 未连接 | 门户能访问，但还没登录 |
| 门户不可达 | 多半没连上校园网。连上后会自动继续 |

门户不可达时，会弹出「请检查WLAN或网线连接」，点「知道了」关闭。掉线或恢复上网时，会弹一次系统通知。

### 托盘图标的颜色

| 颜色 | 含义 |
|---|---|
| 绿色 | 已认证，可以上网 |
| 蓝色 | 正在做第一次检查 |
| 橙色 | 发现未登录，正在重新登录 |
| 红色 | 未连接、门户不可达，或已认证但外网不通 |
| 灰色 | 自动连接已停止 |

鼠标停在图标上，会显示具体状态。

## 隐私说明

程序只为登录校园网和检查能否上网而联网，不做统计上报，也不会把本机配置或日志上传到任何地方。

| 用途 | 地址 | 发送的信息 |
|---|---|---|
| 读取本机 IP、确认门户可达 | `http://10.10.10.10/srun_portal_pc`（可在设置里改） | 普通网页请求，不带账号密码 |
| 获取登录用的 challenge | `http://10.10.10.10/cgi-bin/get_challenge` | 校园网账号、本机 IP |
| 查询是否已登录 | `http://10.10.10.10/cgi-bin/rad_user_info` | 本机 IP |
| 登录校园网 | `http://10.10.10.10/cgi-bin/srun_portal`（`action=login`） | 校园网账号、本机 IP、ac_id。密码不以明文发送 |
| 断开连接 | `http://10.10.10.10/cgi-bin/srun_portal`（`action=logout`） | 校园网账号、本机 IP、ac_id，不含密码 |
| 检查能否上网 | 依次尝试 `http://www.hao123.com/` 等检测地址，任意一个成功就停止 | 普通网页请求，不含账号密码 |
| 域名解析 | Windows 系统配置的 DNS | 查询外网检测地址的域名 |

- 门户请求走 HTTP，这是学校门户本身的方式。
- 账号密码保存在本机 `%APPDATA%\SrunWlan\config.json`，密码用 Windows DPAPI 加密。
- 日志和统计也只保存在本机。不要把 `config.json` 或诊断包随便发给别人。

---

# 技术说明

以下内容面向需要运行源码、排错或修改代码的人。

## 文件

| 文件 | 作用 |
|---|---|
| `gui.py` | 图形界面 |
| `srun_watch.py` | 后台守护：定时检查，掉线后重新登录 |
| `srun_login.py` | 单次登录、查询状态、自检 |
| `start_srun.py` | 控制台菜单版，排错时用 |
| `tray.py` / `notify.py` | 托盘图标和系统通知 |
| `netcheck.py` | 检查能否上网 |
| `stats.py` | 在线时长和断线统计 |
| `config.py` / `appdir.py` / `core.py` | 配置、数据目录、守护进程和开机自启 |
| `安装自启.ps1` | 写入当前用户的开机自启，不需要管理员 |
| `icon.ico` | 程序图标 |

## 配置与日志

```
%APPDATA%\SrunWlan\config.json     账号、密码、门户地址、检查间隔
%APPDATA%\SrunWlan\srun_watch.log  守护进程日志
%APPDATA%\SrunWlan\stats.json      在线时长和断线统计
```

这些文件在用户目录里，不在程序文件夹里。把程序文件夹拷给别人时，不会带上你的密码。

## 从源码运行

```powershell
pythonw gui.py
```

需要看后台日志时：

```powershell
python srun_watch.py
Get-Content "$env:APPDATA\SrunWlan\srun_watch.log" -Tail 20 -Wait
```

## 打包

```powershell
python -m PyInstaller --noconfirm --clean --windowed --onedir --name SrunWlan `
  --icon "$PWD\icon.ico" `
  --hidden-import srun_watch --hidden-import srun_login `
  --hidden-import config --hidden-import core --hidden-import appdir `
  --hidden-import netcheck --hidden-import stats --hidden-import notify --hidden-import tray `
  --distpath "$PWD\dist" --workpath "$PWD\build" --specpath "$PWD\build" gui.py
```

`--icon` 要用绝对路径。打好的程序在 `dist\SrunWlan\SrunWlan.exe`，对方不需要安装 Python。

## 常用命令

```powershell
python srun_login.py --check    # 只查是否在线
python srun_login.py --logout   # 主动注销
python srun_login.py --test     # 用假账号检查加密，不动你的账号
python srun_login.py --debug    # 打印登录过程和原始响应
```

## 排错

| 现象 | 原因 |
|---|---|
| 提示还没有配置账号密码 | 还没在界面里填写，或配置里没有账号密码 |
| 门户不可达 | 没连校园网，或门户地址变了 |
| `password_error` | 密码错 |
| `chksum_error` / `info_error` | 门户的加密方式变了 |
| `vcode_error` / `account_locked` | 需要验证码，或账号被锁定。先用浏览器登录一次 |
| `ip_already_online_error` | 这个 IP 已经在线，不是错误 |

## 登录算法

本机门户使用 `{SRBX1}` 和自定义字母表，不是常见教程里的 `{SRun3}`。

```
token  = GET /cgi-bin/get_challenge
hmd5   = HMAC-MD5(key=token, msg=明文密码)
info   = "{SRBX1}" + 自定义字母表 base64(xencode(JSON, token))
chksum = SHA1(token 与 user、hmd5、acid、ip、n、type、info 的拼接)
```

## 使用提醒

- 只使用自己的账号。
- 检查间隔不要调得太短，默认 30 秒即可。
- 如果学校不允许脚本认证，请先确认规定。

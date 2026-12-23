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
| 断开连接 | 注销校园网登录。如果自动连接开着，它稍后可能又会自动连上 |
| 刷新 | 马上重新检查一次网络状态（按钮会转一会儿圈） |
| 停止 / 开启（自动连接那一行） | 停止或开启后台自动重连 |
| 关闭 / 开启（开机自启那一行） | 关闭或开启开机后自动在后台运行 |
| 设置 | 修改账号、密码、门户地址、检查间隔 |
| 导出诊断包 | 把日志和配置打包成 zip，方便发给别人帮忙排查（学号会打码，不含密码） |

### 关闭窗口和托盘图标

- 点窗口右上角的 **×**：窗口藏起来，后台自动连接**继续运行**。点托盘图标可以再打开窗口。
- 托盘图标 **右键 →「退出」**：隐藏托盘图标，并关掉主界面。后台自动连接**仍然继续运行**，不会因此停止。想再看主界面，双击桌面快捷方式即可。
- 想真正停止自动连接：在主界面「自动连接」那一行点「停止」。

### 状态含义

| 显示 | 含义 |
|---|---|
| 已认证 · 可上网 | 门户在线，且公网探测点可达 |
| 已认证 · 无法上网 | 门户在线，但外网探测失败（不会因此重新登录） |
| 未连接 | 门户可达但未认证 |
| 门户不可达 | 多半没连校园网 WiFi；连上后几秒内会自动继续 |

「门户不可达」时，主界面会弹出提醒「请检查WLAN或网线连接」，点「知道了」关闭。
掉线或恢复可上网时，会弹一次系统通知。

### 托盘图标的颜色

| 颜色 | 含义 |
|---|---|
| 绿色 | 正常：已认证，可以上网 |
| 蓝色 | 检测中：刚启动，还没得出第一次检查结果 |
| 橙色 | 重连中：发现未登录，正在重新登录 |
| 红色 | 异常：未连接、门户不可达，或已认证但外网不通 |
| 灰色 | 已停止：自动连接没有运行（这时托盘图标由主界面提供） |

鼠标停在图标上，会显示具体状态文字。

## 隐私说明

程序只为登录校园网和检查能否上网而联网，不做任何统计上报，也不会把本机的配置或日志上传到任何地方。

| 用途 | 地址 | 发送的信息 |
|---|---|---|
| 读取本机 IP、确认门户可达 | `http://10.10.10.10/srun_portal_pc`（门户地址可在设置里改） | 普通的网页请求，不带账号密码 |
| 获取登录用的 challenge | `http://10.10.10.10/cgi-bin/get_challenge` | 校园网账号、本机 IP |
| 查询是否已登录 | `http://10.10.10.10/cgi-bin/rad_user_info` | 本机 IP |
| 登录校园网 | `http://10.10.10.10/cgi-bin/srun_portal`（`action=login`） | 校园网账号、本机 IP、ac_id；密码不以明文发送，而是用 challenge 加密后的认证数据 |
| 断开连接（注销） | `http://10.10.10.10/cgi-bin/srun_portal`（`action=logout`） | 校园网账号、本机 IP、ac_id，不含密码 |
| 检查能否上网 | 按顺序尝试，任意一个成功就停止：`http://www.hao123.com/`、`http://connect.rom.miui.com/generate_204`、`http://www.msftconnecttest.com/connecttest.txt`、`http://connectivitycheck.gstatic.com/generate_204`、`http://captive.apple.com/hotspot-detect.html` | 普通的网页请求，不含账号密码 |
| 域名解析 | Windows 系统配置的 DNS | 查询上面外网检测地址的域名 |
| 单实例锁 | 本机 `127.0.0.1:47777` | 只在本机内部使用，不出网 |

说明：

- 门户请求走的是 HTTP（未加密），这是学校门户本身的方式。
- 请求会跟随 Windows 系统代理（如果开了代理软件）。
- 外网检测如果被重定向，可能会访问对方返回的跳转地址。
- 账号密码保存在本机 `%APPDATA%\SrunWlan\config.json`，密码用 Windows DPAPI 加密，一般只有保存它的那个 Windows 用户能解开。
- 日志 `%APPDATA%\SrunWlan\srun_watch.log` 和统计 `%APPDATA%\SrunWlan\stats.json` 都只保存在本机。
- 不要把 `config.json` 或导出的诊断包随便发给别人或上传到公开的地方。

---

# 技术说明

以下内容面向需要了解实现、排错或修改代码的人。

### 文件

| 文件 | 作用 |
|---|---|
| `dist\SrunWlan\SrunWlan.exe` | **GUI 版（exe）**，桌面快捷方式指向它。双击出图形界面 |
| `gui.py` | GUI 源码（tkinter），exe 就是它打包出来的 |
| `core.py` | GUI 与控制台共用的底层：守护进程探测/启停、开机自启注册表 |
| `config.py` / `appdir.py` | 配置读写；配置 / 日志 / 统计放 `%APPDATA%\SrunWlan\` |
| `netcheck.py` | 外网可达性探测（与门户认证状态分开） |
| `stats.py` | 在线时长与断线统计 |
| `notify.py` / `tray.py` | Windows 气泡通知与可选托盘图标（失败不影响主流程） |
| `start_srun.py` | **控制台菜单版**（并存，排错用）：`1` 开始连接 / `2` 自动连接 / `0` 取消自动连接 / `4` 打开开机自启 / `5` 关闭开机自启 / `9` 断开连接 |
| `srun_login.py` | 单次登录 / 查状态 / 自检，零依赖（只用标准库）；**凭据从 `config.json` 读，不再硬编码** |
| `srun_watch.py` | 守护进程：按 `check_interval` 轮询（默认 30 秒），掉线自动重登，失败指数退避；改了配置会自动重读；门户不可达时每 3 秒重探；区分已认证/可上网 |
| `安装自启.ps1` | 把「登录后自动跑守护」写进当前用户的**注册表 Run 项**（不需要管理员） |
| `icon.ico` | 程序图标（Pillow 画的：蓝底 + WiFi 弧） |

配置位置（两个版本共用）：

```
%APPDATA%\SrunWlan\config.json    账号 / 密码 / 门户地址 / ac_id
%APPDATA%\SrunWlan\srun_watch.log 守护进程日志
%APPDATA%\SrunWlan\stats.json     在线时长 / 断线统计（无密码）
```

放在 `%APPDATA%` 而不是程序目录，是为了**整个文件夹拷给别人时不带走你的密码**。

掉线或恢复可上网时会弹一次系统通知；关闭图形界面默认藏到托盘（托盘创建失败则直接退出）。托盘图标右键「退出」会隐藏图标并关掉主界面，后台守护继续运行。

### 分发给别人

```
校园网自动连接-便携版.zip   （12.7 MB，解压 27 MB）
└── SrunWlan\
    ├── SrunWlan.exe          双击运行
    ├── _internal\            运行库（Python 3.14 + tkinter），别删
    └── 使用说明.txt           面向陌生同学的上手说明
```

对方解压 → 双击 exe → 输入自己的学号密码 → 完事。**不需要装 Python**。

重新打包（改了源码之后）：

```powershell
cd '你的项目目录'          # 就是放着 gui.py 的那个文件夹
python -m PyInstaller --noconfirm --clean --windowed --onedir --name SrunWlan `
  --icon "$PWD\icon.ico" `
  --hidden-import srun_watch --hidden-import srun_login `
  --hidden-import config --hidden-import core --hidden-import appdir `
  --hidden-import netcheck --hidden-import stats --hidden-import notify --hidden-import tray `
  --distpath "$PWD\dist" `
  --workpath "$PWD\build" `
  --specpath "$PWD\build" gui.py
```

> `--icon` **必须用绝对路径**：`--specpath build` 会让相对路径被解析到 `build\` 下，报
> `FileNotFoundError: Icon input file ...\build\icon.ico not found`。
> 上面用 `$PWD` 就是为了既拿到绝对路径、又不用把个人目录写死。

### 算法（逆向自门户 JS，勿随意改）

```
token  = GET /cgi-bin/get_challenge?username=<账号>&ip=<本机IP>
hmd5   = HMAC-MD5(key=token, msg=明文密码)            小写 hex
info   = "{SRBX1}" + 自定义字母表base64( xencode(JSON, token) )
         JSON = {"username","password","ip","acid","enc_ver":"srun_bx1"}
         字母表 = LVoJPiCN2R8G90yg+hmFHuacZ1OWMnrsSTXkYpUq/3dlbfKwv6xztjI7DeBE45QA
chksum = SHA1( token+user + token+hmd5 + token+acid + token+ip
               + token+n + token+type + token+info )   小写 hex（无 {MD5} 前缀）
认证   = GET /cgi-bin/srun_portal?action=login&password={MD5}<hmd5>&info=…&chksum=…&n=200&type=1
成功   = 返回 JSON 里 error == "ok"（且 suc_msg 不是 ip_already_online_error）
```

> 注意：网上多数老教程是 `{SRun3}` + 标准 base64 + `md5(password)` 再 HMAC。**这个湖的版本不是那样**，
> 它是 `{SRBX1}` + 自定义字母表，而且 js-md5 的 `md5(msg, key)` 本身就是 HMAC-MD5。

### 用法

#### 0. GUI 版（推荐）

双击桌面 **「校园网自动连接」** → `dist\SrunWlan\SrunWlan.exe`，或者直接双击这个 exe。

```
┌─ 校园网自动连接 ──────────────────────┐
│ 校园网自动连接  2026****43     [设置] │
│ ┌────────────────────────────────────┐ │
│ │ ● 在线              10.x.x.133     │ │
│ │ 运营商包年  已用 878.43 GB  余额 240 │ │
│ └────────────────────────────────────┘ │
│ 自动连接  ● 运行中 (PID 17156) [停止]  │
│ 开机自启  ● 已开启              [关闭] │
│ [立即连接] [断开连接] [刷新]           │
│ ┌─ 日志 ─────────────────────────────┐ │
│ └────────────────────────────────────┘ │
└────────────────────────────────────────┘
```

- 第一次运行没有凭据时，会在同一个窗口里显示**填写账号密码**的页面（不弹二级窗）
- 「设置」随时改账号 / 密码 / 门户地址 / ac_id / **检查间隔(秒)**；保存后立刻生效，若后台守护在跑会自动重启它（不用手动重启）
- 状态每 4 秒自动查一次；网络请求都在 worker 线程里跑，界面不会假死
- 日志区读 `%APPDATA%\SrunWlan\srun_watch.log`，显示末 60 行
- 日志标题右边有「**导出诊断包**」：把日志(学号打码) + 去密码的配置 + 运行状态打成一个 zip，发给别人排查用
- 「自动连接」「开机自启」两行右侧按钮就地开关；开机自启若指向旧位置会显示橙色 `● 已开启 (指向旧位置)`
- 关窗口不会停后台守护，守护是独立进程（exe 版就是 `SrunWlan.exe --daemon`）

排错手段（windowed exe 没有控制台，只能写文件）：

```powershell
SrunWlan.exe --diag     # 把 frozen 状态、APP_EXE、daemon 命令、日志路径写到 %APPDATA%\SrunWlan\diag.txt
```

#### 0.5 控制台菜单版（并存，排错用）

双击 `start_srun.py`（或者 `python start_srun.py`）会出现菜单：

```
  1  开始连接        立即认证一次
  2  自动连接        后台常驻，按 check_interval 检查（默认 30 秒），掉线自动重连
  0  取消自动连接    停掉上面那个后台守护
  4  打开开机自启    以后登录 Windows 就自动在后台连网
  5  关闭开机自启    取消上面那个自启
  9  断开连接        主动注销，退出校园网认证（会二次确认）
  q  退出            只关这个菜单窗口，后台守护继续跑
```

菜单顶部会实时显示 `自动连接` 和 `开机自启` 两行状态，一眼就能看到现在开没开。

> 按 `2` 会在后台起一个**独立进程**（`pythonw.exe srun_watch.py`），和开机自启拉起来的是同一个东西。
> 所以**关掉菜单窗口 / 按 `q` / 直接点 × 都不会停掉它**，下次打开菜单会看到
> `自动连接 : ● 运行中 (后台守护进程 PID xxxx)`。要停必须按 `0`。

> `9` 断开连接走的是门户「注销」按钮的同一个接口（`action=logout`，只要账号 / 本机 IP / ac_id）。
> 本校园网开了**无感知认证 / MAC 绑定**，注销后大约 1.5 秒 NAS 会把你自动连回来，
> 所以按完 `9` 常常会看到「⚠ 但你又自动上线了」。真要断网得关 WiFi 或去自助服务解绑设备。
> 另外自动连接开着时按 `9`，它会先问你要不要停掉守护，否则 check_interval 秒内又被连上。
> （本窗口线程在跑、或后台守护进程在跑，两种都会提示。）

#### 1. 填密码
填账号密码有三种方式，随便挑一种：

1. **GUI 首次运行**：第一次双击 exe 会直接显示填写页，填完点「保存并开始」
2. **GUI 里点「设置」**：随时改，保存即生效
3. **直接编辑文件**：`%APPDATA%\SrunWlan\config.json`

```json
{
  "portal_host": "10.10.10.10",
  "ac_id": "4",
  "username": "你的学号",
  "password": "",
  "password_dpapi": "AQAAANCMnd8BFdERjHoAwE/...",
  "check_interval": 30
}
```

> 密码不再明文落盘：存在 `%APPDATA%\SrunWlan\config.json` 的是 **Windows DPAPI 密文**
> （`password_dpapi`，只有本机当前 Windows 用户能解开，不需要额外依赖）。
> 手动写配置时可以直接填 `"password": "你的密码"`，程序下次启动读取配置时会自动改成密文。
> `check_interval` 是轮询秒数（10–3600，默认 30），守护进程每轮都会重读配置，改完自动生效。

> `srun_login.py` 里已经**没有**硬编码凭据了，模块加载时从 `config.json` 读；
> 没有配置文件时 `srun_login.py --check` 会直接提示去配置，不会发出空账号请求。

#### 1.5 开机自启（已装好，GUI 上点开关 / 菜单里按 4 / 5）

自启写在当前用户的**注册表 Run 项**里，普通权限就能改，不需要管理员：

```
HKCU\Software\Microsoft\Windows\CurrentVersion\Run
    SRunAutoLogin = "…\dist\SrunWlan\SrunWlan.exe" --daemon     (exe 版)
    SRunAutoLogin = "D:\Python3.14.7\pythonw.exe" "…\srun_watch.py"  (源码版)
```

每次登录 Windows，它就在后台静默跑起来（GUI 子系统不弹控制台），按 `check_interval` 检查（默认 30 秒），
掉线自动重连，日志写 `%APPDATA%\SrunWlan\srun_watch.log`。

平时不用碰注册表，界面上点开关就行（控制台版是 `4` / `5` 两个键）。

菜单顶部的 `开机自启 : ● 已开启 (注册表 Run)` / `○ 已关闭` 就是实时状态；
命令跟当前程序对不上（换过目录、从源码版换成 exe 版）时会显示 `● 已开启 (指向旧位置)`。

> 为什么不是计划任务：本机 `schtasks` / `ScheduledTasks` 模块要管理员权限，实测报 `拒绝访问`。
> 为什么不是启动文件夹快捷方式：`.lnk` 得靠 COM 生成，而且和菜单里的开关对不上；
> 注册表 `winreg` 是标准库，开、关、查状态三件事都能纯 Python 做完。

想用命令行改也可以：

```powershell
# 打开（密码改了或路径变了就跑一次脚本，它会重写这个值）
powershell -ExecutionPolicy Bypass -File .\安装自启.ps1

# 关闭
Remove-ItemProperty -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' -Name 'SRunAutoLogin'

# 停掉正在跑的后台守护
Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" |
    Where-Object { $_.CommandLine -like '*srun_watch.py*' } |
    ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
```

**注意**：后台守护（不管是本窗口按 `2` 起的，还是开机自启起的）都占着 `127.0.0.1:47777` 当单实例锁，
所以同一时间只能有一个在跑。菜单会自动认出这个状态：

| 情况 | 菜单显示 | 按 `2` | 按 `0` |
|---|---|---|---|
| 没有任何守护 | `自动连接 : ○ 未开启` | 起一个**独立进程**守护 | 提示「本来就没在自动连接」 |
| 已经有一个守护（`2` 起的或自启起的） | `● 运行中 (后台守护进程 PID nnnn)` | 提示「已经在运行了」 | **直接结束那个进程** |

按 `2` 起的进程是脱离菜单窗口的，关窗口 / 按 `q` 都不影响它；只有按 `0` 才会停。
停的时候会提醒一句：开机自启还开着，下次登录 Windows 它还会自己起来，要彻底不要就按 `5`。

#### 2. 验证

```powershell
python srun_login.py --debug        # 真正登录一次
python srun_login.py --check        # 看是否在线
python srun_login.py --logout       # 主动注销（免得去门户点按钮）
```

**重要：在线状态下测不出登录结果。** 这台设备的 NAS 开了无感知认证，
调 `--logout` 后大约 **1.5 秒**就被自动拉回在线，所以紧接着登录只会拿到
`ip_already_online_error` / `AUTH failed, BAS respond timeout`，看起来像失败其实不是。

要干净地验证，请制造一次真实离线：**断开 WiFi 再连回来**（或重启电脑），
然后立刻跑 `python srun_login.py`。

#### 加密链路已用差分实验验证过

| 我故意改坏的东西 | 服务器返回 | 说明 |
|---|---|---|
| `chksum` 置全 0 | `sign_error` | 签名确实会被校验 |
| `chksum` 对、`info` 改成乱码 | `auth_info_error` | `info` 确实会被解密+校验 |
| 两者都正确（真实参数） | 转发给 BAS（`BAS respond timeout`） | 校验全过，已进 RADIUS |

所以算法是对的。

#### 密码也已独立验证过

用同样的账号密码登录**自助服务平台** `https://self.sxtbu.edu.cn:37921`（SRun 自助服务 v5.2.4）。
它直接校验账号密码、和准入会话无关，所以不会断网。流程是 CSRF + 验证码 + RSA(PKCS#1 v1.5) 加密密码，
提交后拿到 `HTTP 302 -> /home` 并进入首页，页头显示本机账号（`2026****43`）、状态「正常」。
**账号密码确认无误**，剩下唯一没验证的只有「真正离线时能不能连上」。

#### 顺带发现：NAS 会留残留会话

自助平台在线列表里同时有两条同账号记录：

| IP | MAC | 上线时间 |
|---|---|---|
| `10.x.x.49` | `D0-39-57-XX-XX-XX` | 17:35:47 |
| `10.x.x.11` | `BC-EC-A0-XX-XX-XX` | 17:40:38 |

这解释了为什么注销后 1.5 秒又"上线"、以及 IP 在 `.11` 和 `.49` 之间来回跳——注销只清掉其中一条，另一条还在。

#### 3. 装自启

最省事的是菜单里按 `4`。等价于：

```powershell
powershell -ExecutionPolicy Bypass -File .\安装自启.ps1
```

- 写 `HKCU\Software\Microsoft\Windows\CurrentVersion\Run` 下的值 `SRunAutoLogin`，当前用户生效，不需要管理员
- 值 = `"<pythonw.exe 全路径>" "<工作区>\srun_watch.py"`，`pythonw` 找不到时退回 `python.exe`（会闪窗）
- 取消：菜单按 `5`，或 `Remove-ItemProperty -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' -Name 'SRunAutoLogin'`

#### 4. 手动跑守护
```powershell
pythonw srun_watch.py        # 无窗口后台（源码版）
python  srun_watch.py        # 有窗口，方便看日志
SrunWlan.exe --daemon        # exe 版的后台守护
Get-Content "$env:APPDATA\SrunWlan\srun_watch.log" -Tail 20 -Wait
```

### 常用命令

```powershell
python srun_login.py --check    # 只查是否在线
python srun_login.py --logout   # 主动注销（会被无感知认证自动拉回）
python srun_login.py --test     # 用假账号自检加密链路（不动你的账号）
python srun_login.py --debug    # 打印 token/hmd5/info/chksum 和原始响应
```

### 排错

| 现象 | 原因 |
|---|---|
| 提示还没有配置账号密码 | 还没在界面里填写账号密码，或 `config.json` 里没有账号密码 |
| `门户不可达` | 没连校园网 WiFi，或 IP 段变了（改 `PORTAL_HOST`） |
| `error: chksum_error` / `info_error` | 加密算法或参数顺序变了，把 `--debug` 输出发出来 |
| `error: password_error` | 密码错 |
| `error: vcode_error` / `account_locked` | 触发验证码或锁定，先用浏览器登录一次解掉 |
| `suc_msg: ip_already_online_error` | 该 IP 已在线，正常，不是错误 |

### 关于验证码

门户 HTML 里有 `验证码` 面板（`/v2/srun_portal_captcha_image`），但它是**按需显示**的：
只有连续失败或风控命中时才要求。正常登录 `captchaId` / `captchaVal` 传空即可。
真的频繁要求验证码时，自动登录就没法纯脚本绕过了（要么减少重试次数，要么接 OCR）。

### 合规提醒

- 只拿自己的账号用，别把 `config.json` 或导出的诊断包发给别人
- 别把轮询间隔调太短（默认 30 秒够用），避免被网管判定为异常登录
- 某些学校条例不允许脚本认证，自己确认一下

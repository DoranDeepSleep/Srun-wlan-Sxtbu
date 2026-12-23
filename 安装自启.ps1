# 打开「登录 Windows 后自动连接校园网」——写 HKCU 的 Run 项，不需要管理员权限
#
# 也可以直接在 menu 里按 4 / 5 开关，效果完全一样。
# 这里保留成脚本，方便密码或路径改了以后一键修复。

$ErrorActionPreference = 'Stop'

$here  = Split-Path -Parent $MyInvocation.MyCommand.Path
$watch = Join-Path $here 'srun_watch.py'
$login = Join-Path $here 'srun_login.py'

if (-not (Test-Path $watch)) { throw ('找不到 ' + $watch) }
if (-not (Test-Path $login)) { throw ('找不到 ' + $login) }

$cfg = Join-Path $env:APPDATA 'SrunWlan\config.json'
if (-not (Test-Path $cfg)) {
    Write-Host '!! 还没有配置账号密码。请先打开界面填写并保存，再运行本脚本。' -ForegroundColor Yellow
    exit 1
}

# 优先用 pythonw.exe（静默后台，不弹黑窗口）
$pywCmd = Get-Command pythonw.exe -ErrorAction SilentlyContinue
$pyCmd = Get-Command python.exe -ErrorAction SilentlyContinue
if ($pywCmd) {
    $pyw = $pywCmd.Source
} elseif ($pyCmd) {
    $beside = Join-Path (Split-Path $pyCmd.Source) 'pythonw.exe'
    if (Test-Path $beside) {
        $pyw = $beside
    } else {
        $pyw = $pyCmd.Source
        Write-Host '未找到 pythonw.exe，改用 python.exe（登录时会闪一个控制台窗口）' -ForegroundColor Yellow
    }
} else {
    Write-Host '!! 找不到 Python。请先安装 Python，并确认 python.exe 或 pythonw.exe 在 PATH 里。' -ForegroundColor Yellow
    exit 1
}

$cmd = '"' + $pyw + '" "' + $watch + '"'
$runKey = 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run'

New-ItemProperty -Path $runKey -Name 'SRunAutoLogin' -Value $cmd `
    -PropertyType String -Force | Out-Null

Write-Host '[OK] 已打开开机自启' -ForegroundColor Green
Write-Host ('     位置: ' + $runKey + '  SRunAutoLogin')
Write-Host ('     命令: ' + $cmd)
Write-Host ''

# 顺手清掉旧方案留在启动文件夹里的快捷方式，避免两处重复
$lnk = Join-Path ([Environment]::GetFolderPath('Startup')) '校园网自动连接.lnk'
if (Test-Path $lnk) {
    Remove-Item $lnk -Force
    Write-Host '[i] 已删除旧的启动文件夹快捷方式' -ForegroundColor Cyan
}

Write-Host '下次登录 Windows 时会在后台自动跑起来（不弹窗口）。'
Write-Host ('日志: ' + (Join-Path $env:APPDATA 'SrunWlan\srun_watch.log'))
Write-Host ''
Write-Host '[关闭自启]  菜单里按 5，或运行:'
Write-Host ('  Remove-ItemProperty -Path "' + $runKey + '" -Name SRunAutoLogin')
Write-Host ''
Write-Host '[停掉正在跑的守护进程]'
Write-Host '  Get-CimInstance Win32_Process -Filter "Name=''pythonw.exe''" | Where-Object { $_.CommandLine -like "*srun_watch.py*" } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }'

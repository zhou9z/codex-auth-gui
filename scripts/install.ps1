param(
    [switch]$RuntimeOnly
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

Write-Host "=== Codex Auth GUI 依赖安装 ===" -ForegroundColor Cyan

$pythonCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $pythonCmd) {
    Write-Host "未找到 Python。请先安装 Python 3.10 或更高版本，并勾选 Add to PATH。" -ForegroundColor Red
    exit 1
}
& python -c "import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)"
if ($LASTEXITCODE -ne 0) {
    Write-Host "当前 Python 版本过低，需要 Python 3.10 或更高版本。" -ForegroundColor Red
    exit 1
}

$venvPython = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    Write-Host "创建虚拟环境 .venv ..."
    & python -m venv .venv
    if ($LASTEXITCODE -ne 0) {
        Write-Host "创建虚拟环境失败。" -ForegroundColor Red
        exit 1
    }
}

Write-Host "安装 Python 依赖 ..."
& $venvPython -m pip install --upgrade pip
$reqFile = if ($RuntimeOnly) { "requirements.txt" } else { "requirements-dev.txt" }
& $venvPython -m pip install -r $reqFile
if ($LASTEXITCODE -ne 0) {
    Write-Host "依赖安装失败，请检查网络连接后重试。" -ForegroundColor Red
    exit 1
}

# 图标资源（缺失时生成）
if (-not (Test-Path (Join-Path $root "app\resources\logo.ico"))) {
    & $venvPython (Join-Path $root "scripts\make_icon.py")
}

Write-Host ""
$cli = Get-Command codex-auth -ErrorAction SilentlyContinue
if ($cli) {
    $ver = (& codex-auth --version 2>$null | Select-Object -First 1)
    Write-Host "已检测到 codex-auth：$ver" -ForegroundColor Green
} else {
    Write-Host "提示：未在 PATH 中检测到 codex-auth，请先执行：npm install -g @loongphy/codex-auth" -ForegroundColor Yellow
}

Write-Host "依赖安装完成。" -ForegroundColor Green
Write-Host "  - 启动图形界面：双击 run.bat，或运行 scripts\run.ps1"
Write-Host "  - 直接运行源码：.venv\Scripts\python.exe run.py"
Write-Host "  - 打包 EXE：双击 build.bat，或运行 scripts\build.ps1"

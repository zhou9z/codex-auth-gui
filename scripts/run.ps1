param(
    [switch]$Minimized
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot

$pythonw = Join-Path $root ".venv\Scripts\pythonw.exe"
if (-not (Test-Path $pythonw)) {
    Write-Host "首次运行：正在安装依赖 ..."
    & (Join-Path $PSScriptRoot "install.ps1")
    if ($LASTEXITCODE -ne 0) {
        Write-Host "依赖安装失败，无法启动。" -ForegroundColor Red
        exit 1
    }
}

$entry = Join-Path $root "run.py"
$argLine = '"' + $entry + '"'
if ($Minimized) {
    $argLine += " --minimized"
}
Start-Process -FilePath $pythonw -ArgumentList $argLine -WorkingDirectory $root
Write-Host "Codex Auth GUI 已启动。"

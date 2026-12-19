$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

Write-Host "=== Codex Auth GUI 打包 ===" -ForegroundColor Cyan

$venvPython = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $venvPython)) {
    & (Join-Path $PSScriptRoot "install.ps1")
    if ($LASTEXITCODE -ne 0) { exit 1 }
}

& $venvPython -c "import PyInstaller, PIL" 2>$null
if ($LASTEXITCODE -ne 0) {
    Write-Host "安装打包依赖 ..."
    & $venvPython -m pip install -r (Join-Path $root "requirements-dev.txt")
    if ($LASTEXITCODE -ne 0) { exit 1 }
}

Write-Host "生成应用图标 ..."
& $venvPython (Join-Path $root "scripts\make_icon.py")
if ($LASTEXITCODE -ne 0) { exit 1 }

$icon = Join-Path $root "app\resources\logo.ico"
$data = "app\resources;app\resources"
$entry = Join-Path $root "run.py"
$translations = Join-Path $root ".venv\Lib\site-packages\PySide6\translations"

$pyiArgs = @(
    "-m", "PyInstaller",
    "--noconfirm", "--clean", "--onefile", "--windowed",
    "--name", "CodexAuthGUI",
    "--icon", $icon,
    "--add-data", $data,
    "--paths", $root,
    "--exclude-module", "tkinter",
    "--exclude-module", "pytest",
    "--exclude-module", "PIL"
)
if (Test-Path $translations) {
    $pyiArgs += @("--add-data", "$translations;PySide6\translations")
}
$pyiArgs += $entry

Write-Host "开始 PyInstaller 打包（onefile / windowed）..."
$pyiOut = Join-Path $env:TEMP "codex_auth_gui_pyinstaller_out.txt"
$pyiErr = Join-Path $env:TEMP "codex_auth_gui_pyinstaller_err.txt"
$proc = Start-Process -FilePath $venvPython -ArgumentList $pyiArgs -NoNewWindow -Wait -PassThru `
    -RedirectStandardOutput $pyiOut -RedirectStandardError $pyiErr
if ($proc.ExitCode -ne 0) {
    if (Test-Path $pyiErr) { Get-Content $pyiErr -Tail 40 }
    Write-Host "打包失败。" -ForegroundColor Red
    exit 1
}

$exe = Join-Path $root "dist\CodexAuthGUI.exe"
if (-not (Test-Path $exe)) {
    Write-Host "未找到打包输出：$exe" -ForegroundColor Red
    exit 1
}
$size = [math]::Round((Get-Item $exe).Length / 1MB, 1)
Write-Host ""
Write-Host "打包完成：$exe（约 $size MB）" -ForegroundColor Green
Write-Host "可双击该 EXE 启动图形界面。"

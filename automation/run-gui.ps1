$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$desktopPython = Join-Path $projectRoot '.venv-automation\Scripts\pythonw.exe'
if (-not (Test-Path -LiteralPath $desktopPython)) {
    throw '请先创建 .venv-automation 并安装 automation/requirements.txt。'
}
Start-Process -FilePath $desktopPython -ArgumentList @('-m', 'automation', 'gui') -WorkingDirectory $projectRoot -WindowStyle Normal

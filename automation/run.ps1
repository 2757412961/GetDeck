$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$automationPython = Join-Path $projectRoot '.venv-automation\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $automationPython)) {
    throw '请先在项目目录执行 python -m venv .venv-automation，然后安装 automation/requirements.txt。'
}
Push-Location -LiteralPath $projectRoot
try {
    & $automationPython -m automation @args
    $automationExitCode = $LASTEXITCODE
} finally {
    Pop-Location
}
exit $automationExitCode

param([switch]$SkipInstall)
$ErrorActionPreference = 'Stop'
$repoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$pythonExe = Join-Path $repoRoot '.venv-automation\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonExe)) { throw 'Create .venv-automation and install automation/requirements.txt first.' }
Push-Location $repoRoot
try {
    & npm.cmd ci --prefix automation/mcp --ignore-scripts
    if ($LASTEXITCODE -ne 0) { throw 'Pilot MCP dependency installation failed.' }
    if (-not $SkipInstall) {
        & $pythonExe -m pip install -r automation/requirements.txt 'pyinstaller>=6.11,<7'
        if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
    }
    & $pythonExe -c 'from rapidocr import RapidOCR; RapidOCR()'
    if ($LASTEXITCODE -ne 0) { throw 'OCR model preparation failed.' }
    & $pythonExe -m PyInstaller --noconfirm --distpath dist --workpath build/desktop automation/GetDeck.spec
    if ($LASTEXITCODE -ne 0) { throw 'EXE build failed.' }
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'EXE-README.txt') -Destination (Join-Path $repoRoot 'dist\GetDeck\README.txt')
    Write-Host "Ready: $repoRoot\dist\GetDeck\GetDeck.exe"
    Write-Host 'Distribute the entire dist/GetDeck folder, including _internal.'
} finally { Pop-Location }

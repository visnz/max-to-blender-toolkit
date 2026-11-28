param([string]$Python = 'python')
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
Push-Location $projectRoot
try {
    # pip and PyInstaller write progress and notices to stderr. Windows PowerShell 5.1
    # turns that into NativeCommandError when the preference is Stop, so native calls
    # run with Continue and the exit code decides success instead.
    $ErrorActionPreference = 'Continue'
    & $Python -m pip install -r requirements-build.txt
    if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed' }
    & $Python -m PyInstaller --noconfirm --clean --onefile --windowed --name MaxToBlenderQueue --paths src --add-data 'runtime;runtime' --add-data 'config.default.json;.' --collect-all tkinterdnd2 --icon assets/app.ico src/app_entry.py
    if ($LASTEXITCODE -ne 0) { throw 'EXE build failed' }
    $ErrorActionPreference = 'Stop'
    Write-Host 'Built: dist\MaxToBlenderQueue.exe'
} finally { Pop-Location }

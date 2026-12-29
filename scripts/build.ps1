# Build FocusGate: tests -> PyInstaller bundle -> Inno Setup installer.
# Usage:  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\build.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$py = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $py)) { throw "Missing .venv. Create it with Python 3.12 and install requirements first." }

Write-Host "== Tests =="
& $py -m pytest -q
if ($LASTEXITCODE -ne 0) { throw "Tests failed." }

Write-Host "== Icon =="
& $py scripts\make_icon.py
if ($LASTEXITCODE -ne 0) { throw "Icon generation failed." }

Write-Host "== PyInstaller =="
& $py -m PyInstaller --noconfirm --clean packaging\focusgate.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed." }

$iscc = @(
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup 6 (ISCC.exe) not found. Install it from https://jrsoftware.org/isdl.php" }

Write-Host "== Inno Setup =="
& $iscc packaging\focusgate.iss
if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed." }

Get-ChildItem dist\installer\*.exe | ForEach-Object {
    Write-Host ("Installer: {0} ({1:N1} MB)" -f $_.FullName, ($_.Length / 1MB))
}

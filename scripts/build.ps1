# Build FocusGate: tests -> PyInstaller bundle -> Inno Setup installer.
# Usage:  powershell -NoProfile -ExecutionPolicy Bypass -File scripts\build.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

# Use the project's .venv on a dev PC; on CI (or any machine without one) use python from PATH.
$venvPy = Join-Path $root ".venv\Scripts\python.exe"
if (Test-Path $venvPy) {
    $py = $venvPy
} else {
    $pyCmd = Get-Command python -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $pyCmd) { throw "No Python found. Create .venv with Python 3.12 and install requirements, or put python on PATH." }
    $py = $pyCmd.Source
}
Write-Host "Python: $py"

Write-Host "== Tests =="
& $py -m pytest -q
if ($LASTEXITCODE -ne 0) { throw "Tests failed." }

Write-Host "== Icon =="
& $py scripts\make_icon.py
if ($LASTEXITCODE -ne 0) { throw "Icon generation failed." }

Write-Host "== PyInstaller =="
& $py -m PyInstaller --noconfirm --clean packaging\focusgate.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed." }

$isccCandidates = @()
if ($env:ISCC) { $isccCandidates += $env:ISCC }
$isccCandidates += @(
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
    # Chocolatey (CI runner) puts a shim in its bin folder and installs to Program Files (x86).
    "$env:ProgramData\chocolatey\bin\ISCC.exe",
    "$env:ChocolateyInstall\bin\ISCC.exe"
)
$iscc = $isccCandidates | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
if (-not $iscc) {
    $isccCmd = Get-Command ISCC.exe -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($isccCmd) { $iscc = $isccCmd.Source }
}
if (-not $iscc) { throw "Inno Setup 6 (ISCC.exe) not found. Install it from https://jrsoftware.org/isdl.php" }
Write-Host "ISCC: $iscc"

Write-Host "== Inno Setup =="
& $iscc packaging\focusgate.iss
if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed." }

Get-ChildItem dist\installer\*.exe | ForEach-Object {
    Write-Host ("Installer: {0} ({1:N1} MB)" -f $_.FullName, ($_.Length / 1MB))
}

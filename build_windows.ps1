<#
  Build TekTribeTextViewer.exe natively on Windows with PyInstaller.

  Usage (from the folder holding this script):
    powershell -ExecutionPolicy Bypass -File .\build_windows.ps1
    powershell -ExecutionPolicy Bypass -File .\build_windows.ps1 -RunTests

  Safety:
    * Copies the source into -BuildRoot\src and builds there. Nothing is written back to the source folder.
    * Refuses to run if the source or build root is inside C:\TekTribe or a Proton Drive folder.
    * Needs internet only for "pip install" (Pillow, Pygments, mistune, PyInstaller). The finished .exe makes no network calls
      except the update check you trigger yourself.
#>
param(
  [string]$BuildRoot = (Join-Path $env:USERPROFILE "TekTribeTools\build-text-viewer"),
  [string]$Python = "py",
  [switch]$RunTests
)
$ErrorActionPreference = "Stop"
$Src = $PSScriptRoot

function Assert-NotProtected([string]$Path, [string]$What) {
  $full = [System.IO.Path]::GetFullPath($Path).TrimEnd('\')
  if ($full -like "C:\TekTribe" -or $full -like "C:\TekTribe\*" -or $full -match "(?i)proton ?drive") {
    throw "$What is inside C:\TekTribe or Proton Drive ($full). Move it to e.g. $env:USERPROFILE\TekTribeTools and rerun."
  }
}
Assert-NotProtected $Src "Source folder"
Assert-NotProtected $BuildRoot "Build root"

Write-Host "== TekTribe Text Viewer build ==" -ForegroundColor Yellow
Write-Host "Source:     $Src"
Write-Host "Build root: $BuildRoot"

$Work = Join-Path $BuildRoot "src"
$Venv = Join-Path $BuildRoot "venv"
$Dist = Join-Path $BuildRoot "dist"
New-Item -ItemType Directory -Force -Path $BuildRoot | Out-Null
if (Test-Path $Work) { Remove-Item -Recurse -Force $Work }   # only our own copy under BuildRoot
New-Item -ItemType Directory -Force -Path $Work | Out-Null
foreach ($item in @("app.py", "text_viewer", "assets", "tests", "tools", "tektribe_text_viewer.spec",
                    "requirements.txt", "requirements-build.txt",
                    "LICENSE", "NOTICE", "CHANGELOG.md", "README.md", "build_windows.ps1", ".github")) {
  Copy-Item -Recurse -Force (Join-Path $Src $item) $Work
}

if (-not (Test-Path (Join-Path $Venv "Scripts\python.exe"))) {
  if ($Python -eq "py") { & py -3 -m venv $Venv } else { & $Python -m venv $Venv }
  if ($LASTEXITCODE -ne 0) { throw "Could not create a venv. Install Python 3.12+ from python.org (tick 'tcl/tk')." }
}
$Py = Join-Path $Venv "Scripts\python.exe"
& $Py -c "import tkinter" ; if ($LASTEXITCODE -ne 0) { throw "This Python has no tkinter. Reinstall from python.org with tcl/tk enabled." }
& $Py -m pip install --upgrade pip | Out-Null
& $Py -m pip install -r (Join-Path $Work "requirements-build.txt")
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }

if ($RunTests) {
  Push-Location $Work
  & $Py -m unittest discover -s tests -v
  $code = $LASTEXITCODE
  Pop-Location
  if ($code -ne 0) { throw "Tests failed" }
}

Push-Location $Work
& $Py -m PyInstaller --noconfirm --clean --distpath $Dist --workpath (Join-Path $BuildRoot "work") tektribe_text_viewer.spec
$code = $LASTEXITCODE
Pop-Location
if ($code -ne 0) { throw "PyInstaller failed" }

$Exe = Join-Path $Dist "TekTribeTextViewer.exe"
$Diag = Join-Path $Dist "diagnose.json"
Start-Process -FilePath $Exe -ArgumentList @("--diagnose", "`"$Diag`"") -Wait   # windowed exe: wait for it
$hash = (Get-FileHash -Algorithm SHA256 $Exe).Hash
$size = "{0:N1} MB" -f ((Get-Item $Exe).Length / 1MB)
Write-Host ""
Write-Host "Built: $Exe ($size)" -ForegroundColor Cyan
Write-Host "SHA-256: $hash"
if (Test-Path $Diag) { Get-Content $Diag }

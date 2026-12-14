# Build the Windows app and installer.  Run from anywhere:   powershell -ExecutionPolicy Bypass -File windows\build.ps1
# Needs Python 3.11+ (python.org or `winget install Python.Python.3.12`) and, for the installer,
# Inno Setup 6 (`winget install JRSoftware.InnoSetup`).  Output: dist\MirrorCloneDesktop\ and dist\*-Setup.exe
$ErrorActionPreference = 'Stop'
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Root = Split-Path -Parent $Here
Set-Location $Root

$Src = if (Test-Path "$Root\src\mcd_client") { "$Root\src" } else { "$Root\client" }
# one version for the whole program lives in mcd_host (older checkouts: mcd_client)
$VerFile = if (Test-Path "$Src\mcd_host\__init__.py") { "$Src\mcd_host\__init__.py" } else { "$Src\mcd_client\__init__.py" }
$Version = if ($env:MCD_VERSION) { $env:MCD_VERSION } else {
  (Select-String -Path $VerFile -Pattern "__version__\s*=\s*'([^']+)'").Matches[0].Groups[1].Value }
Write-Host "==> Mirror Clone Desktop $Version"

if (-not (Test-Path "$Root\.venv-win")) { python -m venv "$Root\.venv-win" }
$Py = "$Root\.venv-win\Scripts\python.exe"
& $Py -m pip install -q --upgrade pip
& $Py -m pip install -q -r "$Here\requirements.txt"

# version resource shown in the exe's Properties > Details
$n = ($Version -split '[^0-9]+' | Where-Object { $_ } | Select-Object -First 3) + @('0','0','0','0')
$tuple = ($n[0..3] -join ', ')
@"
VSVersionInfo(
  ffi=FixedFileInfo(filevers=($tuple), prodvers=($tuple)),
  kids=[StringFileInfo([StringTable('040904B0', [
    StringStruct('CompanyName', 'flesheatingbug'),
    StringStruct('FileDescription', 'Mirror Clone Desktop'),
    StringStruct('FileVersion', '$Version'),
    StringStruct('ProductName', 'Mirror Clone Desktop'),
    StringStruct('ProductVersion', '$Version'),
    StringStruct('OriginalFilename', 'MirrorCloneDesktop.exe')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])]
)
"@ | Set-Content -Encoding UTF8 "$Here\version_info.txt"

Write-Host "==> PyInstaller"
& $Py -m PyInstaller --noconfirm --clean --distpath "$Root\dist" --workpath "$Root\build\pyinstaller" "$Here\mcd.spec"
if ($LASTEXITCODE) { throw "PyInstaller failed" }

$Iscc = @("${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
          "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if ($Iscc) {
  Write-Host "==> Installer"
  & $Iscc /Q "/DAppVersion=$Version" "$Here\installer.iss"
  if ($LASTEXITCODE) { throw "Inno Setup failed" }
} else {
  Write-Host "(Inno Setup 6 not found: skipped the installer. The app is in dist\MirrorCloneDesktop\)"
}

# portable zip
Compress-Archive -Force -Path "$Root\dist\MirrorCloneDesktop\*" -DestinationPath "$Root\dist\MirrorCloneDesktop-$Version-portable.zip"
Write-Host "==> Done:"; Get-ChildItem "$Root\dist" -File | ForEach-Object { "   " + $_.Name }

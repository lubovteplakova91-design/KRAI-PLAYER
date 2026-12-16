$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest
$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root
$Tools = Join-Path $Root ".build_tools"
$PyDir = Join-Path $Tools "Python311"
$InnoDir = Join-Path $Tools "InnoSetup"
$VlcDir = Join-Path $Root "vlc_runtime"
$RedistDir = Join-Path $Root "redist"
$DistDir = Join-Path $Root "dist"
$BuildDir = Join-Path $Root "build"
$ReleaseDir = Join-Path $Root "release"
$PythonVersion = "3.11.9"
$VlcVersion = "3.0.21"
$VCRedistVersion = "14.51.36247"
New-Item -ItemType Directory -Force -Path $Tools, $ReleaseDir, $RedistDir | Out-Null
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$ProgressPreference = "SilentlyContinue"

function Assert-DownloadedFile(
    [string]$Path,
    [string]$ExpectedSha256,
    [string]$ExpectedSigner = ""
) {
    if (!(Test-Path -LiteralPath $Path -PathType Leaf)) {
        throw "Downloaded file is missing: $Path"
    }
    if ($ExpectedSha256 -notmatch '^[A-Fa-f0-9]{64}$') {
        throw "A valid publisher SHA-256 is required for $Path."
    }

    $actualSha256 = (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash
    if ($actualSha256 -ne $ExpectedSha256.ToUpperInvariant()) {
        throw "SHA-256 mismatch for $Path. Expected $ExpectedSha256, got $actualSha256."
    }

    if (![string]::IsNullOrWhiteSpace($ExpectedSigner)) {
        $signature = Get-AuthenticodeSignature -FilePath $Path
        if ($signature.Status -ne [System.Management.Automation.SignatureStatus]::Valid) {
            throw "Authenticode signature is not valid for ${Path}: $($signature.Status)."
        }
        if ($null -eq $signature.SignerCertificate -or
            $signature.SignerCertificate.Subject -notlike "*$ExpectedSigner*") {
            $subject = if ($signature.SignerCertificate) {
                $signature.SignerCertificate.Subject
            } else {
                "<no signer certificate>"
            }
            throw "Unexpected signer for $Path. Expected '$ExpectedSigner', got '$subject'."
        }
    }
}

function Get-PublishedSha256(
    [string]$Url,
    [string]$Pattern = '(?i)(?<hash>[0-9a-f]{64})'
) {
    $curlCommand = Get-Command "curl.exe" -ErrorAction SilentlyContinue
    if (!$curlCommand) {
        throw "curl.exe is not available for checksum retrieval."
    }

    $checksumPath = Join-Path $env:TEMP ("krai-checksum-" + [guid]::NewGuid().ToString("N") + ".txt")
    try {
        & $curlCommand.Source --location --fail --silent --show-error `
            --retry 3 --retry-all-errors --retry-delay 2 --connect-timeout 30 `
            --output $checksumPath $Url
        if ($LASTEXITCODE -ne 0 -or !(Test-Path -LiteralPath $checksumPath)) {
            throw "Could not retrieve publisher checksum: $Url"
        }

        $contents = Get-Content -LiteralPath $checksumPath -Raw
        $match = [regex]::Match($contents, $Pattern)
        if (!$match.Success -or !$match.Groups["hash"].Success) {
            throw "Publisher checksum file does not contain a SHA-256 value: $Url"
        }
        return $match.Groups["hash"].Value.ToUpperInvariant()
    }
    finally {
        if (Test-Path -LiteralPath $checksumPath) {
            Remove-Item -LiteralPath $checksumPath -Force
        }
    }
}

function Download-File {
    param(
        [Parameter(Mandatory = $true)][string]$Url,
        [Parameter(Mandatory = $true)][string]$Path,
        [long]$MinimumBytes = 100000,
        [string]$FallbackUrl = "",
        [string]$ExpectedSha256 = "",
        [string]$ChecksumUrl = "",
        [string]$ChecksumPattern = '(?i)(?<hash>[0-9a-f]{64})',
        [string]$ExpectedSigner = ""
    )

    if (![string]::IsNullOrWhiteSpace($ChecksumUrl)) {
        $ExpectedSha256 = Get-PublishedSha256 -Url $ChecksumUrl -Pattern $ChecksumPattern
    }
    if ($ExpectedSha256 -notmatch '^[A-Fa-f0-9]{64}$') {
        throw "Download is blocked: no trusted SHA-256 is configured for $Url."
    }

    # Cached build inputs are never trusted by size alone.
    if ((Test-Path -LiteralPath $Path) -and
        (Get-Item -LiteralPath $Path).Length -ge $MinimumBytes) {
        try {
            Assert-DownloadedFile -Path $Path -ExpectedSha256 $ExpectedSha256 -ExpectedSigner $ExpectedSigner
            Write-Host "Using SHA-256 verified cache: $Path" -ForegroundColor Green
            return
        }
        catch {
            Write-Host "Cached file failed integrity verification; downloading again: $($_.Exception.Message)" -ForegroundColor Yellow
            Remove-Item -LiteralPath $Path -Force
        }
    }

    $urls = @($Url)
    if (![string]::IsNullOrWhiteSpace($FallbackUrl)) {
        $urls += $FallbackUrl
    }

    $tempPath = "$Path.download"
    $curlCommand = Get-Command "curl.exe" -ErrorAction SilentlyContinue
    if (!$curlCommand) {
        throw "curl.exe is not available on this Windows runner."
    }

    foreach ($currentUrl in $urls) {
        for ($attempt = 1; $attempt -le 4; $attempt++) {
            try {
                if (Test-Path -LiteralPath $tempPath) {
                    Remove-Item -LiteralPath $tempPath -Force
                }

                Write-Host "Downloading (attempt $attempt/4): $currentUrl" -ForegroundColor Cyan
                & $curlCommand.Source `
                    --location --fail --silent --show-error `
                    --retry 3 --retry-all-errors --retry-delay 3 `
                    --connect-timeout 30 --output $tempPath $currentUrl

                if ($LASTEXITCODE -ne 0) {
                    throw "curl.exe exited with code $LASTEXITCODE."
                }
                if (!(Test-Path -LiteralPath $tempPath)) {
                    throw "The download did not create a file."
                }

                $downloadedBytes = (Get-Item -LiteralPath $tempPath).Length
                if ($downloadedBytes -lt $MinimumBytes) {
                    throw "Downloaded file is too small: $downloadedBytes bytes; expected at least $MinimumBytes."
                }

                # Validate the temporary file before it can enter the build cache.
                Assert-DownloadedFile -Path $tempPath -ExpectedSha256 $ExpectedSha256 -ExpectedSigner $ExpectedSigner
                Move-Item -LiteralPath $tempPath -Destination $Path -Force
                Write-Host "Download verified: $Path ($downloadedBytes bytes; SHA-256 $ExpectedSha256)" -ForegroundColor Green
                return
            }
            catch {
                Write-Host "Download attempt failed: $($_.Exception.Message)" -ForegroundColor Yellow
                if (Test-Path -LiteralPath $tempPath) {
                    Remove-Item -LiteralPath $tempPath -Force
                }
                if ($attempt -lt 4) {
                    Start-Sleep -Seconds 5
                }
            }
        }
    }

    throw "All download attempts failed integrity verification: $Path"
}

try {
    Write-Host "`n[1/7] Preparing isolated build Python (not installed for the end user)..." -ForegroundColor Yellow
    $PythonExe = Join-Path $PyDir "python.exe"
    if (!(Test-Path $PythonExe)) {
        New-Item -ItemType Directory -Force -Path $PyDir | Out-Null
        $pythonInstaller = Join-Path $Tools "python-$PythonVersion-amd64.exe"
        Download-File -Url "https://www.python.org/ftp/python/$PythonVersion/python-$PythonVersion-amd64.exe" -Path $pythonInstaller -MinimumBytes 10000000 -ExpectedSha256 "5EE42C4EEE1E6B4464BB23722F90B45303F79442DF63083F05322F1785F5FDDE"
        $args = @('/quiet', 'InstallAllUsers=0', "TargetDir=`"$PyDir`"", 'Include_pip=1', 'Include_test=0', 'Include_launcher=0', 'PrependPath=0', 'Shortcuts=0')
        $proc = Start-Process -FilePath $pythonInstaller -ArgumentList $args -Wait -PassThru
        if ($proc.ExitCode -ne 0 -and !(Test-Path $PythonExe)) { throw "Python build runtime setup failed: $($proc.ExitCode)" }
    }
    if (!(Test-Path $PythonExe)) { throw "Temporary build Python was not created." }

    Write-Host "`n[2/7] Downloading bundled VLC x64 runtime..." -ForegroundColor Yellow
    $VlcDll = Join-Path $VlcDir "libvlc.dll"
    if (!(Test-Path $VlcDll) -or !(Test-Path (Join-Path $VlcDir "plugins"))) {
        $vlcZip = Join-Path $Tools "vlc-$VlcVersion-win64.zip"
        $vlcArchiveUrl = "https://get.videolan.org/vlc/$VlcVersion/win64/vlc-$VlcVersion-win64.zip"
        Download-File -Url $vlcArchiveUrl -Path $vlcZip -MinimumBytes 20000000 `
            -FallbackUrl "https://download.videolan.org/pub/videolan/vlc/$VlcVersion/win64/vlc-$VlcVersion-win64.zip" `
            -ChecksumUrl "$vlcArchiveUrl.sha256"

        $extract = Join-Path $Tools "vlc_extract"
        if (Test-Path $extract) { Remove-Item $extract -Recurse -Force }
        Expand-Archive -LiteralPath $vlcZip -DestinationPath $extract -Force
        $lib = Get-ChildItem -Path $extract -Filter "libvlc.dll" -Recurse | Select-Object -First 1
        if (!$lib) { throw "VLC archive does not contain libvlc.dll." }
        if (Test-Path $VlcDir) { Remove-Item $VlcDir -Recurse -Force }
        New-Item -ItemType Directory -Force -Path $VlcDir | Out-Null
        Copy-Item -Path (Join-Path $lib.Directory.FullName "*") -Destination $VlcDir -Recurse -Force
    }
    if (!(Test-Path $VlcDll) -or !(Test-Path (Join-Path $VlcDir "plugins"))) { throw "VLC runtime is incomplete." }

    Write-Host "`n[3/7] Downloading Microsoft Visual C++ x64 runtime for offline installation..." -ForegroundColor Yellow
    $vcRedist = Join-Path $RedistDir "vc_redist.x64.exe"
    Download-File -Url "https://aka.ms/vs/18/release/$VCRedistVersion/VC_redist.x64.exe" -Path $vcRedist -MinimumBytes 5000000 -ExpectedSha256 "843068991DAAA1F73AD9F6239BCE4D0F6A07A51F18C37EA2A867E9BECA71295C" -ExpectedSigner "Microsoft Corporation"

    Write-Host "`n[4/7] Installing build dependencies into the temporary build environment..." -ForegroundColor Yellow
    & $PythonExe -m pip install --disable-pip-version-check --upgrade pip
    if ($LASTEXITCODE -ne 0) { throw "pip upgrade failed." }
    & $PythonExe -m pip install --disable-pip-version-check -r (Join-Path $Root "requirements.txt")
    if ($LASTEXITCODE -ne 0) { throw "Installing project requirements failed." }

    Write-Host "Building a KRAI-specific PyInstaller bootloader with RTSS compatibility export..." -ForegroundColor Yellow
    # RTSS normally injects its OSD into detected graphics applications. KRAI PLAYER is a media player,
    # so mark this executable as RTSS-hook-incompatible without changing RTSS settings or other applications.
    # This export is read from the EXE itself; setting a Python environment variable is too late/unreliable.
    & $PythonExe -m pip install --disable-pip-version-check pefile
    if ($LASTEXITCODE -ne 0) { throw "Installing the PE verification helper failed." }

    # Keep PE verification in a standalone script. Passing a long Python -c
    # expression through PowerShell can split quoted text into extra arguments.
    $PeVerifyScript = Join-Path $Tools "verify_rtss_export.py"
    $PeVerifyContent = @'
import sys
import pefile

if len(sys.argv) != 3:
    raise SystemExit("Usage: verify_rtss_export.py <exe-path> <label>")

exe_path, label = sys.argv[1], sys.argv[2]
pe = pefile.PE(exe_path)

export_directory = getattr(pe, "DIRECTORY_ENTRY_EXPORT", None)
if export_directory is None:
    raise SystemExit(f"{label}: PE export directory is missing")

matches = [
    item for item in export_directory.symbols
    if item.name == b"RTSSHooksCompatibility"
]
if not matches:
    raise SystemExit(f"{label}: RTSSHooksCompatibility export is missing")

value = pe.get_data(matches[0].address, 4)
if len(value) != 4:
    raise SystemExit(f"{label}: could not read the exported DWORD")

compatibility = int.from_bytes(value, "little")
if compatibility != 0:
    raise SystemExit(
        f"{label}: RTSSHooksCompatibility is 0x{compatibility:08X}, expected 0"
    )

print(f"{label}: RTSSHooksCompatibility export verified (0x00000000)")
'@
    [System.IO.File]::WriteAllText(
        $PeVerifyScript,
        $PeVerifyContent,
        [System.Text.UTF8Encoding]::new($false)
    )

    $PyInstallerVersion = & $PythonExe -c "import PyInstaller; print(PyInstaller.__version__)"
    if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($PyInstallerVersion)) {
        throw "Could not determine the installed PyInstaller version."
    }
    $PyInstallerSourceDir = Join-Path $Tools "pyinstaller-rtss-source"
    if (Test-Path $PyInstallerSourceDir) { Remove-Item $PyInstallerSourceDir -Recurse -Force }
    New-Item -ItemType Directory -Force -Path $PyInstallerSourceDir | Out-Null
    & $PythonExe -m pip download --disable-pip-version-check --no-deps --no-binary=:all: --dest $PyInstallerSourceDir "PyInstaller==$PyInstallerVersion"
    if ($LASTEXITCODE -ne 0) { throw "Could not download the matching PyInstaller source archive." }

    $PyInstallerArchive = Get-ChildItem -Path $PyInstallerSourceDir -Filter "pyinstaller-*.tar.gz" | Select-Object -First 1
    if (!$PyInstallerArchive) { throw "The PyInstaller source archive was not found." }
    $PyInstallerExtractDir = Join-Path $PyInstallerSourceDir "source"
    New-Item -ItemType Directory -Force -Path $PyInstallerExtractDir | Out-Null
    & tar.exe -xzf $PyInstallerArchive.FullName -C $PyInstallerExtractDir
    if ($LASTEXITCODE -ne 0) { throw "Could not extract the PyInstaller source archive." }

    $PyInstallerSource = Get-ChildItem -Path $PyInstallerExtractDir -Directory |
        Where-Object { Test-Path (Join-Path $_.FullName "bootloader\src\main.c") } |
        Select-Object -First 1
    if (!$PyInstallerSource) { throw "PyInstaller bootloader source was not found in the source archive." }

    $BootloaderMain = Join-Path $PyInstallerSource.FullName "bootloader\src\main.c"
    $BootloaderSourceText = [System.IO.File]::ReadAllText($BootloaderMain)
    if ($BootloaderSourceText -notmatch "RTSSHooksCompatibility") {
        $BootloaderInclude = '#include "pyi_main.h"'
        if (!$BootloaderSourceText.Contains($BootloaderInclude)) {
            throw "Could not locate the PyInstaller bootloader insertion point."
        }
        $BootloaderExport = @'
#include "pyi_main.h"

#if defined(_WIN32)
__declspec(dllexport) DWORD RTSSHooksCompatibility = 0x00000000;
#endif
'@
        $BootloaderSourceText = $BootloaderSourceText.Replace($BootloaderInclude, $BootloaderExport.TrimEnd())
        [System.IO.File]::WriteAllText($BootloaderMain, $BootloaderSourceText, [System.Text.UTF8Encoding]::new($false))
    }

    $ProgramFilesX86 = [Environment]::GetEnvironmentVariable("ProgramFiles(x86)")
    $VsWhere = Join-Path $ProgramFilesX86 "Microsoft Visual Studio\Installer\vswhere.exe"
    if (!(Test-Path $VsWhere)) { throw "Visual Studio C++ Build Tools are required to build the RTSS-compatible bootloader." }
    $VsInstall = & $VsWhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
    if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($VsInstall)) {
        throw "Visual Studio x64 C++ Build Tools were not found."
    }
    $VsDevCmd = Join-Path $VsInstall "Common7\Tools\VsDevCmd.bat"
    if (!(Test-Path $VsDevCmd)) { throw "VsDevCmd.bat was not found in the Visual Studio installation." }

    $BootloaderBuildCmd = Join-Path $PyInstallerSource.FullName "build_rtss_bootloader.cmd"
    $BootloaderBuildText = @"
@echo off
call "$VsDevCmd" -no_logo -arch=x64 -host_arch=x64
if errorlevel 1 exit /b %errorlevel%
cd /d "$($PyInstallerSource.FullName)\bootloader"
"$PythonExe" waf all
exit /b %errorlevel%
"@
    [System.IO.File]::WriteAllText($BootloaderBuildCmd, $BootloaderBuildText, [System.Text.Encoding]::ASCII)
    & $BootloaderBuildCmd
    if ($LASTEXITCODE -ne 0) { throw "Building the RTSS-compatible PyInstaller bootloader failed." }

    $CustomBootloader = Join-Path $PyInstallerSource.FullName "PyInstaller\bootloader\Windows-64bit-intel\runw.exe"
    if (!(Test-Path $CustomBootloader)) { throw "The custom windowed PyInstaller bootloader was not created." }
    & $PythonExe $PeVerifyScript $CustomBootloader "Custom PyInstaller bootloader"
    if ($LASTEXITCODE -ne 0) { throw "The custom PyInstaller bootloader does not contain a valid RTSS compatibility export." }
    $InstalledPyInstaller = & $PythonExe -c "import pathlib, PyInstaller; print(pathlib.Path(PyInstaller.__file__).resolve().parent)"
    if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($InstalledPyInstaller)) {
        throw "Could not locate the installed PyInstaller package."
    }
    $InstalledBootloader = Join-Path $InstalledPyInstaller "bootloader\Windows-64bit-intel\runw.exe"
    if (!(Test-Path $InstalledBootloader)) { throw "The installed windowed PyInstaller bootloader was not found." }
    Copy-Item -LiteralPath $CustomBootloader -Destination $InstalledBootloader -Force

   Write-Host "`n[5/7] Generating application assets..." -ForegroundColor Yellow
$env:PYTHONIOENCODING = "utf-8"
& $PythonExe (Join-Path $Root "make_assets.py")
if ($LASTEXITCODE -ne 0) { throw "Asset generation failed." }

    Write-Host "`n[6/7] Building standalone KRAI PLAYER files..." -ForegroundColor Yellow
    if (Test-Path $DistDir) { Remove-Item $DistDir -Recurse -Force }
    if (Test-Path $BuildDir) { Remove-Item $BuildDir -Recurse -Force }
    $addAssets = "assets;assets"
   $addVlc = "$($VlcDir);vlc"
    & $PythonExe -m PyInstaller --noconfirm --clean --windowed --onedir --name KRAI_PLAYER --icon (Join-Path $Root "assets\krai.ico") --add-data $addAssets --add-data $addVlc --collect-all PySide6 --collect-all shiboken6 --collect-all mutagen --collect-all soundcard --collect-all numpy --collect-all pycaw --collect-all comtypes --hidden-import vlc (Join-Path $Root "main.py")
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed." }
    $appExe = Join-Path $DistDir "KRAI_PLAYER\KRAI_PLAYER.exe"
    if (!(Test-Path $appExe)) { throw "PyInstaller did not create KRAI_PLAYER.exe." }

    & $PythonExe $PeVerifyScript $appExe "KRAI_PLAYER.exe"
    if ($LASTEXITCODE -ne 0) { throw "KRAI_PLAYER.exe is missing the RTSS compatibility export." }
    $appVlcDir = Join-Path $DistDir "KRAI_PLAYER\vlc"

if (Test-Path $appVlcDir) {
    Remove-Item $appVlcDir -Recurse -Force
}

New-Item -ItemType Directory -Force -Path $appVlcDir | Out-Null

Copy-Item -Path (Join-Path $VlcDir "*") -Destination $appVlcDir -Recurse -Force

if (!(Test-Path (Join-Path $appVlcDir "libvlc.dll"))) {
    throw "VLC copy failed: libvlc.dll is missing."
}

if (!(Test-Path (Join-Path $appVlcDir "plugins"))) {
    throw "VLC copy failed: plugins folder is missing."
}

Write-Host "VLC runtime successfully copied into application." -ForegroundColor Green

    Write-Host "Running frozen EXE startup smoke test..." -ForegroundColor Yellow
    $PreviousQtPlatform = $env:QT_QPA_PLATFORM
    $env:QT_QPA_PLATFORM = "offscreen"
    try {
        & $appExe --smoke-test
        if ($LASTEXITCODE -ne 0) {
            throw "Frozen EXE startup smoke test failed with exit code $LASTEXITCODE."
        }
    }
    finally {
        if ($null -eq $PreviousQtPlatform) {
            Remove-Item Env:QT_QPA_PLATFORM -ErrorAction SilentlyContinue
        }
        else {
            $env:QT_QPA_PLATFORM = $PreviousQtPlatform
        }
    }

    Write-Host "`n[7/7] Preparing Inno Setup and compiling the offline installer..." -ForegroundColor Yellow
    $iscc = Join-Path $InnoDir "ISCC.exe"
    if (!(Test-Path $iscc)) {
        $innoSetup = Join-Path $Tools "innosetup.exe"
        Download-File -Url "https://github.com/jrsoftware/issrc/releases/download/is-7_1_1/innosetup-7.1.1-x64.exe" -Path $innoSetup -MinimumBytes 5000000 -ChecksumUrl "https://github.com/jrsoftware/issrc/releases/download/is-7_1_1/innosetup-7.1.1-x64.exe.issig" -ChecksumPattern "(?i)file-hash\\s+(?<hash>[0-9a-f]{64})"
        $proc = Start-Process -FilePath $innoSetup -ArgumentList @('/VERYSILENT','/SUPPRESSMSGBOXES','/NORESTART',"/DIR=`"$InnoDir`"") -Wait -PassThru
        if ($proc.ExitCode -ne 0 -and !(Test-Path $iscc)) { throw "Inno Setup installation failed: $($proc.ExitCode)" }
    }
    if (!(Test-Path $iscc)) {
        $found = Get-ChildItem -Path $Tools -Filter "ISCC.exe" -Recurse | Select-Object -First 1
        if ($found) { $iscc = $found.FullName }
    }
    if (!(Test-Path $iscc)) { throw "Inno Setup compiler was not found." }
    & $iscc (Join-Path $Root "installer\KRAI_Setup.iss")
    if ($LASTEXITCODE -ne 0) { throw "Inno Setup compilation failed." }
    $installer = Join-Path $ReleaseDir "KRAI_Setup.exe"
    if (!(Test-Path $installer)) { throw "Installer file was not created." }
    Write-Host "`nBUILD COMPLETED SUCCESSFULLY!" -ForegroundColor Green
    Write-Host "Offline installer: $installer" -ForegroundColor Green
    Write-Host ("Size: {0:N1} MB" -f ((Get-Item $installer).Length / 1MB))
    Write-Host "The target PC does NOT need Python, VLC, pip, or internet access."
    exit 0
} catch {
    Write-Host "`nBUILD ERROR: $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "Build cache is preserved in .build_tools. Fix the issue and run the BAT file again."
    exit 1
}

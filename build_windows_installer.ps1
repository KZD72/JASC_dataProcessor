# Build with the Python environment in which JASC already runs. No system installs.
[CmdletBinding()]
param(
    [string]$PythonExe = $env:JASC_BUILD_PYTHON,
    [string]$PyInstallerTools = "",
    [string]$Makensis = "",
    [string]$Version = "0.1.0",
    [switch]$DownloadTools,
    [switch]$SkipBundle,
    [switch]$TestInstall
)
$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest
$projectRoot = $PSScriptRoot
$buildDirectory = Join-Path $projectRoot "artifacts/windows_installer"
$outputDirectory = Join-Path $projectRoot "output/installers"
New-Item -ItemType Directory -Path $buildDirectory, $outputDirectory -Force | Out-Null
if (-not $PythonExe) {
    $command = Get-Command python.exe -ErrorAction SilentlyContinue
    if (-not $command -or $command.Source -like '*WindowsApps*') {
        throw 'Pass -PythonExe with the existing working Python interpreter path.'
    }
    $PythonExe = $command.Source
}
if (-not $PyInstallerTools) {
    $localTools = Join-Path $projectRoot "artifacts/build_tools"
    if (Test-Path -LiteralPath (Join-Path $localTools 'PyInstaller')) { $PyInstallerTools = $localTools }
}

function Invoke-Python {
    param([string[]]$PythonArguments)
    & $PythonExe -B @PythonArguments
    if ($LASTEXITCODE -ne 0) { throw "Python step failed: $PythonArguments" }
}

# Portable, pinned compiler. SHA-256 is published in the MacPorts NSIS Portfile.
$nsisRoot = Join-Path $projectRoot "artifacts/nsis_tools/nsis-3.12"
if (-not $Makensis) { $Makensis = Join-Path $nsisRoot "makensis.exe" }
if (-not (Test-Path -LiteralPath $Makensis)) {
    if (-not $DownloadTools) { throw "NSIS is missing. Supply -Makensis or use -DownloadTools." }
    $archivePath = Join-Path $projectRoot "artifacts/nsis_tools/nsis-3.12.zip"
    New-Item -ItemType Directory -Path (Split-Path $archivePath) -Force | Out-Null
    Invoke-WebRequest -Uri 'https://distfiles.macports.org/nsis/nsis-3.12.zip' -OutFile $archivePath -UseBasicParsing
    if ((Get-FileHash -LiteralPath $archivePath -Algorithm SHA256).Hash -ne '56581f90db321581c5381193d796fffcf2d24b2f8fed2160a6c6a3baa67f2c4f') {
        throw 'The NSIS archive failed SHA-256 verification.'
    }
    Expand-Archive -LiteralPath $archivePath -DestinationPath (Split-Path $nsisRoot) -Force
}
$Makensis = (Resolve-Path -LiteralPath $Makensis).Path

$vendorDirectory = Join-Path $buildDirectory "vendor_licenses"
New-Item -ItemType Directory -Path $vendorDirectory -Force | Out-Null
$runtimePythonVersion = (& $PythonExe -B -c 'import platform; print(platform.python_version())').Trim()
$runtimeQtVersion = (& $PythonExe -B -c "from importlib.metadata import version; print(version('PySide6'))").Trim()
$upstreamNotices = @{
    'Python-LICENSE.txt' = "https://raw.githubusercontent.com/python/cpython/v$runtimePythonVersion/LICENSE"
    'Qt-LGPL-3.0.txt' = "https://raw.githubusercontent.com/qt/qtbase/v$runtimeQtVersion/LICENSES/LGPL-3.0-only.txt"
    'GCC-runtime-exception.txt' = 'https://raw.githubusercontent.com/gcc-mirror/gcc/releases/gcc-15.2.0/COPYING.RUNTIME'
    'LGPL-2.1.txt' = 'https://raw.githubusercontent.com/gcc-mirror/gcc/releases/gcc-15.2.0/COPYING.LIB'
}
foreach ($notice in $upstreamNotices.GetEnumerator()) {
    $noticePath = Join-Path $vendorDirectory $notice.Key
    if (-not (Test-Path -LiteralPath $noticePath)) {
        if (-not $DownloadTools) { throw "Missing upstream notice $($notice.Key); use -DownloadTools once." }
        Invoke-WebRequest -Uri $notice.Value -OutFile $noticePath -UseBasicParsing
    }
}

$originalPythonPath = $env:PYTHONPATH
$originalNsisDir = $env:NSISDIR
Push-Location $projectRoot
try {
    Invoke-Python -PythonArguments @('-m', 'release_tools.windows_payload', 'prepare')
    if (-not $SkipBundle) {
        $bundleArguments = @('build_windows.py')
        if ($PyInstallerTools) { $bundleArguments += @('--tools', $PyInstallerTools) }
        Invoke-Python -PythonArguments $bundleArguments
    }
    Invoke-Python -PythonArguments @('-m', 'release_tools.windows_payload', 'stage', '--version', $Version)
    Invoke-Python -PythonArguments @('-m', 'release_tools.windows_verify', 'bundle')
    $env:NSISDIR = Split-Path $Makensis
    $setupPath = Join-Path $outputDirectory 'Setup.exe'
    & $Makensis /V2 /WX "/DPAYLOAD=$(Join-Path $projectRoot 'artifacts/standalone/JASC')" "/DBUILD_DIR=$buildDirectory" "/DOUTPUT_FILE=$setupPath" "/DVERSION=$Version" (Join-Path $projectRoot 'installer/JASC.nsi')
    if ($LASTEXITCODE -ne 0) { throw 'NSIS compilation failed.' }
    Invoke-Python -PythonArguments @('-m', 'release_tools.windows_verify', 'payload')
    if ($TestInstall) {
        Invoke-Python -PythonArguments @('-m', 'release_tools.windows_verify', 'install')
    }
    $hash = (Get-FileHash -LiteralPath $setupPath -Algorithm SHA256).Hash.ToLowerInvariant()
    "$hash  Setup.exe" | Set-Content -LiteralPath (Join-Path $outputDirectory 'Setup.exe.sha256') -Encoding ASCII
    Copy-Item -LiteralPath (Join-Path $projectRoot 'WINDOWS_INSTALL.txt') -Destination $outputDirectory -Force
    Copy-Item -LiteralPath (Join-Path $buildDirectory 'build-environment.json') -Destination $outputDirectory -Force
    Write-Output "Installer ready: $setupPath"
    Write-Output "SHA256: $hash"
} finally {
    Pop-Location
    $env:PYTHONPATH = $originalPythonPath
    $env:NSISDIR = $originalNsisDir
}

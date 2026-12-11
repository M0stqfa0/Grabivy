[CmdletBinding()]
param(
    [string]$Python,
    [string]$InnoCompiler,
    [switch]$SingleFile,
    [switch]$SkipInstaller,
    [switch]$InstallerOnly
)

$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
if (-not $Python) { $Python = Join-Path $project '.venv\Scripts\python.exe' }
$projectMetadata = Get-Content -LiteralPath (Join-Path $project 'pyproject.toml') -Raw
$versionMatch = [regex]::Match($projectMetadata, '(?m)^version\s*=\s*"([^"]+)"')
if (-not $versionMatch.Success) { throw 'Could not read the Pickup version.' }
$version = $versionMatch.Groups[1].Value
if ($InstallerOnly -and ($SingleFile -or $SkipInstaller)) {
    throw '-InstallerOnly must be used by itself.'
}

$buildDir = Join-Path $project 'build'
$output = Join-Path $project 'dist'
$release = Join-Path $project 'release'
$icon = Join-Path $project 'grabivy\assets\grabivy.ico'
$assets = Join-Path $project 'grabivy\assets'
$runtimeNotices = Join-Path $project 'installer\Third-Party-Notices.txt'
$appName = if ($SingleFile) { 'Grabivy-Portable' } else { 'Grabivy' }
$bundleMode = if ($SingleFile) { '--onefile' } else { '--onedir' }
$pyInstallerArgs = @(
    '-m', 'PyInstaller', '--noconfirm', '--noupx', '--windowed', $bundleMode,
    '--name', $appName, '--paths', $project, '--specpath', $buildDir,
    '--workpath', $buildDir, '--distpath', $output,
    '--copy-metadata', 'PySide6-Essentials',
    '--exclude-module', 'numpy',
    '--add-data', "${runtimeNotices}:licenses"
)
if (-not $InstallerOnly) {
    $numericVersion = [regex]::Match($version, '^\d+\.\d+\.\d+').Value
    if (-not $numericVersion) { throw 'The Windows version resource needs major, minor, and patch numbers.' }
    $versionTuple = $numericVersion.Replace('.', ', ') + ', 0'
    $notice = (Get-Content -LiteralPath (Join-Path $assets 'copyright.txt') -Raw -Encoding utf8).Trim()
    New-Item -ItemType Directory -Path $buildDir -Force | Out-Null
    $versionFile = Join-Path $buildDir "$appName-version.txt"
    @"
VSVersionInfo(
    ffi=FixedFileInfo(filevers=($versionTuple), prodvers=($versionTuple), mask=0x3f,
                      flags=0, OS=0x40004, fileType=1, subtype=0, date=(0, 0)),
    kids=[
        StringFileInfo([StringTable('040904B0', [
            StringStruct('CompanyName', 'Mostafa Yasser (M0stqfa)'),
            StringStruct('FileDescription', 'Pickup Download Manager'),
            StringStruct('FileVersion', '$version'),
            StringStruct('LegalCopyright', '$notice'),
            StringStruct('OriginalFilename', '$appName.exe'),
            StringStruct('ProductName', 'Pickup Download Manager'),
            StringStruct('ProductVersion', '$version'),
        ])]),
        VarFileInfo([VarStruct('Translation', [1033, 1200])]),
    ],
)
"@ | Set-Content -LiteralPath $versionFile -Encoding utf8
    $pyInstallerArgs += @('--version-file', $versionFile)
    if ($SingleFile) {
        $portableMarker = Join-Path $buildDir 'grabivy-portable-build'
        Set-Content -LiteralPath $portableMarker -Value 'portable' -Encoding ascii
        $pyInstallerArgs += @('--add-data', "${portableMarker}:.")
    }
    if (Test-Path -LiteralPath $icon -PathType Leaf) {
        $pyInstallerArgs += @('--icon', $icon)
    }
    if (Test-Path -LiteralPath $assets -PathType Container) {
        $pyInstallerArgs += @('--add-data', "${assets}:grabivy/assets")
    }
    $pyInstallerArgs += (Join-Path $project 'grabivy\__main__.py')

    & $Python @pyInstallerArgs
    if ($LASTEXITCODE -ne 0) { throw 'PyInstaller did not produce a usable bundle.' }
}
if ($SingleFile -or $SkipInstaller) { return }

if (-not $InnoCompiler) {
    $compilerDirs = @(
        (Join-Path $project '.build-tools\inno'),
        (Join-Path ${env:ProgramFiles(x86)} 'Inno Setup 6'),
        (Join-Path $env:ProgramFiles 'Inno Setup 6'),
        (Join-Path $env:LOCALAPPDATA 'Programs\Inno Setup 6')
    )
    foreach ($directory in $compilerDirs) {
        $candidate = Join-Path $directory 'ISCC.exe'
        if (Test-Path -LiteralPath $candidate -PathType Leaf) { $InnoCompiler = $candidate; break }
    }
    if (-not $InnoCompiler) {
        $InnoCompiler = (Get-Command ISCC.exe -CommandType Application -ErrorAction SilentlyContinue).Source
    }
}
if (-not $InnoCompiler) { throw 'ISCC.exe was unavailable. Install Inno Setup 6 or supply -InnoCompiler.' }

New-Item -ItemType Directory -Force -Path $release | Out-Null
$bundle = Join-Path $output 'Grabivy'
if (-not (Test-Path -LiteralPath (Join-Path $bundle 'Grabivy.exe') -PathType Leaf)) {
    throw 'No standalone Pickup bundle was found. Run the full build first.'
}
$compilerArgs = @("/O$release", "/DMyAppVersion=$version", "/DBundleDir=$bundle")
if (Test-Path -LiteralPath $icon -PathType Leaf) { $compilerArgs += "/DIconFile=$icon" }
$compilerArgs += (Join-Path $project 'installer\Grabivy.iss')
& $InnoCompiler @compilerArgs
if ($LASTEXITCODE -ne 0) { throw 'Inno Setup did not create an installer.' }

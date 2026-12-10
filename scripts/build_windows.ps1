[CmdletBinding()]
param(
    [string]$Python,
    [string]$ToolsDirectory,
    [string]$InnoCompiler,
    [switch]$SingleFile,
    [switch]$SkipInstaller,
    [switch]$InstallerOnly
)

$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
if (-not $Python) { $Python = Join-Path $project '.venv\Scripts\python.exe' }
if (-not $ToolsDirectory) { $ToolsDirectory = Join-Path $project '.build-tools\bin' }
$projectMetadata = Get-Content -LiteralPath (Join-Path $project 'pyproject.toml') -Raw
$versionMatch = [regex]::Match($projectMetadata, '(?m)^version\s*=\s*"([^"]+)"')
if (-not $versionMatch.Success) { throw 'Could not read the StreamVault version.' }
$version = $versionMatch.Groups[1].Value
if ($InstallerOnly -and ($SingleFile -or $SkipInstaller)) {
    throw '-InstallerOnly must be used by itself.'
}

function Find-Tool([string]$Name) {
    $candidate = Join-Path $ToolsDirectory $Name
    if (-not (Test-Path -LiteralPath $candidate -PathType Leaf)) {
        $command = Get-Command $Name -CommandType Application -ErrorAction SilentlyContinue
        if (-not $command) { throw "Required build tool $Name was unavailable in $ToolsDirectory or on PATH." }
        $candidate = $command.Source
    }
    $file = Get-Item -LiteralPath $candidate
    if ($file.LinkType -eq 'SymbolicLink') { return $file.Target }
    return $file.FullName
}

$tools = @('ffmpeg.exe', 'ffprobe.exe', 'deno.exe', 'yt-dlp.exe')
$buildDir = Join-Path $project 'build'
$output = Join-Path $project 'dist'
$release = Join-Path $project 'release'
$icon = Join-Path $project 'streamvault\assets\streamvault.ico'
$assets = Join-Path $project 'streamvault\assets'
$runtimeNotices = Join-Path $project 'installer\Third-Party-Notices.txt'
$runtimeLicenses = Join-Path (Split-Path -Parent $ToolsDirectory) 'licenses'
$appName = if ($SingleFile) { 'StreamVault-Portable' } else { 'StreamVault' }
$bundleMode = if ($SingleFile) { '--onefile' } else { '--onedir' }
$pyInstallerArgs = @(
    '-m', 'PyInstaller', '--noconfirm', '--noupx', '--windowed', $bundleMode,
    '--name', $appName, '--paths', $project, '--specpath', $buildDir,
    '--workpath', $buildDir, '--distpath', $output,
    '--copy-metadata', 'gallery-dl', '--copy-metadata', 'yt-dlp',
    '--copy-metadata', 'yt-dlp-ejs', '--copy-metadata', 'PySide6-Essentials',
    '--collect-all', 'gallery_dl', '--collect-all', 'yt_dlp', '--collect-all', 'yt_dlp_ejs',
    '--add-data', "${runtimeNotices}:licenses"
)
if (-not $InstallerOnly) {
    foreach ($tool in $tools) {
        $path = Find-Tool $tool
        $pyInstallerArgs += @('--add-binary', "${path}:bin")
    }
    $galleryTool = Join-Path $ToolsDirectory 'gallery-dl.exe'
    if (Test-Path -LiteralPath $galleryTool -PathType Leaf) {
        $galleryTool = (Get-Item -LiteralPath $galleryTool).FullName
        $pyInstallerArgs += @('--add-binary', "${galleryTool}:bin")
    }
    if (Test-Path -LiteralPath $runtimeLicenses -PathType Container) {
        $pyInstallerArgs += @('--add-data', "${runtimeLicenses}:licenses")
    }
    if (Test-Path -LiteralPath $icon -PathType Leaf) {
        $pyInstallerArgs += @('--icon', $icon)
    }
    if (Test-Path -LiteralPath $assets -PathType Container) {
        $pyInstallerArgs += @('--add-data', "${assets}:streamvault/assets")
    }
    $pyInstallerArgs += (Join-Path $project 'streamvault\__main__.py')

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
$bundle = Join-Path $output 'StreamVault'
if (-not (Test-Path -LiteralPath (Join-Path $bundle 'StreamVault.exe') -PathType Leaf)) {
    throw 'No standalone StreamVault bundle was found. Run the full build first.'
}
$compilerArgs = @("/O$release", "/DMyAppVersion=$version", "/DBundleDir=$bundle")
if (Test-Path -LiteralPath $icon -PathType Leaf) { $compilerArgs += "/DIconFile=$icon" }
$compilerArgs += (Join-Path $project 'installer\StreamVault.iss')
& $InnoCompiler @compilerArgs
if ($LASTEXITCODE -ne 0) { throw 'Inno Setup did not create an installer.' }

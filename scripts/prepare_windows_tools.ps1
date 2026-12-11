[CmdletBinding()]
param([switch]$SkipCompiler, [switch]$CompilerOnly)

$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
$tools = Join-Path $project '.build-tools'
$downloads = Join-Path $tools 'downloads'
$bin = Join-Path $tools 'bin'
$licenses = Join-Path $tools 'licenses'
New-Item -ItemType Directory -Path $downloads, $bin, $licenses -Force | Out-Null

function Get-VerifiedDownload([string]$Uri, [string]$Name, [string]$Sha256) {
    $destination = Join-Path $downloads $Name
    if ((Test-Path -LiteralPath $destination -PathType Leaf) -and
        ((Get-FileHash -LiteralPath $destination -Algorithm SHA256).Hash -eq $Sha256)) {
        return $destination
    }
    & curl.exe --fail --location --retry 2 --output $destination $Uri
    if ($LASTEXITCODE -ne 0) { throw "Could not download $Name." }
    if ((Get-FileHash -LiteralPath $destination -Algorithm SHA256).Hash -ne $Sha256) {
        throw "SHA-256 verification failed for $Name. Discard the file before running it."
    }
    return $destination
}

function Save-Notice([string]$Uri, [string]$Name) {
    & curl.exe --silent --show-error --fail --location --retry 2 --output (Join-Path $licenses $Name) $Uri
    if ($LASTEXITCODE -ne 0) { throw "Could not download the upstream notice $Name." }
}

if (-not $CompilerOnly) {
    $ytDlp = Get-VerifiedDownload `
        'https://github.com/yt-dlp/yt-dlp/releases/download/2026.12.06/yt-dlp.exe' 'yt-dlp.exe' `
        'ac8abef21e2c2a6a341cff7969b05497aad40390b22beb5ab1bd1cdcf8792df5'
    Copy-Item -LiteralPath $ytDlp -Destination (Join-Path $bin 'yt-dlp.exe') -Force
    Save-Notice 'https://raw.githubusercontent.com/yt-dlp/yt-dlp/2026.12.06/THIRD_PARTY_LICENSES.txt' 'yt-dlp-Third-Party-Licenses.txt'

    $deno = Get-VerifiedDownload `
        'https://github.com/denoland/deno/releases/download/v2.9.9/deno-x86_64-pc-windows-msvc.zip' 'deno.zip' `
        'efdeb5d780faba02b4af2dddaaae6b360c188f97f0e43774df56e0240b7aeade'
    Expand-Archive -LiteralPath $deno -DestinationPath $bin -Force
    Save-Notice 'https://raw.githubusercontent.com/denoland/deno/v2.9.9/LICENSE.md' 'Deno-License.md'

    $ffmpeg = Get-VerifiedDownload `
        'https://github.com/GyanD/codexffmpeg/releases/download/9.1/ffmpeg-9.1-full_build-shared.7z' 'ffmpeg-9.1-shared.7z' `
        '6bc6f09cd4379ed914489728044c1e0115861a9d47f7a1c07d71b8bec02708d7'
    $ffmpegRoot = Join-Path $tools 'ffmpeg-9.1'
    $ffmpegFolder = Join-Path $ffmpegRoot 'ffmpeg-9.1-full_build-shared'
    New-Item -ItemType Directory -Path $ffmpegRoot -Force | Out-Null
    & tar.exe -xf $ffmpeg -C $ffmpegRoot
    if ($LASTEXITCODE -ne 0) { throw 'Could not extract the shared FFmpeg tools.' }
    $ffmpegBin = Join-Path $ffmpegFolder 'bin'
    Copy-Item -LiteralPath (Join-Path $ffmpegBin 'ffmpeg.exe'), (Join-Path $ffmpegBin 'ffprobe.exe') -Destination $bin -Force
    Get-ChildItem -LiteralPath $ffmpegBin -Filter '*.dll' | Copy-Item -Destination $bin -Force
    Copy-Item -LiteralPath (Join-Path $ffmpegFolder 'LICENSE') -Destination (Join-Path $licenses 'FFmpeg-LICENSE') -Force

    try {
        $gallery = Get-VerifiedDownload `
            'https://codeberg.org/mikf/gallery-dl/releases/download/v1.32.22/gallery-dl.exe' 'gallery-dl.exe' `
            '93b935caee40296ce1d0a0498bd8cd711d9da77502e7c213bef2db6e1a9655b7'
        Copy-Item -LiteralPath $gallery -Destination (Join-Path $bin 'gallery-dl.exe') -Force
    } catch {
        Write-Warning 'The standalone gallery-dl binary was unavailable. The build will use its bundled Python module.'
    }
    Save-Notice 'https://raw.githubusercontent.com/mikf/gallery-dl/v1.32.22/LICENSE' 'gallery-dl-LICENSE'
}

if (-not $SkipCompiler) {
    $setup = Get-VerifiedDownload `
        'https://github.com/jrsoftware/issrc/releases/download/is-6_7_3/innosetup-6.7.3.exe' 'innosetup.exe' `
        '9c73c3bae7ed48d44112a0f48e66742c00090bdb5bef71d9d3c056c66e97b732'
    $compilerDir = Join-Path $tools 'inno'
    if (-not (Test-Path -LiteralPath (Join-Path $compilerDir 'ISCC.exe') -PathType Leaf)) {
        $compilerLog = Join-Path $tools 'inno-install.log'
        $arguments = @('/PORTABLE=1', '/VERYSILENT', '/SUPPRESSMSGBOXES', '/NORESTART',
            ('/DIR="{0}"' -f $compilerDir), ('/LOG="{0}"' -f $compilerLog))
        $setupProcess = Start-Process -FilePath $setup -ArgumentList $arguments -Wait -PassThru -WindowStyle Hidden
        if ($setupProcess.ExitCode -ne 0) { throw "The portable Inno Setup compiler failed to install. See $compilerLog." }
    }
}

Write-Host "Build tools are ready in $tools."

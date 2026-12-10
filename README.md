# Grabivy

Grabivy is a Windows desktop app for downloading and organizing accessible media. It runs locally and does not require a Grabivy account, server, subscription, or paid API.

Get the Windows installer or the portable executable from [GitHub Releases](https://github.com/M0stqfa0/Grabivy/releases).

## Use the app

1. Paste or drop a media URL in **Downloads**, or use **Add links** to enter a batch.
   Select **Analyze** to inspect the links.
2. Select a quality or audio format and choose items when the link contains a playlist.
3. Review the estimated transfer, final file size, and peak disk use. Select the destination and queue the download.
4. Open the completed file from Downloads or History. Interrupted downloads can be retried from the queue.

Use **Converter** for local video and audio files. **Statistics** shows tracked
transfer usage and includes a manual storage calculator.

Use **Light** or **Dark** in the sidebar to switch appearance immediately. Grabivy
remembers your choice when it restarts.

The app can handle direct media files and links recognized by its yt-dlp and gallery-dl engines. The available actions depend on the individual URL and the formats exposed by the site. Playlist and gallery extraction can depend on what is publicly accessible. Grabivy handles accessible downloads without bypassing DRM or sign-in restrictions.

Size estimates use source metadata when available and may differ from the final transfer or file size. Processing can require temporary disk space in addition to the final file. Only app-tracked transfers contribute to Grabivy’s usage figures. The monthly limit stops the queue from starting new jobs after the limit is reached and lets active transfers finish.

## Windows packages

- Open `release/Grabivy-Setup.exe` for a per-user installation and Start menu shortcut.
- Run `dist/Grabivy/Grabivy.exe` from the unpacked standalone folder, keeping `_internal` alongside it.
- For a single executable, run `dist/Grabivy-Portable.exe`. It unpacks its runtime on launch and can take longer to start.

The Windows packages target x64 Windows 10 version 1809 or later and Windows 11. They bundle the application runtime and media tooling. The app stores its queue, preferences, and history in the current Windows user’s application data directory. Downloads go to the selected destination.

## Project layout

| Path | Contents |
| --- | --- |
| [grabivy/](grabivy/) | Desktop UI, media engines, queue, and local converter |
| [tests/](tests/) | Engine, queue, and desktop workflow tests |
| [scripts/](scripts/) | Windows dependency preparation and packaging |
| [installer/](installer/) | Inno Setup configuration and runtime notices |
| [docs/RELEASING.md](docs/RELEASING.md) | Windows release checklist |

## Run from source

Run these commands in PowerShell with 64-bit Python 3.11 or later.

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e '.[dev,build]'
.\.venv\Scripts\python.exe -m grabivy
```

For source runs, make FFmpeg and FFprobe available on `PATH` or in the project’s `bin` directory. The preparation script below sets up Deno and the download engine executables under `.build-tools/bin`, which Grabivy also searches during development. The Windows packages include these tools.

Run the tests with `.\.venv\Scripts\python.exe -m pytest` from the project directory.

## Build the Windows packages

The build machine needs x64 Python and compatible Windows FFmpeg and FFprobe binaries. Use the environment from the source setup above. The preparation script downloads the versioned yt-dlp, gallery-dl, Deno, and Inno Setup tools into `.build-tools` after checking their SHA-256 hashes.

```powershell
.\scripts\prepare_windows_tools.ps1
.\scripts\build_windows.ps1
.\scripts\build_windows.ps1 -SingleFile
```

`build_windows.ps1 -SkipInstaller` builds just the standalone folder. `build_windows.ps1 -InstallerOnly` packages an existing standalone folder. Use `-ToolsDirectory` to supply different runtime executables and `-InnoCompiler` to supply a different Inno Setup 6 compiler. Runtime notices and any extra license files under `.build-tools/licenses` are included with the application. The packages created by this script are unsigned.

See the [changelog](CHANGELOG.md) for release history and the [release checklist](docs/RELEASING.md) for publishing updates.

Copyright © 2026 Mostafa Yasser (M0stqfa). See [Grabivy copyright](COPYRIGHT.md) and [third-party notices](installer/Third-Party-Notices.txt).

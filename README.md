# Pickup Download Manager

Pickup is a Windows download manager for direct files, media, playlists, and BitTorrent. It runs locally and does not require an account, server, subscription, or paid API.

Get the Windows installer or the portable executable from [GitHub Releases](https://github.com/M0stqfa0/Pickup-Download-Manager/releases).

## Use the app

1. Paste or drop a file, media, or playlist URL in **Downloads**, or use **Add multiple** to enter a batch.
   Select **Add link** to inspect a URL.
2. Keep the original format for direct files. For media pages, select a quality or audio format and choose items when the link contains a playlist.
3. Review the estimated transfer, final file size, and peak disk use. Select the destination and queue the download.
4. Switch between **Active**, **Queued**, and **Paused** in the sidebar. Use the queue toolbar to pause or resume all eligible downloads or set the speed limit for newly started transfers. Use **History** to find completed downloads and retry failures. Byte-for-byte continuation depends on the file server.

Enable **Automatically download direct file links copied to the clipboard** in **Settings** and save. When Pickup is running, copied HTTP or HTTPS links that resolve to direct files enter the queue using the default destination. Enable **Keep downloads running in the system tray** to keep detection active when the window is closed. Use **Media grabber** to open the link input for media pages and playlists.

Pickup closes to the Windows notification area by default. Open it again from the tray or its shortcut. Choose **Quit** from the tray menu to exit.

The Windows app downloads the tools it needs for media analysis, playlists, galleries, or conversion on first use. Pickup verifies those downloads and caches them per Windows user. Direct HTTP and HTTPS downloads and clipboard capture work before the media cache is set up.

### Torrents

Paste a magnet or torrent URL into **Downloads** and select **Add link**. Select **Open torrent** to browse for local `.torrent` files, or drop them onto the window. Review the torrent and destination before queuing. Multi-file torrents appear as one queue entry and keep their folder structure.

Pickup downloads and verifies the aria2 engine on the first torrent transfer. BitTorrent v1 sources support pause, resume, retry, and the queue's speed limit. BitTorrent v2-only torrents are unsupported. Pickup can upload pieces to peers during a transfer and stops seeding when it finishes. Clipboard auto-download applies to direct files and does not start a peer-to-peer transfer.

Use **Converter** for local video and audio files. **Statistics** shows tracked
transfer usage and includes a manual storage calculator.

New installs start in **Dark**. Use **Light** or **Dark** in the sidebar to switch appearance. Pickup remembers your choice when it restarts.

The app handles direct HTTP and HTTPS files and media pages recognized by yt-dlp and gallery-dl. Site support depends on the URL, accessible formats, and extractor support. Playlist and gallery extraction can depend on what is publicly accessible. Pickup handles accessible downloads without bypassing DRM or sign-in restrictions.

Size estimates use source metadata when available and may differ from the final transfer or file size. Processing can require temporary disk space in addition to the final file. Only app-tracked transfers contribute to Pickup’s usage figures. The monthly limit stops the queue from starting new jobs after the limit is reached and lets active transfers finish.

## Windows packages

Pickup Download Manager is the new name for Grabivy. Existing installations can upgrade in place and keep their settings, queue, and history.

- Open `release/Grabivy-Setup.exe` for a per-user installation and Start menu shortcut.
- Run `dist/Grabivy/Grabivy.exe` from the unpacked standalone folder, keeping `_internal` alongside it.
- For a single executable, run `dist/Grabivy-Portable.exe`. It unpacks its runtime on launch and can take longer to start.

Both release downloads use their previous filenames so older versions can find them through **Check for updates**.

The Windows packages target x64 Windows 10 version 1809 or later and Windows 11. They bundle the application runtime. The app stores its queue, preferences, history, and media tools in the current Windows user’s application data directory. Downloads go to the selected destination.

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
.\.venv\Scripts\python.exe -m pip install -e '.[dev,build,media]'
.\.venv\Scripts\python.exe -m grabivy
```

For source runs, `scripts\prepare_windows_tools.ps1 -SkipCompiler` prepares the media executables under `.build-tools/bin`. Pickup also searches the project’s `bin` directory and `PATH`.

Run the tests with `.\.venv\Scripts\python.exe -m pytest` from the project directory.

## Build the Windows packages

The build machine needs x64 Python with the project’s `build` extra. Use the preparation script to install the local Inno Setup compiler.

```powershell
.\scripts\prepare_windows_tools.ps1 -CompilerOnly
.\scripts\build_windows.ps1
.\scripts\build_windows.ps1 -SingleFile
```

`build_windows.ps1 -SkipInstaller` builds just the standalone folder. `build_windows.ps1 -InstallerOnly` packages an existing standalone folder. Use `-InnoCompiler` to supply a different Inno Setup 6 compiler. The packages created by this script are unsigned.

See the [changelog](CHANGELOG.md) for release history and the [release checklist](docs/RELEASING.md) for publishing updates.

Copyright © 2026 Mostafa Yasser (M0stqfa). See [Pickup copyright](COPYRIGHT.md) and [third-party notices](installer/Third-Party-Notices.txt).

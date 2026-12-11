# Changelog

## 0.5.3

- **Check for updates** retries temporary connection or GitHub failures once and explains when GitHub rate-limits the check.
- Clicking controls such as the sidebar buttons and History table no longer draws a focus outline. The selected sidebar item keeps its blue left marker.

## 0.5.2

- Fresh installations use the Pickup folder, and new downloads default to Downloads/Pickup. Existing settings and download history carry over.
- Windows downloads are named `PDM-Setup.exe` and `PDM-Portable.exe`. The updater supports the new names and earlier release names.

## 0.5.1

- The Downloads screen now calls out YouTube videos and full playlists. Use **Video & playlists** to jump to the link field.
- On first use, Pickup shows which media tool it is downloading, verifying, or installing. A percentage appears when the download size is known.
- **Check for updates** recognizes both Pickup and Grabivy filenames. The Windows downloads are named `Pickup-Setup.exe` and `Pickup-Portable.exe`.

## 0.5.0

- Download BitTorrent v1 from magnet links, local `.torrent` files, and torrent URLs. Open or drop torrent files in Downloads, then review the destination and queue the transfer.
- Pause, resume after restart, retry, or cancel torrents from the same queue as direct files and media. Multi-file torrents retain their directory structure and appear as one download.
- Install and verify the aria2 engine on the first torrent transfer. Direct downloads, clipboard capture, and media workflows continue to use their existing paths. Torrent jobs can share pieces while active and stop seeding at completion.

## 0.4.0

- Introduced the Pickup Download Manager name. Existing settings, queue entries, and history carry over.
- Added a file-and-tray icon and redesigned graphite and cool-white themes. The status bar shows clipboard and tray state, and the sidebar has a Media grabber shortcut.
- Filter downloads by Active, Queued, or Paused, then see size, speed, ETA, progress, source, and destination in the queue. History includes a Failed filter.
- Pause or resume all eligible jobs together and set a per-download speed limit for transfers that start or resume.

## 0.3.0

- The Windows installer and portable app fetch and verify yt-dlp, gallery-dl, Deno, and FFmpeg on first use of the relevant media feature. Cached tools are reused. Direct downloads and clipboard capture work with an empty tool cache.
- Closing the window keeps Grabivy in the notification area by default. Use the tray menu to reopen or quit, or reopen Grabivy from its shortcut.
- The installer shrank from 167.7 MiB to 34.9 MiB, and the portable executable from 193.1 MiB to 38.9 MiB.

## 0.2.0

- Queue direct HTTP and HTTPS downloads for archives, documents, installers, media, and other files, including extensionless links identified by the server. Direct downloads support pause, retry, and range resume when supported by the server.
- Enable **Automatically download direct file links copied to the clipboard** in Settings to detect and start file downloads while Grabivy runs, including in the system tray.
- The public release includes **Check for updates**, first implemented in the 0.1.1 draft. Media analysis remains available for supported sites, playlists, and galleries.
- Shared FFmpeg libraries and deduplicated media engines reduced the installer from 283.8 MiB to 167.7 MiB and the portable executable from 322.7 MiB to 193.1 MiB.

## 0.1.1

- Added **Check for updates** in Settings. The app checks the latest stable GitHub release and offers the matching Windows installer or portable download.
- This version remained a draft. The updater first shipped publicly in 0.2.0.

## 0.1.0

- Analyze single links or batches of direct media URLs, public videos, playlists, and galleries supported by the bundled extractors.
- Select formats and playlist items, and preview transfer size, final file size, and peak disk usage.
- Queue multiple downloads with progress, retries, pause and resume where applicable, and recovery after restart.
- Search download history, track data usage, calculate storage requirements, and convert local video and audio using the bundled FFmpeg tools.
- Offer links copied to the clipboard and optionally keep the app running in the Windows notification area. Set simultaneous downloads, per-download speed, and a monthly usage limit.
- Switch between cool light and dark themes from the sidebar. The Windows installer and portable executable include the runtime.

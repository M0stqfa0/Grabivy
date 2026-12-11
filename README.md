<p align="center">
  <img src="docs/images/pickup-icon.png" width="72" height="72" alt="">
</p>

<h1 align="center">Pickup Download Manager</h1>

<p align="center">
  Direct files, media, playlists, and torrents in one Windows queue.
</p>

<p align="center">
  <strong><a href="https://github.com/M0stqfa0/Pickup-Download-Manager/releases/latest/download/Grabivy-Setup.exe">Download for Windows</a></strong>
  &nbsp;·&nbsp;
  <a href="https://github.com/M0stqfa0/Pickup-Download-Manager/releases/latest/download/Grabivy-Portable.exe">Portable build</a>
  &nbsp;·&nbsp;
  <a href="https://github.com/M0stqfa0/Pickup-Download-Manager/releases">Release notes</a>
</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/pickup-dark.png">
  <source media="(prefers-color-scheme: light)" srcset="docs/images/pickup-light.png">
  <img src="docs/images/pickup-dark.png" width="1100" height="730" alt="Pickup’s Downloads page showing a sample queue with active, queued, and paused transfers, plus progress, speed, and time remaining.">
</picture>

## What you can download

| Source | How it works |
| --- | --- |
| **Direct links** | Paste ordinary HTTP or HTTPS file links, including extensionless links identified by the server. Enable clipboard auto-download to queue copied file links while Pickup runs in the tray. |
| **Media and playlists** | Inspect supported pages, choose video or audio formats, and select individual playlist or gallery items. Review size and disk estimates before queuing. |
| **BitTorrent** | Open a `.torrent` file or paste a magnet or torrent link. Pickup supports BitTorrent v1 and keeps multi-file torrents together in the queue. |

Pause, resume, prioritize, or retry transfers from the queue. Pickup can stay in the Windows tray when the window closes. Media and torrent engines install on first use, so direct file downloads can start right away. Pickup runs locally without an account.

## Get started

1. Run the installer or open the portable build on **Windows 10 or 11, x64**.
2. Paste or drop a link into **Downloads** and choose **Add link**, or use **Open torrent** to select a file.
3. Review the destination and queue the download. Find completed transfers in **History**.

Upgrading from Grabivy or Pickup 0.5.0 and earlier? Quit the app from its tray menu and get the latest installer or portable build from [Releases](https://github.com/M0stqfa0/Pickup-Download-Manager/releases/latest). Your existing queue, settings, and history carry over.

## Documentation

- [User guide](docs/USAGE.md) — clipboard and tray settings, playlists, torrents, and local conversion.
- [Development](docs/DEVELOPMENT.md) — source setup, tests, Windows packaging, and repository layout.
- [Changelog](CHANGELOG.md) — version history. [Release checklist](docs/RELEASING.md) — how Windows builds are verified and published.

Copyright © 2026 Mostafa Yasser (M0stqfa). See the [copyright notice](COPYRIGHT.md) and [third-party notices](installer/Third-Party-Notices.txt).

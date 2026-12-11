# Using Pickup

## Downloads

Paste or drop a direct file, media, playlist, or magnet link into **Downloads** and choose **Add link**. Use **Add multiple** to review a batch. Select a destination and queue the items you want.

Use the **Active**, **Queued**, and **Paused** filters to find transfers. The toolbar can pause or resume eligible jobs together and apply a per-download speed limit when a transfer starts or resumes. Use **History** to find completed transfers or retry failures. For direct downloads, resuming at the same byte depends on the server.

## Clipboard and system tray

In **Settings**, enable **Automatically download direct file links copied to the clipboard**, then save. While Pickup is running, copied HTTP or HTTPS links that resolve to direct files enter the queue using the default destination. Magnet links can be pasted for review.

Pickup closes to the Windows notification area by default. Open it from the tray or its shortcut. Choose **Quit** in the tray menu to exit. Change this behavior with **Keep downloads running in the system tray**.

## Media and playlists

Paste a YouTube video or playlist link into **Downloads**, or use **Video & playlists** to jump to the same link field. Choose a quality or audio format, then select the full playlist or just the items you want. Pickup uses yt-dlp and gallery-dl for media pages. Available formats depend on the site, the link, and extractor support.

Transfer size, final file size, and peak disk use are estimates based on available metadata. Processing may require space for temporary files as well as the final output. Pickup shows setup progress at the bottom of the window while it downloads, verifies, and installs media tools on first use. It caches the tools per Windows user.

## Torrents

Paste a magnet link or torrent URL and choose **Add link**. For local files, use **Open torrent** or drop one or more `.torrent` files into the window. Review the destination before queuing. A multi-file torrent appears as one download and keeps its folder structure.

Pickup downloads and verifies aria2 on the first torrent transfer. Sources must support BitTorrent v1. The queue supports pause, resume, retry, and speed limits. Pickup can upload pieces during a transfer and stops seeding when it finishes.

## Converter, statistics, and appearance

Use **Converter** to convert local video and audio. **Statistics** shows transfers tracked by Pickup and includes a storage calculator. The monthly usage limit holds new jobs after the threshold and lets active transfers finish.

Use **Light** or **Dark** in the sidebar to switch themes. Pickup remembers the choice and starts in Dark on new installs.

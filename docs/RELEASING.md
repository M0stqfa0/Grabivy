# Publishing a Windows release

Run these steps from the repository root on a Windows x64 build machine. Follow the [development setup](../README.md#run-from-source), including the build extras. The [Windows build setup](../README.md#build-the-windows-packages) covers FFmpeg and the bundled tools.

1. Update the version in [pyproject.toml](../pyproject.toml) and [grabivy/__init__.py](../grabivy/__init__.py). Add a matching entry to the [changelog](../CHANGELOG.md).
2. Run the test suite and commit the changes. Push the commit to the repository. Confirm the **Windows checks** run passes. If GitHub does not start a runner, use **Actions → Windows checks → Run workflow** to retry. Keep the local Windows test and smoke results with the release notes if the hosted runner remains unavailable.
3. Build and smoke-test both packages from that same commit. Use a clean Windows test machine when available.

```powershell
.\scripts\prepare_windows_tools.ps1 -CompilerOnly
.\scripts\build_windows.ps1
.\scripts\build_windows.ps1 -SingleFile
```

Run each stage before publishing.

| Stage | Verification |
| --- | --- |
| Direct files | Verify an extensionless file URL, pause/resume with an HTTP range, and fallback from HTML to media analysis. |
| Clipboard and queue | Copy a batch containing a file and a media page with the Pickup window hidden. Verify that the file completes once and appears in History. |
| Media tools | With an empty cache, open a playlist and verify that the required tools install and verify their checksums. Confirm a second analysis uses the cache. Test cancellation and a failed integrity check. |
| BitTorrent | Set `PICKUP_ARIA2_TEST` to the path of the pinned `aria2c.exe` and run `pytest tests/test_torrent.py`. Verify torrent metadata persists, a magnet downloads from a local peer, and a paused multi-file transfer resumes after restart. Verify first-use aria2 download with an empty tool cache. |
| Tray and packages | Run both packages with `--smoke-test`. Verify close-to-tray, reopening from the shortcut, and explicit Quit. Install, launch, and uninstall the setup package in a test location, then compare sizes with the previous version. |
| Rename upgrade | Check that the older updater finds both release assets. Open an existing Grabivy profile in Pickup and verify preferences, queue, partial downloads, and history. |

Use a clean Windows test machine when available. Treat a failed test or an older output file as a failed build.

4. Verify the active GitHub CLI account with `gh api user --jq .login`. Set the release tag below to the version you built and create a draft from the exact source commit. Attach both executables and their SHA-256 checksums.

```powershell
$tag = 'v0.1.0' # Replace with the version being released.
$commit = git rev-parse HEAD
$assets = @('release/Grabivy-Setup.exe', 'dist/Grabivy-Portable.exe')
Get-FileHash -LiteralPath $assets -Algorithm SHA256 |
    ForEach-Object { '{0}  {1}' -f $_.Hash.ToLowerInvariant(), (Split-Path -Leaf $_.Path) } |
    Set-Content -Encoding ascii release/SHA256SUMS.txt

gh release create $tag --draft --target $commit --title "Pickup Download Manager $tag" --notes-file CHANGELOG.md
if ($LASTEXITCODE -ne 0) { throw 'The release draft could not be created.' }
gh release upload $tag $assets release/SHA256SUMS.txt
if ($LASTEXITCODE -ne 0) { throw 'One or more assets failed to upload. Retry the missing uploads.' }
gh release view $tag --json assets,isDraft,url
```

For the release notes, you can pass a file containing only the current changelog entry.

Keep stable tags in the `vMAJOR.MINOR.PATCH` format and preserve both asset names. Older versions' **Check for updates** uses the published stable tag and the matching asset to select the download.

5. Confirm that the draft shows both executables and the checksum file, then publish it with `gh release edit $tag --draft=false`. Keep previous release tags and assets intact so users can download older versions.

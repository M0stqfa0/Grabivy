"""Select the matching Windows download from Pickup's latest stable release."""

import re

REPOSITORY = "M0stqfa0/Pickup-Download-Manager"
LATEST_RELEASE_API = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
PORTABLE_BUILD_MARKER = "pdm-portable-build"
_STABLE_VERSION = re.compile(r"(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}")


def available_update(
    release: object, current_version: str, *, portable: bool
) -> tuple[str, str | None] | None:
    """Return the newer version and its matching asset URL, if that asset is ready."""
    if (
        not isinstance(release, dict)
        or release.get("draft") is not False
        or release.get("prerelease") is not False
        or not isinstance(release.get("assets"), list)
    ):
        raise ValueError("Expected a published stable release.")

    tag = release.get("tag_name")
    if not isinstance(tag, str) or not tag.startswith("v") or not _STABLE_VERSION.fullmatch(tag[1:]):
        raise ValueError("Unexpected release tag.")
    version = tag[1:]
    if tuple(map(int, version.split("."))) <= tuple(map(int, current_version.split("."))):
        return None

    kind = "Portable" if portable else "Setup"
    for brand in ("PDM", "Pickup", "Grabivy"):
        name = f"{brand}-{kind}.exe"
        url = f"https://github.com/{REPOSITORY}/releases/download/{tag}/{name}"
        if any(
            isinstance(asset, dict)
            and asset.get("name") == name
            and asset.get("state") == "uploaded"
            and asset.get("browser_download_url") == url
            for asset in release["assets"]
        ):
            return version, url
    return version, None

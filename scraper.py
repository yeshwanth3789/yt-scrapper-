import json
import sys
import re
import requests


def extract_via_requests(url: str) -> dict:
    """Extract YouTube channel info by scraping the page HTML."""
    result = {}

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0.0.0 Safari/537.36"
        ),
        "Accept-Language": "en-US,en;q=0.9",
    }

    try:
        resp = requests.get(url, headers=headers, timeout=15)
        resp.raise_for_status()
        html = resp.text

        # --- Extract from channelMetadataRenderer (regex) ---
        match = re.search(r'"channelMetadataRenderer":\{"title":"([^"]+)"', html)
        if match:
            result["channel_name"] = match.group(1)

        match = re.search(r'"externalId":"(UC[A-Za-z0-9_-]+)"', html)
        if match:
            result["channel_id"] = match.group(1)

        # --- Extract from ytInitialData JSON (structured, more reliable) ---
        m = re.search(r"var ytInitialData\s*=\s*(\{.*?\});</script>", html, re.DOTALL)
        if m:
            data = json.loads(m.group(1))
            header = data.get("header", {})
            phr = (
                header.get("pageHeaderRenderer", {})
                .get("content", {})
                .get("pageHeaderViewModel", {})
            )
            metadata = phr.get("metadata", {}).get("contentMetadataViewModel", {})
            for row in metadata.get("metadataRows", []):
                for part in row.get("metadataParts", []):
                    txt = part.get("text", {}).get("content", "")
                    if not txt:
                        continue
                    txt_lower = txt.lower()
                    if "subscriber" in txt_lower:
                        result["subscribers"] = txt
                    elif "video" in txt_lower:
                        result["total_videos"] = txt

        # --- Fallback regex patterns if structured data didn't work ---
        if "subscribers" not in result:
            for pattern in [
                r'"subscriberCountText":\{"simpleText":"([^"]+)"',
                r'"subscriberCountText":\{[^}]*"content":"([^"]+)"',
            ]:
                match = re.search(pattern, html)
                if match:
                    result["subscribers"] = match.group(1)
                    break

    except requests.RequestException as e:
        print(f"Error fetching URL: {e}", file=sys.stderr)

    return result


def extract_via_ytdlp(url: str) -> dict:
    """Extract YouTube channel info using yt-dlp (more reliable)."""
    import yt_dlp

    result = {}
    # Point to the /videos tab for yt-dlp to read channel metadata
    channel_base = re.sub(r"/(featured|videos|shorts|playlists|community|about)/?$", "", url)
    videos_url = channel_base + "/videos"

    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "playlist_items": "1",  # fetch minimal to get metadata
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(videos_url, download=False)

        if info:
            result["channel_name"] = info.get("channel") or info.get("uploader")
            result["channel_id"] = info.get("channel_id")

            # yt-dlp sometimes provides follower count
            followers = info.get("channel_follower_count")
            if followers is not None:
                result["subscribers"] = _format_count(followers)

            # Playlist entry count = total videos
            playlist_count = info.get("playlist_count")
            if playlist_count is not None and playlist_count > 0:
                result["total_videos"] = str(playlist_count)

    except Exception as e:
        print(f"yt-dlp extraction error: {e}", file=sys.stderr)

    return result


def _format_count(n: int) -> str:
    """Format a number with commas (e.g., 1234567 -> '1,234,567')."""
    return f"{n:,}"


def get_exact_video_count(channel_id: str) -> str | None:
    """Get exact video count from the channel's uploads playlist."""
    # YouTube stores all uploads in playlist UU + channel_id[2:]
    uploads_playlist_id = "UU" + channel_id[2:]
    playlist_url = f"https://www.youtube.com/playlist?list={uploads_playlist_id}"

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0.0.0 Safari/537.36"
        ),
        "Accept-Language": "en-US,en;q=0.9",
    }

    try:
        resp = requests.get(playlist_url, headers=headers, timeout=15)
        resp.raise_for_status()
        html = resp.text

        m = re.search(r"var ytInitialData\s*=\s*(\{.*?\});</script>", html, re.DOTALL)
        if m:
            data = json.loads(m.group(1))
            sidebar = data.get("sidebar", {}).get("playlistSidebarRenderer", {})
            for item in sidebar.get("items", []):
                primary = item.get("playlistSidebarPrimaryInfoRenderer", {})
                for stat in primary.get("stats", []):
                    runs = stat.get("runs", [])
                    txt = "".join(r.get("text", "") for r in runs)
                    if "video" in txt.lower():
                        # Extract just the number (e.g., "5,164 videos" -> "5,164")
                        num = re.match(r"([\d,]+)", txt)
                        if num:
                            return num.group(1)
    except requests.RequestException as e:
        print(f"Error fetching uploads playlist: {e}", file=sys.stderr)

    return None


def extract_channel_info(url: str) -> dict:
    """Extract YouTube channel information, trying yt-dlp first then requests."""
    result = {
        "channel_name": "Not Available",
        "channel_id": "Not Available",
        "subscribers": "Not Available",
        "total_videos": "Not Available",
    }

    # Try yt-dlp first (most reliable)
    ytdlp_data = extract_via_ytdlp(url)
    for key, val in ytdlp_data.items():
        if val:
            result[key] = val

    # Fall back to requests scraping for any missing fields
    missing = [k for k, v in result.items() if v == "Not Available"]
    if missing:
        req_data = extract_via_requests(url)
        for key in missing:
            if key in req_data and req_data[key]:
                result[key] = req_data[key]

    # Get exact video count from the uploads playlist
    if result["channel_id"] != "Not Available":
        exact_count = get_exact_video_count(result["channel_id"])
        if exact_count:
            result["total_videos"] = exact_count

    return result


def main():
    if len(sys.argv) < 2:
        url = "https://www.youtube.com/@Prasadtechintelugu/featured"
    else:
        url = sys.argv[1]

    info = extract_channel_info(url)
    print(json.dumps(info, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

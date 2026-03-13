"""Extract subtitles for the latest video on a YouTube channel."""

import json
import re
import sys

import yt_dlp
from youtube_transcript_api import YouTubeTranscriptApi

CHANNEL_URL = "https://www.youtube.com/@Prasadtechintelugu/featured"
OUTPUT_FILE = "latest_video_subtitles.json"
SUBTITLES_NOT_AVAILABLE = [{"text": "Subtitles Not Available"}]


def build_videos_url(channel_url: str) -> str:
    """Normalize a channel URL and point it to the Videos tab."""
    channel_base = re.sub(
        r"/(featured|videos|shorts|playlists|community|about)/?$",
        "",
        channel_url.rstrip("/"),
    )
    return channel_base + "/videos"


def get_latest_video(channel_url: str) -> tuple[str | None, str | None, str | None]:
    """Return the latest video's title, URL, and ID from the Videos tab."""
    videos_url = build_videos_url(channel_url)
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "ignoreerrors": True,
        "playlist_items": "1",
    }

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(videos_url, download=False)

    if not info or not info.get("entries"):
        return None, None, None

    latest_entry = next((entry for entry in info["entries"] if entry), None)
    if not latest_entry:
        return None, None, None

    video_id = latest_entry.get("id")
    if not video_id:
        return None, None, None

    return (
        latest_entry.get("title") or "Not Available",
        f"https://www.youtube.com/watch?v={video_id}",
        video_id,
    )


def _segment_text(segment) -> str:
    """Extract caption text from transcript segment objects safely."""
    if hasattr(segment, "text"):
        return segment.text.strip()
    if isinstance(segment, dict):
        return str(segment.get("text", "")).strip()
    return ""


def get_latest_video_subtitles(video_id: str) -> list[dict[str, str]]:
    """Fetch captions for a video, preferring manual transcripts over generated ones."""
    try:
        api = YouTubeTranscriptApi()
        transcript_list = api.list(video_id)
        available_transcripts = list(transcript_list)

        if not available_transcripts:
            return SUBTITLES_NOT_AVAILABLE

        preferred_transcript = next(
            (transcript for transcript in available_transcripts if not transcript.is_generated),
            available_transcripts[0],
        )
        fetched_segments = preferred_transcript.fetch()

        subtitles = []
        for segment in fetched_segments:
            text = _segment_text(segment)
            if text:
                subtitles.append({"text": text})

        return subtitles or SUBTITLES_NOT_AVAILABLE
    except Exception as exc:
        print(f"[captions] {exc}", file=sys.stderr)
        return SUBTITLES_NOT_AVAILABLE


def build_output(video_title: str, video_url: str, subtitles: list[dict[str, str]]) -> dict:
    """Build the JSON payload requested by the caller."""
    return {
        "video_title": video_title,
        "video_url": video_url,
        "subtitles": subtitles,
    }


def save_output(output: dict, output_file: str = OUTPUT_FILE) -> None:
    """Write the latest video subtitle payload to disk."""
    with open(output_file, "w", encoding="utf-8") as file_handle:
        json.dump(output, file_handle, indent=2, ensure_ascii=False)


def main() -> None:
    channel_url = sys.argv[1] if len(sys.argv) > 1 else CHANNEL_URL

    video_title, video_url, video_id = get_latest_video(channel_url)
    if not video_id or not video_url:
        result = build_output(
            "Not Available",
            "Not Available",
            SUBTITLES_NOT_AVAILABLE,
        )
        save_output(result)
        print(json.dumps(result, indent=2, ensure_ascii=False))
        return

    subtitles = get_latest_video_subtitles(video_id)
    result = build_output(video_title or "Not Available", video_url, subtitles)
    save_output(result)
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()

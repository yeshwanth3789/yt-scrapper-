"""
YouTube Video Data Extractor
Extracts full details of the latest video from a given channel.
"""

import json
import re
import sys

import yt_dlp
from deep_translator import GoogleTranslator
from youtube_transcript_api import YouTubeTranscriptApi

CHANNEL_URL = "https://www.youtube.com/@Prasadtechintelugu/featured"


# ---------------------------------------------------------------------------
# Step 1 – Get latest video URL from the Videos tab
# ---------------------------------------------------------------------------
def get_latest_video_url(channel_url: str) -> tuple[str | None, str | None]:
    channel_base = re.sub(
        r"/(featured|videos|shorts|playlists|community|about)/?$",
        "",
        channel_url.rstrip("/"),
    )
    videos_url = channel_base + "/videos"

    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "playlist_items": "1",
    }

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(videos_url, download=False)

    if info and info.get("entries"):
        entry = list(info["entries"])[0]
        vid_id = entry.get("id")
        if vid_id:
            return f"https://www.youtube.com/watch?v={vid_id}", vid_id
    return None, None


# ---------------------------------------------------------------------------
# Step 2 – Extract full video metadata + comments via yt-dlp
# ---------------------------------------------------------------------------
def get_video_metadata(video_url: str) -> dict:
    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "getcomments": True,
        "skip_download": True,
    }
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        return ydl.extract_info(video_url, download=False)


# ---------------------------------------------------------------------------
# Step 3 – Get transcript via youtube_transcript_api (v1.x)
# Returns (transcript_text, language_code)
# ---------------------------------------------------------------------------
def get_transcript(video_id: str) -> tuple[str | None, str]:
    try:
        api = YouTubeTranscriptApi()
        transcript_list = api.list(video_id)
        available = list(transcript_list)
        lang_codes = [t.language_code for t in available]
        print(f"  Available transcripts: {lang_codes}", flush=True)

        # Priority: Telugu manual > Telugu auto > English manual > English auto > any
        for lang in ["te", "en"]:
            try:
                t = transcript_list.find_transcript([lang])
                fetched = t.fetch()
                return " ".join(s.text for s in fetched), lang
            except Exception:
                pass
            try:
                t = transcript_list.find_generated_transcript([lang])
                fetched = t.fetch()
                return " ".join(s.text for s in fetched), lang
            except Exception:
                pass

        # Fall back to first available
        if available:
            fetched = available[0].fetch()
            return " ".join(s.text for s in fetched), available[0].language_code

    except Exception as exc:
        print(f"  [transcript] {exc}", file=sys.stderr)
    return None, ""


# ---------------------------------------------------------------------------
# Step 4 – Return Telugu transcript as-is, or translate if another language
# ---------------------------------------------------------------------------
def translate_to_telugu(text: str, source_lang: str = "en") -> str:
    if not text:
        return "Not Available"
    # Already Telugu — return directly
    if source_lang == "te":
        return text
    try:
        translator = GoogleTranslator(source=source_lang or "auto", target="te")
        chunk_size = 4500
        chunks = [text[i : i + chunk_size] for i in range(0, len(text), chunk_size)]
        translated = [translator.translate(c) for c in chunks]
        return " ".join(translated)
    except Exception as exc:
        return f"Translation error: {exc}"


# ---------------------------------------------------------------------------
# Step 5 – Format upload timestamp
# ---------------------------------------------------------------------------
def format_upload_time(info: dict) -> str:
    # Prefer human-readable release timestamp
    ts = info.get("release_timestamp") or info.get("timestamp")
    if ts:
        import datetime
        return datetime.datetime.utcfromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S UTC")
    raw = info.get("upload_date", "")
    if raw and len(raw) == 8:
        return f"{raw[:4]}-{raw[4:6]}-{raw[6:]}"
    return "Not Available"


# ---------------------------------------------------------------------------
# Step 6 – Format comments (oldest → newest)
# ---------------------------------------------------------------------------
def format_comments(comments: list | None) -> list:
    if not comments:
        return []
    sorted_comments = sorted(comments, key=lambda c: c.get("timestamp", 0))
    result = []
    for c in sorted_comments:
        likes = c.get("like_count")
        result.append(
            {
                "user_id": c.get("author") or "Not Available",
                "comment": c.get("text") or "Not Available",
                "count comment_likes": str(likes) if likes is not None else "0",
            }
        )
    return result


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
def main():
    channel_url = sys.argv[1] if len(sys.argv) > 1 else CHANNEL_URL

    print("Step 1/5 : Finding latest video ...", flush=True)
    video_url, video_id = get_latest_video_url(channel_url)
    if not video_url:
        print(json.dumps({"error": "Could not find latest video"}))
        return
    print(f"          {video_url}", flush=True)

    print("Step 2/5 : Extracting metadata & comments (may take a while) ...", flush=True)
    info = get_video_metadata(video_url)

    print("Step 3/5 : Fetching transcript ...", flush=True)
    transcript_text, transcript_lang = get_transcript(video_id)
    if not transcript_text:
        print("          No transcript found.", flush=True)

    print("Step 4/5 : Translating transcript to Telugu ...", flush=True)
    telugu = translate_to_telugu(transcript_text, transcript_lang) if transcript_text else "Not Available"

    print("Step 5/5 : Building output ...", flush=True)

    like_count = info.get("like_count")
    comment_count = info.get("comment_count")

    result = {
        "video_url": video_url,
        "title": info.get("title") or "Not Available",
        "uploaded_time_or_date": format_upload_time(info),
        "exact count of views": str(info.get("view_count")) if info.get("view_count") is not None else "Not Available",
        "exact count for likes": str(like_count) if like_count is not None else "Not Available",
        "exact count for comments_count": str(comment_count) if comment_count is not None else "Not Available",
        "description": info.get("description") or "Not Available",
        "telugu_transcript": telugu,
        "comments": format_comments(info.get("comments")),
    }

    print("\n" + json.dumps(result, indent=2, ensure_ascii=False))

    # Also save to a file for easy reference
    with open("latest_video_data.json", "w", encoding="utf-8") as f:
        json.dump(result, f, indent=2, ensure_ascii=False)
    print("\nSaved to latest_video_data.json", flush=True)


if __name__ == "__main__":
    main()

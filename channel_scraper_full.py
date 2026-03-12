"""
YouTube Channel Full Scraper
Extracts ALL videos from a channel with metadata, comments, transcripts, and Telugu translation.
Supports resumable processing and batch saving.
"""

import json
import os
import re
import sys
import time
from datetime import datetime

import yt_dlp
from deep_translator import GoogleTranslator
from youtube_transcript_api import YouTubeTranscriptApi

# Configuration
BATCH_SIZE = 10  # Save progress every N videos
PROGRESS_FILE = "scrape_progress.json"
OUTPUT_FILE = "channel_full_data.json"
DELAY_BETWEEN_VIDEOS = 2  # seconds - be nice to YouTube


def load_progress():
    """Load previous progress if exists."""
    if os.path.exists(PROGRESS_FILE):
        with open(PROGRESS_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {"processed_ids": [], "videos": [], "channel_url": ""}


def save_progress(progress):
    """Save current progress."""
    with open(PROGRESS_FILE, "w", encoding="utf-8") as f:
        json.dump(progress, f, indent=2, ensure_ascii=False)


def save_final_output(channel_url, videos):
    """Save final output."""
    output = {"channel_url": channel_url, "videos": videos}
    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        json.dump(output, f, indent=2, ensure_ascii=False)


def get_all_video_ids(channel_url: str) -> list[dict]:
    """Get all video IDs from channel's Videos tab (excluding Shorts)."""
    channel_base = re.sub(
        r"/(featured|videos|shorts|playlists|community|about)/?$",
        "",
        channel_url.rstrip("/"),
    )
    videos_url = channel_base + "/videos"

    print(f"Fetching video list from: {videos_url}")

    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "extract_flat": True,
        "ignoreerrors": True,
    }

    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(videos_url, download=False)

    if not info or not info.get("entries"):
        return []

    videos = []
    for entry in info["entries"]:
        if entry is None:
            continue
        vid_id = entry.get("id")
        title = entry.get("title", "")
        # Skip Shorts (usually < 60 seconds, but we filter by title pattern or duration later)
        if vid_id:
            videos.append({"id": vid_id, "title": title})

    print(f"Found {len(videos)} videos (excluding Shorts)")
    return videos


def get_video_metadata(video_id: str) -> dict | None:
    """Extract full video metadata including comments."""
    video_url = f"https://www.youtube.com/watch?v={video_id}"

    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "getcomments": True,
        "skip_download": True,
        "ignoreerrors": True,
    }

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info = ydl.extract_info(video_url, download=False)
        return info
    except Exception as e:
        print(f"  Error extracting metadata: {e}")
        return None


def get_transcript(video_id: str) -> tuple[str | None, str]:
    """Get transcript, preferring Telugu, then English."""
    try:
        api = YouTubeTranscriptApi()
        transcript_list = api.list(video_id)
        available = list(transcript_list)

        if not available:
            return None, ""

        # Priority: Telugu > English > any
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

        # Fallback to first available
        fetched = available[0].fetch()
        return " ".join(s.text for s in fetched), available[0].language_code

    except Exception:
        return None, ""


def translate_to_telugu(text: str, source_lang: str) -> str:
    """Translate to Telugu if not already Telugu."""
    if not text:
        return "Transcript Not Available"
    if source_lang == "te":
        return text
    try:
        translator = GoogleTranslator(source=source_lang or "auto", target="te")
        chunk_size = 4500
        chunks = [text[i : i + chunk_size] for i in range(0, len(text), chunk_size)]
        translated = [translator.translate(c) for c in chunks if c.strip()]
        return " ".join(translated)
    except Exception as e:
        return f"Translation error: {e}"


def format_upload_time(info: dict) -> str:
    """Format upload timestamp."""
    ts = info.get("release_timestamp") or info.get("timestamp")
    if ts:
        return datetime.utcfromtimestamp(ts).strftime("%Y-%m-%d %H:%M:%S UTC")
    raw = info.get("upload_date", "")
    if raw and len(raw) == 8:
        return f"{raw[:4]}-{raw[4:6]}-{raw[6:]}"
    return "Not Available"


def format_comments(comments: list | None) -> list:
    """Format comments oldest to newest."""
    if not comments:
        return []
    sorted_comments = sorted(comments, key=lambda c: c.get("timestamp", 0))
    result = []
    for c in sorted_comments:
        likes = c.get("like_count")
        result.append({
            "user_id": c.get("author") or "Not Available",
            "comment": c.get("text") or "Not Available",
            "comment_likes": str(likes) if likes is not None else "0",
        })
    return result


def is_short(info: dict) -> bool:
    """Check if video is a Short (< 60 seconds)."""
    duration = info.get("duration", 0)
    return duration is not None and duration < 60


def process_video(video_id: str, index: int, total: int) -> dict | None:
    """Process a single video and return structured data."""
    video_url = f"https://www.youtube.com/watch?v={video_id}"
    print(f"  [{index}/{total}] Processing: {video_url}")

    # Get metadata
    info = get_video_metadata(video_id)
    if not info:
        print(f"    Skipped (could not extract metadata)")
        return None

    # Skip Shorts
    if is_short(info):
        print(f"    Skipped (Short video)")
        return None

    # Get transcript
    print(f"    Fetching transcript...")
    transcript_text, transcript_lang = get_transcript(video_id)

    # Translate if needed
    if transcript_text:
        print(f"    Translating to Telugu...")
        telugu = translate_to_telugu(transcript_text, transcript_lang)
    else:
        telugu = "Transcript Not Available"

    like_count = info.get("like_count")
    comment_count = info.get("comment_count")

    result = {
        "video_url": video_url,
        "title": info.get("title") or "Not Available",
        "uploaded_time_or_date": format_upload_time(info),
        "views": str(info.get("view_count")) if info.get("view_count") is not None else "Not Available",
        "likes": str(like_count) if like_count is not None else "Not Available",
        "comments_count": str(comment_count) if comment_count is not None else "Not Available",
        "description": info.get("description") or "Not Available",
        "telugu_transcript": telugu,
        "comments": format_comments(info.get("comments")),
    }

    print(f"    Done: {info.get('title', '')[:50]}...")
    return result


def main():
    if len(sys.argv) < 2:
        channel_url = "https://www.youtube.com/@Prasadtechintelugu"
    else:
        channel_url = sys.argv[1]

    # Option to limit videos for testing
    limit = None
    if len(sys.argv) >= 3:
        limit = int(sys.argv[2])
        print(f"Limiting to {limit} videos")

    print(f"\n{'='*60}")
    print(f"YouTube Channel Full Scraper")
    print(f"Channel: {channel_url}")
    print(f"{'='*60}\n")

    # Load previous progress
    progress = load_progress()
    processed_ids = set(progress.get("processed_ids", []))
    videos_data = progress.get("videos", [])

    if processed_ids:
        print(f"Resuming from previous progress: {len(processed_ids)} videos already processed")

    # Get all video IDs
    print("\nStep 1: Fetching all video IDs from channel...")
    all_videos = get_all_video_ids(channel_url)

    if not all_videos:
        print("No videos found!")
        return

    if limit:
        all_videos = all_videos[:limit]

    total = len(all_videos)
    remaining = [v for v in all_videos if v["id"] not in processed_ids]
    print(f"\nTotal videos: {total}")
    print(f"Already processed: {len(processed_ids)}")
    print(f"Remaining: {len(remaining)}")

    if not remaining:
        print("\nAll videos already processed!")
        save_final_output(channel_url, videos_data)
        print(f"Output saved to: {OUTPUT_FILE}")
        return

    print(f"\nStep 2: Processing {len(remaining)} videos...")
    print(f"Estimated time: {len(remaining) * 30 / 60:.1f} - {len(remaining) * 60 / 60:.1f} minutes\n")

    start_time = time.time()
    batch_count = 0

    for i, video in enumerate(remaining, 1):
        video_id = video["id"]

        try:
            result = process_video(video_id, i, len(remaining))

            if result:
                videos_data.append(result)

            processed_ids.add(video_id)
            batch_count += 1

            # Save progress every batch
            if batch_count >= BATCH_SIZE:
                progress = {
                    "processed_ids": list(processed_ids),
                    "videos": videos_data,
                    "channel_url": channel_url,
                }
                save_progress(progress)
                print(f"\n  [Progress saved: {len(processed_ids)} videos processed]\n")
                batch_count = 0

            # Be nice to YouTube
            time.sleep(DELAY_BETWEEN_VIDEOS)

        except KeyboardInterrupt:
            print("\n\nInterrupted! Saving progress...")
            progress = {
                "processed_ids": list(processed_ids),
                "videos": videos_data,
                "channel_url": channel_url,
            }
            save_progress(progress)
            print(f"Progress saved. Run again to resume.")
            return

        except Exception as e:
            print(f"    Error: {e}")
            processed_ids.add(video_id)  # Mark as processed to skip on retry
            continue

    # Final save
    elapsed = time.time() - start_time
    print(f"\n{'='*60}")
    print(f"Completed!")
    print(f"Total videos processed: {len(videos_data)}")
    print(f"Time elapsed: {elapsed/60:.1f} minutes")
    print(f"{'='*60}")

    save_final_output(channel_url, videos_data)
    print(f"\nFinal output saved to: {OUTPUT_FILE}")

    # Clean up progress file
    if os.path.exists(PROGRESS_FILE):
        os.remove(PROGRESS_FILE)
        print(f"Progress file cleaned up.")


if __name__ == "__main__":
    main()

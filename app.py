"""
YouTube Channel Scraper - Flask Web Application
Backend API that reuses existing scraper logic
"""

import os
import re
import time
from datetime import datetime
from flask import Flask, request, jsonify, send_from_directory
from flask_cors import CORS

import yt_dlp
from deep_translator import GoogleTranslator
from youtube_transcript_api import YouTubeTranscriptApi

app = Flask(__name__, static_folder='static')
CORS(app)

# Configuration
MAX_VIDEOS = 50  # Limit for web requests to avoid timeout
DELAY_BETWEEN_VIDEOS = 1


def get_video_ids(channel_url: str, limit: int = MAX_VIDEOS) -> list[dict]:
    """Get video IDs from channel's Videos tab."""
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
        "ignoreerrors": True,
        "playlist_items": f"1:{limit}",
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
        if vid_id:
            videos.append({"id": vid_id, "title": entry.get("title", "")})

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
    except Exception:
        return None


def get_transcript(video_id: str) -> tuple[str | None, str]:
    """Get transcript, preferring Telugu, then English."""
    try:
        api = YouTubeTranscriptApi()
        transcript_list = api.list(video_id)
        available = list(transcript_list)

        if not available:
            return None, ""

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


def process_video(video_id: str) -> dict | None:
    """Process a single video and return structured data."""
    video_url = f"https://www.youtube.com/watch?v={video_id}"

    info = get_video_metadata(video_id)
    if not info:
        return None

    if is_short(info):
        return None

    transcript_text, transcript_lang = get_transcript(video_id)

    if transcript_text:
        telugu = translate_to_telugu(transcript_text, transcript_lang)
    else:
        telugu = "Transcript Not Available"

    like_count = info.get("like_count")
    comment_count = info.get("comment_count")

    return {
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


# ===================== API ROUTES =====================

@app.route('/')
def index():
    """Serve the frontend."""
    return send_from_directory('static', 'index.html')


@app.route('/api/fetch-channel-data', methods=['POST'])
def fetch_channel_data():
    """Main API endpoint to fetch channel data."""
    data = request.get_json()
    channel_url = data.get('channel_url', '').strip()
    limit = min(int(data.get('limit', 10)), MAX_VIDEOS)

    if not channel_url:
        return jsonify({"error": "Channel URL is required"}), 400

    # Validate URL
    if not re.match(r'https?://(www\.)?youtube\.com/', channel_url):
        return jsonify({"error": "Invalid YouTube channel URL"}), 400

    try:
        # Get video list
        video_list = get_video_ids(channel_url, limit)

        if not video_list:
            return jsonify({"error": "No videos found or invalid channel URL"}), 404

        # Process each video
        videos_data = []
        for video in video_list:
            result = process_video(video["id"])
            if result:
                videos_data.append(result)
            time.sleep(DELAY_BETWEEN_VIDEOS)

        return jsonify({
            "channel_url": channel_url,
            "total_videos": len(videos_data),
            "videos": videos_data
        })

    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route('/api/health', methods=['GET'])
def health_check():
    """Simple health endpoint for frontend connectivity checks."""
    return jsonify({"status": "ok"})


@app.route('/api/fetch-single-video', methods=['POST'])
def fetch_single_video():
    """Fetch data for a single video by ID."""
    data = request.get_json()
    video_id = data.get('video_id', '').strip()

    if not video_id:
        return jsonify({"error": "Video ID is required"}), 400

    try:
        result = process_video(video_id)
        if result:
            return jsonify(result)
        return jsonify({"error": "Could not fetch video data"}), 404
    except Exception as e:
        return jsonify({"error": str(e)}), 500


if __name__ == '__main__':
    # Create static folder if not exists
    os.makedirs('static', exist_ok=True)
    print("Starting YouTube Channel Scraper Web App...")
    print("Open http://localhost:5001 in your browser")
    app.run(debug=True, host='0.0.0.0', port=5001)

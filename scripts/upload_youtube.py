import json
import os
import sys
import time
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]
VIDEO_FILE = Path("output/DSAIN60SECONDS-final.mp4")
DATA_FILE = Path("output/script-data.json")


def required_env(name):
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing required GitHub Actions secret: {name}")
    return value


def build_youtube_client():
    credentials = Credentials(
        token=None,
        refresh_token=required_env("YOUTUBE_REFRESH_TOKEN"),
        token_uri="https://oauth2.googleapis.com/token",
        client_id=required_env("YOUTUBE_CLIENT_ID"),
        client_secret=required_env("YOUTUBE_CLIENT_SECRET"),
        scopes=SCOPES,
    )
    credentials.refresh(Request())
    return build("youtube", "v3", credentials=credentials, cache_discovery=False)


def build_metadata(data, privacy_status):
    topic = (data.get("topic_label") or data.get("selected_topic") or "Java").strip()
    title = f"{topic} in 30 Seconds | DSAIN60SECONDS #Shorts"
    narration = (data.get("narration") or "").strip()
    description = (
        f"{narration}\n\n"
        "Follow DSAIN60SECONDS for practical Java, DSA and system design concepts.\n\n"
        "#Shorts #Java #Programming #DSA #SoftwareEngineering"
    )
    tags = [
        "DSAIN60SECONDS", "Java", "Programming", "Software Engineering",
        "Data Structures", "Algorithms", "System Design", "Coding Shorts",
    ]
    return {
        "snippet": {
            "title": title[:100],
            "description": description[:5000],
            "tags": tags,
            "categoryId": "28",
            "defaultLanguage": "en",
        },
        "status": {
            "privacyStatus": privacy_status,
            "selfDeclaredMadeForKids": False,
        },
    }


def upload_video(youtube, metadata):
    media = MediaFileUpload(
        str(VIDEO_FILE),
        mimetype="video/mp4",
        chunksize=8 * 1024 * 1024,
        resumable=True,
    )
    request = youtube.videos().insert(
        part="snippet,status",
        body=metadata,
        media_body=media,
        notifySubscribers=False,
    )

    response = None
    while response is None:
        try:
            _, response = request.next_chunk()
        except HttpError as exc:
            if exc.resp.status not in (500, 502, 503, 504):
                raise
            print(f"Temporary YouTube API error ({exc.resp.status}); retrying...")
            time.sleep(2)

    return response["id"]


def verify_public_video(youtube, video_id):
    response = youtube.videos().list(
        part="status",
        id=video_id,
    ).execute()
    items = response.get("items", [])
    if not items:
        raise RuntimeError(
            f"Upload returned video ID {video_id}, but YouTube could not verify it."
        )

    actual_status = items[0].get("status", {}).get("privacyStatus")
    if actual_status != "public":
        raise RuntimeError(
            f"Video {video_id} was uploaded but is not public "
            f"(actual privacy status: {actual_status!r})."
        )
    return actual_status


def main():
    if not VIDEO_FILE.is_file() or VIDEO_FILE.stat().st_size == 0:
        raise RuntimeError(f"Generated video not found or empty: {VIDEO_FILE}")
    if not DATA_FILE.is_file():
        raise RuntimeError(f"Video metadata file not found: {DATA_FILE}")

    # This pipeline is intentionally public-by-default. Test uploads should use
    # a separate workflow/repository configuration, not silently change this.
    privacy = os.getenv("YOUTUBE_PRIVACY_STATUS", "public").strip().lower()
    if privacy != "public":
        raise RuntimeError(
            "This production workflow only permits public uploads. "
            "Use a separate test workflow for private or unlisted uploads."
        )

    data = json.loads(DATA_FILE.read_text(encoding="utf-8"))
    youtube = build_youtube_client()
    metadata = build_metadata(data, privacy)

    print(f"Uploading: {VIDEO_FILE}")
    print("Requested privacy: public")
    video_id = upload_video(youtube, metadata)
    video_url = f"https://www.youtube.com/watch?v={video_id}"

    actual_status = verify_public_video(youtube, video_id)
    result = {
        "video_id": video_id,
        "video_url": video_url,
        "privacy_status": actual_status,
        "title": metadata["snippet"]["title"],
        "verified": True,
    }
    Path("output/youtube-upload.json").write_text(
        json.dumps(result, indent=2), encoding="utf-8"
    )
    print(f"UPLOAD_SUCCESS_PUBLIC: {video_url}")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"YouTube upload failed: {exc}", file=sys.stderr)
        raise

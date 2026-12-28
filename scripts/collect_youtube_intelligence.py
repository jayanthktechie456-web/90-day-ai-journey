import json
import os
import re
import sys
from datetime import date, timedelta, timezone, datetime
from pathlib import Path

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
]
OUTPUT = Path("output")
OUTPUT.mkdir(exist_ok=True)


def required_env(name):
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing GitHub Actions secret: {name}")
    return value


def clients():
    creds = Credentials(
        token=None,
        refresh_token=required_env("YOUTUBE_REFRESH_TOKEN"),
        token_uri="https://oauth2.googleapis.com/token",
        client_id=required_env("YOUTUBE_CLIENT_ID"),
        client_secret=required_env("YOUTUBE_CLIENT_SECRET"),
        scopes=SCOPES,
    )
    creds.refresh(Request())
    return (
        build("youtube", "v3", credentials=creds, cache_discovery=False),
        build("youtubeAnalytics", "v2", credentials=creds, cache_discovery=False),
    )


def list_recent_upload_ids(youtube, limit=200):
    channel_response = youtube.channels().list(
        part="contentDetails",
        mine=True,
        maxResults=1,
    ).execute()
    items = channel_response.get("items", [])
    if not items:
        raise RuntimeError("No YouTube channel was returned for the authorized Google account.")

    uploads_playlist = items[0]["contentDetails"]["relatedPlaylists"]["uploads"]
    video_ids = []
    page_token = None
    while len(video_ids) < limit:
        page = youtube.playlistItems().list(
            part="contentDetails",
            playlistId=uploads_playlist,
            maxResults=min(50, limit - len(video_ids)),
            pageToken=page_token,
        ).execute()
        video_ids.extend(
            item["contentDetails"]["videoId"]
            for item in page.get("items", [])
            if item.get("contentDetails", {}).get("videoId")
        )
        page_token = page.get("nextPageToken")
        if not page_token:
            break
    return video_ids


def query_channel_analytics(youtube, analytics):
    # Analytics data can lag; use yesterday as the end date.
    end = date.today() - timedelta(days=1)
    start = end - timedelta(days=27)
    video_ids = list_recent_upload_ids(youtube)
    if not video_ids:
        return {
            "period_start": start.isoformat(),
            "period_end": end.isoformat(),
            "headers": [],
            "videos": [],
        }

    # creatorContentType is a playback-detail dimension. Multiple video IDs
    # in the filter allow video to be included as a report dimension.
    playback = analytics.reports().query(
        ids="channel==MINE",
        startDate=start.isoformat(),
        endDate=end.isoformat(),
        dimensions="video,creatorContentType",
        filters=f"video=={','.join(video_ids)}",
        metrics=(
            "views,engagedViews,estimatedMinutesWatched,"
            "averageViewDuration,averageViewPercentage"
        ),
        maxResults=200,
    ).execute()

    playback_headers = [h["name"] for h in playback.get("columnHeaders", [])]
    playback_rows = []
    for values in playback.get("rows", []):
        row = dict(zip(playback_headers, values))
        if row.get("creatorContentType") == "SHORTS":
            playback_rows.append(row)
    short_ids = [str(row["video"]) for row in playback_rows if row.get("video")]

    if not short_ids:
        return {
            "period_start": start.isoformat(),
            "period_end": end.isoformat(),
            "headers": playback_headers,
            "videos": [],
        }

    basic = analytics.reports().query(
        ids="channel==MINE",
        startDate=start.isoformat(),
        endDate=end.isoformat(),
        dimensions="video",
        filters=f"video=={','.join(short_ids)}",
        metrics="comments,likes,shares,subscribersGained,subscribersLost",
        maxResults=200,
    ).execute()

    basic_headers = [h["name"] for h in basic.get("columnHeaders", [])]
    basic_by_video = {
        str(row[0]): dict(zip(basic_headers, row))
        for row in basic.get("rows", [])
    }
    own_titles = {}
    for offset in range(0, len(short_ids), 50):
        own_video_metadata = youtube.videos().list(
            part="snippet",
            id=",".join(short_ids[offset:offset + 50]),
            maxResults=50,
        ).execute()
        for item in own_video_metadata.get("items", []):
            own_titles[item["id"]] = item.get("snippet", {}).get("title", "")

    merged = []
    for row in playback_rows:
        video_id = str(row.get("video", ""))
        if video_id:
            merged.append({
                **row,
                **basic_by_video.get(video_id, {}),
                "title": own_titles.get(video_id, ""),
                "url": f"https://www.youtube.com/watch?v={video_id}",
            })

    headers = list(dict.fromkeys(playback_headers + basic_headers))
    return {
        "period_start": start.isoformat(),
        "period_end": end.isoformat(),
        "headers": headers,
        "videos": merged,
    }

def search_competitors(youtube):
    # Public search results only. These are discovery queries, not an exhaustive
    # census of Shorts or a claim about private audience-retention data.
    queries = [
        "Java interview questions",
        "Spring Boot microservices interview",
        "DSA coding interview",
    ]
    found = {}
    published_after = (
        datetime.now(timezone.utc) - timedelta(days=90)
    ).isoformat().replace("+00:00", "Z")

    for query in queries:
        response = youtube.search().list(
            part="snippet",
            q=query,
            type="video",
            order="viewCount",
            publishedAfter=published_after,
            videoDuration="short",
            maxResults=25,
            regionCode="IN",
            relevanceLanguage="en",
        ).execute()
        for item in response.get("items", []):
            video_id = item["id"].get("videoId")
            if video_id:
                found[video_id] = {
                    "video_id": video_id,
                    "title": item["snippet"].get("title", ""),
                    "channel_id": item["snippet"].get("channelId", ""),
                    "channel_title": item["snippet"].get("channelTitle", ""),
                    "published_at": item["snippet"].get("publishedAt", ""),
                    "query_match": query,
                    "url": f"https://www.youtube.com/watch?v={video_id}",
                }

    videos = list(found.values())
    enriched = []
    for offset in range(0, len(videos), 50):
        batch = videos[offset:offset + 50]
        stats = youtube.videos().list(
            part="statistics,contentDetails,snippet",
            id=",".join(v["video_id"] for v in batch),
            maxResults=50,
        ).execute()
        for item in stats.get("items", []):
            vid = item["id"]
            base = next(v for v in batch if v["video_id"] == vid)
            duration = item.get("contentDetails", {}).get("duration", "")
            # Search's "short" duration bucket is not identical to Shorts.
            # Keep up to 180 seconds and label these as short-form candidates.
            seconds = parse_duration(duration)
            if seconds > 180:
                continue
            stat = item.get("statistics", {})
            published = base.get("published_at", "")
            age_days = max(
                1.0,
                (datetime.now(timezone.utc) -
                 datetime.fromisoformat(published.replace("Z", "+00:00"))).total_seconds()
                / 86400,
            ) if published else 90.0
            views = int(stat.get("viewCount", 0))
            enriched.append({
                **base,
                "duration_seconds": seconds,
                "views": views,
                "likes": int(stat.get("likeCount", 0)),
                "comments": int(stat.get("commentCount", 0)),
                "views_per_day": round(views / age_days, 1),
            })

    channel_ids = sorted({v["channel_id"] for v in enriched if v.get("channel_id")})
    channel_subscribers = {}
    for offset in range(0, len(channel_ids), 50):
        batch_ids = channel_ids[offset:offset + 50]
        channel_response = youtube.channels().list(
            part="statistics",
            id=",".join(batch_ids),
            maxResults=50,
        ).execute()
        for channel in channel_response.get("items", []):
            stats = channel.get("statistics", {})
            channel_subscribers[channel["id"]] = (
                None if stats.get("hiddenSubscriberCount")
                else int(stats.get("subscriberCount", 0))
            )

    for video in enriched:
        subs = channel_subscribers.get(video.get("channel_id"))
        video["channel_subscribers"] = subs
        video["views_to_subscriber_ratio"] = (
            round(video["views"] / max(subs, 1), 2) if subs else None
        )

    enriched.sort(key=lambda x: x["views_per_day"], reverse=True)
    return enriched[:50]


def parse_duration(value):
    # YouTube duration is ISO-8601, e.g. PT1M12S.
    match = re.fullmatch(r"PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", value or "")
    if not match:
        return 999999
    hours, minutes, seconds = (int(v or 0) for v in match.groups())
    return hours * 3600 + minutes * 60 + seconds


def topic_recommendations(topics, competitors, own_videos):
    stop = {
        "the", "and", "for", "with", "from", "how", "why", "what", "when",
        "your", "this", "that", "into", "versus", "using", "explained",
        "in", "of", "to", "a", "an", "is", "are", "does", "can",
    }

    def words(text):
        return {
            w for w in re.findall(r"[a-z0-9]+", text.lower())
            if len(w) > 2 and w not in stop
        }

    scored = []
    for topic in topics:
        topic_words = words(topic)
        score = 0.0
        matched = []
        for video in competitors:
            overlap = topic_words & words(video.get("title", ""))
            if overlap:
                score += min(video["views_per_day"], 100000) * (
                    len(overlap) / max(1, len(topic_words))
                )
                matched.append(video["title"])

        # First-party performance is weighted more heavily once the channel
        # has enough engaged views to provide a meaningful signal.
        for video in own_videos:
            overlap = topic_words & words(video.get("title", ""))
            engaged = float(video.get("engagedViews", 0) or 0)
            retention = float(video.get("averageViewPercentage", 0) or 0)
            if overlap and engaged >= 50:
                own_signal = min(engaged, 100000) * min(retention, 200) / 100
                score += own_signal * 3 * (
                    len(overlap) / max(1, len(topic_words))
                )
                matched.append(f"Your channel: {video['title']}")
        scored.append({
            "topic": topic,
            "research_score": round(score, 2),
            "matching_competitor_titles": matched[:3],
        })
    scored.sort(key=lambda x: x["research_score"], reverse=True)
    return scored[:10]


def main():
    youtube, analytics = clients()
    print("Collecting first-party YouTube Analytics...")
    own = query_channel_analytics(youtube, analytics)
    print(f"Retrieved analytics rows: {len(own['videos'])}")

    print("Researching public short-form competitors...")
    competitors = search_competitors(youtube)
    print(f"Retrieved public competitor candidates: {len(competitors)}")

    topics = json.loads(Path("config/topics.json").read_text(encoding="utf-8"))
    recommendations = topic_recommendations(topics, competitors, own["videos"])
    own_sorted = sorted(
        own["videos"],
        key=lambda x: float(x.get("averageViewPercentage", 0) or 0),
        reverse=True,
    )

    brief = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "selection_policy": (
            "Use channel analytics as the primary signal once enough data exists. "
            "Competitor public statistics are directional research only."
        ),
        "channel_period": {
            "start": own["period_start"],
            "end": own["period_end"],
        },
        "own_channel_best_by_average_view_percentage": own_sorted[:10],
        "competitor_research": competitors[:25],
        "topic_recommendations": recommendations,
        "recommended_topic": recommendations[0]["topic"] if recommendations else "",
        "limitations": [
            "Competitor retention, swipe-away rate and subscriber conversion are private.",
            "Public search results are a sample, not all Shorts in the niche.",
            "YouTube Data API short-duration search results can include non-Shorts videos.",
            "New/small channels may have too little analytics data; use topic rotation until enough data accumulates.",
        ],
    }

    Path("output/youtube-intelligence.json").write_text(
        json.dumps({"channel_analytics": own, "competitors": competitors}, indent=2),
        encoding="utf-8",
    )
    Path("output/improvement-brief.json").write_text(
        json.dumps(brief, indent=2),
        encoding="utf-8",
    )
    print(f"Recommended next topic: {brief['recommended_topic'] or 'rotation fallback'}")


if __name__ == "__main__":
    try:
        main()
    except HttpError as exc:
        print(f"YouTube API request failed: {exc}", file=sys.stderr)
        raise
    except Exception as exc:
        print(f"Intelligence collection failed: {exc}", file=sys.stderr)
        raise

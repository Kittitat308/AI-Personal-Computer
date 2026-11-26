from html import unescape

import requests


SEARCH_URL = "https://www.googleapis.com/youtube/v3/search"


class YouTubeService:
    def __init__(self, api_key: str):
        self.api_key = api_key

    def find_video(self, query: str) -> dict:
        """The most relevant video for the query, searched for Thai viewers."""
        query = query.strip() if isinstance(query, str) else ""

        if not query:
            raise ValueError("Search query must not be blank")

        if not self.api_key:
            raise RuntimeError("YOUTUBE_API_KEY is not configured")

        response = requests.get(
            SEARCH_URL,
            params={
                "part": "snippet",
                "q": query,
                "type": "video",
                # Only videos that may be played outside YouTube's own player
                # pages, which rules out most that would refuse to play.
                "videoEmbeddable": "true",
                "order": "relevance",
                # A few results: the search can put a channel first even
                # with type=video, as it does for "ข่าวช่อง 7".
                "maxResults": 5,
                "regionCode": "TH",
                "relevanceLanguage": "th",
                "safeSearch": "moderate",
                "key": self.api_key,
            },
            timeout=15,
        )

        try:
            payload = response.json()
        except ValueError as error:
            raise RuntimeError("YouTube API returned an invalid response") from error

        if not response.ok:
            details = payload.get("error", {}).get("message", "Unknown YouTube API error")
            raise RuntimeError(f"YouTube API request failed: {details}")

        # The first result that is a video; a channel result has no videoId
        # and its link would open the YouTube home page instead.
        item = next(
            (item for item in payload.get("items", []) if item.get("id", {}).get("videoId")),
            None,
        )
        if item is None:
            raise RuntimeError(f"No YouTube video found for: {query}")

        snippet = item.get("snippet", {})
        video_id = item["id"]["videoId"]
        return {
            "title": unescape(snippet.get("title", "")),
            "channel": unescape(snippet.get("channelTitle", "")),
            "url": f"https://www.youtube.com/watch?v={video_id}",
        }

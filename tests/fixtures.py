#!/usr/bin/env python3
"""유튜브 떡상 레이더 테스트용 가짜 클라이언트·픽스처.

픽스처(tests/fixtures/*.json)는 2026-12-21 실제 유튜브 InnerTube 검색·oEmbed·네이버 뉴스
응답에서 필요한 부분만 남긴 것이다.
"""
from __future__ import annotations

import json
import pathlib

FIX = pathlib.Path(__file__).resolve().parent / "fixtures"

SEARCH_PARAMS_WEEK = "EgQIAxABGAM"
SEARCH_PARAMS_SHORTS = "EgIYAQ%3D%3D"
SEARCH_PARAMS_CHANNEL = "EgIQAg%3D%3D"


def _load(name: str):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


class FakeYouTubeClient:
    """InnerTube 검색·oEmbed 대신 준비된 픽스처를 돌려준다."""

    def __init__(self, fail: bool = False):
        self.fail = fail
        self.regular = _load("search_regular.json")
        self.shorts = _load("search_shorts.json")["items"]
        self.channels = _load("channels.json")
        self.oembed_fix = _load("oembed.json")
        self.calls: list[tuple[str, str]] = []
        self.oembed_calls: list[str] = []

    def search(self, query: str, params: str):
        self.calls.append((query, params))
        if self.fail:
            return None
        if params == SEARCH_PARAMS_CHANNEL:
            q = str(query or "").lstrip("/")
            for cid, ch in self.channels.items():
                if str(ch.get("query") or "").lstrip("/") == q and ch.get("items"):
                    return {"contents": [{"channelRenderer": c} for c in ch["items"]]}
            return None
        if params == SEARCH_PARAMS_SHORTS:
            if query == "쇼츠":
                return {"contents": [{"shortsLockupViewModel": s} for s in self.shorts]}
            return None
        key = query if query in self.regular else ("_empty" if query == "" else None)
        if key is None:
            return None
        return {"contents": [{"videoRenderer": v} for v in self.regular[key]]}

    def oembed(self, video_id: str):
        self.oembed_calls.append(video_id)
        if self.fail:
            return None
        if video_id == self.oembed_fix.get("videoId"):
            return {
                "authorName": self.oembed_fix.get("author_name", ""),
                "handle": _handle_from_url(self.oembed_fix.get("author_url", "")),
            }
        return None


def _handle_from_url(url: str) -> str:
    import urllib.parse

    s = str(url or "")
    if "youtube.com/@" not in s:
        return ""
    h = s.split("youtube.com/", 1)[1]
    return urllib.parse.unquote(h.split("/")[0])


class FakeApiClient:
    """YouTube Data API v3 대신 응답을 흉내낸다.

    mode='denied' → 403 PERMISSION_DENIED, mode='ok' → videos/channels 200 응답.
    """

    def __init__(self, mode: str = "denied"):
        self.mode = mode
        self.urls: list[str] = []

    def videos_payload(self):
        return {
            "items": [
                {
                    "id": "APIvid00001",
                    "snippet": {
                        "title": "API 인기 영상 1위 테스트",
                        "channelId": "UCapi000000000000000001",
                        "channelTitle": "API 채널 하나",
                        "publishedAt": "2026-12-20T03:00:00Z",
                        "thumbnails": {"high": {"url": "https://i.ytimg.com/vi/APIvid00001/hqdefault.jpg"}},
                    },
                    "statistics": {"viewCount": "500000"},
                    "contentDetails": {"duration": "PT12M30S"},
                },
                {
                    "id": "APIvid00002",
                    "snippet": {
                        "title": "API 인기 쇼츠 테스트 #쇼츠",
                        "channelId": "UCapi000000000000000002",
                        "channelTitle": "API 채널 둘",
                        "publishedAt": "2026-12-20T05:00:00Z",
                        "thumbnails": {"medium": {"url": "https://i.ytimg.com/vi/APIvid00002/hqdefault.jpg"}},
                    },
                    "statistics": {"viewCount": "800000"},
                    "contentDetails": {"duration": "PT45S"},
                },
                {
                    "id": "APIvid00003",
                    "snippet": {
                        "title": "API 인기 영상 3위 테스트",
                        "channelId": "UCapi000000000000000003",
                        "channelTitle": "API 채널 셋",
                        "publishedAt": "2026-12-19T09:00:00Z",
                        "thumbnails": {"default": {"url": "https://i.ytimg.com/vi/APIvid00003/default.jpg"}},
                    },
                    "statistics": {"viewCount": "12000"},
                    "contentDetails": {"duration": "PT3M"},
                },
            ]
        }

    def channels_payload(self):
        return {
            "items": [
                {"id": "UCapi000000000000000001", "statistics": {"subscriberCount": "25000"}},
                {"id": "UCapi000000000000000002", "statistics": {"subscriberCount": "1000000"}},
                {"id": "UCapi000000000000000003", "statistics": {"subscriberCount": "0"}},
            ]
        }

    def get(self, url: str):
        self.urls.append(url)
        if self.mode == "denied":
            return 403, json.dumps({
                "error": {
                    "code": 403,
                    "message": "Permission denied on the service.",
                    "errors": [{"message": "Permission denied on the service.", "domain": "global", "reason": "forbidden"}],
                    "status": "PERMISSION_DENIED",
                }
            })
        if "/videos?" in url:
            return 200, json.dumps(self.videos_payload(), ensure_ascii=False)
        if "/channels?" in url:
            return 200, json.dumps(self.channels_payload(), ensure_ascii=False)
        return 404, "{}"


def fake_news(env=None):
    items = _load("naver_news.json")["items"]
    out = []
    for it in items[:4]:
        out.append({
            "title": "뉴스 제목",
            "link": it.get("originallink") or it.get("link"),
            "description": "뉴스 설명",
            "pubDate": it.get("pubDate", ""),
        })
    return out


def no_news(env=None):
    return []

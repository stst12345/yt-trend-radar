#!/usr/bin/env python3
"""📺 유튜브 떡상 레이더 (trend.1yeol.com) — 로컬 D1(SQLite) 에뮬레이션 + API 서버.

Cloudflare Pages Functions(`functions/api/[[path]].js`)와 같은 엔드포인트·응답 계약을
로컬 SQLite에서 그대로 구현한다. 실제 유튜브·네이버 왕복은 기본 클라이언트가 처리하며,
테스트에서는 FakeYouTubeClient·가짜 뉴스 함수를 주입한다.

실행:
    python3 local_server.py --port 8795 --fresh
    python3 local_server.py --db /tmp/tr-test.db --fresh
"""
from __future__ import annotations

import argparse
import hashlib
import html as html_lib
import json
import mimetypes
import os
import pathlib
import re
import secrets
import sqlite3
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

ROOT = pathlib.Path(__file__).resolve().parent
PUBLIC = ROOT / "public"
DEFAULT_DB = ROOT / "local.db"
DATA = json.loads((ROOT / "data" / "site_data.json").read_text(encoding="utf-8"))

SITE_URL = DATA["site"]["url"].rstrip("/")
ADSENSE_CLIENT = DATA["adsense"]["client"]
ADSENSE_ENABLED = bool(DATA["adsense"]["enabled"])
ADSENSE_SLOTS = dict(DATA["adsense"]["slots"])
LIMITS = dict(DATA["limits"])

CACHE_TTL_SEC = int(LIMITS["cacheTtlSec"])
CHANNEL_TTL_SEC = int(LIMITS["channelTtlSec"])
CHANNEL_CACHE_KEEP_MS = 7 * 24 * 3600 * 1000
RATE_WINDOW_SEC = int(LIMITS["rateWindowSec"])
VOTE_RATE_MAX = int(LIMITS["voteRateMax"])
COMMENT_RATE_MAX = int(LIMITS["commentRateMax"])
MAX_COMMENT_LEN = int(LIMITS["maxCommentLen"])
MAX_NICKNAME_LEN = int(LIMITS["maxNicknameLen"])
SMALL_CHANNEL_MAX = int(LIMITS["smallChannelMax"])
RISING_INDEX = float(LIMITS["risingIndex"])
MAX_AGE_DAYS = 30
MAX_VIDEOS = 120
MAX_CHANNEL_LOOKUPS = 12
MAX_SHORTS_RESOLVE = 6

GRADE_MIN = {"MEGA": 5.0, "HOT": 2.0, "WARM": 1.0}
GRADE_LABEL = {"MEGA": "대박 떡상", "HOT": "떡상", "WARM": "인기", "CALM": "안정"}

SEARCH_PARAMS_WEEK = "EgQIAxABGAM"
SEARCH_PARAMS_SHORTS = "EgIYAQ%3D%3D"
SEARCH_PARAMS_CHANNEL = "EgIQAg%3D%3D"
SEARCH_QUERIES = [
    {"q": "", "cat": "전체"},
    {"q": "먹방", "cat": "먹방"},
    {"q": "게임", "cat": "게임"},
    {"q": "예능", "cat": "예능"},
    {"q": "브이로그", "cat": "브이로그"},
]
SHORTS_QUERY = {"q": "쇼츠", "cat": "쇼츠"}
NAEWS_QUERY = "유튜브 급상승"
NEWS_DISPLAY = 8

INNERTUBE_CTX = {"client": {"clientName": "WEB", "clientVersion": "2.20241219.01.00", "hl": "ko", "gl": "KR"}}
YT_HEADERS = {
    "Content-Type": "application/json",
    "Accept": "application/json",
    "Accept-Language": "ko-KR,ko;q=0.9",
    "Origin": "https://www.youtube.com",
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36",
}
KST = timezone(timedelta(hours=9))

STOPWORDS = {
    "ㅋㅋ", "ㅋㅋㅋ", "ㅋㅋㅋㅋ", "ㅎㅎ", "ㅎㅎㅎ", "진짜", "정말", "이거", "그거", "저거", "이게", "그게", "저게", "근데", "그리고", "그냥", "왜", "뭐", "어떻게",
    "공식", "영상", "유튜브", "쇼츠", "shorts", "video", "official", "mv", "full", "live", "ft", "feat", "the", "and", "with", "for", "vs", "ep",
}


# ───────────────────────────── 순수 함수 (JS와 동일 계약) ─────────────────────────────

def utc_iso(ms: int) -> str:
    dt = datetime.fromtimestamp(ms / 1000, tz=timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def kst_day_key(ms: int) -> str:
    return (datetime.fromtimestamp(ms / 1000, tz=timezone.utc) + timedelta(hours=9)).strftime("%Y-%m-%d")


def text_of(o) -> str:
    if o is None:
        return ""
    if isinstance(o, str):
        return o
    if isinstance(o, dict):
        if o.get("simpleText") is not None:
            return str(o["simpleText"])
        if isinstance(o.get("runs"), list):
            return "".join((r or {}).get("text", "") if isinstance(r, dict) else "" for r in o["runs"])
        if o.get("content") is not None:
            return str(o["content"])
        acc = o.get("accessibility")
        if isinstance(acc, dict) and isinstance(acc.get("accessibilityData"), dict):
            return str(acc["accessibilityData"].get("label", ""))
        return ""
    return str(o)


_COUNT_RE = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*(억|만|천)?")


def parse_count_text(raw) -> int:
    s = "" if raw is None else str(raw)
    s = s.replace(",", "")
    m = _COUNT_RE.search(s)
    if not m:
        return 0
    try:
        n = float(m.group(1))
    except ValueError:
        return 0
    unit = m.group(2) or ""
    mult = {"억": 100000000, "만": 10000, "천": 1000}.get(unit, 1)
    return int(round(n * mult))


_AGE_RE = re.compile(r"([0-9]+(?:\.[0-9]+)?)\s*(초|분|시간|일|주|개월|달|년)")


def parse_age_days(raw):
    s = "" if raw is None else str(raw)
    if "방금" in s or "지금" in s:
        return 0
    if "어제" in s:
        return 1
    m = _AGE_RE.search(s)
    if not m:
        return None
    try:
        n = float(m.group(1))
    except ValueError:
        return None
    u = m.group(2)
    if u in ("초", "분"):
        return 0
    if u == "시간":
        return round(n / 24, 2)
    if u == "일":
        return n
    if u == "주":
        return n * 7
    if u in ("개월", "달"):
        return n * 30
    if u == "년":
        return n * 365
    return None


def parse_length_sec(raw) -> int:
    s = "" if raw is None else str(raw).strip()
    if not s or not re.fullmatch(r"[0-9:]+", s):
        return 0
    try:
        parts = [int(p) for p in s.split(":")]
    except ValueError:
        return 0
    sec = 0
    for p in parts:
        sec = sec * 60 + p
    return sec


def compute_index(views, subs):
    try:
        v = float(views or 0)
        s = float(subs or 0)
    except (TypeError, ValueError):
        return None
    if v <= 0 or s <= 0:
        return None
    return round(v / s + 1e-12, 2) if False else int((v / s) * 100 + 0.5) / 100


def grade_for(index):
    if index is None:
        return None
    i = float(index or 0)
    if i >= GRADE_MIN["MEGA"]:
        return "MEGA"
    if i >= GRADE_MIN["HOT"]:
        return "HOT"
    if i >= GRADE_MIN["WARM"]:
        return "WARM"
    return "CALM"


_TAG_RE = re.compile(r"#([^\s#]{1,24})")
_PUNCT_RE = re.compile(r"[\[\](){}<>〈〉《》「」『』\"'`~!@#$%^&*_=+|\\/:;,.?\-–—·•…]")
_KEEP_RE = re.compile(r"[^\w가-힣ㄱ-ㅎㅏ-ㅣ]")


def extract_keywords(title) -> list:
    raw = "" if title is None else str(title)
    out: list[str] = []
    seen: set[str] = set()

    def push(w):
        k = str(w or "").strip()
        if not k or len(k) < 1:
            return
        key = k.lower()
        if key in seen or len(out) >= 6:
            return
        seen.add(key)
        out.append(k)

    for m in _TAG_RE.finditer(raw):
        if len(out) >= 3:
            break
        w = _KEEP_RE.sub("", m.group(1))
        if len(w) >= 2 and not re.fullmatch(r"[0-9]+", w):
            push(w)
    cleaned = _PUNCT_RE.sub(" ", _TAG_RE.sub(" ", raw))
    for tok in cleaned.split():
        if len(out) >= 6:
            break
        t = _KEEP_RE.sub("", tok)
        if len(t) < 2:
            continue
        if re.fullmatch(r"[0-9]+", t):
            continue
        if t.lower() in STOPWORDS:
            continue
        push(t)
    return out


_BAD_WORDS = ["시발", "씨발", "ㅅㅂ", "병신", "ㅂㅅ", "개새끼", "좆", "fuck", "shit"]
_LINK_RE = re.compile(r"(https?://|www\.|\.com|\.net|\.kr|\.io|\.xyz|t\.me|bit\.ly)", re.I)


def is_blocked_text(text) -> bool:
    s = "" if text is None else str(text)
    if _LINK_RE.search(s):
        return True
    low = s.lower()
    return any(w in low for w in _BAD_WORDS)


_CTRL_RE = re.compile(r"[\u0000-\u001f\u007f]")


def normalize_nickname(raw) -> str:
    s = _CTRL_RE.sub(" ", "" if raw is None else str(raw))
    s = " ".join(s.split()).strip()
    if not s:
        return "익명"
    return s[:MAX_NICKNAME_LEN]


def normalize_comment_body(raw) -> str:
    s = "" if raw is None else str(raw)
    s = re.sub(r"[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]", " ", s)
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\s*\n\s*", " ", s).strip()
    return s[:MAX_COMMENT_LEN]


_VID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")


def is_valid_video_id(v) -> bool:
    return isinstance(v, str) and bool(_VID_RE.match(v))


def strip_html(s) -> str:
    s = "" if s is None else str(s)
    s = re.sub(r"<[^>]*>", "", s)
    for a, b in (("&quot;", '"'), ("&#39;", "'"), ("&amp;", "&"), ("&lt;", "<"), ("&gt;", ">")):
        s = s.replace(a, b)
    return " ".join(s.split()).strip()


def extract_handle_from_url(u) -> str:
    m = re.search(r"youtube\.com/(@[^/?#]+)", str(u or ""), re.I)
    if not m:
        return ""
    try:
        return urllib.parse.unquote(m.group(1))
    except Exception:
        return m.group(1)


def collect_by_key(node, key, out=None, depth=0):
    if out is None:
        out = []
    if node is None or depth > 14:
        return out
    if isinstance(node, list):
        for v in node:
            collect_by_key(v, key, out, depth + 1)
        return out
    if isinstance(node, dict):
        if key in node:
            out.append(node[key])
        for v in node.values():
            if isinstance(v, (dict, list)):
                collect_by_key(v, key, out, depth + 1)
    return out


def parse_video_renderer(v, category="전체"):
    if not isinstance(v, dict) or not v.get("videoId"):
        return None
    vid = str(v["videoId"])
    if not _VID_RE.match(vid):
        return None
    byline = ((v.get("longBylineText") or {}).get("runs") or (v.get("ownerText") or {}).get("runs") or [])
    first = byline[0] if byline else {}
    nav = ((first.get("navigationEndpoint") or {}).get("browseEndpoint") or {}) if isinstance(first, dict) else {}
    handle = nav.get("canonicalBaseUrl") or ""
    try:
        handle = urllib.parse.unquote(handle).lstrip("/") if handle else ""
    except Exception:
        handle = ""
    title = text_of(v.get("title"))
    views = parse_count_text(text_of(v.get("viewCountText")))
    published_text = text_of(v.get("publishedTimeText"))
    length_text = text_of(v.get("lengthText"))
    length_sec = parse_length_sec(length_text)
    thumbs = ((v.get("thumbnail") or {}).get("thumbnails") or [])
    thumbnail = ""
    for t in thumbs:
        if isinstance(t, dict) and t.get("url"):
            if not thumbnail or (t.get("width") or 0) >= 320:
                thumbnail = t["url"]
    return {
        "id": vid,
        "title": title,
        "channelId": nav.get("browseId") or "",
        "channelTitle": first.get("text", "") if isinstance(first, dict) else "",
        "handle": handle,
        "views": views,
        "publishedText": published_text,
        "publishedDays": parse_age_days(published_text),
        "lengthText": length_text,
        "lengthSec": length_sec,
        "isShorts": 0 < length_sec <= 60,
        "thumbnail": thumbnail or f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
        "url": f"https://www.youtube.com/watch?v={vid}",
        "category": category,
        "source": "search",
    }


def parse_shorts_lockup(sv, category="쇼츠"):
    if not isinstance(sv, dict):
        return None
    vid = ""
    ent = sv.get("entityId")
    if isinstance(ent, str) and ent.startswith("shorts-shelf-item-"):
        vid = ent[len("shorts-shelf-item-"):]
    if not vid:
        ep = ((sv.get("onTap") or {}).get("innertubeCommand") or {}).get("reelWatchEndpoint") or {}
        vid = str(ep.get("videoId") or "")
    if not _VID_RE.match(vid):
        return None
    meta = sv.get("overlayMetadata") or {}
    title = (meta.get("primaryText") or {}).get("content") or ""
    parts = [((p or {}).get("text") or {}).get("content") or "" for p in ((meta.get("secondRow") or {}).get("metadataParts") or [])]
    parts = [p for p in parts if p]
    segs = [s.strip() for s in " · ".join(parts).split("·") if s.strip()]
    views_part = next((s for s in segs if "조회수" in s), "")
    age_part = next((s for s in segs if "조회수" not in s and ("전" in s or "어제" in s or "방금" in s)), "")
    views = parse_count_text(views_part)
    published_text = age_part
    sources = []
    tv = sv.get("thumbnailViewModel") or {}
    if isinstance(tv.get("image"), dict) and tv["image"].get("sources"):
        sources = tv["image"]["sources"]
    elif isinstance(tv.get("thumbnailViewModel"), dict) and isinstance(tv["thumbnailViewModel"].get("image"), dict):
        sources = tv["thumbnailViewModel"]["image"].get("sources") or []
    thumbnail = ""
    if sources:
        last = sources[-1] if isinstance(sources[-1], dict) else {}
        first = sources[0] if isinstance(sources[0], dict) else {}
        thumbnail = last.get("url") or first.get("url") or ""
    return {
        "id": vid,
        "title": title,
        "channelId": "",
        "channelTitle": "",
        "handle": "",
        "views": views,
        "publishedText": published_text,
        "publishedDays": parse_age_days(published_text),
        "lengthText": "",
        "lengthSec": 0,
        "isShorts": True,
        "thumbnail": thumbnail or f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
        "url": f"https://www.youtube.com/shorts/{vid}",
        "category": category,
        "source": "shorts",
    }


def parse_channel_renderer(c):
    if not isinstance(c, dict) or not c.get("channelId"):
        return None
    handle = text_of(c.get("subscriberCountText"))
    if handle and not handle.startswith("@"):
        handle = "@" + handle
    return {
        "channelId": str(c["channelId"]),
        "title": text_of(c.get("title")),
        "handle": handle,
        "subscribers": parse_count_text(text_of(c.get("videoCountText"))),
    }


def extract_videos_from_search(data):
    out = []
    for vr in collect_by_key(data, "videoRenderer"):
        p = parse_video_renderer(vr)
        if p and p["title"]:
            out.append(p)
    return out


def extract_shorts_from_search(data):
    out = []
    for sv in collect_by_key(data, "shortsLockupViewModel"):
        p = parse_shorts_lockup(sv)
        if p and p["title"]:
            out.append(p)
    return out


def extract_channels_from_search(data):
    out = []
    for ch in collect_by_key(data, "channelRenderer"):
        p = parse_channel_renderer(ch)
        if p:
            out.append(p)
    return out


def sort_videos(videos) -> list:
    def key(v):
        idx = -1 if v.get("index") is None else float(v.get("index") or 0)
        return (-idx, -(int(v.get("views") or 0)))

    return sorted(list(videos or []), key=key)


def build_stats(videos) -> dict:
    lst = list(videos or [])
    stats = {"total": len(lst), "shorts": 0, "longform": 0, "rising": 0, "mega": 0, "smallChannel": 0, "withIndex": 0}
    for v in lst:
        if v.get("isShorts"):
            stats["shorts"] += 1
        else:
            stats["longform"] += 1
        idx = v.get("index")
        if idx is not None:
            stats["withIndex"] += 1
            if idx >= RISING_INDEX:
                stats["rising"] += 1
            if idx >= GRADE_MIN["MEGA"]:
                stats["mega"] += 1
            subs = int(v.get("subscribers") or 0)
            if 0 < subs <= SMALL_CHANNEL_MAX and idx >= 1.0:
                stats["smallChannel"] += 1
    return stats


def finalize_videos(videos, channel_map, now_ms) -> list:
    out = []
    seen = set()
    for v in videos or []:
        if not v or not v.get("id") or v["id"] in seen:
            continue
        seen.add(v["id"])
        pd = v.get("publishedDays")
        if pd is not None and pd > MAX_AGE_DAYS:
            continue
        ch = channel_map.get(v.get("channelId") or "") or {}
        subs = int(v.get("subscribers") or 0) or int(ch.get("subs") or 0)
        idx = compute_index(v.get("views"), subs)
        kws = extract_keywords(v.get("title"))
        kwq = (kws[0] if kws else (str(v.get("title") or "")[:20] or v["id"]))
        out.append({
            "id": v["id"],
            "title": v.get("title") or "",
            "channelId": v.get("channelId") or "",
            "channelTitle": v.get("channelTitle") or ch.get("title") or "",
            "handle": v.get("handle") or ch.get("handle") or "",
            "subscribers": subs,
            "views": int(v.get("views") or 0),
            "index": idx,
            "grade": grade_for(idx),
            "isShorts": bool(v.get("isShorts")),
            "lengthSec": int(v.get("lengthSec") or 0),
            "lengthText": v.get("lengthText") or "",
            "publishedText": v.get("publishedText") or "",
            "publishedDays": pd,
            "thumbnail": v.get("thumbnail") or f"https://i.ytimg.com/vi/{v['id']}/hqdefault.jpg",
            "url": v.get("url") or f"https://www.youtube.com/watch?v={v['id']}",
            "category": v.get("category") or "전체",
            "keywords": kws,
            "kwUrl": "https://kw.1yeol.com/?q=" + urllib.parse.quote(kwq),
            "source": v.get("source") or "search",
        })
    return sort_videos(out)[:MAX_VIDEOS]


# ───────────────────────────── 네트워크 클라이언트 ─────────────────────────────

class YouTubeClient:
    """유튜브 공개 웹(InnerTube) 검색·oEmbed 클라이언트 (실제 HTTP)."""

    def __init__(self, timeout: int = 12):
        self.timeout = timeout
        self.calls = 0

    def _post(self, path: str, body: dict):
        url = f"https://www.youtube.com/youtubei/v1/{path}?prettyPrint=false"
        req = urllib.request.Request(url, data=json.dumps(body).encode(), headers=YT_HEADERS, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception:
            return None

    def search(self, query: str, params: str):
        self.calls += 1
        return self._post("search", {"context": INNERTUBE_CTX, "query": query, "params": params})

    def oembed(self, video_id: str):
        self.calls += 1
        url = f"https://www.youtube.com/oembed?url={urllib.parse.quote('https://www.youtube.com/shorts/' + video_id)}&format=json"
        req = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": YT_HEADERS["User-Agent"]})
        try:
            with urllib.request.urlopen(req, timeout=8) as r:
                j = json.loads(r.read().decode("utf-8"))
                return {"authorName": j.get("author_name", ""), "handle": extract_handle_from_url(j.get("author_url", ""))}
        except Exception:
            return None


class YouTubeApiClient:
    """YouTube Data API v3 클라이언트."""

    def __init__(self, timeout: int = 10):
        self.timeout = timeout

    def get(self, url: str):
        req = urllib.request.Request(url)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as r:
                return r.status, r.read().decode("utf-8", "ignore")
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "ignore")
        except Exception as e:  # noqa: BLE001
            return 0, str(e)


def parse_iso_duration(s) -> int:
    m = re.match(r"^PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$", str(s or ""))
    if not m:
        return 0
    return int(m.group(1) or 0) * 3600 + int(m.group(2) or 0) * 60 + int(m.group(3) or 0)


def try_youtube_api(api_client, env) -> dict:
    key_raw = (env or {}).get("YOUTUBE_API_KEY") or ""
    if not key_raw:
        return {"ok": False, "reason": "not_configured", "videos": []}
    key = urllib.parse.quote(key_raw, safe="")
    url = f"https://www.googleapis.com/youtube/v3/videos?part=snippet,statistics,contentDetails&chart=mostPopular&regionCode=KR&maxResults=30&key={key}"
    status, body = api_client.get(url)
    if status == 403:
        reason = "permission_denied" if re.search(r"PERMISSION_DENIED|accessNotConfigured|forbidden", body, re.I) else "forbidden"
        return {"ok": False, "reason": reason, "videos": []}
    if status != 200:
        return {"ok": False, "reason": f"http_{status}", "videos": []}
    try:
        data = json.loads(body)
    except Exception:
        return {"ok": False, "reason": "bad_json", "videos": []}
    items = data.get("items") or []
    if not items:
        return {"ok": False, "reason": "empty", "videos": []}
    ch_ids = list(dict.fromkeys([(it.get("snippet") or {}).get("channelId") for it in items if (it.get("snippet") or {}).get("channelId")]))
    subs = {}
    if ch_ids:
        ch_url = f"https://www.googleapis.com/youtube/v3/channels?part=statistics&id={urllib.parse.quote(','.join(ch_ids), safe='')}&key={key}"
        st, cb = api_client.get(ch_url)
        if st == 200:
            try:
                for c in (json.loads(cb).get("items") or []):
                    n = (c.get("statistics") or {}).get("subscriberCount")
                    try:
                        subs[c.get("id")] = int(n)
                    except (TypeError, ValueError):
                        pass
            except Exception:
                pass
    videos = []
    for it in items:
        sn = it.get("snippet") or {}
        stt = it.get("statistics") or {}
        cd = it.get("contentDetails") or {}
        vid = str(it.get("id") or "")
        views = int(stt.get("viewCount") or 0)
        subs_n = int(subs.get(sn.get("channelId")) or 0)
        length_sec = parse_iso_duration(cd.get("duration"))
        thumbs = sn.get("thumbnails") or {}
        thumb = ((thumbs.get("high") or thumbs.get("medium") or thumbs.get("default") or {}) or {}).get("url") or f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg"
        is_shorts = 0 < length_sec <= 60
        videos.append({
            "id": vid,
            "title": sn.get("title") or "",
            "channelId": sn.get("channelId") or "",
            "channelTitle": sn.get("channelTitle") or "",
            "handle": "",
            "subscribers": subs_n,
            "views": views,
            "index": compute_index(views, subs_n),
            "isShorts": is_shorts,
            "lengthSec": length_sec,
            "lengthText": "",
            "publishedText": sn.get("publishedAt") or "",
            "publishedDays": None,
            "thumbnail": thumb,
            "url": f"https://www.youtube.com/shorts/{vid}" if is_shorts else f"https://www.youtube.com/watch?v={vid}",
            "category": "전체",
            "source": "api",
        })
    videos = [v for v in videos if v["id"] and v["title"]]
    return {"ok": True, "reason": "ok", "videos": videos}


def default_fetch_naver_news(env) -> list:
    env = env or {}
    if not env.get("NAVER_CLIENT_ID") or not env.get("NAVER_CLIENT_SECRET"):
        return []
    url = f"https://openapi.naver.com/v1/search/news.json?query={urllib.parse.quote(NAEWS_QUERY)}&display={NEWS_DISPLAY}&sort=date"
    req = urllib.request.Request(url, headers={
        "X-Naver-Client-Id": env["NAVER_CLIENT_ID"],
        "X-Naver-Client-Secret": env["NAVER_CLIENT_SECRET"],
    })
    try:
        with urllib.request.urlopen(req, timeout=8) as r:
            data = json.loads(r.read().decode("utf-8"))
    except Exception:
        return []
    out = []
    for it in (data.get("items") or []):
        title = strip_html(it.get("title"))
        link = it.get("originallink") or it.get("link") or ""
        if title and link:
            out.append({
                "title": title,
                "link": link,
                "description": strip_html(it.get("description"))[:160],
                "pubDate": it.get("pubDate") or "",
            })
    return out


# ───────────────────────────── D1(로컬) 헬퍼 ─────────────────────────────

def init_db(db_path: pathlib.Path, fresh: bool = True) -> None:
    if fresh and db_path.exists():
        db_path.unlink()
    conn = sqlite3.connect(db_path)
    try:
        conn.executescript((ROOT / "schema.sql").read_text(encoding="utf-8"))
        conn.commit()
    finally:
        conn.close()


def reset_baseline(db_path: pathlib.Path) -> None:
    conn = sqlite3.connect(db_path)
    try:
        for t in ("tr_videos_cache", "tr_votes", "tr_comments", "tr_rate_events", "tr_api_usage"):
            conn.execute(f"DELETE FROM {t}")
        conn.commit()
    finally:
        conn.close()


def load_channel_map(conn, now_ms: int) -> dict:
    out = {}
    row = conn.execute("SELECT payload FROM tr_videos_cache WHERE cache_key = 'channels:v1'").fetchone()
    if row and row[0]:
        try:
            parsed = json.loads(row[0])
            for k, c in (parsed or {}).items():
                if isinstance(c, dict) and c.get("at") and now_ms - int(c["at"]) < CHANNEL_CACHE_KEEP_MS:
                    out[k] = c
        except Exception:
            pass
    return out


def save_channel_map(conn, channel_map: dict, now_ms: int) -> None:
    conn.execute(
        "INSERT OR REPLACE INTO tr_videos_cache (cache_key, payload, created_at, expires_at) VALUES ('channels:v1', ?, ?, ?)",
        (json.dumps(channel_map, ensure_ascii=False), now_ms, now_ms + CHANNEL_CACHE_KEEP_MS),
    )
    conn.commit()


def channel_lookup(yt, query, expected_channel_id=None):
    if not query:
        return None
    data = yt.search(query, SEARCH_PARAMS_CHANNEL)
    if not data:
        return None
    lst = extract_channels_from_search(data)
    if expected_channel_id:
        for c in lst:
            if c["channelId"] == expected_channel_id:
                return c
        return None
    for c in lst:
        if c["subscribers"] > 0:
            return c
    return None


def build_radar(conn, yt, env, now_ms: int, api=None, news_fn=None) -> dict:
    channel_map = load_channel_map(conn, now_ms)
    meta = {"source": "youtube_web", "youtubeApi": "not_configured"}
    videos = []

    if api is not None and (env or {}).get("YOUTUBE_API_KEY"):
        try:
            res = try_youtube_api(api, env)
            if res["ok"] and res["videos"]:
                videos = res["videos"]
                meta["source"] = "youtube_api"
                meta["youtubeApi"] = "ok"
            else:
                meta["youtubeApi"] = res["reason"] or "error"
        except Exception:
            meta["youtubeApi"] = "error"

    if not videos:
        by_id = {}
        for qq in SEARCH_QUERIES:
            data = yt.search(qq["q"], SEARCH_PARAMS_WEEK)
            if not data:
                continue
            for it in extract_videos_from_search(data):
                it["category"] = qq["cat"]
                prev = by_id.get(it["id"])
                if not prev:
                    by_id[it["id"]] = it
                elif prev.get("category") == "전체" and it["category"] != "전체":
                    prev["category"] = it["category"]
        sdata = yt.search(SHORTS_QUERY["q"], SEARCH_PARAMS_SHORTS)
        if sdata:
            for it in extract_shorts_from_search(sdata):
                it["category"] = SHORTS_QUERY["cat"]
                if it["id"] not in by_id:
                    by_id[it["id"]] = it
        web_videos = list(by_id.values())
        if not web_videos:
            raise RuntimeError("no_web_videos")

        need = {}
        for v in web_videos:
            cid = v.get("channelId") or ""
            if not cid or v.get("isShorts"):
                continue
            cached = channel_map.get(cid)
            fresh = bool(cached) and now_ms - int(cached.get("at") or 0) < CHANNEL_TTL_SEC * 1000 and int(cached.get("subs") or 0) > 0
            if fresh:
                continue
            if not cached:
                channel_map[cid] = {"subs": 0, "title": v.get("channelTitle") or "", "handle": v.get("handle") or "", "at": 0}
            cur = need.get(cid)
            if not cur or v["views"] > cur["views"]:
                need[cid] = {
                    "channelId": cid, "views": v["views"],
                    "handle": v.get("handle") or (cached or {}).get("handle") or "",
                    "title": v.get("channelTitle") or "",
                    "query": v.get("handle") or v.get("channelTitle") or "",
                }
        candidates = sorted(need.values(), key=lambda c: -c["views"])[:MAX_CHANNEL_LOOKUPS]
        for c in candidates:
            found = channel_lookup(yt, c["query"], c["channelId"])
            if not found and c["title"] and c["title"] != c["query"]:
                found = channel_lookup(yt, c["title"], c["channelId"])
            if found:
                channel_map[c["channelId"]] = {"subs": found["subscribers"] or 0, "title": found["title"] or c["title"], "handle": found["handle"] or c["handle"], "at": now_ms}
            elif c["channelId"] not in channel_map:
                channel_map[c["channelId"]] = {"subs": 0, "title": c["title"], "handle": c["handle"], "at": now_ms}

        top_shorts = sorted([v for v in web_videos if v.get("isShorts") and not v.get("channelId")], key=lambda v: -v["views"])[:MAX_SHORTS_RESOLVE]
        for v in top_shorts:
            oe = yt.oembed(v["id"])
            if not oe or not (oe.get("handle") or oe.get("authorName")):
                continue
            found = channel_lookup(yt, oe.get("handle"), None) if oe.get("handle") else None
            if not found and oe.get("authorName"):
                found = channel_lookup(yt, oe["authorName"], None)
            if not found:
                continue
            cid = found["channelId"]
            if cid not in channel_map or now_ms - int(channel_map[cid].get("at") or 0) >= CHANNEL_TTL_SEC * 1000:
                channel_map[cid] = {"subs": found["subscribers"] or 0, "title": found["title"] or oe.get("authorName") or "", "handle": found["handle"] or oe.get("handle") or "", "at": now_ms}
            v["channelId"] = cid
            v["channelTitle"] = found["title"] or oe.get("authorName") or ""
            v["handle"] = found["handle"] or oe.get("handle") or ""
        videos = web_videos

    news = []
    try:
        news = (news_fn or default_fetch_naver_news)(env) or []
    except Exception:
        news = []

    final_videos = finalize_videos(videos, channel_map, now_ms)
    if not final_videos:
        raise RuntimeError("no_videos_after_finalize")
    stats = build_stats(final_videos)
    save_channel_map(conn, channel_map, now_ms)
    return {
        "builtAt": now_ms,
        "source": meta["source"],
        "youtubeApi": meta["youtubeApi"],
        "stats": stats,
        "videos": final_videos,
        "news": news,
        "newsBuiltAt": now_ms,
    }


def client_key(ip: str) -> str:
    return "tr-radar:" + hashlib.sha256(ip.encode("utf-8")).hexdigest()[:16]


def hash_comment_password(salt: str, password: str) -> str:
    return hashlib.sha256(f"trend-comment:{salt}:{password}".encode("utf-8")).hexdigest()


def decorate_radar(conn, payload, now_ms, cached=False, stale=False, expires_at=None) -> dict:
    votes = {}
    for vid, vote, n in conn.execute("SELECT video_id, vote, COUNT(*) FROM tr_votes GROUP BY video_id, vote"):
        if vote in ("up", "mid", "down"):
            votes.setdefault(vid, {"up": 0, "mid": 0, "down": 0})[vote] = n
    counts = {vid: n for vid, n in conn.execute("SELECT video_id, COUNT(*) FROM tr_comments WHERE hidden = 0 GROUP BY video_id")}
    videos = []
    for v in payload.get("videos") or []:
        nv = dict(v)
        nv["votes"] = votes.get(v["id"], {"up": 0, "mid": 0, "down": 0})
        nv["commentCount"] = counts.get(v["id"], 0)
        videos.append(nv)
    return {
        "ok": True,
        "cached": bool(cached),
        "stale": bool(stale),
        "generatedAt": utc_iso(int(payload.get("builtAt") or now_ms)),
        "cacheUntil": utc_iso(int(expires_at)) if expires_at is not None else None,
        "ttlSec": CACHE_TTL_SEC,
        "source": payload.get("source") or "youtube_web",
        "youtubeApi": payload.get("youtubeApi") or "not_configured",
        "stats": payload.get("stats") or build_stats(videos),
        "videos": videos,
        "news": payload.get("news") if isinstance(payload.get("news"), list) else [],
        "newsBuiltAt": utc_iso(int(payload["newsBuiltAt"])) if payload.get("newsBuiltAt") else None,
        "serverTime": utc_iso(now_ms),
    }


# ───────────────────────────── HTTP 서버 ─────────────────────────────

class TrRadarServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, addr, db_path: pathlib.Path, yt=None, env=None, api=None, news_fn=None,
                 now_fn=None, fail_mode=False, adsense_enabled=True):
        super().__init__(addr, Handler)
        self.db_path = pathlib.Path(db_path)
        self.yt = yt if yt is not None else YouTubeClient()
        self.env = env if env is not None else {}
        self.api = api
        self.news_fn = news_fn
        self.now_fn = now_fn or (lambda: int(time.time() * 1000))
        self.fail_mode = fail_mode
        self.adsense_enabled = adsense_enabled
        self.lock = threading.Lock()

    def now_ms(self) -> int:
        return int(self.now_fn())


class Handler(SimpleHTTPRequestHandler):
    server_version = "TrRadarLocal/1.0"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(PUBLIC), **kwargs)

    def log_message(self, fmt, *args):  # 조용히
        pass

    def _send_json(self, data: dict, status: int = 200) -> None:
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _read_json(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0 or length > 65536:
            return None
        raw = self.rfile.read(length)
        try:
            return json.loads(raw.decode("utf-8"))
        except Exception:
            return None

    def _client_key(self) -> str:
        ip = (self.headers.get("X-Forwarded-For") or self.client_address[0] or "unknown").split(",")[0].strip()
        return client_key(ip)

    def _path(self) -> str:
        return urllib.parse.urlsplit(self.path).path

    def do_HEAD(self):
        self._route(head=True)

    def do_GET(self):
        self._route(head=False)

    def do_POST(self):
        self._route_post()

    def _route(self, head=False):
        path = self._path()
        if path.startswith("/api/"):
            name = path[len("/api/"):].strip("/")
            if name == "health":
                self._api_health()
                return
            if name == "config":
                self._api_config()
                return
            if name == "radar":
                self._api_radar()
                return
            if name == "comments":
                self._api_comments_list()
                return
            if name in ("vote", "comments/delete"):
                self._send_json({"ok": False, "error": "method_not_allowed"}, 405)
                return
            self._send_json({"ok": False, "error": "not_found"}, 404)
            return
        self._serve_static(path, head=head)

    def _route_post(self):
        path = self._path()
        if not path.startswith("/api/"):
            self._serve_static(path, head=False)
            return
        name = path[len("/api/"):].strip("/")
        if name == "vote":
            self._api_vote()
        elif name == "comments":
            self._api_comment_create()
        elif name == "comments/delete":
            self._api_comment_delete()
        elif name in ("health", "config", "radar"):
            self._send_json({"ok": False, "error": "method_not_allowed"}, 405)
        else:
            self._send_json({"ok": False, "error": "not_found"}, 404)

    # ── API ──
    def _api_health(self):
        try:
            conn = sqlite3.connect(self.server.db_path)
            conn.execute("SELECT 1").fetchone()
            conn.close()
            self._send_json({"ok": True, "db": "ok", "runtime": "local-sqlite"})
        except Exception:
            self._send_json({"ok": True, "db": "error", "runtime": "local-sqlite"})

    def _api_config(self):
        self._send_json({
            "ok": True,
            "siteUrl": SITE_URL,
            "adsense": {"enabled": ADSENSE_ENABLED and self.server.adsense_enabled, "client": ADSENSE_CLIENT, "slots": ADSENSE_SLOTS},
            "limits": {
                "cacheTtlSec": CACHE_TTL_SEC, "channelTtlSec": CHANNEL_TTL_SEC, "rateWindowSec": RATE_WINDOW_SEC,
                "voteRateMax": VOTE_RATE_MAX, "commentRateMax": COMMENT_RATE_MAX, "maxCommentLen": MAX_COMMENT_LEN,
                "maxNicknameLen": MAX_NICKNAME_LEN, "smallChannelMax": SMALL_CHANNEL_MAX, "risingIndex": RISING_INDEX,
            },
            "categories": ["쇼츠", "먹방", "게임", "예능", "브이로그"],
        })

    def _api_radar(self):
        if self.server.fail_mode:
            self._send_json({"ok": False, "error": "upstream_error", "message": "지금 유튜브 데이터를 불러오지 못했어요. 잠시 후 다시 시도해 주세요."}, 502)
            return
        with self.server.lock:
            now_ms = self.server.now_ms()
            conn = sqlite3.connect(self.server.db_path)
            try:
                row = conn.execute("SELECT payload, expires_at FROM tr_videos_cache WHERE cache_key = 'radar:v1'").fetchone()
                payload = None
                if row and row[0]:
                    try:
                        payload = json.loads(row[0])
                    except Exception:
                        payload = None
                if payload and payload.get("videos") and int(row[1]) > now_ms:
                    self._send_json(decorate_radar(conn, payload, now_ms, cached=True, stale=False, expires_at=int(row[1])))
                    return
                try:
                    built = build_radar(conn, self.server.yt, self.server.env, now_ms, api=self.server.api, news_fn=self.server.news_fn)
                    expires = now_ms + CACHE_TTL_SEC * 1000
                    conn.execute(
                        "INSERT OR REPLACE INTO tr_videos_cache (cache_key, payload, created_at, expires_at) VALUES ('radar:v1', ?, ?, ?)",
                        (json.dumps(built, ensure_ascii=False), now_ms, expires),
                    )
                    conn.commit()
                    self._send_json(decorate_radar(conn, built, now_ms, cached=False, stale=False, expires_at=expires))
                except Exception:
                    if payload and payload.get("videos"):
                        self._send_json(decorate_radar(conn, payload, now_ms, cached=True, stale=True, expires_at=int(row[1]) if row and row[1] else now_ms))
                    else:
                        self._send_json({"ok": False, "error": "upstream_error", "message": "지금 유튜브 데이터를 불러오지 못했어요. 잠시 후 다시 시도해 주세요."}, 502)
            finally:
                conn.close()

    def _rate_check(self, conn, ckey: str, max_n: int, now_ms: int):
        start = now_ms - RATE_WINDOW_SEC * 1000
        used = conn.execute("SELECT COUNT(*) FROM tr_rate_events WHERE client_key = ? AND created_at >= ?", (ckey, start)).fetchone()[0]
        if used >= max_n:
            oldest = conn.execute("SELECT MIN(created_at) FROM tr_rate_events WHERE client_key = ? AND created_at >= ?", (ckey, start)).fetchone()[0]
            base = int(oldest or start)
            retry = max(1, int((base + RATE_WINDOW_SEC * 1000 - now_ms) / 1000 + 0.999))
            return False, retry
        conn.execute("INSERT INTO tr_rate_events (client_key, created_at) VALUES (?, ?)", (ckey, now_ms))
        return True, 0

    def _vote_counts(self, conn, video_id: str) -> dict:
        out = {"up": 0, "mid": 0, "down": 0}
        for vote, n in conn.execute("SELECT vote, COUNT(*) FROM tr_votes WHERE video_id = ? GROUP BY vote", (video_id,)):
            if vote in out:
                out[vote] = n
        return out

    def _api_vote(self):
        body = self._read_json()
        video_id = (body or {}).get("videoId")
        vote = (body or {}).get("vote")
        if not is_valid_video_id(video_id) or vote not in ("up", "mid", "down"):
            self._send_json({"ok": False, "error": "invalid_vote", "message": "잘못된 요청이에요."}, 400)
            return
        now_ms = self.server.now_ms()
        conn = sqlite3.connect(self.server.db_path)
        try:
            ckey = self._client_key()
            ok, retry = self._rate_check(conn, ckey, VOTE_RATE_MAX, now_ms)
            conn.commit()
            if not ok:
                self._send_json({"ok": False, "error": "rate_limited", "message": "잠시 후 다시 투표해 주세요.", "retryAfterSec": retry}, 429)
                return
            conn.execute(
                "INSERT INTO tr_votes (video_id, client_key, vote, created_at) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(video_id, client_key) DO UPDATE SET vote = excluded.vote, created_at = excluded.created_at",
                (video_id, ckey, vote, now_ms),
            )
            conn.execute("DELETE FROM tr_rate_events WHERE created_at < ?", (now_ms - 24 * 3600 * 1000,))
            conn.commit()
            self._send_json({"ok": True, "videoId": video_id, "myVote": vote, "votes": self._vote_counts(conn, video_id)})
        finally:
            conn.close()

    def _api_comments_list(self):
        q = urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query)
        video_id = (q.get("videoId") or [""])[0]
        if not is_valid_video_id(video_id):
            self._send_json({"ok": False, "error": "invalid_video", "message": "잘못된 영상 주소예요."}, 400)
            return
        conn = sqlite3.connect(self.server.db_path)
        try:
            rows = conn.execute(
                "SELECT id, video_id, nickname, body, created_at FROM tr_comments WHERE video_id = ? AND hidden = 0 ORDER BY id DESC LIMIT 50",
                (video_id,),
            ).fetchall()
            comments = [{"id": r[0], "videoId": r[1], "nickname": r[2], "body": r[3], "createdAt": utc_iso(int(r[4]))} for r in rows]
            self._send_json({"ok": True, "videoId": video_id, "comments": comments, "count": len(comments)})
        finally:
            conn.close()

    def _api_comment_create(self):
        body = self._read_json()
        video_id = (body or {}).get("videoId")
        if not is_valid_video_id(video_id):
            self._send_json({"ok": False, "error": "invalid_video", "message": "잘못된 영상 주소예요."}, 400)
            return
        nickname = normalize_nickname((body or {}).get("nickname"))
        text = normalize_comment_body((body or {}).get("body"))
        password = str((body or {}).get("password") or "")
        if len(text) < 2:
            self._send_json({"ok": False, "error": "invalid_body", "message": "한줄 댓글은 2자 이상 입력해 주세요."}, 400)
            return
        if not re.fullmatch(r"[0-9]{4}", password):
            self._send_json({"ok": False, "error": "invalid_password", "message": "삭제용 4자리 비밀번호를 숫자로 입력해 주세요."}, 400)
            return
        if is_blocked_text(text) or is_blocked_text(nickname):
            self._send_json({"ok": False, "error": "blocked_text", "message": "링크·욕설이 들어간 댓글은 등록할 수 없어요."}, 400)
            return
        now_ms = self.server.now_ms()
        conn = sqlite3.connect(self.server.db_path)
        try:
            ckey = self._client_key()
            ok, retry = self._rate_check(conn, ckey, COMMENT_RATE_MAX, now_ms)
            conn.commit()
            if not ok:
                self._send_json({"ok": False, "error": "rate_limited", "message": "댓글은 1시간에 5개까지 등록할 수 있어요. 잠시 후 다시 시도해 주세요.", "retryAfterSec": retry}, 429)
                return
            salt = secrets.token_hex(4)
            pw_hash = f"{salt}:{hash_comment_password(salt, password)}"
            cur = conn.execute(
                "INSERT INTO tr_comments (video_id, nickname, body, pw_hash, client_key, created_at, hidden) VALUES (?, ?, ?, ?, ?, ?, 0)",
                (video_id, nickname, text, pw_hash, ckey, now_ms),
            )
            conn.commit()
            cid = cur.lastrowid
            count = conn.execute("SELECT COUNT(*) FROM tr_comments WHERE video_id = ? AND hidden = 0", (video_id,)).fetchone()[0]
            self._send_json({"ok": True, "comment": {"id": cid, "videoId": video_id, "nickname": nickname, "body": text, "createdAt": utc_iso(now_ms)}, "commentCount": count}, 201)
        finally:
            conn.close()

    def _api_comment_delete(self):
        body = self._read_json()
        video_id = (body or {}).get("videoId")
        try:
            cid = int((body or {}).get("id"))
        except (TypeError, ValueError):
            cid = 0
        password = str((body or {}).get("password") or "")
        if not is_valid_video_id(video_id) or cid <= 0 or not re.fullmatch(r"[0-9]{4}", password):
            self._send_json({"ok": False, "error": "invalid_request", "message": "삭제 정보가 올바르지 않아요."}, 400)
            return
        now_ms = self.server.now_ms()
        conn = sqlite3.connect(self.server.db_path)
        try:
            row = conn.execute("SELECT id, pw_hash FROM tr_comments WHERE id = ? AND video_id = ? AND hidden = 0", (cid, video_id)).fetchone()
            if not row:
                self._send_json({"ok": False, "error": "not_found", "message": "이미 삭제되었거나 없는 댓글이에요."}, 404)
                return
            salt, _, stored = str(row[1] or "").partition(":")
            if not salt or hash_comment_password(salt, password) != stored:
                self._send_json({"ok": False, "error": "wrong_password", "message": "비밀번호가 맞지 않아요."}, 403)
                return
            conn.execute("UPDATE tr_comments SET hidden = 1 WHERE id = ?", (cid,))
            conn.commit()
            count = conn.execute("SELECT COUNT(*) FROM tr_comments WHERE video_id = ? AND hidden = 0", (video_id,)).fetchone()[0]
            self._send_json({"ok": True, "deleted": True, "id": cid, "commentCount": count, "deletedAt": utc_iso(now_ms)})
        finally:
            conn.close()

    # ── 정적 파일 ──
    def _serve_static(self, path: str, head: bool = False):
        clean = urllib.parse.unquote(path)
        if clean in ("/", ""):
            clean = "/index.html"
        if clean == "/privacy":
            clean = "/privacy.html"
        if clean == "/sitemap.xml":
            clean = "/sitemap.xml"
        target = (PUBLIC / clean.lstrip("/")).resolve()
        try:
            target.relative_to(PUBLIC.resolve())
        except ValueError:
            target = None
        if not target or not target.exists() or target.is_dir():
            body = (PUBLIC / "404.html").read_bytes() if (PUBLIC / "404.html").exists() else b"404"
            self.send_response(404)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            if not head:
                self.wfile.write(body)
            return
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in ("application/javascript", "application/json", "application/xml", "image/svg+xml"):
            ctype += "; charset=utf-8"
        body = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if not head:
            self.wfile.write(body)


def create_server(port: int = 0, db_path=None, fresh: bool = True, yt=None, env=None, api=None,
                  news_fn=None, now_fn=None, fail_mode: bool = False, adsense_enabled: bool = True) -> TrRadarServer:
    dbp = pathlib.Path(db_path) if db_path else DEFAULT_DB
    if fresh:
        init_db(dbp, fresh=True)
    srv = TrRadarServer(("127.0.0.1", port), dbp, yt=yt, env=env, api=api, news_fn=news_fn,
                        now_fn=now_fn, fail_mode=fail_mode, adsense_enabled=adsense_enabled)
    return srv


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8795)
    ap.add_argument("--db", default=str(DEFAULT_DB))
    ap.add_argument("--fresh", action="store_true")
    args = ap.parse_args()
    env = {k: os.environ.get(k) for k in ("YOUTUBE_API_KEY", "NAVER_CLIENT_ID", "NAVER_CLIENT_SECRET") if os.environ.get(k)}
    srv = create_server(port=args.port, db_path=args.db, fresh=args.fresh, env=env,
                        api=YouTubeApiClient() if env.get("YOUTUBE_API_KEY") else None)
    print(f"yt-trend-radar local server: http://127.0.0.1:{args.port}")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

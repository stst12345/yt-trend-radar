#!/usr/bin/env python3
"""📺 유튜브 떡상 레이더 — '영상 찾기' UI 종단 테스트 (Playwright + API 목 응답).

외부 네트워크·YouTube 쿼터를 쓰지 않도록 /api/* 요청을 page.route 로 가로채 목 데이터를 돌려준다.
실행:
    LD_LIBRARY_PATH=/workspace/.libs/usr/lib/x86_64-linux-gnu python3 tests/test_finder_ui.py
"""
from __future__ import annotations

import functools
import http.server
import json
import pathlib
import sys
import threading
import time
import urllib.parse

ROOT = pathlib.Path(__file__).resolve().parent.parent
PUBLIC = ROOT / "public"
sys.path.insert(0, str(ROOT))

from playwright.sync_api import sync_playwright  # noqa: E402

passes = 0
fails: list[str] = []


def check(name, got, want):
    global passes
    if got == want:
        passes += 1
    else:
        fails.append(name)
        print(f"  FAIL {name}: {got!r} (기대 {want!r})")


def check_true(name, cond, detail=""):
    global passes
    if cond:
        passes += 1
    else:
        fails.append(name)
        print(f"  FAIL {name}" + (f" — {detail}" if detail else ""))


def wait_until(page, expr, timeout=8.0):
    end = time.time() + timeout
    while time.time() < end:
        try:
            if page.evaluate(expr):
                return True
        except Exception:
            pass
        page.wait_for_timeout(100)
    return False


def make_result(i, *, title=None, shorts=False, perf=10.0, ptier="GREAT", contrib=5.0, ctier="GOOD",
                subs=25000, views=250000, vph=1000, published="2026-12-29T12:00:00Z", ptext="3일 전",
                channel_id="UC1234567890123456789012", channel_title="테스트채널", published_at=None):
    vid = f"VID{i:08d}"[:11]
    return {
        "id": vid,
        "title": title or f"테스트 영상 {i}",
        "url": f"https://www.youtube.com/shorts/{vid}" if shorts else f"https://www.youtube.com/watch?v={vid}",
        "thumbnail": f"https://i.ytimg.com/vi/{vid}/hqdefault.jpg",
        "publishedAt": published,
        "publishedText": ptext,
        "publishedDays": 3,
        "ageHours": 72,
        "views": views,
        "likes": 1200,
        "comments": 45,
        "lengthSec": 45 if shorts else 253,
        "lengthText": "0:45" if shorts else "4:13",
        "isShorts": shorts,
        "channelId": channel_id,
        "channelTitle": channel_title,
        "channelHandle": "@testchan",
        "channelPublishedAt": published_at or "2021-03-05T00:00:00Z",
        "subscribers": subs,
        "channelTotalViews": 1000000,
        "channelVideoCount": 100,
        "avgChannelViews": 10000,
        "subscriberConversion": 0.025,
        "performance": perf,
        "contribution": contrib,
        "performanceTier": ptier,
        "contributionTier": ctier,
        "viewsPerHour": vph,
        "viewsPerDay": (vph or 0) * 24 if vph is not None else None,
        "likeRate": 0.0048,
        "keywords": ["테스트", "영상"],
        "kwUrl": "https://kw.1yeol.com/?q=%ED%85%8C%EC%8A%A4%ED%8A%B8",
    }


def results_for(q):
    base = [
        make_result(1, title=f"[{q}] 성과도 최고 영상", perf=25.4, ptier="GREAT", contrib=8.2, ctier="GOOD", subs=10000, views=254000, vph=3600),
        make_result(2, title=f"[{q}] 기여도 최고 영상", perf=3.1, ptier="GOOD", contrib=15.0, ctier="GREAT", subs=50000, views=155000, vph=900, shorts=True),
        make_result(3, title=f"[{q}] 보통 영상", perf=0.8, ptier="NORMAL", contrib=1.2, ctier="NORMAL", subs=300000, views=240000, vph=120),
        make_result(4, title=f"[{q}] 아쉬운 영상", perf=0.2, ptier="BAD", contrib=0.4, ctier="BAD", subs=800000, views=160000, vph=30, shorts=True),
        make_result(5, title=f"[{q}] 최신 영상", perf=1.5, ptier="NORMAL", contrib=2.0, ctier="NORMAL", subs=8000, views=12000, vph=50, published="2026-12-31T00:00:00Z", ptext="1일 전"),
        make_result(6, title=f"[{q}] <img src=x onerror=window.__xss=1>", perf=4.0, ptier="GOOD", contrib=4.1, ctier="GOOD", subs=20000, views=80000, vph=300),
    ]
    return base


RADAR_RESPONSE = {
    "ok": True, "cached": True, "stale": False, "source": "youtube_api", "youtubeApi": "ok",
    "generatedAt": "2027-01-01T11:00:00Z", "cacheUntil": "2027-01-01T12:00:00Z", "ttlSec": 3600,
    "stats": {"total": 2, "shorts": 1, "longform": 1, "rising": 1, "mega": 1, "smallChannel": 1, "withIndex": 2},
    "videos": [
        {"id": "RADARVID001", "title": "급상승 영상 1", "channelTitle": "급상승채널", "channelId": "UC1234567890123456789012",
         "handle": "@hot", "subscribers": 20000, "views": 300000, "index": 15.0, "grade": "MEGA", "isShorts": False,
         "lengthSec": 252, "lengthText": "4:12", "publishedText": "2일 전", "publishedDays": 2,
         "thumbnail": "https://i.ytimg.com/vi/RADARVID001/hqdefault.jpg", "url": "https://www.youtube.com/watch?v=RADARVID001",
         "category": "먹방", "keywords": ["급상승", "먹방"], "kwUrl": "https://kw.1yeol.com/?q=%EA%B8%89%EC%83%81%EC%8A%B9",
         "votes": {"up": 1, "mid": 0, "down": 0}, "commentCount": 0},
        {"id": "RADARVID002", "title": "급상승 쇼츠", "channelTitle": "쇼츠채널", "channelId": "UCabcdefghijklmnopqrstuv",
         "handle": "@short", "subscribers": 5000, "views": 90000, "index": 18.0, "grade": "MEGA", "isShorts": True,
         "lengthSec": 30, "lengthText": "", "publishedText": "1일 전", "publishedDays": 1,
         "thumbnail": "https://i.ytimg.com/vi/RADARVID002/hqdefault.jpg", "url": "https://www.youtube.com/shorts/RADARVID002",
         "category": "쇼츠", "keywords": ["쇼츠"], "kwUrl": "https://kw.1yeol.com/?q=%EC%87%BC%EC%B8%A0",
         "votes": {"up": 0, "mid": 0, "down": 0}, "commentCount": 0},
    ],
    "news": [{"title": "유튜브 뉴스 1", "link": "https://example.com/news1", "description": "설명", "pubDate": "Fri, 01 Jan 2027 00:00:00 +0900"}],
}

CHANNEL_RESPONSE = {
    "ok": True, "cached": True, "stale": False,
    "channel": {"id": "UC1234567890123456789012", "title": "테스트채널", "handle": "@testchan", "publishedAt": "2021-03-05T00:00:00Z",
                "subscribers": 25000, "totalViews": 1000000, "videoCount": 100, "avgViews": 10000,
                "subscriberConversion": 0.025, "thumbnail": ""},
    "videos": [
        make_result(11, title="채널 인기 영상 1", views=900000, perf=36.0, ptier="GREAT"),
        make_result(12, title="채널 인기 영상 2", views=500000, perf=20.0, ptier="GREAT"),
        make_result(13, title="채널 인기 영상 3", views=100000, perf=4.0, ptier="GOOD"),
    ],
    "scope": "최근 업로드 50개 중 조회수 상위 12개",
    "generatedAt": "2027-01-01T12:00:00Z", "ttlSec": 86400,
}


class Handler(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if path.startswith("/api/"):
            self.send_response(404)
            self.send_header("Content-Type", "application/json")
            self.end_headers()
            self.wfile.write(b'{"ok":false}')
            return
        # clean URLs: /privacy → privacy.html
        if path == "/privacy":
            self.path = "/privacy.html"
        super().do_GET()


def main():
    handler = functools.partial(Handler, directory=str(PUBLIC))
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    threading.Thread(target=srv.serve_forever, daemon=True).start()

    calls: dict[str, list[str]] = {"search": [], "channel": [], "radar": 0}
    mode = {"search_error": False}

    def route_all(route):
        url = route.request.url
        parsed = urllib.parse.urlparse(url)
        if parsed.path.startswith("/api/"):
            qs = urllib.parse.parse_qs(parsed.query)
            if parsed.path == "/api/search":
                calls["search"].append(url)
                if mode["search_error"]:
                    route.fulfill(status=500, content_type="application/json", body=json.dumps({"ok": False, "error": "upstream_error", "message": "지금 유튜브 검색 데이터를 불러오지 못했어요. 잠시 후 다시 시도해 주세요."}))
                    return
                q = (qs.get("q") or [""])[0]
                res = results_for(q)
                route.fulfill(status=200, content_type="application/json", body=json.dumps({
                    "ok": True, "cached": False, "stale": False,
                    "query": {"q": q, "region": (qs.get("region") or ["KR"])[0], "period": int((qs.get("period") or ["365"])[0]), "max": 30, "order": "viewCount"},
                    "count": len(res), "results": res,
                    "generatedAt": "2027-01-01T11:40:00Z", "ttlSec": 28800, "cacheUntil": "2027-01-01T19:40:00Z",
                    "quota": {"searchUsedToday": 7, "searchDailyLimit": 60, "unitsPerSearch": 102},
                    "source": "youtube_api_v3", "note": "공식 YouTube Data API v3",
                }, ensure_ascii=False))
                return
            if parsed.path == "/api/channel":
                calls["channel"].append(url)
                route.fulfill(status=200, content_type="application/json", body=json.dumps(CHANNEL_RESPONSE, ensure_ascii=False))
                return
            if parsed.path == "/api/radar":
                calls["radar"] += 1
                route.fulfill(status=200, content_type="application/json", body=json.dumps(RADAR_RESPONSE, ensure_ascii=False))
                return
            if parsed.path.startswith("/api/comments"):
                route.fulfill(status=200, content_type="application/json", body=json.dumps({"ok": True, "videoId": "RADARVID001", "comments": [], "count": 0}))
                return
            route.fulfill(status=404, content_type="application/json", body='{"ok":false}')
            return
        if parsed.hostname not in ("127.0.0.1", "localhost"):
            route.abort()
            return
        route.continue_()

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(args=["--disable-dev-shm-usage"])
            ctx = browser.new_context(viewport={"width": 1440, "height": 1000}, locale="ko-KR",
                                      permissions=["clipboard-read", "clipboard-write"], accept_downloads=True)
            ctx.route("**/*", route_all)
            page = ctx.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))

            page.goto(base + "/", wait_until="domcontentloaded")
            wait_until(page, "document.querySelectorAll('#search-grid .sr-card').length === 6", 10)

            # ── 기본 자동 검색 ──
            check_true("기본 검색 요청", len(calls["search"]) >= 1 and "q=%EC%8B%9C%EB%8B%88%EC%96%B4+%EC%82%AC%EC%97%B0" in calls["search"][0] or "%EC%8B%9C%EB%8B%88%EC%96%B4%20%EC%82%AC%EC%97%B0" in calls["search"][0], calls["search"][0] if calls["search"] else "")
            check("기본 검색어 입력값", page.input_value("#search-input"), "시니어 사연")
            check("기본 검색 카드 6개", page.locator("#search-grid .sr-card").count(), 6)
            check_true("기본 탭 활성", "is-active" in (page.get_attribute("#tab-finder", "class") or ""))
            check_true("요약 문구", "시니어 사연" in page.inner_text("#search-summary") and "개 표시" in page.inner_text("#search-summary"), page.inner_text("#search-summary"))
            check_true("메타 문구(API·캐시)", "YouTube Data API v3" in page.inner_text("#search-meta") and "8시간" in page.inner_text("#search-meta"), page.inner_text("#search-meta"))
            check("성과도·기여도 배지 개수", page.locator("#search-grid .tier-badge").count(), 12)
            check_true("GREAT 배지 존재", page.locator('#search-grid .tier-badge[data-tier="GREAT"]').count() >= 2)
            check_true("배지 문구", "성과도" in page.locator("#search-grid .sr-badges").first.inner_text() and "기여도" in page.locator("#search-grid .sr-badges").first.inner_text(), page.locator("#search-grid .sr-badges").first.inner_text())
            check("정렬 기본(성과도순) 첫 카드", page.locator("#search-grid .sr-title").first.inner_text(), "[시니어 사연] 성과도 최고 영상")
            check("속도 표시", page.locator("#search-grid .sr-velocity").first.inner_text(), "⚡ 시간당 3,600회 · 하루 8.6만회")

            # XSS: 제목의 <img onerror> 는 텍스트로만 렌더
            check("XSS 미실행", page.evaluate("window.__xss === undefined"), True)
            check_true("XSS 원문 태그 없음", page.evaluate("document.querySelector('#search-grid').innerHTML.indexOf('<img src=x') === -1"))
            page.screenshot(path=str(ROOT / "screenshots" / "finder-ui-00-finder.png"))

            # ── 검색어 입력·제출 ──
            page.fill("#search-input", "연말정산")
            page.press("#search-input", "Enter")
            wait_until(page, "document.querySelector('#search-summary').innerText.indexOf('연말정산') >= 0 && document.querySelector('#search-summary').innerText.indexOf('개 표시') >= 0 && document.querySelectorAll('#search-grid .sr-card').length === 6", 8)
            check_true("연말정산 요청", any("%EC%97%B0%EB%A7%90%EC%A0%95%EC%82%B0" in u for u in calls["search"]), calls["search"][-1])
            check_true("URL q 갱신", "q=%EC%97%B0%EB%A7%90%EC%A0%95%EC%82%B0" in page.evaluate("location.search"), page.evaluate("location.search"))
            check_true("카드 제목 갱신", "연말정산" in page.locator("#search-grid .sr-title").first.inner_text())

            # ── 추천 검색어 칩 ──
            page.click('.preset-chip[data-q="경제 다큐"]')
            wait_until(page, "document.querySelector('#search-summary').innerText.indexOf('경제 다큐') >= 0 && document.querySelector('#search-summary').innerText.indexOf('개 표시') >= 0 && document.querySelectorAll('#search-grid .sr-card').length === 6", 8)
            check("추천 칩 입력값", page.input_value("#search-input"), "경제 다큐")
            check_true("추천 칩 요청", "q=%EA%B2%BD%EC%A0%9C%20%EB%8B%A4%ED%81%90" in calls["search"][-1] or "q=%EA%B2%BD%EC%A0%9C+%EB%8B%A4%ED%81%90" in calls["search"][-1], calls["search"][-1])

            # ── 형식 필터(클라이언트, 추가 API 호출 없음) ──
            before = len(calls["search"])
            page.select_option("#search-format", "shorts")
            page.wait_for_timeout(150)
            check("쇼츠만 카드 2개", page.locator("#search-grid .sr-card").count(), 2)
            check("쇼츠만 모두 쇼츠", page.locator('#search-grid .sr-card[data-shorts="1"]').count(), 2)
            page.select_option("#search-format", "long")
            page.wait_for_timeout(150)
            check("롱폼만 카드 4개", page.locator("#search-grid .sr-card").count(), 4)
            page.select_option("#search-format", "all")
            page.wait_for_timeout(150)
            check("전체 복귀 6개", page.locator("#search-grid .sr-card").count(), 6)
            check("필터 전환 시 API 추가 호출 없음", len(calls["search"]), before)

            # ── 정렬 ──
            page.select_option("#search-sort", "contribution")
            page.wait_for_timeout(150)
            check("기여도순 첫 카드", page.locator("#search-grid .sr-title").first.inner_text(), "[경제 다큐] 기여도 최고 영상")
            page.select_option("#search-sort", "velocity")
            page.wait_for_timeout(150)
            check("시간당 조회수순 첫 카드", page.locator("#search-grid .sr-title").first.inner_text(), "[경제 다큐] 성과도 최고 영상")
            page.select_option("#search-sort", "subs")
            page.wait_for_timeout(150)
            check("구독자 적은순 첫 카드", page.locator("#search-grid .sr-title").first.inner_text(), "[경제 다큐] 최신 영상")
            page.select_option("#search-sort", "recent")
            page.wait_for_timeout(150)
            check("최신순 첫 카드", page.locator("#search-grid .sr-title").first.inner_text(), "[경제 다큐] 최신 영상")
            page.select_option("#search-sort", "performance")
            page.wait_for_timeout(150)

            # ── 등급 빠른 필터 ──
            page.click('.gf-chip[data-gf="perf-good"]')
            page.wait_for_timeout(150)
            check("성과도 Good+ 카드 3개", page.locator("#search-grid .sr-card").count(), 3)
            check("성과도 Good+ 배지", page.locator('#search-grid .tier-badge[data-tier="BAD"]').count(), 0)
            page.click('.gf-chip[data-gf="contrib-good"]')
            page.wait_for_timeout(150)
            check("성과도+기여도 Good+ 카드 3개", page.locator("#search-grid .sr-card").count(), 3)
            page.click('.gf-chip[data-gf="perf-good"]')
            page.click('.gf-chip[data-gf="contrib-good"]')
            page.click('.gf-chip[data-gf="small"]')
            page.wait_for_timeout(150)
            check("소규모(1만 이하) 카드 2개", page.locator("#search-grid .sr-card").count(), 2)
            page.click('.gf-chip[data-gf="small"]')
            page.wait_for_timeout(150)

            # ── 국가·기간 변경 → API 재호출 ──
            page.select_option("#search-region", "US")
            wait_until(page, "document.querySelector('#search-summary').innerText.indexOf('미국') >= 0 && document.querySelector('#search-summary').innerText.indexOf('개 표시') >= 0", 8)
            check_true("국가 변경 요청 region=US", "region=US" in calls["search"][-1], calls["search"][-1])
            page.select_option("#search-period", "7")
            wait_until(page, "document.querySelector('#search-summary').innerText.indexOf('최근 7일') >= 0 && document.querySelector('#search-summary').innerText.indexOf('개 표시') >= 0", 8)
            check_true("기간 변경 요청 period=7", "period=7" in calls["search"][-1], calls["search"][-1])
            page.select_option("#search-region", "KR")
            page.select_option("#search-period", "365")
            wait_until(page, "document.querySelector('#search-summary').innerText.indexOf('최근 1년') >= 0 && document.querySelector('#search-summary').innerText.indexOf('개 표시') >= 0 && document.querySelectorAll('#search-grid .sr-card').length === 6", 8)

            # ── 수집(북마크) + 수집한 영상 탭 + 내보내기 ──
            check("처음 수집 배지 0", page.inner_text("#saved-count"), "0")
            page.locator("#search-grid .sr-card").first.locator(".js-save").click()
            page.wait_for_timeout(200)
            check("수집 후 배지 1", page.inner_text("#saved-count"), "1")
            check_true("수집 버튼 is-on", "is-on" in (page.locator("#search-grid .sr-card").first.locator(".js-save").get_attribute("class") or ""))
            page.click("#tab-saved")
            page.wait_for_timeout(200)
            check("수집 탭 카드 1개", page.locator("#saved-grid .sr-card").count(), 1)
            check("수집 탭 총계", page.inner_text("#saved-total"), "1")
            check_true("수집 탭 메타", "localStorage" in page.inner_text("#saved-meta"), page.inner_text("#saved-meta"))

            with page.expect_download() as dl_json:
                page.click("#saved-export-json")
            djson = dl_json.value
            check_true("JSON 파일명", djson.suggested_filename.startswith("trend-saved-videos-") and djson.suggested_filename.endswith(".json"), djson.suggested_filename)
            data_json = json.loads(pathlib.Path(djson.path()).read_text(encoding="utf-8"))
            check("JSON 내보내기 개수", data_json.get("count"), 1)
            check("JSON 내보내기 제목", data_json["items"][0]["title"], "[경제 다큐] 성과도 최고 영상")

            with page.expect_download() as dl_csv:
                page.click("#saved-export-csv")
            dcsv = dl_csv.value
            check_true("CSV 파일명", dcsv.suggested_filename.endswith(".csv"), dcsv.suggested_filename)
            csv_text = pathlib.Path(dcsv.path()).read_text(encoding="utf-8-sig")
            check_true("CSV 헤더", csv_text.startswith("저장일시,수집경로,제목,채널") and "성과도" in csv_text.splitlines()[0], csv_text[:120])
            check_true("CSV 행", "[경제 다큐] 성과도 최고 영상" in csv_text and "25.4" in csv_text.splitlines()[1], csv_text[:300])

            # 새로고침해도 localStorage 유지(재검색은 목)
            page.reload(wait_until="domcontentloaded")
            wait_until(page, "document.querySelectorAll('#search-grid .sr-card').length === 6", 10)
            check("새로고침 후 수집 배지 유지", page.inner_text("#saved-count"), "1")

            # 전체 비우기
            page.click("#tab-saved")
            page.wait_for_timeout(200)
            page.once("dialog", lambda d: d.accept())
            page.click("#saved-clear")
            page.wait_for_timeout(200)
            check("비우기 후 배지 0", page.inner_text("#saved-count"), "0")
            check_true("비우기 후 빈 안내 표시", page.is_visible("#saved-empty"))

            # ── 상세 모달 + 채널 인기 영상 ──
            page.click("#tab-finder")
            page.wait_for_timeout(150)
            page.locator("#search-grid .sr-card").first.locator(".js-detail").click()
            page.wait_for_selector("#modal-backdrop:not([hidden])")
            check_true("모달 열림", page.is_visible("#video-modal"))
            check_true("모달 제목에 검색어", "경제 다큐" in page.inner_text("#modal-title"), page.inner_text("#modal-title"))
            modal_text = page.inner_text("#modal-content")
            check_true("모달 성과도 공식", "성과도" in modal_text and "÷" in modal_text and "25.4x" in modal_text, modal_text[:200])
            check_true("모달 채널 프로필(개설일·구독 전환 효율)", "개설일" in modal_text and "구독 전환 효율" in modal_text and "2.5%" in modal_text)
            check_true("모달 면책 문구", "노출확률" in modal_text and "YouTube Data API v3" in modal_text)

            page.click(".js-channel-popular")
            wait_until(page, "document.querySelectorAll('#modal-channel-result .ch-pop-item').length === 3", 8)
            check("채널 인기 영상 3개", page.locator("#modal-channel-result .ch-pop-item").count(), 3)
            check_true("채널 요청 id", calls["channel"] and "id=UC1234567890123456789012" in calls["channel"][-1], calls["channel"][-1] if calls["channel"] else "")
            check_true("채널 인기 범위 문구", "최근 업로드 50개 중 조회수 상위 12개" in page.inner_text("#modal-channel-result"), page.inner_text("#modal-channel-result")[:160])
            check_true("채널 인기 캐시 표시", "캐시" in page.inner_text("#modal-channel-result"))

            page.click(".js-modal-copy")
            page.wait_for_timeout(250)
            check_true("모달 제목 복사 토스트", "복사했어요" in page.inner_text("#site-toast"), page.inner_text("#site-toast"))

            page.click("#modal-close")
            page.wait_for_timeout(150)
            check_true("모달 닫힘", page.locator("#modal-backdrop").is_hidden())

            # Esc 닫기
            page.locator("#search-grid .sr-card").first.locator(".js-detail").click()
            page.wait_for_selector("#modal-backdrop:not([hidden])")
            page.keyboard.press("Escape")
            page.wait_for_timeout(150)
            check_true("Esc로 모달 닫힘", page.locator("#modal-backdrop").is_hidden())

            # ── 오류 폴백 ──
            mode["search_error"] = True
            page.fill("#search-input", "오류테스트")
            page.click("#search-submit")
            wait_until(page, "!document.querySelector('#search-error').hidden", 8)
            check_true("오류 배너 메시지", "불러오지 못했어요" in page.inner_text("#search-error"), page.inner_text("#search-error"))
            check_true("오류 시에도 페이지 유지(빈 화면 아님)", page.is_visible("#search-form"))
            mode["search_error"] = False

            # ── 급상승 탭 (기존 레이더) ──
            page.click("#tab-hot")
            wait_until(page, "document.querySelectorAll('#video-grid .video-card').length === 2", 8)
            check("급상승 카드 2개", page.locator("#video-grid .video-card").count(), 2)
            check("급상승 stat-total", page.inner_text("#stat-total"), "2")
            check_true("급상승 radar-meta", "1시간마다" in page.inner_text("#radar-meta"), page.inner_text("#radar-meta"))
            check("뉴스 1건", page.locator(".news-item").count(), 1)
            check_true("급상승 카드에도 수집 버튼", page.locator("#video-grid .video-card .js-save").count() == 2)

            overflow_desktop = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            check_true("데스크톱 가로 넘침 0", overflow_desktop <= 1, str(overflow_desktop))
            check("데스크톱 pageerror 0", len(errors), 0)

            page.screenshot(path=str(ROOT / "screenshots" / "finder-ui-01-desktop.png"))

            # ── 모바일 390×844 ──
            m = browser.new_context(viewport={"width": 390, "height": 844}, locale="ko-KR", is_mobile=True, has_touch=True)
            m.route("**/*", route_all)
            mp = m.new_page()
            merr: list[str] = []
            mp.on("pageerror", lambda e: merr.append(str(e)))
            mp.goto(base + "/", wait_until="domcontentloaded")
            wait_until(mp, "document.querySelectorAll('#search-grid .sr-card').length === 6", 10)
            check_true("모바일 카드 렌더", mp.locator("#search-grid .sr-card").count() == 6)
            over1 = mp.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            check_true("모바일 가로 넘침 0 (홈)", over1 <= 1, str(over1))
            mp.locator("#search-grid .sr-card").first.locator(".js-detail").click()
            mp.wait_for_selector("#modal-backdrop:not([hidden])")
            over2 = mp.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            check_true("모바일 가로 넘침 0 (모달)", over2 <= 1, str(over2))
            mp.click("#modal-close")
            mp.click("#tab-saved")
            mp.wait_for_timeout(200)
            over3 = mp.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            check_true("모바일 가로 넘침 0 (수집 탭)", over3 <= 1, str(over3))
            mp.screenshot(path=str(ROOT / "screenshots" / "finder-ui-02-mobile.png"))
            check("모바일 pageerror 0", len(merr), 0)

            browser.close()
    finally:
        srv.shutdown()
        srv.server_close()

    print(f"\ntest_finder_ui: {passes} PASS, {len(fails)} FAIL")
    if fails:
        sys.exit(1)


if __name__ == "__main__":
    main()

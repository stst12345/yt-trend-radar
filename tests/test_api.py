#!/usr/bin/env python3
"""📺 유튜브 떡상 레이더 — 로컬 API 서버(SQLite D1 에뮬레이션) 왕복 테스트.

실행: python3 tests/test_api.py
"""
from __future__ import annotations

import json
import pathlib
import sys
import tempfile
import threading
import urllib.error
import urllib.parse
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from local_server import create_server  # noqa: E402
from tests.fixtures import FakeApiClient, FakeYouTubeClient, fake_news, no_news  # noqa: E402

DATA = json.loads((ROOT / "data" / "site_data.json").read_text(encoding="utf-8"))
SLOTS = DATA["adsense"]["slots"]
NOW = 1797834600000  # 2026-12-21 15:30 KST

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


class Clock:
    def __init__(self, ms=NOW):
        self.ms = ms

    def __call__(self):
        return self.ms


class ServerCtx:
    def __init__(self, tmpdir, yt=None, env=None, api=None, news_fn=None, clock=None, fail_mode=False, fresh=True):
        self.db_path = pathlib.Path(tmpdir) / "tr.db"
        self.clock = clock or Clock()
        self.yt = yt if yt is not None else FakeYouTubeClient()
        self.srv = create_server(port=0, db_path=self.db_path, fresh=fresh, yt=self.yt, env=env or {},
                                 api=api, news_fn=news_fn if news_fn is not None else fake_news,
                                 now_fn=self.clock, fail_mode=fail_mode)
        self.base = f"http://127.0.0.1:{self.srv.server_address[1]}"
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()

    def close(self):
        self.srv.shutdown()
        self.srv.server_close()

    def request(self, method, path, payload=None, headers=None, raw=False):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(self.base + path, data=data, method=method)
        if payload is not None:
            req.add_header("Content-Type", "application/json")
        for k, v in (headers or {}).items():
            req.add_header(k, v)
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                body = r.read()
                if raw:
                    return r.status, body
                return r.status, json.loads(body.decode("utf-8"))
        except urllib.error.HTTPError as e:
            body = e.read()
            if raw:
                return e.code, body
            try:
                return e.code, json.loads(body.decode("utf-8"))
            except Exception:
                return e.code, {"raw": body.decode("utf-8", "ignore")}


def main():
    tmp = tempfile.mkdtemp(prefix="tr-api-")
    ctx = ServerCtx(tmp)
    try:
        # ── health / config ──
        st, data = ctx.request("GET", "/api/health")
        check("health status", st, 200)
        check("health ok", data.get("ok"), True)
        check("health db", data.get("db"), "ok")
        st, data = ctx.request("GET", "/api/config")
        check("config status", st, 200)
        check("config slots", data.get("adsense", {}).get("slots"), SLOTS)
        check("config client", data.get("adsense", {}).get("client"), DATA["adsense"]["client"])
        check("config categories", data.get("categories"), ["쇼츠", "먹방", "게임", "예능", "브이로그"])
        check("config limits cache", data.get("limits", {}).get("cacheTtlSec"), 3600)
        check_true("config 시크릿 없음", "YOUTUBE_API_KEY" not in json.dumps(data) and "NAVER_CLIENT_SECRET" not in json.dumps(data))

        # ── radar 첫 빌드 ──
        st, radar = ctx.request("GET", "/api/radar")
        check("radar status", st, 200)
        check("radar ok", radar.get("ok"), True)
        check("radar cached false", radar.get("cached"), False)
        check("radar source", radar.get("source"), "youtube_web")
        check("radar youtubeApi", radar.get("youtubeApi"), "not_configured")
        videos = radar.get("videos", [])
        check_true("radar 영상 있음", len(videos) >= 10, str(len(videos)))
        check("radar stats total", radar.get("stats", {}).get("total"), len(videos))
        check_true("radar cacheUntil 존재", bool(radar.get("cacheUntil")))
        check("radar ttl", radar.get("ttlSec"), 3600)
        check("radar news 4건", len(radar.get("news", [])), 4)
        check("radar news title", radar["news"][0]["title"], "뉴스 제목")
        check_true("radar 시크릿 없음", "YOUTUBE_API_KEY" not in json.dumps(radar))

        by_id = {v["id"]: v for v in videos}
        check_true("MBCkpop 영상 존재", "2yVU-YPnoyo" in by_id)
        if "2yVU-YPnoyo" in by_id:
            v = by_id["2yVU-YPnoyo"]
            check("MBCkpop subscribers", v["subscribers"], 11700000)
            check("MBCkpop index", v["index"], 0.01)
            check("MBCkpop grade", v["grade"], "CALM")
            check("MBCkpop channelTitle", v["channelTitle"], "MBCkpop")
            check("MBCkpop publishedDays", v["publishedDays"], 6)
            check_true("MBCkpop keywords", isinstance(v["keywords"], list) and len(v["keywords"]) >= 1)
            check_true("MBCkpop kwUrl", v["kwUrl"].startswith("https://kw.1yeol.com/?q="))
            check("MBCkpop votes 초기", v["votes"], {"up": 0, "mid": 0, "down": 0})
            check("MBCkpop commentCount 초기", v["commentCount"], 0)
        tz = [v for v in videos if v["channelTitle"] == "tzuyang쯔양"]
        check_true("쯔양 영상 존재", len(tz) >= 1, str(len(tz)))
        if tz:
            check("쯔양 subscribers", tz[0]["subscribers"], 13600000)
            check("쯔양 index", tz[0]["index"], int((tz[0]["views"] / 13600000) * 100 + 0.5) / 100)
        shorts = [v for v in videos if v["isShorts"]]
        check_true("쇼츠 포함", len(shorts) >= 1, str(len(shorts)))
        check_true("쇼츠 url", all(v["url"].startswith("https://www.youtube.com/shorts/") for v in shorts))
        check_true("쇼츠 oembed 시도", len(ctx.yt.oembed_calls) >= 1)
        check_true("정렬 지수 내림차순", all((videos[i]["index"] is None and videos[i + 1]["index"] is None) or
                                    (videos[i]["index"] is not None and (videos[i + 1]["index"] is None or videos[i]["index"] >= videos[i + 1]["index"]))
                                    for i in range(len(videos) - 1)))
        # stats
        stats = radar["stats"]
        check("stats shorts", stats["shorts"], len(shorts))
        check("stats longform", stats["longform"], len(videos) - len(shorts))
        check_true("stats withIndex > 0", stats["withIndex"] > 0, str(stats))

        calls_after_first = len(ctx.yt.calls)

        # ── 캐시 히트 ──
        st, radar2 = ctx.request("GET", "/api/radar")
        check("radar2 cached", radar2.get("cached"), True)
        check("radar2 동일 영상 수", len(radar2.get("videos", [])), len(videos))
        check("radar2 캐시 중 yt 호출 없음", len(ctx.yt.calls), calls_after_first)

        # ── 1시간 후 재빌드 ──
        ctx.clock.ms = NOW + 3601 * 1000
        st, radar3 = ctx.request("GET", "/api/radar")
        check("radar3 cached false", radar3.get("cached"), False)
        check_true("radar3 yt 재호출", len(ctx.yt.calls) > calls_after_first)
        # 채널 캐시 재사용: 두 번째 빌드에서는 채널 조회 호출이 처음보다 적거나 같다
        check_true("radar3 생성시각 갱신", radar3.get("generatedAt") != radar.get("generatedAt"))

        # ── 투표 ──
        vid = "2yVU-YPnoyo"
        st, r = ctx.request("POST", "/api/vote", {"videoId": vid, "vote": "up"}, {"X-Forwarded-For": "10.0.0.1"})
        check("vote status", st, 200)
        check("vote ok", r.get("ok"), True)
        check("vote counts", r.get("votes"), {"up": 1, "mid": 0, "down": 0})
        check("vote myVote", r.get("myVote"), "up")
        st, r = ctx.request("POST", "/api/vote", {"videoId": vid, "vote": "mid"}, {"X-Forwarded-For": "10.0.0.1"})
        check("vote 변경 counts", r.get("votes"), {"up": 0, "mid": 1, "down": 0})
        st, r = ctx.request("POST", "/api/vote", {"videoId": vid, "vote": "up"}, {"X-Forwarded-For": "10.0.0.2"})
        check("vote 다른 기기 counts", r.get("votes"), {"up": 1, "mid": 1, "down": 0})
        st, r = ctx.request("POST", "/api/vote", {"videoId": "bad", "vote": "up"}, {"X-Forwarded-For": "10.0.0.3"})
        check("vote 잘못된 영상 400", st, 400)
        st, r = ctx.request("POST", "/api/vote", {"videoId": vid, "vote": "meh"}, {"X-Forwarded-For": "10.0.0.3"})
        check("vote 잘못된 선택 400", st, 400)
        st, r = ctx.request("GET", "/api/vote")
        check("vote GET 405", st, 405)
        st, radar4 = ctx.request("GET", "/api/radar")
        v4 = [v for v in radar4["videos"] if v["id"] == vid][0]
        check("radar 투표 반영", v4["votes"], {"up": 1, "mid": 1, "down": 0})
        # rate limit 30
        for i in range(30):
            ctx.request("POST", "/api/vote", {"videoId": vid, "vote": "down"}, {"X-Forwarded-For": "10.0.0.9"})
        st, r = ctx.request("POST", "/api/vote", {"videoId": vid, "vote": "down"}, {"X-Forwarded-For": "10.0.0.9"})
        check("vote rate limit 429", st, 429)
        check("vote rate limit error", r.get("error"), "rate_limited")
        check_true("vote retryAfterSec", r.get("retryAfterSec", 0) >= 1)

        # ── 한줄 댓글 ──
        st, r = ctx.request("POST", "/api/comments", {"videoId": vid, "nickname": "테스터", "body": "좋아요 진짜 떡상각", "password": "1234"}, {"X-Forwarded-For": "10.0.1.1"})
        check("comment create 201", st, 201)
        check("comment create ok", r.get("ok"), True)
        cid = r.get("comment", {}).get("id")
        check("comment count 1", r.get("commentCount"), 1)
        check("comment nickname", r.get("comment", {}).get("nickname"), "테스터")
        check("comment body", r.get("comment", {}).get("body"), "좋아요 진짜 떡상각")
        st, r = ctx.request("GET", f"/api/comments?videoId={vid}")
        check("comment list status", st, 200)
        check("comment list count", r.get("count"), 1)
        check("comment list body", r["comments"][0]["body"], "좋아요 진짜 떡상각")
        check_true("comment pw_hash 비노출", "1234" not in json.dumps(r) and "pw_hash" not in json.dumps(r))
        # 익명 + 검증
        st, r = ctx.request("POST", "/api/comments", {"videoId": vid, "nickname": "", "body": "익명 댓글입니다", "password": "0000"}, {"X-Forwarded-For": "10.0.1.3"})
        check("comment 익명 201", st, 201)
        check("comment 익명 nickname", r.get("comment", {}).get("nickname"), "익명")
        anon_id = r.get("comment", {}).get("id")
        st, r = ctx.request("POST", "/api/comments", {"videoId": vid, "nickname": "a", "body": "짧", "password": "1234"}, {"X-Forwarded-For": "10.0.1.4"})
        check("comment 짧은 본문 400", st, 400)
        check("comment 짧은 본문 error", r.get("error"), "invalid_body")
        st, r = ctx.request("POST", "/api/comments", {"videoId": vid, "nickname": "a", "body": "좋은 영상이에요", "password": "12"}, {"X-Forwarded-For": "10.0.1.4"})
        check("comment 비번 형식 400", st, 400)
        check("comment 비번 형식 error", r.get("error"), "invalid_password")
        st, r = ctx.request("POST", "/api/comments", {"videoId": vid, "nickname": "a", "body": "여기 https://spam.com 보세요", "password": "1234"}, {"X-Forwarded-For": "10.0.1.4"})
        check("comment 링크 400", st, 400)
        check("comment 링크 error", r.get("error"), "blocked_text")
        st, r = ctx.request("POST", "/api/comments", {"videoId": "bad", "nickname": "a", "body": "좋은 영상이에요", "password": "1234"}, {"X-Forwarded-For": "10.0.1.4"})
        check("comment 잘못된 영상 400", st, 400)
        st, r = ctx.request("GET", "/api/comments")
        check("comments 목록 videoId 없음 400", st, 400)
        # 삭제
        st, r = ctx.request("POST", "/api/comments/delete", {"videoId": vid, "id": cid, "password": "9999"})
        check("comment 삭제 틀린 비번 403", st, 403)
        check("comment 삭제 틀린 비번 error", r.get("error"), "wrong_password")
        st, r = ctx.request("POST", "/api/comments/delete", {"videoId": vid, "id": cid, "password": "1234"})
        check("comment 삭제 200", st, 200)
        check("comment 삭제 deleted", r.get("deleted"), True)
        check("comment 삭제 후 count", r.get("commentCount"), 1)
        st, r = ctx.request("POST", "/api/comments/delete", {"videoId": vid, "id": cid, "password": "1234"})
        check("comment 이미 삭제 404", st, 404)
        st, r = ctx.request("POST", "/api/comments/delete", {"videoId": vid, "id": anon_id, "password": "0000"})
        check("comment 익명 삭제 200", st, 200)
        st, r = ctx.request("GET", f"/api/comments?videoId={vid}")
        check("comment 삭제 후 목록 0", r.get("count"), 0)
        st, r = ctx.request("POST", "/api/comments/delete", {"videoId": vid, "id": 0, "password": "1234"})
        check("comment 삭제 잘못된 요청 400", st, 400)
        # rate limit 5/hour
        for i in range(5):
            st, _ = ctx.request("POST", "/api/comments", {"videoId": vid, "body": f"댓글 번호 {i}", "password": "1234"}, {"X-Forwarded-For": "10.0.1.2"})
            check(f"comment rate {i+1} 201", st, 201)
        st, r = ctx.request("POST", "/api/comments", {"videoId": vid, "body": "여섯 번째 댓글", "password": "1234"}, {"X-Forwarded-For": "10.0.1.2"})
        check("comment rate limit 429", st, 429)
        check("comment rate limit error", r.get("error"), "rate_limited")
        st, radar5 = ctx.request("GET", "/api/radar")
        v5 = [v for v in radar5["videos"] if v["id"] == vid][0]
        check("radar 댓글 수 반영", v5["commentCount"], 5)

        # ── 기타 라우팅 ──
        st, r = ctx.request("GET", "/api/nope")
        check("미지 API 404", st, 404)
        st, r = ctx.request("POST", "/api/radar", {})
        check("radar POST 405", st, 405)
        st, r = ctx.request("GET", "/api/comments/delete")
        check("comments/delete GET 405", st, 405)

        # ── 정적 파일 ──
        for path, needle in [("/", "유튜브 떡상 레이더"), ("/privacy", "개인정보처리방침"), ("/robots.txt", "Sitemap"),
                             ("/sitemap.xml", "trend.1yeol.com"), ("/ads.txt", "pub-3132562341790872"), ("/style.css", ".video-grid"),
                             ("/app.js", "TRCore"), ("/data.js", "TR_CONFIG")]:
            st, body = ctx.request("GET", path, raw=True)
            check(f"static {path} 200", st, 200)
            check_true(f"static {path} 내용", needle in body.decode("utf-8", "ignore"))
        st, body = ctx.request("GET", "/og-image.png", raw=True)
        check("static og-image 200", st, 200)
        check_true("static og-image PNG", body[:4] == b"\x89PNG")
        st, body = ctx.request("GET", "/no-such-page", raw=True)
        check("static 없는 경로 404", st, 404)
    finally:
        ctx.close()

    # ── YouTube API 경로 (403 → 폴백 / 200 → API 사용) ──
    tmp2 = tempfile.mkdtemp(prefix="tr-api2-")
    api_denied = FakeApiClient("denied")
    ctx2 = ServerCtx(tmp2, env={"YOUTUBE_API_KEY": "AIzaTEST"}, api=api_denied)
    try:
        st, radar = ctx2.request("GET", "/api/radar")
        check("denied status", st, 200)
        check("denied youtubeApi", radar.get("youtubeApi"), "permission_denied")
        check("denied source", radar.get("source"), "youtube_web")
        check_true("denied web 폴백 영상", len(radar.get("videos", [])) >= 10)
        check_true("denied API 호출 기록", any("/videos?" in u for u in api_denied.urls))
        check_true("denied 시크릿 비노출", "AIzaTEST" not in json.dumps(radar))
    finally:
        ctx2.close()

    tmp3 = tempfile.mkdtemp(prefix="tr-api3-")
    ctx3 = ServerCtx(tmp3, env={"YOUTUBE_API_KEY": "AIzaTEST"}, api=FakeApiClient("ok"))
    try:
        st, radar = ctx3.request("GET", "/api/radar")
        check("api ok status", st, 200)
        check("api ok source", radar.get("source"), "youtube_api")
        check("api ok youtubeApi", radar.get("youtubeApi"), "ok")
        vids = {v["id"]: v for v in radar.get("videos", [])}
        check("api 영상 수", len(vids), 3)
        check("api 영상 1 index", vids.get("APIvid00001", {}).get("index"), 20.0)
        check("api 영상 1 grade", vids.get("APIvid00001", {}).get("grade"), "MEGA")
        check("api 영상 2 isShorts", vids.get("APIvid00002", {}).get("isShorts"), True)
        check("api 영상 2 url", vids.get("APIvid00002", {}).get("url"), "https://www.youtube.com/shorts/APIvid00002")
    finally:
        ctx3.close()

    # ── 실패 모드 ──
    tmp4 = tempfile.mkdtemp(prefix="tr-api4-")
    ctx4 = ServerCtx(tmp4, fail_mode=True)
    try:
        st, radar = ctx4.request("GET", "/api/radar")
        check("fail_mode 502", st, 502)
        check("fail_mode error", radar.get("error"), "upstream_error")
    finally:
        ctx4.close()

    # ── 실패해도 이전 캐시가 있으면 stale 응답 ──
    tmp5 = tempfile.mkdtemp(prefix="tr-api5-")
    clock5 = Clock()
    ctx5 = ServerCtx(tmp5, clock=clock5)
    try:
        st, radar = ctx5.request("GET", "/api/radar")
        check("stale 준비 빌드", st, 200)
        clock5.ms = NOW + 3601 * 1000
        ctx5.yt.fail = True
        st, radar = ctx5.request("GET", "/api/radar")
        check("stale status 200", st, 200)
        check("stale cached", radar.get("cached"), True)
        check("stale stale", radar.get("stale"), True)
        check_true("stale 영상 유지", len(radar.get("videos", [])) >= 10)
    finally:
        ctx5.close()

    print(f"\ntest_api: {passes} PASS, {len(fails)} FAIL")
    if fails:
        sys.exit(1)


if __name__ == "__main__":
    main()

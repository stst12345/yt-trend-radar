#!/usr/bin/env python3
"""📺 유튜브 떡상 레이더 — 데이터·정적 산출물·파이썬 순수 로직 테스트.

실행: python3 tests/test_core.py
"""
from __future__ import annotations

import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import local_server as ls  # noqa: E402
from tests.fixtures import FIX, FakeApiClient, FakeYouTubeClient  # noqa: E402

PUBLIC = ROOT / "public"
DATA = json.loads((ROOT / "data" / "site_data.json").read_text(encoding="utf-8"))
SLOTS = DATA["adsense"]["slots"]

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


def load_fix(name):
    return json.loads((FIX / name).read_text(encoding="utf-8"))


def main():
    # ── 사이트 데이터 무결성 ──
    site = DATA["site"]
    check("사이트 이름", site["name"], "유튜브 떡상 레이더")
    check("사이트 URL", site["url"], "https://trend.1yeol.com")
    check("게시자 ID", DATA["adsense"]["client"], "ca-pub-3132562341790872")
    check("애드센스 활성", DATA["adsense"]["enabled"], True)
    check("슬롯 3개", sorted(SLOTS.keys()), ["bottom", "mid", "top"])
    check_true("슬롯 ID 서로 다름", len(set(SLOTS.values())) == 3)
    check_true("슬롯 ID 숫자", all(re.fullmatch(r"\d{8,}", v or "") for v in SLOTS.values()))
    check("등급 4개", [g["id"] for g in DATA["grades"]], ["MEGA", "HOT", "WARM", "CALM"])
    check_true("FAQ 5개 이상", len(DATA["faq"]) >= 5)
    check("카테고리", DATA["categories"], ["먹방", "게임", "예능", "브이로그"])
    lim = DATA["limits"]
    check("캐시 1시간", lim["cacheTtlSec"], 3600)
    check("채널 캐시 24시간", lim["channelTtlSec"], 86400)

    # ── 정적 산출물 ──
    index_html = (PUBLIC / "index.html").read_text(encoding="utf-8")
    check_true("index.html 플레이스홀더 없음", "[[" not in index_html)
    check_true("canonical", 'rel="canonical" href="https://trend.1yeol.com/"' in index_html)
    check_true("google-adsense-account 메타", 'name="google-adsense-account" content="ca-pub-3132562341790872"' in index_html)
    check_true("adsbygoogle 로더 1회", index_html.count("adsbygoogle.js?client=ca-pub-3132562341790872") == 1)
    for pos in ("top", "mid", "bottom"):
        check_true(f"슬롯 {pos} 삽입", f'data-ad-slot="{SLOTS[pos]}"' in index_html)
        passes_ = index_html.count(f'data-ad-slot="{SLOTS[pos]}"')
        check_true(f"슬롯 {pos} 1회", passes_ == 1, str(passes_))
    check("adsbygoogle push 3회", index_html.count("(adsbygoogle = window.adsbygoogle || []).push({})"), 3)
    m = re.search(r'<script type="application/ld\+json">(.*?)</script>', index_html, re.S)
    check_true("JSON-LD 존재", bool(m))
    if m:
        jld = json.loads(m.group(1).replace("<\\/", "</"))
        graph = jld["@graph"]
        check("JSON-LD WebApplication", graph[0]["@type"], "WebApplication")
        check("JSON-LD FAQPage", graph[1]["@type"], "FAQPage")
        check("JSON-LD FAQ 문항 수", len(graph[1]["mainEntity"]), len(DATA["faq"]))
    check_true("히어로 제목", "<h1>유튜브 떡상 레이더</h1>" in index_html)
    check_true("가이드 표", index_html.count('class="grade-dot"') == 4)
    check_true("FAQ 접기 6개", index_html.count('class="faq-item"') == len(DATA["faq"]))

    data_js = (PUBLIC / "data.js").read_text(encoding="utf-8")
    check_true("data.js TR_CONFIG", "window.TR_CONFIG = " in data_js)
    for pos in ("top", "mid", "bottom"):
        check_true(f"data.js 슬롯 {pos}", SLOTS[pos] in data_js)

    robots = (PUBLIC / "robots.txt").read_text(encoding="utf-8")
    check_true("robots sitemap", "Sitemap: https://trend.1yeol.com/sitemap.xml" in robots)
    check_true("robots api 차단", "Disallow: /api/" in robots)
    sitemap = (PUBLIC / "sitemap.xml").read_text(encoding="utf-8")
    check("sitemap URL 2개", sitemap.count("<loc>"), 2)
    check_true("sitemap privacy", "<loc>https://trend.1yeol.com/privacy</loc>" in sitemap)
    check("ads.txt", (PUBLIC / "ads.txt").read_text(encoding="utf-8").strip(),
          "google.com, pub-3132562341790872, DIRECT, f08c47fec0942fa0")
    privacy = (PUBLIC / "privacy.html").read_text(encoding="utf-8")
    check_true("privacy canonical", 'rel="canonical" href="https://trend.1yeol.com/privacy"' in privacy)
    check_true("privacy 4자리 비번 해시 고지", "SHA-256" in privacy and "4자리" in privacy)
    check_true("404.html 존재", "<h1>404</h1>" in (PUBLIC / "404.html").read_text(encoding="utf-8"))
    headers = (PUBLIC / "_headers").read_text(encoding="utf-8")
    check_true("_headers nosniff", "X-Content-Type-Options: nosniff" in headers)
    check_true("_headers api no-store", "/api/*" in headers and "no-store" in headers)
    app_js = (PUBLIC / "app.js").read_text(encoding="utf-8")
    check_true("app.js TRCore", "TRCore" in app_js)
    check_true("app.js /api/radar 호출", "/api/radar" in app_js)
    check_true("app.js /api/vote 호출", "/api/vote" in app_js)
    check_true("app.js /api/comments 호출", "/api/comments" in app_js)
    style = (PUBLIC / "style.css").read_text(encoding="utf-8")
    check_true("style.css video-grid", ".video-grid" in style)
    try:
        from PIL import Image
        im = Image.open(PUBLIC / "og-image.png")
        check("og-image 크기", im.size, (1200, 630))
    except Exception as e:  # noqa: BLE001
        check_true("og-image 열림", False, str(e))

    # ── 순수 함수 ──
    check("parse_count_text 조회수", ls.parse_count_text("조회수 130,021회"), 130021)
    check("parse_count_text 천", ls.parse_count_text("조회수 4.7천회"), 4700)
    check("parse_count_text 만", ls.parse_count_text("조회수 1.2만회"), 12000)
    check("parse_count_text 억", ls.parse_count_text("조회수 1.1억회"), 110000000)
    check("parse_count_text 구독자", ls.parse_count_text("구독자 1170만명"), 11700000)
    check("parse_count_text 구독자 소수", ls.parse_count_text("구독자 11.9만명"), 119000)
    check("parse_count_text 명", ls.parse_count_text("구독자 850명"), 850)
    check("parse_count_text 없음", ls.parse_count_text("조회수 없음"), 0)
    check("parse_count_text 빈값", ls.parse_count_text(""), 0)
    check("parse_count_text 억 단위 소수", ls.parse_count_text("조회수 2.8억회"), 280000000)

    check("parse_age_days 일", ls.parse_age_days("6일 전"), 6)
    check("parse_age_days 시간", ls.parse_age_days("21시간 전"), 0.88)
    check("parse_age_days 주", ls.parse_age_days("2주 전"), 14)
    check("parse_age_days 개월", ls.parse_age_days("3개월 전"), 90)
    check("parse_age_days 년", ls.parse_age_days("1년 전"), 365)
    check("parse_age_days 어제", ls.parse_age_days("어제"), 1)
    check("parse_age_days 방금", ls.parse_age_days("방금 전"), 0)
    check("parse_age_days 빈값", ls.parse_age_days(""), None)

    check("parse_length_sec 분:초", ls.parse_length_sec("4:12"), 252)
    check("parse_length_sec 시:분:초", ls.parse_length_sec("1:02:10"), 3730)
    check("parse_length_sec 0:46", ls.parse_length_sec("0:46"), 46)
    check("parse_length_sec 빈값", ls.parse_length_sec(""), 0)
    check("parse_length_sec 이상값", ls.parse_length_sec("abc"), 0)

    check("compute_index MBCkpop", ls.compute_index(130021, 11700000), 0.01)
    check("compute_index 20.0", ls.compute_index(500000, 25000), 20.0)
    check("compute_index 12.4", ls.compute_index(1240000, 100000), 12.4)
    check("compute_index 0.15", ls.compute_index(2019048, 13600000), 0.15)
    check("compute_index 구독자 0", ls.compute_index(1000, 0), None)
    check("compute_index 조회수 0", ls.compute_index(0, 1000), None)

    check("grade_for 5.0", ls.grade_for(5.0), "MEGA")
    check("grade_for 4.99", ls.grade_for(4.99), "HOT")
    check("grade_for 2.0", ls.grade_for(2.0), "HOT")
    check("grade_for 1.99", ls.grade_for(1.99), "WARM")
    check("grade_for 1.0", ls.grade_for(1.0), "WARM")
    check("grade_for 0.99", ls.grade_for(0.99), "CALM")
    check("grade_for None", ls.grade_for(None), None)

    kws = ls.extract_keywords("[#복가스테이지풀캠] #샤크라이언🦈🦁의 복면 데뷔쇼! 🎵Until I Found You🎵 | 현장 직캠 | MBC261213방송 #복면가왕")
    check_true("extract_keywords 해시태그 포함", "복가스테이지풀캠" in kws and "복면가왕" in kws, str(kws))
    check_true("extract_keywords 최대 6개", len(kws) <= 6, str(kws))
    check_true("extract_keywords 빈 제목", ls.extract_keywords("") == [])
    kws2 = ls.extract_keywords("성공자 0명🔥 장어 20마리 먹방 도전")
    check_true("extract_keywords 일반 단어", "먹방" in kws2 or "장어" in kws2, str(kws2))

    check("normalize_nickname 빈값", ls.normalize_nickname(""), "익명")
    check("normalize_nickname 공백", ls.normalize_nickname("  "), "익명")
    check("normalize_nickname 12자 제한", len(ls.normalize_nickname("가" * 30)), 12)
    check("normalize_comment_body 줄바꿈", ls.normalize_comment_body("좋아요\n\n정말 "), "좋아요 정말")
    check("normalize_comment_body 120자 제한", len(ls.normalize_comment_body("가" * 300)), 120)
    check("is_blocked_text 링크", ls.is_blocked_text("여기 보세요 https://abc.com"), True)
    check("is_blocked_text www", ls.is_blocked_text("www.naver.com"), True)
    check("is_blocked_text 욕설", ls.is_blocked_text("씨발"), True)
    check("is_blocked_text 정상", ls.is_blocked_text("떡상 각이다 진짜"), False)
    check("strip_html", ls.strip_html("<b>유튜브</b> &quot;급상승&quot; &amp; 쇼츠"), '유튜브 "급상승" & 쇼츠')
    check("extract_handle_from_url", ls.extract_handle_from_url("https://www.youtube.com/@MBCkpop"), "@MBCkpop")
    check("extract_handle_from_url 인코딩", ls.extract_handle_from_url("https://www.youtube.com/@%EB%9E%AD%ED%82%B9%EA%B0%95_77%EA%B5%AC%EB%8F%85"), "@랭킹강_77구독")
    check("extract_handle_from_url 없음", ls.extract_handle_from_url("https://example.com"), "")
    check("is_valid_video_id", ls.is_valid_video_id("9N8yjBiaOjw"), True)
    check("is_valid_video_id 짧음", ls.is_valid_video_id("abc"), False)
    check("is_valid_video_id 특수문자", ls.is_valid_video_id("abc<script>!"), False)

    # ── 픽스처 파싱 ──
    reg = load_fix("search_regular.json")
    v0 = ls.parse_video_renderer(reg["_empty"][0])
    check("parse_video_renderer id", v0["id"], "2yVU-YPnoyo")
    check("parse_video_renderer views", v0["views"], 130157)
    check("parse_video_renderer channelId", v0["channelId"], "UCe52oeb7Xv_KaJsEzcKXJJg")
    check("parse_video_renderer handle", v0["handle"], "@MBCkpop")
    check("parse_video_renderer channelTitle", v0["channelTitle"], "MBCkpop")
    check("parse_video_renderer lengthSec", v0["lengthSec"], 252)
    check("parse_video_renderer publishedDays", v0["publishedDays"], 6)
    check("parse_video_renderer isShorts", v0["isShorts"], False)
    check("parse_video_renderer url", v0["url"], "https://www.youtube.com/watch?v=2yVU-YPnoyo")
    v_short = ls.parse_video_renderer({"videoId": "abcdefghijk", "title": {"simpleText": "짧은 영상"}, "viewCountText": {"simpleText": "조회수 1만회"}, "lengthText": {"simpleText": "0:42"}, "publishedTimeText": {"simpleText": "3일 전"}})
    check("60초 이하 쇼츠 분류", v_short["isShorts"], True)

    sh = load_fix("search_shorts.json")["items"][0]
    p_sh = ls.parse_shorts_lockup(sh)
    check("parse_shorts_lockup id", p_sh["id"], "9N8yjBiaOjw")
    check("parse_shorts_lockup views", p_sh["views"], 47000)
    check("parse_shorts_lockup publishedDays", p_sh["publishedDays"], 6)
    check("parse_shorts_lockup isShorts", p_sh["isShorts"], True)
    check("parse_shorts_lockup url", p_sh["url"], "https://www.youtube.com/shorts/9N8yjBiaOjw")
    check_true("parse_shorts_lockup title", "클라이밍" in p_sh["title"], p_sh["title"])

    chs = load_fix("channels.json")
    mb = chs["UCe52oeb7Xv_KaJsEzcKXJJg"]["items"][0]
    p_ch = ls.parse_channel_renderer(mb)
    check("parse_channel_renderer subs", p_ch["subscribers"], 11700000)
    check("parse_channel_renderer handle", p_ch["handle"], "@MBCkpop")
    check("parse_channel_renderer title", p_ch["title"], "MBCkpop")

    # extract_* (검색 응답 래퍼)
    yt = FakeYouTubeClient()
    vids = ls.extract_videos_from_search(yt.search("", ls.SEARCH_PARAMS_WEEK))
    check("extract_videos_from_search 개수", len(vids), 6)
    shorts = ls.extract_shorts_from_search(yt.search("쇼츠", ls.SEARCH_PARAMS_SHORTS))
    check("extract_shorts_from_search 개수", len(shorts), 8)
    chans = ls.extract_channels_from_search(yt.search("@MBCkpop", ls.SEARCH_PARAMS_CHANNEL))
    check("extract_channels_from_search 개수", len(chans), 1)
    check("channel_lookup 일치", ls.channel_lookup(yt, "@MBCkpop", "UCe52oeb7Xv_KaJsEzcKXJJg")["subscribers"], 11700000)
    check("channel_lookup 불일치", ls.channel_lookup(yt, "@MBCkpop", "UC_other_channel_xyz"), None)
    check("channel_lookup 없음", ls.channel_lookup(yt, "@없는핸들", None), None)

    # sort_videos / build_stats / finalize_videos
    sample = [
        {"id": "a", "index": 1.2, "views": 100, "isShorts": False, "subscribers": 50000},
        {"id": "b", "index": None, "views": 9000, "isShorts": True, "subscribers": 0},
        {"id": "c", "index": 12.0, "views": 500, "isShorts": False, "subscribers": 10000},
    ]
    check("sort_videos 순서", [v["id"] for v in ls.sort_videos(sample)], ["c", "a", "b"])
    st = ls.build_stats(sample)
    check("build_stats total", st["total"], 3)
    check("build_stats shorts", st["shorts"], 1)
    check("build_stats rising", st["rising"], 1)
    check("build_stats mega", st["mega"], 1)
    check("build_stats smallChannel", st["smallChannel"], 2)
    check("build_stats withIndex", st["withIndex"], 2)

    cmap = {"UCe52oeb7Xv_KaJsEzcKXJJg": {"subs": 11700000, "title": "MBCkpop", "handle": "@MBCkpop", "at": 1}}
    fin = ls.finalize_videos([v0], cmap, 1000)
    check("finalize_videos index", fin[0]["index"], 0.01)
    check("finalize_videos grade", fin[0]["grade"], "CALM")
    check("finalize_videos kwUrl", "kw.1yeol.com/?q=" in fin[0]["kwUrl"], True)
    old = dict(v0)
    old = dict(old, id="abcdefghijk", publishedDays=40)
    check("finalize_videos 30일 초과 제외", len(ls.finalize_videos([old], cmap, 1000)), 0)

    # ── API 클라이언트 파싱 (YouTube Data API) ──
    res_denied = ls.try_youtube_api(FakeApiClient("denied"), {"YOUTUBE_API_KEY": "AIzaTESTKEY"})
    check("try_youtube_api 403 reason", res_denied["reason"], "permission_denied")
    check("try_youtube_api 403 비어있음", res_denied["videos"], [])
    res_ok = ls.try_youtube_api(FakeApiClient("ok"), {"YOUTUBE_API_KEY": "AIzaTESTKEY"})
    check("try_youtube_api ok", res_ok["ok"], True)
    check("try_youtube_api 영상 수", len(res_ok["videos"]), 3)
    v_api = {v["id"]: v for v in res_ok["videos"]}
    check("try_youtube_api 구독자", v_api["APIvid00001"]["subscribers"], 25000)
    check("try_youtube_api index", v_api["APIvid00001"]["index"], 20.0)
    check("try_youtube_api 쇼츠 분류", v_api["APIvid00002"]["isShorts"], True)
    check("try_youtube_api 쇼츠 url", v_api["APIvid00002"]["url"], "https://www.youtube.com/shorts/APIvid00002")
    check("try_youtube_api 구독자 0 → index None", v_api["APIvid00003"]["index"], None)
    check("try_youtube_api 키 없음", ls.try_youtube_api(FakeApiClient("ok"), {})["reason"], "not_configured")

    print(f"\ntest_core: {passes} PASS, {len(fails)} FAIL")
    if fails:
        sys.exit(1)


if __name__ == "__main__":
    main()

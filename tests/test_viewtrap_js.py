#!/usr/bin/env python3
"""📺 유튜브 떡상 레이더 — 뷰트랩 스타일 업그레이드(키워드 검색·성과도/기여도·수집함) JS 단위 테스트.

Functions(functions/api/[[path]].js) 와 프론트(public/app.js)의 순수 함수를 QuickJS로 검사한다.
실행: python3 tests/test_viewtrap_js.py
"""
from __future__ import annotations

import json
import pathlib
import sys

import quickjs

ROOT = pathlib.Path(__file__).resolve().parent.parent
PUBLIC = ROOT / "public"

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


NOW = 1798718400000  # 2026-12-31 12:00:00 UTC (2026-12-31 21:00 KST)
CH1 = "UC1234567890123456789012"
CH2 = "UCabcdefghijklmnopqrstuv"
CH3 = "UCzzzzzzzzzzzzzzzzzzzzzz"
CH4 = "UCbbbbbbbbbbbbbbbbbbbbbb"

V1 = "AAAAAAAAAAA"
V2 = "BBBBBBBBBBB"
V3 = "CCCCCCCCCCC"
V4 = "DDDDDDDDDDD"


def main():
    app_src = (PUBLIC / "app.js").read_text(encoding="utf-8")
    data_src = (PUBLIC / "data.js").read_text(encoding="utf-8")
    fn_src = (ROOT / "functions" / "api" / "[[path]].js").read_text(encoding="utf-8")

    ctx = quickjs.Context()
    ctx.eval("var window = globalThis;")
    ctx.eval(data_src)
    ctx.eval(app_src)
    ctx.eval(
        "var TR_FN = (function(){\n"
        + fn_src.replace("export ", "")
        + "\nreturn {normalizeQuery,resolveSearchParams,buildSearchCacheKey,parseIsoDuration,formatDurationText,"
        "perfTier,contribTier,relativeTimeKo,buildSearchResults,buildChannelProfile,"
        "SEARCH_TTL_SEC,SEARCH_DAILY_CALL_LIMIT,SEARCH_QUOTA_UNITS,PERF_TIER_MIN,CONTRIB_TIER_MIN};})();"
    )

    def js(expr):
        return json.loads(ctx.eval(f"JSON.stringify({expr})"))

    # ── ISO 8601 기간 파싱 ──
    for raw, want in [
        ("PT45S", 45), ("PT4M13S", 253), ("PT1H2M10S", 3730), ("PT12H", 43200),
        ("P1DT2H", 93600), ("P0D", 0), ("", 0), ("PT", 0), ("invalid", 0),
    ]:
        check(f"parseIsoDuration {raw!r}", js(f"TR_FN.parseIsoDuration({json.dumps(raw)})"), want)
    for sec, want in [(45, "0:45"), (253, "4:13"), (3730, "1:02:10"), (3600, "1:00:00"), (0, "")]:
        check(f"formatDurationText {sec}", js(f"TR_FN.formatDurationText({sec})"), want)
        check(f"TRCore.formatDuration {sec}", js(f"TRCore.formatDuration({sec})"), want)

    # ── 5단계 등급 임계값 (서버·클라이언트 동일) ──
    check("PERF_TIER_MIN", js("TR_FN.PERF_TIER_MIN"), {"GREAT": 10, "GOOD": 2, "NORMAL": 0.5, "BAD": 0.15})
    check("CONTRIB_TIER_MIN", js("TR_FN.CONTRIB_TIER_MIN"), {"GREAT": 10, "GOOD": 3, "NORMAL": 1, "BAD": 0.3})
    check("TRCore.PERF_TIER_MIN", js("TRCore.PERF_TIER_MIN"), js("TR_FN.PERF_TIER_MIN"))
    check("TRCore.CONTRIB_TIER_MIN", js("TRCore.CONTRIB_TIER_MIN"), js("TR_FN.CONTRIB_TIER_MIN"))
    check("SEARCH_TTL_SEC 8시간", js("TR_FN.SEARCH_TTL_SEC"), 28800)
    check("SEARCH_DAILY_CALL_LIMIT", js("TR_FN.SEARCH_DAILY_CALL_LIMIT"), 60)

    for val, want in [
        (10, "GREAT"), (9.99, "GOOD"), (2, "GOOD"), (1.99, "NORMAL"), (0.5, "NORMAL"),
        (0.49, "BAD"), (0.15, "BAD"), (0.149, "WORST"), (0, "WORST"), (None, None), ("NaN", None),
    ]:
        lit = "NaN" if val == "NaN" else json.dumps(val)
        check(f"perfTier {val}", js(f"TR_FN.perfTier({lit})"), want)
        check(f"TRCore.perfTier {val}", js(f"TRCore.perfTier({lit})"), want)
    for val, want in [
        (10, "GREAT"), (9.99, "GOOD"), (3, "GOOD"), (2.99, "NORMAL"), (1, "NORMAL"),
        (0.99, "BAD"), (0.3, "BAD"), (0.299, "WORST"), (0, "WORST"), (None, None),
    ]:
        lit = json.dumps(val)
        check(f"contribTier {val}", js(f"TR_FN.contribTier({lit})"), want)
        check(f"TRCore.contribTier {lit}", js(f"TRCore.contribTier({lit})"), want)
    # 서버·클라이언트 임계값 동작 일치
    for x in [0, 0.149, 0.15, 0.49, 0.5, 1.99, 2, 9.99, 10, 50]:
        check(f"tier sync perf {x}", js(f"TR_FN.perfTier({x}) === TRCore.perfTier({x})"), True)
        check(f"tier sync contrib {x}", js(f"TR_FN.contribTier({x}) === TRCore.contribTier({x})"), True)

    # ── 상대 시간 ──
    for h, want in [(0.2, "방금 전"), (1, "1시간 전"), (5.9, "5시간 전"), (23.9, "23시간 전"),
                    (24, "어제"), (48, "2일 전"), (72.5, "3일 전"), (24 * 40, "1개월 전"),
                    (24 * 400, "1년 전"), (None, "")]:
        check(f"relativeTimeKo {h}", js(f"TR_FN.relativeTimeKo({json.dumps(h)})"), want)

    # ── 검색어 정규화·파라미터·캐시 키 ──
    check("normalizeQuery 공백/제어문자", js("TR_FN.normalizeQuery('  연말   정산\\u0000 ')"), "연말 정산")
    check("normalizeQuery 80자 제한", len(js("TR_FN.normalizeQuery('가'.repeat(120))")), 80)
    check("resolveSearchParams 빈 검색어", js("TR_FN.resolveSearchParams({})"), {"ok": False, "error": "empty_query", "q": "", "region": "KR", "period": 365, "max": 30})
    check("resolveSearchParams 정상", js("TR_FN.resolveSearchParams({q:' 연말정산 ', region:'us', period:'7', max:'50'})"),
          {"ok": True, "error": None, "q": "연말정산", "region": "US", "period": 7, "max": 50})
    check("resolveSearchParams 잘못된 값 폴백", js("TR_FN.resolveSearchParams({q:'x', region:'XX', period:'999', max:'999'})"),
          {"ok": True, "error": None, "q": "x", "region": "KR", "period": 365, "max": 30})
    check("resolveSearchParams 기간 전체(0)", js("TR_FN.resolveSearchParams({q:'x', period:'0'}).period"), 0)
    check("resolveSearchParams null 기간 → 기본 365", js("TR_FN.resolveSearchParams({q:'x', region:null, period:null, max:null})"),
          {"ok": True, "error": None, "q": "x", "region": "KR", "period": 365, "max": 30})
    check("resolveSearchParams 빈 문자열 기간 → 기본 365", js("TR_FN.resolveSearchParams({q:'x', period:''}).period"), 365)

    k1 = js("TR_FN.buildSearchCacheKey({q:'연말정산', region:'KR', period:365, max:30})")
    k2 = js("TR_FN.buildSearchCacheKey({q:'  연말정산  ', region:'KR', period:365, max:30})")
    k3 = js("TR_FN.buildSearchCacheKey({q:'연말정산', region:'US', period:365, max:30})")
    k4 = js("TR_FN.buildSearchCacheKey({q:'Tax', region:'KR', period:365, max:30})")
    k5 = js("TR_FN.buildSearchCacheKey({q:'tax', region:'KR', period:365, max:30})")
    check_true("cacheKey 정규화 동일", k1 == k2, f"{k1} vs {k2}")
    check_true("cacheKey 국가 구분", k1 != k3, f"{k1} vs {k3}")
    check_true("cacheKey 영문 소문자 정규화", k4 == k5, f"{k4} vs {k5}")
    check_true("cacheKey prefix", k1.startswith("search:v1:KR:365:30:"), k1)

    # ── buildSearchResults: 지표 계산 ──
    ctx.eval(
        "var VIDEOS = ["
        f"{{id:'{V1}', snippet:{{title:'연말정산 꿀팁', channelId:'{CH1}', channelTitle:'테스트채널', publishedAt:'2026-12-29T12:00:00Z', thumbnails:{{high:{{url:'https://i.ytimg.com/vi/{V1}/hqdefault.jpg'}}}}}},"
        "statistics:{viewCount:'500000', likeCount:'12000', commentCount:'450'}, contentDetails:{duration:'PT4M13S'}},"
        f"{{id:'{V2}', snippet:{{title:'짧은 쇼츠', channelId:'{CH2}', channelTitle:'쇼츠채널', publishedAt:'2026-12-30T06:00:00Z', thumbnails:{{}}}},"
        "statistics:{viewCount:'10000', likeCount:'300', commentCount:'20'}, contentDetails:{duration:'PT45S'}},"
        f"{{id:'{V3}', snippet:{{title:'구독자 비공개 채널', channelId:'{CH3}', channelTitle:'비밀채널', publishedAt:'2026-12-31T00:00:00Z'}},"
        "statistics:{viewCount:'2000'}, contentDetails:{duration:'PT10M'}},"
        f"{{id:'{V4}', snippet:{{title:'방금 올라온 영상', channelId:'{CH4}', channelTitle:'신생채널', publishedAt:'2026-12-31T11:30:00Z'}},"
        "statistics:{viewCount:'500', likeCount:'50', commentCount:'5'}, contentDetails:{duration:'PT30S'}}"
        "];"
        "var CHANNELS = ["
        f"{{id:'{CH1}', snippet:{{title:'테스트채널', customUrl:'@testchan', publishedAt:'2021-03-05T00:00:00Z'}}, statistics:{{subscriberCount:'25000', viewCount:'1000000', videoCount:'100'}}}},"
        f"{{id:'{CH2}', snippet:{{title:'쇼츠채널', publishedAt:'2022-01-01T00:00:00Z'}}, statistics:{{subscriberCount:'50000', viewCount:'5000000', videoCount:'50'}}}},"
        f"{{id:'{CH3}', snippet:{{title:'비밀채널'}}, statistics:{{hiddenSubscriberCount:true, viewCount:'0', videoCount:'0'}}}},"
        f"{{id:'{CH4}', snippet:{{title:'신생채널', publishedAt:'2026-06-01T00:00:00Z'}}, statistics:{{subscriberCount:'1000', viewCount:'10000', videoCount:'10'}}}}"
        "];"
    )
    res = js(f"TR_FN.buildSearchResults(VIDEOS, CHANNELS, {NOW})")
    check("buildSearchResults 개수", len(res), 4)
    check("buildSearchResults 기본 정렬(성과도순)", [r["id"] for r in res], [V1, V4, V2, V3])
    r1 = res[0]
    check("r1 성과도", r1["performance"], 20)
    check("r1 성과도 등급", r1["performanceTier"], "GREAT")
    check("r1 기여도", r1["contribution"], 50)
    check("r1 기여도 등급", r1["contributionTier"], "GREAT")
    check("r1 평균 채널 조회수", r1["avgChannelViews"], 10000)
    check("r1 구독 전환 효율", r1["subscriberConversion"], 0.025)
    check("r1 영상 길이(초)", r1["lengthSec"], 253)
    check("r1 영상 길이 텍스트", r1["lengthText"], "4:13")
    check("r1 쇼츠 아님", r1["isShorts"], False)
    check("r1 watch URL", r1["url"], f"https://www.youtube.com/watch?v={V1}")
    check("r1 게시 상대시간", r1["publishedText"], "2일 전")
    check("r1 시간당 조회수", r1["viewsPerHour"], 10417)
    check("r1 하루 조회수", r1["viewsPerDay"], 250008)
    check("r1 좋아요율", r1["likeRate"], 0.024)
    check("r1 채널 개설일", r1["channelPublishedAt"], "2021-03-05T00:00:00Z")
    r2 = res[2]
    check("r2 성과도", r2["performance"], 0.2)
    check("r2 성과도 등급", r2["performanceTier"], "BAD")
    check("r2 기여도", r2["contribution"], 0.1)
    check("r2 기여도 등급", r2["contributionTier"], "WORST")
    check("r2 쇼츠", r2["isShorts"], True)
    check("r2 쇼츠 URL", r2["url"], f"https://www.youtube.com/shorts/{V2}")
    check("r2 상대시간(어제)", r2["publishedText"], "어제")
    r3 = res[3]
    check("r3 구독자 비공개 → null", r3["subscribers"], None)
    check("r3 성과도 null", r3["performance"], None)
    check("r3 성과도 등급 null", r3["performanceTier"], None)
    check("r3 기여도 null(채널 평균 0)", r3["contribution"], None)
    check("r3 기여도 등급 null", r3["contributionTier"], None)
    r4 = res[1]
    check("r4 성과도 0.5", r4["performance"], 0.5)
    check("r4 성과도 등급 NORMAL", r4["performanceTier"], "NORMAL")
    check("r4 기여도 0.5 → BAD", r4["contribution"], 0.5)
    check("r4 기여도 등급 BAD", r4["contributionTier"], "BAD")
    check("r4 최소 1시간 기준 시간당 조회수", r4["viewsPerHour"], 500)
    check("r4 하루 조회수", r4["viewsPerDay"], 12000)
    check("r4 방금 전", r4["publishedText"], "방금 전")
    check("r4 쇼츠(30초)", r4["isShorts"], True)

    # 썸네일 폴백 · 중복/잘못된 id 제거
    res_dup = js(f"TR_FN.buildSearchResults([VIDEOS[0], VIDEOS[0], {{id:'bad'}}], CHANNELS, {NOW})")
    check("중복·잘못된 id 제거", len(res_dup), 1)
    check_true("썸네일 hqdefault 폴백", res[1]["thumbnail"] == f"https://i.ytimg.com/vi/{V4}/hqdefault.jpg", res[1]["thumbnail"])

    prof = js(f"TR_FN.buildChannelProfile(CHANNELS[0])")
    check("buildChannelProfile 구독자", prof["subscribers"], 25000)
    check("buildChannelProfile 평균", prof["avgViews"], 10000)
    check("buildChannelProfile 전환율", prof["subscriberConversion"], 0.025)
    check("buildChannelProfile 핸들", prof["handle"], "@testchan")
    prof3 = js("TR_FN.buildChannelProfile(CHANNELS[2])")
    check("buildChannelProfile 구독자 비공개 null", prof3["subscribers"], None)

    # ── 프론트: 필터·정렬 ──
    ctx.eval(
        "var R = ["
        "{id:'aaaaaaaaaaa', performance:20, performanceTier:'GREAT', contribution:50, contributionTier:'GREAT', viewsPerHour:100, views:1000, subscribers:100, isShorts:false, publishedAt:'2026-12-30T00:00:00Z', publishedDays:2},"
        "{id:'bbbbbbbbbbb', performance:0.2, performanceTier:'BAD', contribution:0.1, contributionTier:'WORST', viewsPerHour:5000, views:50000, subscribers:100000, isShorts:true, publishedAt:'2026-12-31T00:00:00Z', publishedDays:1},"
        "{id:'ccccccccccc', performance:2, performanceTier:'GOOD', contribution:3, contributionTier:'GOOD', viewsPerHour:null, views:300, subscribers:5000, isShorts:false, publishedAt:'2026-12-20T00:00:00Z', publishedDays:12},"
        "{id:'ddddddddddd', performance:0.5, performanceTier:'NORMAL', contribution:1, contributionTier:'NORMAL', viewsPerHour:50, views:100, subscribers:200, isShorts:false, publishedAt:'2026-12-29T00:00:00Z', publishedDays:3}"
        "];"
    )

    def ids(st_js):
        return js(f"TRCore.filterSearchResults(R, {st_js}).map(function(v){{return v.id}})")

    check("정렬 성과도순", ids("{sort:'performance'}"), ["aaaaaaaaaaa", "ccccccccccc", "ddddddddddd", "bbbbbbbbbbb"])
    check("정렬 기여도순", ids("{sort:'contribution'}"), ["aaaaaaaaaaa", "ccccccccccc", "ddddddddddd", "bbbbbbbbbbb"])
    check("정렬 시간당 조회수순", ids("{sort:'velocity'}"), ["bbbbbbbbbbb", "aaaaaaaaaaa", "ddddddddddd", "ccccccccccc"])
    check("정렬 조회수순", ids("{sort:'views'}"), ["bbbbbbbbbbb", "aaaaaaaaaaa", "ccccccccccc", "ddddddddddd"])
    check("정렬 구독자 적은순", ids("{sort:'subs'}"), ["aaaaaaaaaaa", "ddddddddddd", "ccccccccccc", "bbbbbbbbbbb"])
    check("정렬 최신순", ids("{sort:'recent'}"), ["bbbbbbbbbbb", "aaaaaaaaaaa", "ddddddddddd", "ccccccccccc"])
    check("필터 롱폼만", ids("{sort:'performance', format:'long'}"), ["aaaaaaaaaaa", "ccccccccccc", "ddddddddddd"])
    check("필터 쇼츠만", ids("{sort:'performance', format:'shorts'}"), ["bbbbbbbbbbb"])
    check("필터 성과도 Good+", ids("{sort:'performance', perfGood:true}"), ["aaaaaaaaaaa", "ccccccccccc"])
    check("필터 기여도 Good+", ids("{sort:'performance', contribGood:true}"), ["aaaaaaaaaaa", "ccccccccccc"])
    check("필터 소규모(1만 이하)", ids("{sort:'subs', small:true}"), ["aaaaaaaaaaa", "ddddddddddd", "ccccccccccc"])
    check("필터 조합(롱폼+성과도 Good+)", ids("{sort:'views', format:'long', perfGood:true}"), ["aaaaaaaaaaa", "ccccccccccc"])

    # ── 프론트: 표시 포맷 ──
    for v, want in [(0.523, "0.52x"), (12.44, "12.4x"), (1545.24, "1,545x"), (5, "5.00x"), (99.9, "99.9x"), (None, "–")]:
        check(f"formatRatio {v}", js(f"TRCore.formatRatio({json.dumps(v)})"), want)
    for v, want in [(3237, "3,237"), (250008, "25만"), (0, "0"), (None, "–")]:
        check(f"formatSpeed {v}", js(f"TRCore.formatSpeed({json.dumps(v)})"), want)
    for v, want in [(0.025, "2.5%"), (0.0012, "0.12%"), (0.5, "50%"), (0.15, "15%"), (0.08, "8.0%"), (None, "–")]:
        check(f"formatPercent {v}", js(f"TRCore.formatPercent({json.dumps(v)})"), want)
    check("formatDateKst UTC→KST 날짜 넘김", js("TRCore.formatDateKst('2026-12-31T16:00:00Z')"), "2027.01.01")
    check("formatDateTimeKst", js("TRCore.formatDateTimeKst('2027-01-01T11:38:49Z')"), "2027.01.01 20:38")
    check("formatDateKst 없음", js("TRCore.formatDateKst(null)"), "–")

    # ── 프론트: XSS 방어 ──
    ctx.eval(
        "var EVIL = {id:'xxxxxxxxxxx', title:'<script>alert(1)</script>', channelTitle:'\\\"><img src=x onerror=alert(1)>', "
        "url:'javascript:alert(1)', thumbnail:'javascript:alert(2)', views:1, subscribers:1, performance:1, performanceTier:'NORMAL', "
        "contribution:1, contributionTier:'NORMAL', keywords:['<b>x</b>'], kwUrl:'javascript:alert(3)', channelId:'javascript:alert(4)', "
        "publishedText:'<img src=x onerror=alert(5)>', lengthText:'<svg onload=alert(6)>'};"
    )
    card = ctx.eval("TRCore.resultCardHtml(EVIL, {rank:1, saved:false})")
    check_true("카드 XSS: <script> 원문 없음", "<script>" not in card, card[:300])
    check_true("카드 XSS: <img src=x 없음", "<img src=x" not in card, card[:300])
    check_true("카드 XSS: javascript: URL 없음", "javascript:" not in card.lower(), card[:300])
    check_true("카드 XSS: title escape", "&lt;script&gt;alert(1)&lt;/script&gt;" in card)
    check_true("카드 XSS: keyword escape", "&lt;b&gt;x&lt;/b&gt;" in card)
    check_true("카드 XSS: youtube URL 폴백", f"https://www.youtube.com/watch?v=xxxxxxxxxxx" in card)
    modal = ctx.eval("TRCore.modalHtml(EVIL)")
    check_true("모달 XSS: <script> 원문 없음", "<script>" not in modal, modal[:300])
    check_true("모달 XSS: javascript: 없음", "javascript:" not in modal.lower())
    check_true("모달 XSS: 채널 버튼 숨김(잘못된 채널ID)", "js-channel-popular" not in modal)
    pop = ctx.eval("TRCore.channelPopularHtml({channel:{title:'<img src=x onerror=alert(7)>'}, videos:[{id:'yyyyyyyyyyy', title:'<svg onload=alert(8)>', views:10, url:'javascript:alert(9)'}], scope:'<b>x</b>'})")
    check_true("채널 인기 XSS: <img src=x 없음", "<img src=x" not in pop, pop[:300])
    check_true("채널 인기 XSS: <svg 없음", "<svg" not in pop, pop[:300])
    check_true("채널 인기 XSS: javascript: 없음", "javascript:" not in pop.lower())
    check_true("escapeHtml 기본", js("TRCore.escapeHtml('<a href=\"x\">&\\'')") == "&lt;a href=&quot;x&quot;&gt;&amp;&#39;")
    check_true("safeYoutubeUrl 정상 유지", js("TRCore.safeYoutubeUrl('https://www.youtube.com/shorts/BBBBBBBBBBB','BBBBBBBBBBB')") == "https://www.youtube.com/shorts/BBBBBBBBBBB")
    check_true("safeYoutubeUrl 공격 차단", js("TRCore.safeYoutubeUrl('https://evil.com/x','BBBBBBBBBBB')") == "https://www.youtube.com/watch?v=BBBBBBBBBBB")

    # ── 프론트: CSV 내보내기 ──
    check("csvCell 쉼표", js("TRCore.csvCell('a,b')"), '"a,b"')
    check("csvCell 따옴표", js("TRCore.csvCell('he said \"hi\"')"), '"he said ""hi"""')
    check("csvCell 수식 주입 방지 =", js("TRCore.csvCell('=SUM(A1)')"), "'=SUM(A1)")
    check("csvCell 수식 주입 방지 -", js("TRCore.csvCell('-1')"), "'-1")
    check("csvCell 일반", js("TRCore.csvCell('plain')"), "plain")
    check("csvCell null", js("TRCore.csvCell(null)"), "")
    csv = ctx.eval("TRCore.buildSavedCsv([{savedAt:'2027-01-01T00:00:00Z', savedFrom:'연말정산', title:'제목, \"인용\"', channelTitle:'채널', subscribers:25000, views:500000, performance:20, performanceTier:'GREAT', contribution:50, contributionTier:'GREAT', viewsPerHour:10417, viewsPerDay:250008, lengthText:'4:13', isShorts:false, publishedAt:'2026-12-29T12:00:00Z', url:'https://www.youtube.com/watch?v=AAAAAAAAAAA'}])")
    check_true("CSV BOM 포함", csv.startswith("\ufeff"), repr(csv[:5]))
    lines = csv.lstrip("\ufeff").strip().split("\r\n")
    check("CSV 헤더+1행", len(lines), 2)
    check_true("CSV 헤더 성과도", "성과도" in lines[0] and "기여도" in lines[0], lines[0])
    check_true("CSV 행 이스케이프", '"제목, ""인용"""' in lines[1], lines[1])
    check_true("CSV 행 값", "GREAT" in lines[1] and "250008" in lines[1], lines[1])

    # ── 프론트: normalizeSaved (급상승 레이더 → 수집함 정규화) ──
    ctx.eval("var RADARV = {id:'zzzzzzzzzzz', title:'급상승 영상', views:12345, subscribers:1000, index:12.345, grade:'MEGA', isShorts:false, keywords:['급상승'], url:'https://www.youtube.com/watch?v=zzzzzzzzzzz'};")
    ns = js("TRCore.normalizeSaved(RADARV, '급상승')")
    check("normalizeSaved performance ← index", ns["performance"], 12.345)
    check("normalizeSaved performanceTier", ns["performanceTier"], "GREAT")
    check("normalizeSaved contribution null", ns["contribution"], None)
    check("normalizeSaved savedFrom", ns["savedFrom"], "급상승")
    check_true("normalizeSaved savedAt 존재", isinstance(ns["savedAt"], str) and len(ns["savedAt"]) > 10)
    check("normalizeSaved kwUrl", ns["kwUrl"], "https://kw.1yeol.com/?q=%EA%B8%89%EC%83%81%EC%8A%B9")

    # ── 프론트: 스켈레톤 ──
    check("skeletonCards 6개", ctx.eval("TRCore.skeletonCards(6).split('sk-card').length - 1"), 6)

    print(f"\ntest_viewtrap_js: {passes} PASS, {len(fails)} FAIL")
    if fails:
        sys.exit(1)


if __name__ == "__main__":
    main()

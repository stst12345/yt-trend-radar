#!/usr/bin/env python3
"""📺 유튜브 떡상 레이더 — 프론트엔드 코어(TRCore) + Functions 순수 함수 JS 검사 (QuickJS).

실행: python3 tests/test_functions_js.py
"""
from __future__ import annotations

import json
import pathlib
import re
import sys

import quickjs

ROOT = pathlib.Path(__file__).resolve().parent.parent
PUBLIC = ROOT / "public"
DATA = json.loads((ROOT / "data" / "site_data.json").read_text(encoding="utf-8"))
SLOTS = DATA["adsense"]["slots"]
FIX = ROOT / "tests" / "fixtures"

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


def main():
    app_src = (PUBLIC / "app.js").read_text(encoding="utf-8")
    data_src = (PUBLIC / "data.js").read_text(encoding="utf-8")
    index_html = (PUBLIC / "index.html").read_text(encoding="utf-8")
    fn_src = (ROOT / "functions" / "api" / "[[path]].js").read_text(encoding="utf-8")

    ctx = quickjs.Context()
    ctx.eval("var window = globalThis;")
    ctx.eval(data_src)
    ctx.eval(app_src)
    ctx.eval(
        "var TR_FN = (function(){\n"
        + fn_src.replace("export ", "")
        + "\nreturn {parseCountText,parseAgeDays,parseLengthSec,computeIndex,gradeFor,extractKeywords,isBlockedText,normalizeNickname,normalizeCommentBody,isValidVideoId,textOf,parseVideoRenderer,parseShortsLockup,parseChannelRenderer,collectByKey,extractVideosFromSearch,extractShortsFromSearch,extractChannelsFromSearch,stripHtml,extractHandleFromUrl,sortVideos,buildStats,gradeLabel,kstDayKey,tryYouTubeApi};})();"
    )
    ctx.eval("var FIX_REG = " + (FIX / "search_regular.json").read_text(encoding="utf-8") + ";")
    ctx.eval("var FIX_SHORTS = " + (FIX / "search_shorts.json").read_text(encoding="utf-8") + ";")
    ctx.eval("var FIX_CH = " + (FIX / "channels.json").read_text(encoding="utf-8") + ";")

    def js(expr):
        return json.loads(ctx.eval(f"JSON.stringify({expr})"))

    # ── TRCore (app.js) ──
    check("window.TRCore 노출", ctx.eval("typeof window.TRCore"), "object")
    check("TR_CONFIG 슬롯", js("TR_CONFIG.adsense.slots"), SLOTS)
    check("TR_CONFIG limits", js("TR_CONFIG.limits.risingIndex"), DATA["limits"]["risingIndex"])
    check("TR_CONFIG grades", js("TR_CONFIG.grades.map(function(g){return g.id})"), ["MEGA", "HOT", "WARM", "CALM"])

    for lit, want in [("0", "0"), ("999", "999"), ("1000", "1,000"), ("130021", "130,021"), ("1234567", "1,234,567"), ("-1234", "-1,234"), ("NaN", "0"), ("null", "0")]:
        check(f"formatNumber {lit}", js(f"TRCore.formatNumber({lit})"), want)
    for v, want in [(980, "980"), (1500, "1.5천"), (12345, "1.2만"), (11700000, "1170만"), (100000000, "1억"), (47000, "4.7만")]:
        check(f"formatCount {v}", js(f"TRCore.formatCount({v})"), want)
    for v, want in [(0.01, "×0.01"), (4.2, "×4.20"), (12.34, "×12.3"), (123, "×123"), (None, "–"), (5, "×5.00")]:
        check(f"formatIndex {v}", js(f"TRCore.formatIndex({json.dumps(v)})"), want)
    for v, want in [(5.0, "MEGA"), (4.99, "HOT"), (2.0, "HOT"), (1.99, "WARM"), (1.0, "WARM"), (0.9, "CALM"), (None, None)]:
        check(f"gradeFor {v}", js(f"TRCore.gradeFor({json.dumps(v)})"), want)

    ctx.eval(
        "var SAMPLE = ["
        "{id:'a',title:'먹방 1',views:100,index:1.2,isShorts:false,subscribers:50000,category:'먹방',publishedDays:3,grade:'WARM',keywords:['먹방'],url:'https://www.youtube.com/watch?v=aaaaaaaaaaa',channelTitle:'채널A'} ,"
        "{id:'b',title:'쇼츠 1',views:9000,index:null,isShorts:true,subscribers:0,category:'쇼츠',publishedDays:1,grade:null,keywords:[],url:'https://www.youtube.com/shorts/bbbbbbbbbbb',channelTitle:''} ,"
        "{id:'c',title:'게임 1',views:500,index:12.0,isShorts:false,subscribers:10000,category:'게임',publishedDays:8,grade:'MEGA',keywords:['게임'],url:'https://www.youtube.com/watch?v=ccccccccccc',channelTitle:'채널C'} ,"
        "{id:'d',title:'먹방 2',views:7000,index:3.5,isShorts:false,subscribers:200000,category:'먹방',publishedDays:2,grade:'HOT',keywords:['먹방'],url:'https://www.youtube.com/watch?v=ddddddddddd',channelTitle:'채널D'}"
        "];"
    )
    check("filterVideos all/index", js("TRCore.filterVideos(SAMPLE,{kind:'all',cat:'all',sort:'index'}).map(function(v){return v.id})"), ["c", "d", "a", "b"])
    check("filterVideos rising", js("TRCore.filterVideos(SAMPLE,{kind:'rising',cat:'all',sort:'index'}).map(function(v){return v.id})"), ["c", "d"])
    check("filterVideos shorts", js("TRCore.filterVideos(SAMPLE,{kind:'shorts',cat:'all',sort:'index'}).map(function(v){return v.id})"), ["b"])
    check("filterVideos long", js("TRCore.filterVideos(SAMPLE,{kind:'long',cat:'all',sort:'index'}).map(function(v){return v.id})"), ["c", "d", "a"])
    check("filterVideos small", js("TRCore.filterVideos(SAMPLE,{kind:'small',cat:'all',sort:'index'}).map(function(v){return v.id})"), ["c", "a"])
    check("filterVideos cat 먹방", js("TRCore.filterVideos(SAMPLE,{kind:'all',cat:'먹방',sort:'views'}).map(function(v){return v.id})"), ["d", "a"])
    check("filterVideos sort views", js("TRCore.filterVideos(SAMPLE,{kind:'all',cat:'all',sort:'views'}).map(function(v){return v.id})"), ["b", "d", "c", "a"])
    check("filterVideos sort recent", js("TRCore.filterVideos(SAMPLE,{kind:'all',cat:'all',sort:'recent'}).map(function(v){return v.id})"), ["b", "d", "a", "c"])

    copy_text = ctx.eval("TRCore.buildCopyText(SAMPLE[2])")
    check_true("buildCopyText 제목", "게임 1" in copy_text, copy_text)
    check_true("buildCopyText 지수", "12.00" in copy_text, copy_text)
    check_true("buildCopyText 키워드", "#게임" in copy_text, copy_text)
    check_true("buildCopyText 영상 링크", "watch?v=ccccccccccc" in copy_text, copy_text)

    # ── Functions 순수 함수 ──
    for raw, want in [("조회수 130,021회", 130021), ("조회수 4.7천회", 4700), ("조회수 1.2만회", 12000), ("조회수 1.1억회", 110000000),
                      ("구독자 1170만명", 11700000), ("구독자 11.9만명", 119000), ("구독자 850명", 850), ("조회수 없음", 0), ("", 0)]:
        check(f"JS parseCountText {raw}", js(f"TR_FN.parseCountText({json.dumps(raw)})"), want)
    for raw, want in [("6일 전", 6), ("21시간 전", 0.88), ("2주 전", 14), ("3개월 전", 90), ("1년 전", 365), ("어제", 1), ("방금 전", 0), ("", None)]:
        check(f"JS parseAgeDays {raw}", js(f"TR_FN.parseAgeDays({json.dumps(raw)})"), want)
    for raw, want in [("4:12", 252), ("1:02:10", 3730), ("0:46", 46), ("", 0), ("abc", 0)]:
        check(f"JS parseLengthSec {raw}", js(f"TR_FN.parseLengthSec({json.dumps(raw)})"), want)
    for views, subs, want in [(130021, 11700000, 0.01), (500000, 25000, 20.0), (1240000, 100000, 12.4), (1000, 0, None), (0, 1000, None)]:
        check(f"JS computeIndex {views}/{subs}", js(f"TR_FN.computeIndex({views},{subs})"), want)
    for idx, want in [(5.0, "MEGA"), (4.99, "HOT"), (2.0, "HOT"), (1.99, "WARM"), (1.0, "WARM"), (0.99, "CALM"), (None, None)]:
        check(f"JS gradeFor {idx}", js(f"TR_FN.gradeFor({json.dumps(idx)})"), want)
    kws = js("TR_FN.extractKeywords('[#복가스테이지풀캠] #샤크라이언🦈🦁의 복면 데뷔쇼! 🎵Until I Found You🎵 | 현장 직캠 | MBC261213방송 #복면가왕')")
    check_true("JS extractKeywords 해시태그", "복가스테이지풀캠" in kws and "복면가왕" in kws, str(kws))
    check_true("JS extractKeywords 최대 6", len(kws) <= 6, str(kws))
    check("JS normalizeNickname 빈값", js("TR_FN.normalizeNickname('')"), "익명")
    check("JS normalizeNickname 길이", len(js("TR_FN.normalizeNickname('가'.repeat(30))")), 12)
    check("JS normalizeCommentBody", js("TR_FN.normalizeCommentBody('좋아요\\n\\n정말 ')" ), "좋아요 정말")
    check("JS isBlockedText 링크", js("TR_FN.isBlockedText('https://abc.com')"), True)
    check("JS isBlockedText 정상", js("TR_FN.isBlockedText('떡상 각이다 진짜')"), False)
    check("JS stripHtml", js("TR_FN.stripHtml('<b>유튜브</b> &quot;급상승&quot; &amp; 쇼츠')"), '유튜브 "급상승" & 쇼츠')
    check("JS extractHandleFromUrl", js("TR_FN.extractHandleFromUrl('https://www.youtube.com/@MBCkpop')"), "@MBCkpop")
    check("JS extractHandleFromUrl 인코딩", js("TR_FN.extractHandleFromUrl('https://www.youtube.com/@%EB%9E%AD%ED%82%B9%EA%B0%95_77%EA%B5%AC%EB%8F%85')"), "@랭킹강_77구독")
    check("JS isValidVideoId", js("TR_FN.isValidVideoId('9N8yjBiaOjw')"), True)
    check("JS isValidVideoId 짧음", js("TR_FN.isValidVideoId('abc')"), False)
    check("JS kstDayKey", js("TR_FN.kstDayKey(1797834600000)"), "2026-12-21")

    # ── 픽스처 파싱 ──
    v0 = js("TR_FN.parseVideoRenderer(FIX_REG._empty[0])")
    check("JS videoRenderer id", v0["id"], "2yVU-YPnoyo")
    check("JS videoRenderer views", v0["views"], 130157)
    check("JS videoRenderer handle", v0["handle"], "@MBCkpop")
    check("JS videoRenderer channelId", v0["channelId"], "UCe52oeb7Xv_KaJsEzcKXJJg")
    check("JS videoRenderer lengthSec", v0["lengthSec"], 252)
    check("JS videoRenderer publishedDays", v0["publishedDays"], 6)
    check("JS videoRenderer isShorts", v0["isShorts"], False)

    sh = js("TR_FN.parseShortsLockup(FIX_SHORTS.items[0])")
    check("JS shorts id", sh["id"], "9N8yjBiaOjw")
    check("JS shorts views", sh["views"], 47000)
    check("JS shorts publishedDays", sh["publishedDays"], 6)
    check("JS shorts url", sh["url"], "https://www.youtube.com/shorts/9N8yjBiaOjw")
    check("JS shorts isShorts", sh["isShorts"], True)

    ch = js("TR_FN.parseChannelRenderer(FIX_CH['UCe52oeb7Xv_KaJsEzcKXJJg'].items[0])")
    check("JS channelRenderer subs", ch["subscribers"], 11700000)
    check("JS channelRenderer handle", ch["handle"], "@MBCkpop")

    check("JS extractVideosFromSearch 개수", js("TR_FN.extractVideosFromSearch({contents: FIX_REG._empty.map(function(v){return {videoRenderer: v}}) }).length"), 6)
    check("JS extractShortsFromSearch 개수", js("TR_FN.extractShortsFromSearch({contents: FIX_SHORTS.items.map(function(v){return {shortsLockupViewModel: v}}) }).length"), 8)
    check("JS extractChannelsFromSearch 개수", js("TR_FN.extractChannelsFromSearch({contents: FIX_CH['UCe52oeb7Xv_KaJsEzcKXJJg'].items.map(function(c){return {channelRenderer: c}}) }).length"), 1)

    ctx.eval(
        "var SAMPLE2 = ["
        "{id:'a',index:1.2,views:100,isShorts:false,subscribers:50000},"
        "{id:'b',index:null,views:9000,isShorts:true,subscribers:0},"
        "{id:'c',index:12.0,views:500,isShorts:false,subscribers:10000}"
        "];"
    )
    check("JS sortVideos", js("TR_FN.sortVideos(SAMPLE2).map(function(v){return v.id})"), ["c", "a", "b"])
    stats = js("TR_FN.buildStats(SAMPLE2)")
    check("JS buildStats total", stats["total"], 3)
    check("JS buildStats shorts", stats["shorts"], 1)
    check("JS buildStats rising", stats["rising"], 1)
    check("JS buildStats mega", stats["mega"], 1)
    check("JS buildStats smallChannel", stats["smallChannel"], 2)
    check("JS buildStats withIndex", stats["withIndex"], 2)

    # ── 정적 HTML ↔ app.js id 계약 ──
    for el_id in ["stat-total", "stat-rising", "stat-shorts", "stat-small", "stat-updated", "radar-error", "radar", "radar-count", "radar-empty", "radar-meta",
                  "kind-chips", "cat-select", "sort-select", "video-grid", "news-list", "news-empty", "guide", "faq"]:
        check_true(f"index.html id={el_id}", f'id="{el_id}"' in index_html)
    check_true("index.html 칩 5개", index_html.count("data-kind=") == 5)
    check_true("index.html 카테고리 option", 'value="브이로그"' in index_html)

    print(f"\ntest_functions_js: {passes} PASS, {len(fails)} FAIL")
    if fails:
        sys.exit(1)


if __name__ == "__main__":
    main()

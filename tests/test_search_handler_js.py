#!/usr/bin/env python3
"""📺 유튜브 떡상 레이더 — /api/search · /api/channel 핸들러 통합 테스트 (QuickJS).

실제 functions/api/[[path]].js 의 handleSearch·handleChannel·handleConfig 를
가짜 fetch(YouTube Data API 응답) + 메모리 D1(FakeDB)으로 실행해
캐시·쿼터 상한·속도 제한·stale 폴백·채널 분석을 검증한다. 외부 네트워크·쿼터 사용 0.

실행: python3 tests/test_search_handler_js.py
"""
from __future__ import annotations

import json
import pathlib
import sys

import quickjs

ROOT = pathlib.Path(__file__).resolve().parent.parent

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


NOW = 1798804800000  # 2027-01-01 12:00:00 UTC (21:00 KST)
CH1 = "UC1234567890123456789012"
CH_OTHER = "UCabcdefghijklmnopqrstuv"

HARNESS = r"""
var globalThis = this;
function Response(body, opts) {
  this._body = body == null ? '' : String(body);
  this.status = (opts && opts.status) || 200;
  this.ok = this.status >= 200 && this.status < 300;
  this.headers = (opts && opts.headers) || {};
}
Response.prototype.json = function () { return Promise.resolve(JSON.parse(this._body)); };
Response.prototype.text = function () { return Promise.resolve(this._body); };

function URL(input) {
  var s = String(input);
  var m = s.match(/^https?:\/\/([^\/?#]+)(\/[^?#]*)?(?:\?([^#]*))?/);
  this.host = m ? m[1] : '';
  this.pathname = (m && m[2]) || '/';
  var q = (m && m[3]) || '';
  var map = {};
  q.split('&').forEach(function (kv) {
    if (!kv) return;
    var i = kv.indexOf('=');
    var k = i >= 0 ? kv.slice(0, i) : kv;
    var v = i >= 0 ? kv.slice(i + 1) : '';
    try { k = decodeURIComponent(k.replace(/\+/g, ' ')); } catch (e) {}
    try { v = decodeURIComponent(v.replace(/\+/g, ' ')); } catch (e) {}
    if (!(k in map)) map[k] = v;
  });
  this.searchParams = { get: function (k) { return Object.prototype.hasOwnProperty.call(map, k) ? map[k] : null; } };
}

function TextEncoder() {}
TextEncoder.prototype.encode = function (s) {
  var a = [];
  for (var i = 0; i < s.length; i++) a.push(s.charCodeAt(i) & 255);
  return new Uint8Array(a);
};
var crypto = {
  subtle: {
    digest: function (alg, buf) {
      var sum = 7;
      for (var i = 0; i < buf.length; i++) sum = (sum * 131 + buf[i]) & 0xffffffff;
      var out = new Uint8Array(32);
      for (var j = 0; j < 32; j++) out[j] = (sum >> ((j % 4) * 8)) & 255;
      return Promise.resolve(out.buffer);
    }
  }
};

// ── 메모리 D1 (사용하는 SQL만 구현) ──
function FakeDB() {
  this.cache = {};
  this.apiUsage = {};
  this.rate = [];
}
FakeDB.prototype.prepare = function (sql) {
  var self = this;
  return {
    _args: [],
    bind: function () { this._args = Array.prototype.slice.call(arguments); return this; },
    first: function () { return Promise.resolve(self._first(sql, this._args)); },
    all: function () { return Promise.resolve(self._all(sql, this._args)); },
    run: function () { return Promise.resolve(self._run(sql, this._args)); }
  };
};
FakeDB.prototype._first = function (sql, a) {
  if (sql.indexOf('FROM tr_videos_cache WHERE cache_key = ?') >= 0) {
    var r = this.cache[a[0]];
    return r ? { payload: r.payload, expires_at: r.expires_at } : null;
  }
  if (sql.indexOf('SELECT calls FROM tr_api_usage') >= 0) {
    return { calls: this.apiUsage[a[0] + '|' + a[1]] || 0 };
  }
  if (sql.indexOf('SELECT COUNT(*) AS n FROM tr_rate_events WHERE client_key = ? AND created_at >= ?') >= 0) {
    var n = 0;
    for (var i = 0; i < this.rate.length; i++) if (this.rate[i].client_key === a[0] && this.rate[i].created_at >= a[1]) n++;
    return { n: n };
  }
  if (sql.indexOf('SELECT MIN(created_at) AS t FROM tr_rate_events WHERE client_key = ? AND created_at >= ?') >= 0) {
    var min = null;
    for (var j = 0; j < this.rate.length; j++) {
      var e = this.rate[j];
      if (e.client_key === a[0] && e.created_at >= a[1] && (min == null || e.created_at < min)) min = e.created_at;
    }
    return { t: min };
  }
  if (sql.indexOf('SELECT 1 AS one') >= 0) return { one: 1 };
  return null;
};
FakeDB.prototype._all = function (sql, a) {
  return { results: [] };
};
FakeDB.prototype._run = function (sql, a) {
  if (sql.indexOf('INSERT OR REPLACE INTO tr_videos_cache') >= 0) {
    this.cache[a[0]] = { payload: a[1], created_at: a[2], expires_at: a[3] };
    return { meta: { changes: 1 } };
  }
  if (sql.indexOf('DELETE FROM tr_videos_cache WHERE expires_at < ?') >= 0) {
    for (var k of Object.keys(this.cache)) if (this.cache[k].expires_at < a[0]) delete this.cache[k];
    return { meta: { changes: 1 } };
  }
  if (sql.indexOf('INSERT INTO tr_api_usage') >= 0) {
    var key = a[0] + '|' + a[1];
    this.apiUsage[key] = (this.apiUsage[key] || 0) + a[2];
    return { meta: { changes: 1 } };
  }
  if (sql.indexOf('INSERT INTO tr_rate_events') >= 0) {
    this.rate.push({ client_key: a[0], created_at: a[1] });
    return { meta: { changes: 1 } };
  }
  if (sql.indexOf('DELETE FROM tr_rate_events WHERE created_at < ?') >= 0) {
    this.rate = this.rate.filter(function (e) { return e.created_at >= a[0]; });
    return { meta: { changes: 1 } };
  }
  return { meta: { changes: 0 } };
};

// ── 가짜 YouTube Data API fetch ──
var FETCH_LOG = [];
var FETCH_MODE = { search: 'ok', channel: 'ok' };
function mockResponse(status, body) {
  return {
    ok: status >= 200 && status < 300,
    status: status,
    json: function () { return Promise.resolve(JSON.parse(body)); },
    text: function () { return Promise.resolve(String(body)); }
  };
}
function mockFetch(url) {
  var u = String(url);
  FETCH_LOG.push(u);
  if (u.indexOf('/youtube/v3/search?') >= 0) {
    if (FETCH_MODE.search === 'quota') return Promise.resolve(mockResponse(403, JSON.stringify({ error: { errors: [{ reason: 'quotaExceeded' }] } })));
    if (FETCH_MODE.search === 'empty') return Promise.resolve(mockResponse(200, JSON.stringify({ items: [] })));
    return Promise.resolve(mockResponse(200, JSON.stringify({ items: [{ id: { videoId: 'VID00000001' } }, { id: { videoId: 'VID00000002' } }] })));
  }
  if (u.indexOf('/youtube/v3/videos?') >= 0) {
    var m = u.match(/[?&]id=([^&]+)/);
    var ids = decodeURIComponent(m ? m[1] : '').split(',').filter(Boolean);
    var items = ids.map(function (id) {
      var isShort = id === 'VID00000002';
      var views = isShort ? '10000' : (id === 'VID00000003' ? '90000' : '500000');
      return {
        id: id,
        snippet: {
          title: '영상 ' + id, channelId: 'CHANNEL_PLACEHOLDER', channelTitle: '테스트채널',
          publishedAt: isShort ? '2026-12-31T06:00:00Z' : '2026-12-29T12:00:00Z',
          thumbnails: { high: { url: 'https://i.ytimg.com/vi/' + id + '/hqdefault.jpg' } }
        },
        statistics: { viewCount: views, likeCount: '1000', commentCount: '50' },
        contentDetails: { duration: isShort ? 'PT45S' : 'PT4M13S' }
      };
    });
    return Promise.resolve(mockResponse(200, JSON.stringify({ items: items })));
  }
  if (u.indexOf('/youtube/v3/channels?') >= 0) {
    if (FETCH_MODE.channel === 'empty') return Promise.resolve(mockResponse(200, JSON.stringify({ items: [] })));
    return Promise.resolve(mockResponse(200, JSON.stringify({ items: [{
      id: 'CHANNEL_PLACEHOLDER',
      snippet: { title: '테스트채널', customUrl: '@testchan', publishedAt: '2021-03-05T00:00:00Z', thumbnails: { medium: { url: 'https://yt3.googleusercontent.com/x' } } },
      statistics: { hiddenSubscriberCount: false, subscriberCount: '25000', viewCount: '1000000', videoCount: '100' },
      contentDetails: { relatedPlaylists: { uploads: 'UU1234567890123456789012' } }
    }] })));
  }
  if (u.indexOf('/youtube/v3/playlistItems?') >= 0) {
    return Promise.resolve(mockResponse(200, JSON.stringify({ items: [
      { contentDetails: { videoId: 'VID00000001' } },
      { contentDetails: { videoId: 'VID00000002' } },
      { contentDetails: { videoId: 'VID00000003' } }
    ] })));
  }
  return Promise.resolve(mockResponse(404, '{}'));
}

var ENV = { DB: new FakeDB(), YOUTUBE_API_KEY: 'TESTKEY123' };
var CTX = { request: { url: 'https://trend.1yeol.com/api/search', headers: { get: function (k) { return k === 'CF-Connecting-IP' ? '1.2.3.4' : ''; } } } };
function searchUrl(q, extra) { return new URL('https://trend.1yeol.com/api/search?q=' + encodeURIComponent(q) + (extra || '')); }
function withKey(url, key, val) { return url + (url.indexOf('?') >= 0 ? '&' : '?') + key + '=' + val; }
"""


def main():
    fn_src = (ROOT / "functions" / "api" / "[[path]].js").read_text(encoding="utf-8")
    ctx = quickjs.Context()
    ctx.eval(HARNESS.replace("CHANNEL_PLACEHOLDER", CH1))
    ctx.eval("var fetch = mockFetch;")
    ctx.eval(
        "(function(){\n"
        + fn_src.replace("export ", "")
        + "\nglobalThis.TR = {handleSearch, handleChannel, handleConfig, buildSearchCacheKey, clientKeyFor};\n})();"
    )

    def pump():
        for _ in range(500):
            if ctx.eval("__RES !== null || __ERR !== null"):
                break
            progressed = ctx.execute_pending_job()
            if not progressed:
                break

    def call(expr):
        ctx.eval(f"var __RES = null, __ERR = null; ({expr}).then(function(r){{ __RES = r; }}, function(e){{ __ERR = String((e && e.stack) || e); }});")
        pump()
        err = ctx.eval("__ERR")
        if err is not None:
            raise AssertionError(f"JS error: {err}")
        out = ctx.eval("JSON.stringify({status: __RES.status, body: JSON.parse(__RES._body)})")
        return json.loads(out)

    def eval_async(expr):
        ctx.eval(f"var __VAL = null, __VERR = null; Promise.resolve({expr}).then(function(v){{ __VAL = v; }}, function(e){{ __VERR = String((e && e.stack) || e); }});")
        for _ in range(200):
            if ctx.eval("__VAL !== null || __VERR !== null"):
                break
            if not ctx.execute_pending_job():
                break
        err = ctx.eval("__VERR")
        if err is not None:
            raise AssertionError(f"JS async error: {err}")
        return ctx.eval("__VAL")

    # ── 1) 첫 검색: 캐시 없음 → API 3회 호출(102 units), 지표 계산 ──
    r1 = call(f"TR.handleSearch(CTX, ENV, searchUrl('연말정산'), {NOW})")
    check("검색1 status", r1["status"], 200)
    b1 = r1["body"]
    check("검색1 ok", b1.get("ok"), True)
    check("검색1 cached", b1.get("cached"), False)
    check("검색1 stale", b1.get("stale"), False)
    check("검색1 결과 수", b1.get("count"), 2)
    check("검색1 ttl 8시간", b1.get("ttlSec"), 28800)
    check("검색1 quota used 1", b1.get("quota", {}).get("searchUsedToday"), 1)
    check("검색1 quota limit 60", b1.get("quota", {}).get("searchDailyLimit"), 60)
    check("검색1 기본 기간 365일 publishedAfter 포함", "publishedAfter=" in ctx.eval("FETCH_LOG[0]"), True)
    check("검색1 search URL order=viewCount", "order=viewCount" in ctx.eval("FETCH_LOG[0]"), True)
    check("검색1 search URL regionCode=KR", "regionCode=KR" in ctx.eval("FETCH_LOG[0]"), True)
    check("검색1 search URL relevanceLanguage=ko", "relevanceLanguage=ko" in ctx.eval("FETCH_LOG[0]"), True)
    check("검색1 API 호출 3회(search+videos+channels)", ctx.eval("FETCH_LOG.length"), 3)
    v1, v2 = b1["results"][0], b1["results"][1]
    check("검색1 r1 id", v1["id"], "VID00000001")
    check("검색1 r1 성과도", v1["performance"], 20)
    check("검색1 r1 성과도 등급", v1["performanceTier"], "GREAT")
    check("검색1 r1 기여도", v1["contribution"], 50)
    check("검색1 r1 기여도 등급", v1["contributionTier"], "GREAT")
    check("검색1 r1 시간당 조회수", v1["viewsPerHour"], 6944)
    check("검색1 r1 구독 전환 효율", v1["subscriberConversion"], 0.025)
    check("검색1 r2 쇼츠", v2["isShorts"], True)
    check("검색1 r2 성과도 0.4 → BAD", (v2["performance"], v2["performanceTier"]), (0.4, "BAD"))
    check("검색1 r2 기여도 1 → NORMAL", (v2["contribution"], v2["contributionTier"]), (1, "NORMAL"))
    check("검색1 r2 쇼츠 URL", v2["url"], "https://www.youtube.com/shorts/VID00000002")
    check("검색1 캐시 저장", ctx.eval("Object.keys(ENV.DB.cache).length"), 1)
    check("검색1 캐시 키", ctx.eval("Object.keys(ENV.DB.cache)[0]"), "search:v1:KR:365:30:%EC%97%B0%EB%A7%90%EC%A0%95%EC%82%B0")
    check("검색1 사용량 기록", ctx.eval("ENV.DB.apiUsage['2027-01-01|youtube_search']"), 1)

    # ── 2) 같은 검색 재호출 → 캐시 hit, API 0회, 0 units ──
    r2 = call(f"TR.handleSearch(CTX, ENV, searchUrl('연말정산'), {NOW + 60000})")
    check("검색2 status", r2["status"], 200)
    check("검색2 cached true", r2["body"].get("cached"), True)
    check("검색2 API 추가 호출 0", ctx.eval("FETCH_LOG.length"), 3)
    check("검색2 결과 동일", r2["body"].get("count"), 2)
    check("검색2 사용량 그대로 1", r2["body"].get("quota", {}).get("searchUsedToday"), 1)

    # 공백·대소문자 정규화 캐시 키
    r2b = call(f"TR.handleSearch(CTX, ENV, searchUrl('  연말정산  '), {NOW + 120000})")
    check("검색2b 공백 정규화 캐시 hit", r2b["body"].get("cached"), True)
    check("검색2b API 호출 0", ctx.eval("FETCH_LOG.length"), 3)

    # ── 3) 다른 검색어 → 새 호출 ──
    r3 = call(f"TR.handleSearch(CTX, ENV, searchUrl('경제 다큐'), {NOW + 180000})")
    check("검색3 cached false", r3["body"].get("cached"), False)
    check("검색3 API 호출 누적 6", ctx.eval("FETCH_LOG.length"), 6)
    check("검색3 사용량 2", r3["body"].get("quota", {}).get("searchUsedToday"), 2)

    # ── 4) 기간·국가 파라미터 ──
    r4 = call(f"TR.handleSearch(CTX, ENV, searchUrl('연말정산', '&region=US&period=7'), {NOW + 240000})")
    last_search_url = ctx.eval("FETCH_LOG[6]")
    check_true("검색4 region=US", "regionCode=US" in last_search_url and "relevanceLanguage=en" in last_search_url, last_search_url[:200])
    check_true("검색4 period=7 publishedAfter", "publishedAfter=2026-12-25T12%3A04%3A00.000Z" in last_search_url, last_search_url[:220])
    check("검색4 cached false", r4["body"].get("cached"), False)
    # period=0(전체) → publishedAfter 없음
    call(f"TR.handleSearch(CTX, ENV, searchUrl('연말정산', '&region=JP&period=0'), {NOW + 300000})")
    last_search_url = ctx.eval("FETCH_LOG[FETCH_LOG.length - 3]")
    check_true("검색4b period=0 전체 → publishedAfter 없음", "publishedAfter=" not in last_search_url, last_search_url[:200])
    check_true("검색4b JP relevanceLanguage=ja", "relevanceLanguage=ja" in last_search_url and "regionCode=JP" in last_search_url, last_search_url[:200])

    # ── 5) 빈 검색어 → 400 ──
    r5 = call(f"TR.handleSearch(CTX, ENV, new URL('https://trend.1yeol.com/api/search?q=%20%20'), {NOW})")
    check("빈 검색어 status 400", r5["status"], 400)
    check("빈 검색어 error", r5["body"].get("error"), "empty_query")

    # ── 6) 하루 검색 상한(60) → 새 검색 차단, 만료 캐시가 있으면 stale 폴백 ──
    ctx.eval("ENV.DB.apiUsage['2027-01-01|youtube_search'] = 60;")
    before_fetch = ctx.eval("FETCH_LOG.length")
    r6 = call(f"TR.handleSearch(CTX, ENV, searchUrl('사건사고'), {NOW + 400000})")
    check("상한 초과 status 429", r6["status"], 429)
    check("상한 초과 error", r6["body"].get("error"), "quota_budget")
    check("상한 초과 API 호출 0", ctx.eval("FETCH_LOG.length"), before_fetch)
    # stale 캐시 삽입 후 재요청 → 200 + stale true
    stale_key = ctx.eval(f"TR.buildSearchCacheKey({{q:'사건사고', region:'KR', period:365, max:30}})")
    payload = json.dumps({"ok": True, "query": {"q": "사건사고"}, "count": 1, "results": [{"id": "STALEvid001"}], "generatedAt": "2026-12-31T00:00:00.000Z"}, ensure_ascii=False)
    ctx.eval(f"ENV.DB.cache[{json.dumps(stale_key)}] = {{payload: {json.dumps(payload)}, created_at: {NOW - 10 * 3600 * 1000}, expires_at: {NOW - 1000}}};")
    r6b = call(f"TR.handleSearch(CTX, ENV, searchUrl('사건사고'), {NOW + 410000})")
    check("상한 초과+stale status 200", r6b["status"], 200)
    check("상한 초과+stale stale true", r6b["body"].get("stale"), True)
    check("상한 초과+stale 결과 유지", r6b["body"].get("count"), 1)
    check_true("상한 초과+stale notice", bool(r6b["body"].get("notice")), str(r6b["body"].get("notice")))
    ctx.eval("ENV.DB.apiUsage['2027-01-01|youtube_search'] = 2;")

    # ── 7) IP 속도 제한(1시간 30회) ──
    ckey = eval_async("TR.clientKeyFor(CTX, 'tr-search:')")
    check_true("clientKey prefix", isinstance(ckey, str) and ckey.startswith("tr-search:"), str(ckey))
    ctx.eval(f"ENV.DB.rate = []; for (var i = 0; i < 30; i++) ENV.DB.rate.push({{client_key: {json.dumps(ckey)}, created_at: {NOW - 5000}}});")
    r7 = call(f"TR.handleSearch(CTX, ENV, searchUrl('요리 레시피'), {NOW + 500000})")
    check("속도 제한 status 429", r7["status"], 429)
    check("속도 제한 error", r7["body"].get("error"), "rate_limited")
    ctx.eval("ENV.DB.rate = [];")

    # ── 8) YouTube 403 quotaExceeded → 502 youtube_quota ──
    ctx.eval("FETCH_MODE.search = 'quota';")
    used_before = ctx.eval("ENV.DB.apiUsage['2027-01-01|youtube_search']")
    r8 = call(f"TR.handleSearch(CTX, ENV, searchUrl('밀봉된 기록'), {NOW + 600000})")
    check("YouTube 쿼터 오류 status 502", r8["status"], 502)
    check("YouTube 쿼터 오류 error", r8["body"].get("error"), "youtube_quota")
    check("YouTube 쿼터 오류 사용량 미증가", ctx.eval("ENV.DB.apiUsage['2027-01-01|youtube_search']"), used_before)
    ctx.eval("FETCH_MODE.search = 'ok';")

    # ── 9) 검색 결과 0건은 정상 응답 ──
    ctx.eval("FETCH_MODE.search = 'empty';")
    r9 = call(f"TR.handleSearch(CTX, ENV, searchUrl('없는검색어zzz'), {NOW + 700000})")
    check("결과 0건 status 200", r9["status"], 200)
    check("결과 0건 count 0", r9["body"].get("count"), 0)
    check("결과 0건 cached false", r9["body"].get("cached"), False)
    ctx.eval("FETCH_MODE.search = 'ok';")

    # ── 10) 채널 분석 ──
    before_fetch = ctx.eval("FETCH_LOG.length")
    c1 = call(f"TR.handleChannel(CTX, ENV, new URL('https://trend.1yeol.com/api/channel?id={CH1}'), {NOW})")
    check("채널1 status 200", c1["status"], 200)
    cb1 = c1["body"]
    check("채널1 ok", cb1.get("ok"), True)
    check("채널1 cached false", cb1.get("cached"), False)
    check("채널1 API 3회(channels+playlistItems+videos)", ctx.eval("FETCH_LOG.length") - before_fetch, 3)
    check("채널1 프로필 구독자", cb1["channel"]["subscribers"], 25000)
    check("채널1 프로필 평균 조회수", cb1["channel"]["avgViews"], 10000)
    check("채널1 프로필 구독 전환 효율", cb1["channel"]["subscriberConversion"], 0.025)
    check("채널1 영상 3개", len(cb1["videos"]), 3)
    check("채널1 조회수 내림차순", [v["id"] for v in cb1["videos"]], ["VID00000001", "VID00000003", "VID00000002"])
    check("채널1 scope 문구", cb1["scope"], "최근 업로드 50개 중 조회수 상위 12개")
    check("채널1 quota 1", cb1.get("quota", {}).get("channelUsedToday"), 1)
    check("채널1 사용량 기록", ctx.eval("ENV.DB.apiUsage['2027-01-01|channel_lookup']"), 1)

    before_fetch = ctx.eval("FETCH_LOG.length")
    c2 = call(f"TR.handleChannel(CTX, ENV, new URL('https://trend.1yeol.com/api/channel?id={CH1}'), {NOW + 60000})")
    check("채널2 cached true", c2["body"].get("cached"), True)
    check("채널2 API 추가 호출 0", ctx.eval("FETCH_LOG.length") - before_fetch, 0)
    check("채널2 결과 유지", len(c2["body"].get("videos", [])), 3)

    c3 = call(f"TR.handleChannel(CTX, ENV, new URL('https://trend.1yeol.com/api/channel?id=bad'), {NOW})")
    check("채널 잘못된 id 400", c3["status"], 400)
    check("채널 잘못된 id error", c3["body"].get("error"), "invalid_channel")

    ctx.eval("FETCH_MODE.channel = 'empty';")
    c4 = call(f"TR.handleChannel(CTX, ENV, new URL('https://trend.1yeol.com/api/channel?id={CH_OTHER}'), {NOW})")
    check("채널 없음 404", c4["status"], 404)
    check("채널 없음 error", c4["body"].get("error"), "not_found")
    ctx.eval("FETCH_MODE.channel = 'ok';")

    ctx.eval("ENV.DB.apiUsage['2027-01-01|channel_lookup'] = 150;")
    c5 = call(f"TR.handleChannel(CTX, ENV, new URL('https://trend.1yeol.com/api/channel?id={CH_OTHER}'), {NOW})")
    check("채널 상한 초과 429", c5["status"], 429)
    check("채널 상한 초과 error", c5["body"].get("error"), "quota_budget")

    # ── 11) /api/config 확장 필드 ──
    cfg_raw = ctx.eval("(function(){ var r = TR.handleConfig(); return r._body; })()")
    cfg = json.loads(cfg_raw)
    check("config searchTtlSec", cfg["limits"]["searchTtlSec"], 28800)
    check("config searchDailyCallLimit", cfg["limits"]["searchDailyCallLimit"], 60)
    check("config channelDailyCallLimit", cfg["limits"]["channelDailyCallLimit"], 150)
    check("config tiers performance GREAT", cfg["tiers"]["performance"]["GREAT"], 10)
    check("config tiers contribution GOOD", cfg["tiers"]["contribution"]["GOOD"], 3)
    check("config 슬롯 유지", cfg["adsense"]["slots"], {"top": "4470167278", "mid": "6665406578", "bottom": "1460860558"})
    check("config 비밀값 없음", ("TESTKEY123" in cfg_raw) or ("YOUTUBE_API_KEY" in cfg_raw), False)

    print(f"\ntest_search_handler_js: {passes} PASS, {len(fails)} FAIL")
    if fails:
        sys.exit(1)


if __name__ == "__main__":
    main()

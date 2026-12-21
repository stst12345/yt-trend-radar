// 📺 유튜브 떡상 레이더 (trend.1yeol.com) — Cloudflare Pages Functions API (D1)
// 라우트: /api/*  (functions/api/[[path]].js)
//  · GET  /api/health          — D1 연결 확인
//  · GET  /api/config          — 사이트·애드센스 슬롯·한도 설정 (비밀값 없음)
//  · GET  /api/radar           — 한국 유튜브 떡상·쇼츠 레이더 (D1 1시간 캐시)
//        YouTube Data API v3 사용 가능 시 우선 사용, 403(미활성)이면 공개 유튜브 웹 데이터로 폴백
//        + 네이버 뉴스 검색 API (이슈 뉴스, 1시간 캐시)
//  · POST /api/vote            — 영상별 투표 (🔥 up / 👀 mid / 💤 down, IP 해시당 1표)
//  · GET  /api/comments        — 영상별 한줄 댓글 목록
//  · POST /api/comments        — 한줄 댓글 등록 (닉네임·본문·4자리 비번 해시)
//  · POST /api/comments/delete — 한줄 댓글 삭제 (4자리 비번 검증)
// 저장 원칙: IP 원문 대신 'tr-radar:' + SHA-256 16자 해시만 단기 보관.
// 비밀 키(YOUTUBE_API_KEY·NAVER_CLIENT_ID·NAVER_CLIENT_SECRET)는 Cloudflare Pages Secrets(env)로만 두며
// 응답·로그·정적 파일에 넣지 않는다.

export const SITE_URL = 'https://trend.1yeol.com';
export const ADSENSE_CLIENT = 'ca-pub-3132562341790872';
export const ADSENSE_ENABLED = true;
export const ADSENSE_SLOTS = { top: '4470167278', mid: '6665406578', bottom: '1460860558' };

export const CACHE_TTL_SEC = 3600;
export const CHANNEL_TTL_SEC = 86400;
export const CHANNEL_CACHE_KEEP_MS = 7 * 24 * 3600 * 1000;
export const RATE_WINDOW_SEC = 3600;
export const VOTE_RATE_MAX = 30;
export const COMMENT_RATE_MAX = 5;
export const MAX_COMMENT_LEN = 120;
export const MAX_NICKNAME_LEN = 12;
export const SMALL_CHANNEL_MAX = 100000;
export const RISING_INDEX = 2.0;
export const MAX_AGE_DAYS = 30;
export const MAX_VIDEOS = 120;
export const MAX_CHANNEL_LOOKUPS = 12;
export const MAX_SHORTS_RESOLVE = 6;
export const NEW_WINDOW_DAYS = 10;

export const GRADE_MIN = { MEGA: 5.0, HOT: 2.0, WARM: 1.0 };
export const GRADE_LABEL = { MEGA: '대박 떡상', HOT: '떡상', WARM: '인기', CALM: '안정' };

// 유튜브 검색 필터 파라미터 (InnerTube 공개 웹 클라이언트)
export const SEARCH_PARAMS_WEEK = 'EgQIAxABGAM';
export const SEARCH_PARAMS_SHORTS = 'EgIYAQ%3D%3D';
export const SEARCH_PARAMS_CHANNEL = 'EgIQAg%3D%3D';
export const SEARCH_QUERIES = [
  { q: '', cat: '전체' },
  { q: '먹방', cat: '먹방' },
  { q: '게임', cat: '게임' },
  { q: '예능', cat: '예능' },
  { q: '브이로그', cat: '브이로그' },
];
export const SHORTS_QUERY = { q: '쇼츠', cat: '쇼츠' };
export const INNERTUBE_CTX = { client: { clientName: 'WEB', clientVersion: '2.20241219.01.00', hl: 'ko', gl: 'KR' } };
export const YT_HEADERS = {
  'Content-Type': 'application/json',
  'Accept': 'application/json',
  'Accept-Language': 'ko-KR,ko;q=0.9',
  'Origin': 'https://www.youtube.com',
  'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36',
};
export const NAEWS_QUERY = '유튜브 급상승';
export const NEWS_DISPLAY = 8;

const STOPWORDS = new Set([
  'ㅋㅋ', 'ㅋㅋㅋ', 'ㅋㅋㅋㅋ', 'ㅎㅎ', 'ㅎㅎㅎ', '진짜', '정말', '이거', '그거', '저거', '이게', '그게', '저게', '근데', '그리고', '그냥', '왜', '뭐', '어떻게',
  '공식', '영상', '유튜브', '쇼츠', 'shorts', 'video', 'official', 'mv', 'full', 'live', 'ft', 'feat', 'the', 'and', 'with', 'for', 'vs', 'ep',
]);

const JSON_HEADERS = {
  'Content-Type': 'application/json; charset=utf-8',
  'Cache-Control': 'no-store',
  'X-Content-Type-Options': 'nosniff',
  'Referrer-Policy': 'strict-origin-when-cross-origin',
};

export function json(data, status = 200) {
  return new Response(JSON.stringify(data), { status, headers: JSON_HEADERS });
}

export function kstDayKey(ms) {
  return new Date(ms + 9 * 3600 * 1000).toISOString().slice(0, 10);
}

export function iso(ms) {
  return new Date(ms).toISOString();
}

// ───────────────────────── 순수 함수 (파싱·계산) ─────────────────────────

export function textOf(o) {
  if (o == null) return '';
  if (typeof o === 'string') return o;
  if (o.simpleText != null) return String(o.simpleText);
  if (Array.isArray(o.runs)) return o.runs.map((r) => (r && r.text) || '').join('');
  if (o.content != null) return String(o.content);
  if (o.accessibility && o.accessibility.accessibilityData && o.accessibility.accessibilityData.label) {
    return String(o.accessibility.accessibilityData.label);
  }
  return '';
}

// "조회수 130,021회" · "조회수 4.7천회" · "구독자 1170만명" · "조회수 1.1억회" → 정수
export function parseCountText(raw) {
  const s = String(raw == null ? '' : raw).replace(/,/g, '');
  const m = s.match(/([0-9]+(?:\.[0-9]+)?)\s*(억|만|천)?/);
  if (!m) return 0;
  const n = Number(m[1]);
  const unit = m[2] || '';
  const mult = unit === '억' ? 100000000 : unit === '만' ? 10000 : unit === '천' ? 1000 : 1;
  if (!Number.isFinite(n)) return 0;
  return Math.round(n * mult);
}

// "6일 전" → 6 · "21시간 전" → 0.88 · "2주 전" → 14 · "3개월 전" → 90 · "1년 전" → 365
export function parseAgeDays(raw) {
  const s = String(raw == null ? '' : raw);
  if (/방금|지금/.test(s)) return 0;
  if (/어제/.test(s)) return 1;
  const m = s.match(/([0-9]+(?:\.[0-9]+)?)\s*(초|분|시간|일|주|개월|달|년)/);
  if (!m) return null;
  const n = Number(m[1]);
  const u = m[2];
  if (!Number.isFinite(n)) return null;
  if (u === '초' || u === '분') return 0;
  if (u === '시간') return Math.round((n / 24) * 100) / 100;
  if (u === '일') return n;
  if (u === '주') return n * 7;
  if (u === '개월' || u === '달') return n * 30;
  if (u === '년') return n * 365;
  return null;
}

// "4:12" → 252초 · "1:02:10" → 3730초
export function parseLengthSec(raw) {
  const s = String(raw == null ? '' : raw).trim();
  if (!s || !/^[0-9:]+$/.test(s)) return 0;
  const parts = s.split(':').map((p) => Number(p));
  if (parts.some((n) => !Number.isFinite(n))) return 0;
  let sec = 0;
  for (const p of parts) sec = sec * 60 + p;
  return sec;
}

export function computeIndex(views, subs) {
  const v = Number(views) || 0;
  const s = Number(subs) || 0;
  if (!(v > 0) || !(s > 0)) return null;
  return Math.round((v / s) * 100) / 100;
}

export function gradeFor(index) {
  if (index == null) return null;
  const i = Number(index) || 0;
  if (i >= GRADE_MIN.MEGA) return 'MEGA';
  if (i >= GRADE_MIN.HOT) return 'HOT';
  if (i >= GRADE_MIN.WARM) return 'WARM';
  return 'CALM';
}

// 제목에서 해시태그·핵심 키워드 추출 (최대 6개)
export function extractKeywords(title) {
  const raw = String(title == null ? '' : title);
  const out = [];
  const seen = new Set();
  const push = (w) => {
    const k = String(w || '').trim();
    if (!k || k.length < 1) return;
    const key = k.toLowerCase();
    if (seen.has(key) || out.length >= 6) return;
    seen.add(key);
    out.push(k);
  };
  const tagRe = /#([^\s#]{1,24})/g;
  let m;
  while ((m = tagRe.exec(raw)) !== null && out.length < 3) {
    const w = m[1].replace(/[^\w가-힣ㄱ-ㅎㅏ-ㅣ]/g, '');
    if (w.length >= 2 && !/^[0-9]+$/.test(w)) push(w);
  }
  const cleaned = raw.replace(/#[^\s#]+/g, ' ').replace(/[[\](){}<>〈〉《》「」『』"'`~!@#$%^&*_=+|\\/:;,.?\-–—·•…]/g, ' ');
  const tokens = cleaned.split(/\s+/).map((t) => t.replace(/[^\w가-힣ㄱ-ㅎㅏ-ㅣ]/g, '')).filter((t) => t.length >= 2);
  for (const t of tokens) {
    if (out.length >= 6) break;
    if (/^[0-9]+$/.test(t)) continue;
    if (STOPWORDS.has(t.toLowerCase())) continue;
    push(t);
  }
  return out;
}

export function isBlockedText(text) {
  const s = String(text == null ? '' : text);
  if (/(https?:\/\/|www\.|\.com|\.net|\.kr|\.io|\.xyz|t\.me|bit\.ly)/i.test(s)) return true;
  const bad = ['시발', '씨발', 'ㅅㅂ', '병신', 'ㅂㅅ', '개새끼', '좆', 'fuck', 'shit'];
  const low = s.toLowerCase();
  return bad.some((w) => low.includes(w));
}

export function normalizeNickname(raw) {
  const s = String(raw == null ? '' : raw).replace(/[\u0000-\u001f\u007f]/g, ' ').replace(/\s+/g, ' ').trim();
  if (!s) return '익명';
  if (s.length > MAX_NICKNAME_LEN) return s.slice(0, MAX_NICKNAME_LEN);
  return s;
}

export function normalizeCommentBody(raw) {
  const s = String(raw == null ? '' : raw)
    .replace(/[\u0000-\u0008\u000b\u000c\u000e-\u001f\u007f]/g, ' ')
    .replace(/[ \t]+/g, ' ')
    .replace(/\s*\n\s*/g, ' ')
    .trim();
  if (s.length > MAX_COMMENT_LEN) return s.slice(0, MAX_COMMENT_LEN);
  return s;
}

export function isValidVideoId(v) {
  return typeof v === 'string' && /^[A-Za-z0-9_-]{11}$/.test(v);
}

// ── 유튜브 응답 파서 ──

export function parseVideoRenderer(v) {
  if (!v || typeof v !== 'object' || !v.videoId) return null;
  const id = String(v.videoId);
  if (!/^[A-Za-z0-9_-]{11}$/.test(id)) return null;
  const byline = (v.longBylineText && v.longBylineText.runs) || (v.ownerText && v.ownerText.runs) || [];
  const first = byline[0] || {};
  const nav = (first.navigationEndpoint && first.navigationEndpoint.browseEndpoint) || {};
  let handle = nav.canonicalBaseUrl || '';
  try {
    handle = handle ? decodeURIComponent(handle).replace(/^\//, '') : '';
  } catch (e) {
    handle = '';
  }
  const title = textOf(v.title);
  const views = parseCountText(textOf(v.viewCountText));
  const publishedText = textOf(v.publishedTimeText);
  const lengthText = textOf(v.lengthText);
  const lengthSec = parseLengthSec(lengthText);
  const thumbs = (v.thumbnail && v.thumbnail.thumbnails) || [];
  let thumbnail = '';
  for (const t of thumbs) {
    if (t && t.url && (!thumbnail || (t.width || 0) >= 320)) thumbnail = t.url;
  }
  return {
    id,
    title,
    channelId: nav.browseId || '',
    channelTitle: first.text || '',
    handle,
    views,
    publishedText,
    publishedDays: parseAgeDays(publishedText),
    lengthText,
    lengthSec,
    isShorts: lengthSec > 0 && lengthSec <= 60,
    thumbnail: thumbnail || `https://i.ytimg.com/vi/${id}/hqdefault.jpg`,
    url: `https://www.youtube.com/watch?v=${id}`,
    source: 'search',
  };
}

export function parseShortsLockup(sv) {
  if (!sv || typeof sv !== 'object') return null;
  let id = '';
  if (typeof sv.entityId === 'string' && sv.entityId.startsWith('shorts-shelf-item-')) {
    id = sv.entityId.slice('shorts-shelf-item-'.length);
  }
  if (!id) {
    const ep = sv.onTap && sv.onTap.innertubeCommand && sv.onTap.innertubeCommand.reelWatchEndpoint;
    if (ep && ep.videoId) id = String(ep.videoId);
  }
  if (!/^[A-Za-z0-9_-]{11}$/.test(id)) return null;
  const meta = sv.overlayMetadata || {};
  const title = (meta.primaryText && meta.primaryText.content) || '';
  const parts = ((meta.secondRow && meta.secondRow.metadataParts) || []).map((p) => (p && p.text && p.text.content) || '').filter(Boolean);
  const segs = parts.join(' · ').split('·').map((s) => s.trim()).filter(Boolean);
  const viewsPart = segs.find((s) => s.includes('조회수')) || '';
  const agePart = segs.find((s) => !s.includes('조회수') && /전|어제|방금/.test(s)) || '';
  const views = parseCountText(viewsPart);
  const publishedText = agePart;
  let thumbnail = '';
  const tv = sv.thumbnailViewModel;
  let sources = [];
  if (tv) {
    if (tv.image && tv.image.sources) sources = tv.image.sources;
    else if (tv.thumbnailViewModel && tv.thumbnailViewModel.image && tv.thumbnailViewModel.image.sources) sources = tv.thumbnailViewModel.image.sources;
  }
  if (sources.length) thumbnail = sources[sources.length - 1].url || sources[0].url || '';
  return {
    id,
    title,
    channelId: '',
    channelTitle: '',
    handle: '',
    views,
    publishedText,
    publishedDays: parseAgeDays(publishedText),
    lengthText: '',
    lengthSec: 0,
    isShorts: true,
    thumbnail: thumbnail || `https://i.ytimg.com/vi/${id}/hqdefault.jpg`,
    url: `https://www.youtube.com/shorts/${id}`,
    source: 'shorts',
  };
}

export function parseChannelRenderer(c) {
  if (!c || typeof c !== 'object' || !c.channelId) return null;
  const subs = parseCountText(textOf(c.videoCountText));
  let handle = textOf(c.subscriberCountText);
  if (handle && !handle.startsWith('@')) handle = '@' + handle;
  return {
    channelId: String(c.channelId),
    title: textOf(c.title),
    handle,
    subscribers: subs,
  };
}

// 재귀 탐색: 응답 JSON 안에서 'videoRenderer' / 'shortsLockupViewModel' / 'channelRenderer' 객체를 모두 찾는다
export function collectByKey(node, key, out = [], depth = 0) {
  if (!node || depth > 14) return out;
  if (Array.isArray(node)) {
    for (const v of node) collectByKey(v, key, out, depth + 1);
    return out;
  }
  if (typeof node === 'object') {
    if (Object.prototype.hasOwnProperty.call(node, key)) out.push(node[key]);
    for (const k of Object.keys(node)) {
      const v = node[k];
      if (v && typeof v === 'object') collectByKey(v, key, out, depth + 1);
    }
  }
  return out;
}

export function extractVideosFromSearch(data) {
  const out = [];
  for (const vr of collectByKey(data, 'videoRenderer')) {
    const p = parseVideoRenderer(vr);
    if (p && p.title) out.push(p);
  }
  return out;
}

export function extractShortsFromSearch(data) {
  const out = [];
  for (const sv of collectByKey(data, 'shortsLockupViewModel')) {
    const p = parseShortsLockup(sv);
    if (p && p.title) out.push(p);
  }
  return out;
}

export function extractChannelsFromSearch(data) {
  const out = [];
  for (const ch of collectByKey(data, 'channelRenderer')) {
    const p = parseChannelRenderer(ch);
    if (p) out.push(p);
  }
  return out;
}

export function stripHtml(s) {
  return String(s == null ? '' : s)
    .replace(/<[^>]*>/g, '')
    .replace(/&quot;/g, '"')
    .replace(/&#39;/g, "'")
    .replace(/&amp;/g, '&')
    .replace(/&lt;/g, '<')
    .replace(/&gt;/g, '>')
    .replace(/\s+/g, ' ')
    .trim();
}

export function extractHandleFromUrl(u) {
  const s = String(u || '');
  const m = s.match(/youtube\.com\/(@[^/?#]+)/i);
  if (!m) return '';
  try {
    return decodeURIComponent(m[1]);
  } catch (e) {
    return m[1];
  }
}

export function gradeLabel(id) {
  return GRADE_LABEL[id] || '';
}

// 최종 목록 정렬·통계
export function sortVideos(videos) {
  return (Array.isArray(videos) ? videos : [])
    .slice()
    .sort((a, b) => {
      const ai = a.index == null ? -1 : a.index;
      const bi = b.index == null ? -1 : b.index;
      if (bi !== ai) return bi - ai;
      return (Number(b.views) || 0) - (Number(a.views) || 0);
    });
}

export function buildStats(videos) {
  const list = Array.isArray(videos) ? videos : [];
  const stats = { total: list.length, shorts: 0, longform: 0, rising: 0, mega: 0, smallChannel: 0, withIndex: 0 };
  for (const v of list) {
    if (v.isShorts) stats.shorts += 1;
    else stats.longform += 1;
    if (v.index != null) {
      stats.withIndex += 1;
      if (v.index >= RISING_INDEX) stats.rising += 1;
      if (v.index >= GRADE_MIN.MEGA) stats.mega += 1;
      if (v.subscribers > 0 && v.subscribers <= SMALL_CHANNEL_MAX && v.index >= 1.0) stats.smallChannel += 1;
    }
  }
  return stats;
}

// ───────────────────────── 네트워크 ─────────────────────────

async function fetchWithTimeout(url, options = {}, ms = 12000) {
  const ctrl = typeof AbortController !== 'undefined' ? new AbortController() : null;
  const timer = ctrl ? setTimeout(() => ctrl.abort(), ms) : null;
  try {
    const opts = Object.assign({}, options);
    if (ctrl) opts.signal = ctrl.signal;
    return await fetch(url, opts);
  } catch (e) {
    return null;
  } finally {
    if (timer) clearTimeout(timer);
  }
}

async function ytPost(fetchFn, path, body, ms) {
  const res = await fetchWithTimeout(`https://www.youtube.com/youtubei/v1/${path}?prettyPrint=false`, {
    method: 'POST',
    headers: YT_HEADERS,
    body: JSON.stringify(body),
  }, ms || 12000);
  if (!res || !res.ok) return null;
  try {
    return await res.json();
  } catch (e) {
    return null;
  }
}

export async function searchVideos(fetchFn, query, params, cat, isShortsQuery) {
  const data = await ytPost(fetchFn, 'search', { context: INNERTUBE_CTX, query, params });
  if (!data) return [];
  const items = isShortsQuery ? extractShortsFromSearch(data) : extractVideosFromSearch(data);
  for (const it of items) it.category = cat;
  return items;
}

export async function channelLookup(fetchFn, query, expectedChannelId) {
  if (!query) return null;
  const data = await ytPost(fetchFn, 'search', { context: INNERTUBE_CTX, query, params: SEARCH_PARAMS_CHANNEL }, 10000);
  if (!data) return null;
  const list = extractChannelsFromSearch(data);
  if (expectedChannelId) {
    for (const c of list) {
      if (c.channelId === expectedChannelId) return c;
    }
    return null;
  }
  for (const c of list) {
    if (c.subscribers > 0) return c;
  }
  return null;
}

export async function shortsChannelViaOembed(fetchFn, videoId) {
  const url = `https://www.youtube.com/oembed?url=${encodeURIComponent('https://www.youtube.com/shorts/' + videoId)}&format=json`;
  const res = await fetchWithTimeout(url, { headers: { 'Accept': 'application/json', 'User-Agent': YT_HEADERS['User-Agent'] } }, 8000);
  if (!res || !res.ok) return null;
  try {
    const j = await res.json();
    return { authorName: j.author_name || '', handle: extractHandleFromUrl(j.author_url || '') };
  } catch (e) {
    return null;
  }
}

export async function fetchNaverNews(fetchFn, env) {
  if (!env || !env.NAVER_CLIENT_ID || !env.NAVER_CLIENT_SECRET) return [];
  const url = `https://openapi.naver.com/v1/search/news.json?query=${encodeURIComponent(NAEWS_QUERY)}&display=${NEWS_DISPLAY}&sort=date`;
  const res = await fetchWithTimeout(url, {
    headers: {
      'X-Naver-Client-Id': env.NAVER_CLIENT_ID,
      'X-Naver-Client-Secret': env.NAVER_CLIENT_SECRET,
    },
  }, 8000);
  if (!res || !res.ok) return [];
  try {
    const data = await res.json();
    const items = Array.isArray(data && data.items) ? data.items : [];
    return items.map((it) => ({
      title: stripHtml(it.title),
      link: it.originallink || it.link || '',
      description: stripHtml(it.description).slice(0, 160),
      pubDate: it.pubDate || '',
    })).filter((n) => n.title && n.link);
  } catch (e) {
    return [];
  }
}

async function mapPool(items, limit, fn) {
  const list = Array.isArray(items) ? items : [];
  const results = new Array(list.length);
  let idx = 0;
  const workers = new Array(Math.min(limit, list.length)).fill(0).map(async () => {
    while (idx < list.length) {
      const i = idx++;
      try {
        results[i] = await fn(list[i], i);
      } catch (e) {
        results[i] = null;
      }
    }
  });
  await Promise.all(workers);
  return results;
}

// ───────────────────────── YouTube Data API v3 (키 활성 시) ─────────────────────────

function parseIsoDuration(s) {
  const m = String(s || '').match(/^PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$/);
  if (!m) return 0;
  return (Number(m[1]) || 0) * 3600 + (Number(m[2]) || 0) * 60 + (Number(m[3]) || 0);
}

export async function tryYouTubeApi(fetchFn, env) {
  if (!env || !env.YOUTUBE_API_KEY) return { ok: false, reason: 'not_configured', videos: [] };
  const key = encodeURIComponent(env.YOUTUBE_API_KEY);
  const listUrl = `https://www.googleapis.com/youtube/v3/videos?part=snippet,statistics,contentDetails&chart=mostPopular&regionCode=KR&maxResults=30&key=${key}`;
  const res = await fetchWithTimeout(listUrl, {}, 10000);
  if (!res) return { ok: false, reason: 'network_error', videos: [] };
  if (res.status === 403) {
    let body = '';
    try {
      body = await res.text();
    } catch (e) {
      body = '';
    }
    const reason = /PERMISSION_DENIED|accessNotConfigured|forbidden/i.test(body) ? 'permission_denied' : 'forbidden';
    return { ok: false, reason, videos: [] };
  }
  if (!res.ok) return { ok: false, reason: 'http_' + res.status, videos: [] };
  let data = null;
  try {
    data = await res.json();
  } catch (e) {
    return { ok: false, reason: 'bad_json', videos: [] };
  }
  const items = Array.isArray(data && data.items) ? data.items : [];
  if (!items.length) return { ok: false, reason: 'empty', videos: [] };
  const chIds = Array.from(new Set(items.map((it) => it.snippet && it.snippet.channelId).filter(Boolean)));
  const subs = {};
  if (chIds.length) {
    const chUrl = `https://www.googleapis.com/youtube/v3/channels?part=statistics&id=${encodeURIComponent(chIds.join(','))}&key=${key}`;
    const chRes = await fetchWithTimeout(chUrl, {}, 10000);
    if (chRes && chRes.ok) {
      try {
        const chData = await chRes.json();
        for (const c of (chData.items || [])) {
          const n = Number(c.statistics && c.statistics.subscriberCount);
          if (Number.isFinite(n)) subs[c.id] = n;
        }
      } catch (e) {
        /* noop */
      }
    }
  }
  const videos = items.map((it) => {
    const sn = it.snippet || {};
    const st = it.statistics || {};
    const cd = it.contentDetails || {};
    const id = String(it.id || '');
    const views = Number(st.viewCount) || 0;
    const subsN = subs[sn.channelId] || 0;
    const lengthSec = parseIsoDuration(cd.duration);
    const thumbs = (sn.thumbnails && (sn.thumbnails.high || sn.thumbnails.medium || sn.thumbnails.default)) || {};
    return {
      id,
      title: sn.title || '',
      channelId: sn.channelId || '',
      channelTitle: sn.channelTitle || '',
      handle: '',
      subscribers: subsN,
      views,
      index: computeIndex(views, subsN),
      isShorts: lengthSec > 0 && lengthSec <= 60,
      lengthSec,
      lengthText: '',
      publishedText: sn.publishedAt || '',
      publishedDays: null,
      thumbnail: thumbs.url || `https://i.ytimg.com/vi/${id}/hqdefault.jpg`,
      url: lengthSec > 0 && lengthSec <= 60 ? `https://www.youtube.com/shorts/${id}` : `https://www.youtube.com/watch?v=${id}`,
      category: '전체',
      source: 'api',
    };
  }).filter((v) => v.id && v.title);
  return { ok: true, reason: 'ok', videos };
}

// ───────────────────────── 레이더 빌드 ─────────────────────────

async function loadChannelMap(db, nowMs) {
  const map = {};
  try {
    const row = await db.prepare("SELECT payload, expires_at FROM tr_videos_cache WHERE cache_key = 'channels:v1'").first();
    if (row && row.payload) {
      const parsed = JSON.parse(row.payload);
      if (parsed && typeof parsed === 'object') {
        for (const k of Object.keys(parsed)) {
          const c = parsed[k];
          if (c && Number(c.at) && nowMs - Number(c.at) < CHANNEL_CACHE_KEEP_MS) map[k] = c;
        }
      }
    }
  } catch (e) {
    /* noop */
  }
  return map;
}

async function saveChannelMap(db, map, nowMs) {
  try {
    await db
      .prepare("INSERT OR REPLACE INTO tr_videos_cache (cache_key, payload, created_at, expires_at) VALUES ('channels:v1', ?, ?, ?)")
      .bind(JSON.stringify(map), nowMs, nowMs + CHANNEL_CACHE_KEEP_MS)
      .run();
  } catch (e) {
    /* noop */
  }
}

function finalizeVideos(videos, channelMap, nowMs) {
  const out = [];
  const seen = new Set();
  for (const v of videos) {
    if (!v || !v.id || seen.has(v.id)) continue;
    seen.add(v.id);
    if (v.publishedDays != null && v.publishedDays > MAX_AGE_DAYS) continue;
    const ch = channelMap[v.channelId];
    const subscribers = Number(v.subscribers) || (ch && Number(ch.subs)) || 0;
    const index = computeIndex(v.views, subscribers);
    const keywords = extractKeywords(v.title);
    const kwQ = keywords[0] || String(v.title || '').slice(0, 20) || v.id;
    out.push({
      id: v.id,
      title: v.title,
      channelId: v.channelId || '',
      channelTitle: v.channelTitle || (ch && ch.title) || '',
      handle: v.handle || (ch && ch.handle) || '',
      subscribers,
      views: Number(v.views) || 0,
      index,
      grade: gradeFor(index),
      isShorts: Boolean(v.isShorts),
      lengthSec: Number(v.lengthSec) || 0,
      lengthText: v.lengthText || '',
      publishedText: v.publishedText || '',
      publishedDays: v.publishedDays == null ? null : v.publishedDays,
      thumbnail: v.thumbnail || `https://i.ytimg.com/vi/${v.id}/hqdefault.jpg`,
      url: v.url || `https://www.youtube.com/watch?v=${v.id}`,
      category: v.category || '전체',
      keywords,
      kwUrl: `https://kw.1yeol.com/?q=${encodeURIComponent(kwQ)}`,
      source: v.source || 'search',
    });
  }
  const sorted = sortVideos(out).slice(0, MAX_VIDEOS);
  return sorted;
}

export async function buildRadar(fetchFn, env, db, nowMs) {
  const channelMap = await loadChannelMap(db, nowMs);
  const meta = { source: 'youtube_web', youtubeApi: 'not_configured' };
  let videos = [];

  if (env && env.YOUTUBE_API_KEY) {
    try {
      const api = await tryYouTubeApi(fetchFn, env);
      if (api.ok && api.videos.length) {
        videos = api.videos;
        meta.source = 'youtube_api';
        meta.youtubeApi = 'ok';
      } else {
        meta.youtubeApi = api.reason || 'error';
      }
    } catch (e) {
      meta.youtubeApi = 'error';
    }
  }

  if (!videos.length) {
    // 공개 유튜브 웹(InnerTube) 검색 — 이번 주 · 조회수순 · 영상
    const regularLists = await mapPool(SEARCH_QUERIES, 5, async (qq) => {
      const items = await searchVideos(fetchFn, qq.q, SEARCH_PARAMS_WEEK, qq.cat, false);
      return items;
    });
    const shortsList = await searchVideos(fetchFn, SHORTS_QUERY.q, SEARCH_PARAMS_SHORTS, SHORTS_QUERY.cat, true);

    const byId = new Map();
    for (const list of regularLists) {
      for (const it of (list || [])) {
        const prev = byId.get(it.id);
        if (!prev) byId.set(it.id, it);
        else if (prev.category === '전체' && it.category && it.category !== '전체') prev.category = it.category;
      }
    }
    for (const it of shortsList) {
      if (!byId.has(it.id)) byId.set(it.id, it);
    }
    const webVideos = Array.from(byId.values());
    if (!webVideos.length) throw new Error('no_web_videos');

    // 채널 구독자 수 조회 (캐시 없거나 24시간 지난 채널만, 조회수 큰 순서로 제한)
    const need = new Map();
    for (const v of webVideos) {
      if (!v.channelId || v.isShorts) continue;
      const cached = channelMap[v.channelId];
      const fresh = cached && nowMs - Number(cached.at) < CHANNEL_TTL_SEC * 1000 && Number(cached.subs) > 0;
      if (fresh) continue;
      if (!cached) channelMap[v.channelId] = { subs: 0, title: v.channelTitle || '', handle: v.handle || '', at: 0 };
      const cur = need.get(v.channelId);
      if (!cur || v.views > cur.views) need.set(v.channelId, { channelId: v.channelId, views: v.views, handle: v.handle || (cached && cached.handle) || '', title: v.channelTitle || '', query: v.handle || v.channelTitle || '' });
    }
    const candidates = Array.from(need.values()).sort((a, b) => b.views - a.views).slice(0, MAX_CHANNEL_LOOKUPS);
    await mapPool(candidates, 5, async (c) => {
      let found = await channelLookup(fetchFn, c.query, c.channelId);
      if (!found && c.title && c.title !== c.query) found = await channelLookup(fetchFn, c.title, c.channelId);
      if (found) {
        channelMap[c.channelId] = { subs: found.subscribers || 0, title: found.title || c.title, handle: found.handle || c.handle || '', at: nowMs };
      } else if (!channelMap[c.channelId]) {
        channelMap[c.channelId] = { subs: 0, title: c.title, handle: c.handle, at: nowMs };
      }
    });

    // 쇼츠 채널 해석 (oEmbed → 핸들 → 채널 검색) : 조회수 상위 일부만
    const topShorts = webVideos.filter((v) => v.isShorts && !v.channelId).sort((a, b) => b.views - a.views).slice(0, MAX_SHORTS_RESOLVE);
    await mapPool(topShorts, 4, async (v) => {
      const oe = await shortsChannelViaOembed(fetchFn, v.id);
      if (!oe || (!oe.handle && !oe.authorName)) return;
      let found = null;
      if (oe.handle) found = await channelLookup(fetchFn, oe.handle, null);
      if (!found && oe.authorName) found = await channelLookup(fetchFn, oe.authorName, null);
      if (!found) return;
      if (!channelMap[found.channelId] || nowMs - Number(channelMap[found.channelId].at) >= CHANNEL_TTL_SEC * 1000) {
        channelMap[found.channelId] = { subs: found.subscribers || 0, title: found.title || oe.authorName || '', handle: found.handle || oe.handle, at: nowMs };
      }
      v.channelId = found.channelId;
      v.channelTitle = found.title || oe.authorName || '';
      v.handle = found.handle || oe.handle;
    });

    videos = webVideos;
  }

  // 네이버 뉴스 (이슈)
  let news = [];
  try {
    news = await fetchNaverNews(fetchFn, env);
  } catch (e) {
    news = [];
  }

  const finalVideos = finalizeVideos(videos, channelMap, nowMs);
  if (!finalVideos.length) throw new Error('no_videos_after_finalize');
  const stats = buildStats(finalVideos);

  await saveChannelMap(db, channelMap, nowMs);

  return {
    builtAt: nowMs,
    source: meta.source,
    youtubeApi: meta.youtubeApi,
    stats,
    videos: finalVideos,
    news,
    newsBuiltAt: nowMs,
  };
}

// ───────────────────────── D1 기록·장식 ─────────────────────────

async function decorateRadar(db, payload, nowMs, cached, stale, expiresAt) {
  let voteRows = [];
  let commentRows = [];
  try {
    const vr = await db.prepare('SELECT video_id, vote, COUNT(*) AS n FROM tr_votes GROUP BY video_id, vote').all();
    voteRows = (vr && vr.results) || [];
  } catch (e) {
    /* noop */
  }
  try {
    const cr = await db.prepare('SELECT video_id, COUNT(*) AS n FROM tr_comments WHERE hidden = 0 GROUP BY video_id').all();
    commentRows = (cr && cr.results) || [];
  } catch (e) {
    /* noop */
  }
  const votes = {};
  for (const r of voteRows) {
    const id = r.video_id;
    if (!votes[id]) votes[id] = { up: 0, mid: 0, down: 0 };
    if (r.vote === 'up' || r.vote === 'mid' || r.vote === 'down') votes[id][r.vote] = Number(r.n) || 0;
  }
  const counts = {};
  for (const r of commentRows) counts[r.video_id] = Number(r.n) || 0;

  const videos = (payload.videos || []).map((v) => Object.assign({}, v, {
    votes: votes[v.id] || { up: 0, mid: 0, down: 0 },
    commentCount: counts[v.id] || 0,
  }));

  return {
    ok: true,
    cached: Boolean(cached),
    stale: Boolean(stale),
    generatedAt: iso(Number(payload.builtAt) || nowMs),
    cacheUntil: expiresAt != null ? iso(expiresAt) : null,
    ttlSec: CACHE_TTL_SEC,
    source: payload.source || 'youtube_web',
    youtubeApi: payload.youtubeApi || 'not_configured',
    stats: payload.stats || buildStats(videos),
    videos,
    news: Array.isArray(payload.news) ? payload.news : [],
    newsBuiltAt: payload.newsBuiltAt ? iso(Number(payload.newsBuiltAt)) : null,
    serverTime: iso(nowMs),
  };
}

function getLimits() {
  return {
    cacheTtlSec: CACHE_TTL_SEC,
    channelTtlSec: CHANNEL_TTL_SEC,
    rateWindowSec: RATE_WINDOW_SEC,
    voteRateMax: VOTE_RATE_MAX,
    commentRateMax: COMMENT_RATE_MAX,
    maxCommentLen: MAX_COMMENT_LEN,
    maxNicknameLen: MAX_NICKNAME_LEN,
    smallChannelMax: SMALL_CHANNEL_MAX,
    risingIndex: RISING_INDEX,
  };
}

export async function sha256Hex(text) {
  const buf = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(text));
  return Array.from(new Uint8Array(buf)).map((b) => b.toString(16).padStart(2, '0')).join('');
}

async function clientKeyFor(context) {
  const h = context.request.headers;
  const ipHeader = h.get('CF-Connecting-IP') || h.get('X-Forwarded-For') || '';
  const ip = String(ipHeader).split(',')[0].trim() || 'unknown';
  return 'tr-radar:' + (await sha256Hex(ip)).slice(0, 16);
}

async function rateCheck(db, clientKey, max, nowMs, windowMs) {
  const start = nowMs - windowMs;
  const r = await db.prepare('SELECT COUNT(*) AS n FROM tr_rate_events WHERE client_key = ? AND created_at >= ?').bind(clientKey, start).first();
  const used = Number(r && r.n) || 0;
  if (used >= max) {
    const oldest = await db.prepare('SELECT MIN(created_at) AS t FROM tr_rate_events WHERE client_key = ? AND created_at >= ?').bind(clientKey, start).first();
    const base = Number(oldest && oldest.t) || start;
    const retryAfterSec = Math.max(1, Math.ceil((base + windowMs - nowMs) / 1000));
    return { allowed: false, retryAfterSec };
  }
  await db.prepare('INSERT INTO tr_rate_events (client_key, created_at) VALUES (?, ?)').bind(clientKey, nowMs).run();
  return { allowed: true, retryAfterSec: 0 };
}

async function readVoteCounts(db, videoId) {
  const out = { up: 0, mid: 0, down: 0 };
  const res = await db.prepare('SELECT vote, COUNT(*) AS n FROM tr_votes WHERE video_id = ? GROUP BY vote').bind(videoId).all();
  for (const r of ((res && res.results) || [])) {
    if (r.vote === 'up' || r.vote === 'mid' || r.vote === 'down') out[r.vote] = Number(r.n) || 0;
  }
  return out;
}

async function countComments(db, videoId) {
  const r = await db.prepare('SELECT COUNT(*) AS n FROM tr_comments WHERE video_id = ? AND hidden = 0').bind(videoId).first();
  return Number(r && r.n) || 0;
}

async function handleVote(context, env) {
  const db = env.DB;
  const nowMs = Date.now();
  let body = null;
  try {
    body = await context.request.json();
  } catch (e) {
    body = null;
  }
  const videoId = body && body.videoId;
  const vote = body && body.vote;
  if (!isValidVideoId(videoId) || !['up', 'mid', 'down'].includes(vote)) {
    return json({ ok: false, error: 'invalid_vote', message: '잘못된 요청이에요.' }, 400);
  }
  const clientKey = await clientKeyFor(context);
  const rl = await rateCheck(db, clientKey, VOTE_RATE_MAX, nowMs, RATE_WINDOW_SEC * 1000);
  if (!rl.allowed) {
    return json({ ok: false, error: 'rate_limited', message: '잠시 후 다시 투표해 주세요.', retryAfterSec: rl.retryAfterSec }, 429);
  }
  await db
    .prepare(
      `INSERT INTO tr_votes (video_id, client_key, vote, created_at) VALUES (?, ?, ?, ?)
       ON CONFLICT(video_id, client_key) DO UPDATE SET vote = excluded.vote, created_at = excluded.created_at`
    )
    .bind(videoId, clientKey, vote, nowMs)
    .run();
  try {
    await db.prepare('DELETE FROM tr_rate_events WHERE created_at < ?').bind(nowMs - 24 * 3600 * 1000).run();
  } catch (e) {
    /* noop */
  }
  const counts = await readVoteCounts(db, videoId);
  return json({ ok: true, videoId, myVote: vote, votes: counts });
}

function commentSalt() {
  const arr = new Uint8Array(8);
  if (typeof crypto !== 'undefined' && crypto.getRandomValues) crypto.getRandomValues(arr);
  else for (let i = 0; i < arr.length; i++) arr[i] = Math.floor(Math.random() * 256);
  return Array.from(arr).map((b) => b.toString(16).padStart(2, '0')).join('');
}

export async function hashCommentPassword(salt, password) {
  return sha256Hex('trend-comment:' + salt + ':' + password);
}

async function handleCommentsList(url, env) {
  const db = env.DB;
  const videoId = url.searchParams.get('videoId') || '';
  if (!isValidVideoId(videoId)) return json({ ok: false, error: 'invalid_video', message: '잘못된 영상 주소예요.' }, 400);
  const res = await db
    .prepare('SELECT id, video_id, nickname, body, created_at FROM tr_comments WHERE video_id = ? AND hidden = 0 ORDER BY id DESC LIMIT 50')
    .bind(videoId)
    .all();
  const comments = ((res && res.results) || []).map((r) => ({
    id: r.id,
    videoId: r.video_id,
    nickname: r.nickname,
    body: r.body,
    createdAt: iso(Number(r.created_at)),
  }));
  return json({ ok: true, videoId, comments, count: comments.length });
}

async function handleCommentCreate(context, env) {
  const db = env.DB;
  const nowMs = Date.now();
  let body = null;
  try {
    body = await context.request.json();
  } catch (e) {
    body = null;
  }
  const videoId = body && body.videoId;
  if (!isValidVideoId(videoId)) return json({ ok: false, error: 'invalid_video', message: '잘못된 영상 주소예요.' }, 400);
  const nickname = normalizeNickname(body && body.nickname);
  const text = normalizeCommentBody(body && body.body);
  const password = String((body && body.password) || '');
  if (text.length < 2) return json({ ok: false, error: 'invalid_body', message: '한줄 댓글은 2자 이상 입력해 주세요.' }, 400);
  if (!/^[0-9]{4}$/.test(password)) return json({ ok: false, error: 'invalid_password', message: '삭제용 4자리 비밀번호를 숫자로 입력해 주세요.' }, 400);
  if (isBlockedText(text) || isBlockedText(nickname)) {
    return json({ ok: false, error: 'blocked_text', message: '링크·욕설이 들어간 댓글은 등록할 수 없어요.' }, 400);
  }
  const clientKey = await clientKeyFor(context);
  const rl = await rateCheck(db, clientKey, COMMENT_RATE_MAX, nowMs, RATE_WINDOW_SEC * 1000);
  if (!rl.allowed) {
    return json({ ok: false, error: 'rate_limited', message: '댓글은 1시간에 5개까지 등록할 수 있어요. 잠시 후 다시 시도해 주세요.', retryAfterSec: rl.retryAfterSec }, 429);
  }
  const salt = commentSalt();
  const pwHash = `${salt}:${await hashCommentPassword(salt, password)}`;
  const ins = await db
    .prepare('INSERT INTO tr_comments (video_id, nickname, body, pw_hash, client_key, created_at, hidden) VALUES (?, ?, ?, ?, ?, ?, 0)')
    .bind(videoId, nickname, text, pwHash, clientKey, nowMs)
    .run();
  const id = (ins && ins.meta && ins.meta.last_row_id) || 0;
  const count = await countComments(db, videoId);
  return json({
    ok: true,
    comment: { id: Number(id), videoId, nickname, body: text, createdAt: iso(nowMs) },
    commentCount: count,
  }, 201);
}

async function handleCommentDelete(context, env) {
  const db = env.DB;
  const nowMs = Date.now();
  let body = null;
  try {
    body = await context.request.json();
  } catch (e) {
    body = null;
  }
  const videoId = body && body.videoId;
  const id = Number(body && body.id);
  const password = String((body && body.password) || '');
  if (!isValidVideoId(videoId) || !Number.isFinite(id) || id <= 0 || !/^[0-9]{4}$/.test(password)) {
    return json({ ok: false, error: 'invalid_request', message: '삭제 정보가 올바르지 않아요.' }, 400);
  }
  const row = await db.prepare('SELECT id, pw_hash FROM tr_comments WHERE id = ? AND video_id = ? AND hidden = 0').bind(id, videoId).first();
  if (!row) return json({ ok: false, error: 'not_found', message: '이미 삭제되었거나 없는 댓글이에요.' }, 404);
  const [salt, hash] = String(row.pw_hash || '').split(':');
  const check = await hashCommentPassword(salt || '', password);
  if (!salt || check !== hash) {
    return json({ ok: false, error: 'wrong_password', message: '비밀번호가 맞지 않아요.' }, 403);
  }
  await db.prepare('UPDATE tr_comments SET hidden = 1 WHERE id = ?').bind(id).run();
  const count = await countComments(db, videoId);
  return json({ ok: true, deleted: true, id, commentCount: count, deletedAt: iso(nowMs) });
}

// ───────────────────────── 핸들러 ─────────────────────────

async function handleHealth(env) {
  try {
    await env.DB.prepare('SELECT 1 AS one').first();
    return json({ ok: true, db: 'ok', runtime: 'cloudflare-pages-functions' });
  } catch (e) {
    return json({ ok: true, db: 'error', runtime: 'cloudflare-pages-functions' });
  }
}

function handleConfig() {
  return json({
    ok: true,
    siteUrl: SITE_URL,
    adsense: { enabled: ADSENSE_ENABLED, client: ADSENSE_CLIENT, slots: ADSENSE_SLOTS },
    limits: getLimits(),
    categories: ['쇼츠', '먹방', '게임', '예능', '브이로그'],
  });
}

async function handleRadar(env, nowMs) {
  const db = env.DB;
  const row = await db.prepare("SELECT payload, expires_at FROM tr_videos_cache WHERE cache_key = 'radar:v1'").first();
  let payload = null;
  if (row && row.payload) {
    try {
      payload = JSON.parse(row.payload);
    } catch (e) {
      payload = null;
    }
  }
  if (payload && payload.videos && Number(row.expires_at) > nowMs) {
    return json(await decorateRadar(db, payload, nowMs, true, false, Number(row.expires_at)));
  }
  try {
    const built = await buildRadar(fetch, env, db, nowMs);
    const expiresAt = nowMs + CACHE_TTL_SEC * 1000;
    await db
      .prepare("INSERT OR REPLACE INTO tr_videos_cache (cache_key, payload, created_at, expires_at) VALUES ('radar:v1', ?, ?, ?)")
      .bind(JSON.stringify(built), nowMs, expiresAt)
      .run();
    return json(await decorateRadar(db, built, nowMs, false, false, expiresAt));
  } catch (e) {
    if (payload && payload.videos) {
      return json(await decorateRadar(db, payload, nowMs, true, true, Number(row.expires_at) || nowMs));
    }
    return json({ ok: false, error: 'upstream_error', message: '지금 유튜브 데이터를 불러오지 못했어요. 잠시 후 다시 시도해 주세요.' }, 502);
  }
}

function methodNotAllowed() {
  return json({ ok: false, error: 'method_not_allowed' }, 405);
}

export async function onRequest(context) {
  const { request, env } = context;
  const url = new URL(request.url);
  const path = url.pathname.replace(/^\/api\/?/, '').replace(/\/+$/, '');
  const method = (request.method || 'GET').toUpperCase();
  try {
    if (path === 'health') {
      if (method !== 'GET' && method !== 'HEAD') return methodNotAllowed();
      return handleHealth(env);
    }
    if (path === 'config') {
      if (method !== 'GET' && method !== 'HEAD') return methodNotAllowed();
      return handleConfig();
    }
    if (path === 'radar') {
      if (method !== 'GET' && method !== 'HEAD') return methodNotAllowed();
      if (!env.DB) return json({ ok: false, error: 'db_error', message: '저장소 설정이 준비되지 않았어요.' }, 503);
      return handleRadar(env, Date.now());
    }
    if (path === 'vote') {
      if (method !== 'POST') return methodNotAllowed();
      if (!env.DB) return json({ ok: false, error: 'db_error' }, 503);
      return handleVote(context, env);
    }
    if (path === 'comments') {
      if (!env.DB) return json({ ok: false, error: 'db_error' }, 503);
      if (method === 'GET' || method === 'HEAD') return handleCommentsList(url, env);
      if (method === 'POST') return handleCommentCreate(context, env);
      return methodNotAllowed();
    }
    if (path === 'comments/delete') {
      if (method !== 'POST') return methodNotAllowed();
      if (!env.DB) return json({ ok: false, error: 'db_error' }, 503);
      return handleCommentDelete(context, env);
    }
    return json({ ok: false, error: 'not_found' }, 404);
  } catch (e) {
    return json({ ok: false, error: 'server_error', message: '일시적인 오류가 발생했어요. 잠시 후 다시 시도해 주세요.' }, 500);
  }
}

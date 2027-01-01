/* 📺 유튜브 떡상 레이더 (trend.1yeol.com) — 프론트엔드 코어
   · 영상 찾기(키워드 검색) · 급상승 · 수집한 영상 탭
   · 성과도(조회수÷구독자) · 기여도(조회수÷채널 평균 조회수) 5단계 등급
   · 영상 상세 모달 · 채널 분석 · localStorage 수집함(JSON/CSV 내보내기) */
(function (global) {
  'use strict';

  var CONFIG = (typeof window !== 'undefined' && window.TR_CONFIG) || {};
  var SITE = (CONFIG.site && CONFIG.site.url) || 'https://trend.1yeol.com';
  var LIMITS = CONFIG.limits || {};
  var RISING_INDEX = Number(LIMITS.risingIndex) || 2.0;
  var SMALL_MAX = Number(LIMITS.smallChannelMax) || 100000;
  var GRADE_MIN = { MEGA: 5.0, HOT: 2.0, WARM: 1.0 };
  var GRADE_LABEL = { MEGA: '대박 떡상', HOT: '떡상', WARM: '인기', CALM: '안정' };
  var GRADE_EMOJI = { MEGA: '🚀', HOT: '🔥', WARM: '👍', CALM: '🌙' };

  // 서버(functions/api/[[path]].js)와 같은 5단계 등급 임계값
  var PERF_TIER_MIN = { GREAT: 10, GOOD: 2, NORMAL: 0.5, BAD: 0.15 };
  var CONTRIB_TIER_MIN = { GREAT: 10, GOOD: 3, NORMAL: 1, BAD: 0.3 };
  var TIER_LABEL = { GREAT: 'Great', GOOD: 'Good', NORMAL: 'Normal', BAD: 'Bad', WORST: 'Worst' };
  var TIER_ORDER = ['GREAT', 'GOOD', 'NORMAL', 'BAD', 'WORST'];

  var DEFAULT_QUERY = '시니어 사연';
  var SAVED_KEY = 'tr_saved_videos_v1';
  var SMALL_SEARCH_MAX = Number(LIMITS.searchSmallChannelMax) || 10000;
  var SEARCH_TTL_LABEL = '8시간';

  var state = {
    kind: 'all', cat: 'all', sort: 'index', videos: [], news: [], meta: null, votes: {},
    tab: 'finder',
    search: { q: '', region: 'KR', period: 365, format: 'all', sort: 'performance', perfGood: false, contribGood: false, small: false },
    results: [], searchMeta: null, loading: false, radarLoaded: false,
    saved: [],
  };
  var myVotes = {};
  var searchReqId = 0;
  var channelReqId = 0;
  var modalVideo = null;
  var toastTimer = null;

  // ── 순수 함수 (API functions/api/[[path]].js와 같은 규칙) ──

  function escapeHtml(s) {
    return String(s == null ? '' : s)
      .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;')
      .replace(/"/g, '&quot;').replace(/'/g, '&#39;');
  }

  function formatNumber(n) {
    var v = Math.round(Number(n) || 0);
    var neg = v < 0;
    var s = String(Math.abs(v)).replace(/\B(?=(\d{3})+(?!\d))/g, ',');
    return (neg ? '-' : '') + s;
  }

  // 12345 → "1.2만" · 980 → "980"
  function formatCount(n) {
    var v = Math.max(0, Number(n) || 0);
    if (v >= 100000000) return trimZero(v / 100000000) + '억';
    if (v >= 10000) return trimZero(v / 10000) + '만';
    if (v >= 1000) return trimZero(v / 1000) + '천';
    return formatNumber(v);
  }

  function trimZero(x) {
    var s = (Math.round(x * 10) / 10).toFixed(1);
    return s.replace(/\.0$/, '');
  }

  function formatIndex(idx) {
    if (idx == null || !isFinite(Number(idx))) return '–';
    var v = Number(idx);
    if (v >= 100) return '×' + formatNumber(v);
    if (v >= 10) return '×' + (Math.round(v * 10) / 10).toFixed(1);
    return '×' + v.toFixed(2);
  }

  function gradeFor(index) {
    if (index == null) return null;
    var i = Number(index) || 0;
    if (i >= GRADE_MIN.MEGA) return 'MEGA';
    if (i >= GRADE_MIN.HOT) return 'HOT';
    if (i >= GRADE_MIN.WARM) return 'WARM';
    return 'CALM';
  }

  function gradeInfo(id) {
    var list = CONFIG.grades || [];
    for (var i = 0; i < list.length; i++) if (list[i] && list[i].id === id) return list[i];
    return { id: id, label: GRADE_LABEL[id] || '', desc: '' };
  }

  function pad2(n) {
    n = Number(n) || 0;
    return (n < 10 ? '0' : '') + n;
  }

  function roundTo(x, d) {
    var f = Math.pow(10, d == null ? 2 : d);
    return Math.round(Number(x) * f) / f;
  }

  function tierFrom(value, mins) {
    if (value == null || !isFinite(Number(value))) return null;
    var v = Number(value);
    if (v >= mins.GREAT) return 'GREAT';
    if (v >= mins.GOOD) return 'GOOD';
    if (v >= mins.NORMAL) return 'NORMAL';
    if (v >= mins.BAD) return 'BAD';
    return 'WORST';
  }

  function perfTier(perf) { return tierFrom(perf, PERF_TIER_MIN); }
  function contribTier(contrib) { return tierFrom(contrib, CONTRIB_TIER_MIN); }

  // 0.523 → "0.52x" · 12.44 → "12.4x" · 1545 → "1,545x" · null → "–"
  function formatRatio(x) {
    if (x == null || !isFinite(Number(x))) return '–';
    var v = Number(x);
    if (v >= 100) return formatNumber(Math.round(v)) + 'x';
    if (v >= 10) return (Math.round(v * 10) / 10).toFixed(1) + 'x';
    return v.toFixed(2) + 'x';
  }

  function formatSpeed(n) {
    if (n == null || !isFinite(Number(n))) return '–';
    var v = Math.max(0, Number(n));
    if (v >= 10000) return formatCount(v);
    return formatNumber(Math.round(v));
  }

  function formatPercent(ratio) {
    if (ratio == null || !isFinite(Number(ratio))) return '–';
    var p = Number(ratio) * 100;
    if (p >= 10) return (Math.round(p * 10) / 10) + '%';
    if (p >= 1) return p.toFixed(1) + '%';
    return p.toFixed(2) + '%';
  }

  function formatDateKst(isoStr) {
    if (!isoStr) return '–';
    var t = Date.parse(isoStr);
    if (isNaN(t)) return '–';
    var d = new Date(t + 9 * 3600 * 1000);
    return d.getUTCFullYear() + '.' + pad2(d.getUTCMonth() + 1) + '.' + pad2(d.getUTCDate());
  }

  function formatDateTimeKst(isoStr) {
    if (!isoStr) return '–';
    var t = Date.parse(isoStr);
    if (isNaN(t)) return '–';
    var d = new Date(t + 9 * 3600 * 1000);
    return d.getUTCFullYear() + '.' + pad2(d.getUTCMonth() + 1) + '.' + pad2(d.getUTCDate()) + ' ' + pad2(d.getUTCHours()) + ':' + pad2(d.getUTCMinutes());
  }

  // 252 → "4:12" · 3730 → "1:02:10"
  function formatDuration(sec) {
    var n = Math.max(0, Math.round(Number(sec) || 0));
    if (!n) return '';
    var h = Math.floor(n / 3600);
    var m = Math.floor((n % 3600) / 60);
    var s = n % 60;
    var ss = (s < 10 ? '0' : '') + s;
    if (h > 0) return h + ':' + pad2(m) + ':' + ss;
    return m + ':' + ss;
  }

  function matchesKind(v, kind) {
    if (kind === 'rising') return v.index != null && Number(v.index) >= RISING_INDEX;
    if (kind === 'long') return !v.isShorts;
    if (kind === 'shorts') return Boolean(v.isShorts);
    if (kind === 'small') return Number(v.subscribers) > 0 && Number(v.subscribers) <= SMALL_MAX && v.index != null && Number(v.index) >= 1.0;
    return true;
  }

  function filterVideos(videos, st) {
    var list = (Array.isArray(videos) ? videos : []).filter(function (v) {
      if (!matchesKind(v, st.kind)) return false;
      if (st.cat && st.cat !== 'all' && v.category !== st.cat) return false;
      return true;
    });
    list.sort(function (a, b) {
      if (st.sort === 'views') return (Number(b.views) || 0) - (Number(a.views) || 0);
      if (st.sort === 'recent') {
        var ad = a.publishedDays == null ? 9999 : Number(a.publishedDays);
        var bd = b.publishedDays == null ? 9999 : Number(b.publishedDays);
        if (ad !== bd) return ad - bd;
        return (Number(b.views) || 0) - (Number(a.views) || 0);
      }
      var ai = a.index == null ? -1 : Number(a.index);
      var bi = b.index == null ? -1 : Number(b.index);
      if (bi !== ai) return bi - ai;
      return (Number(b.views) || 0) - (Number(a.views) || 0);
    });
    return list;
  }

  function cmpMetricDesc(a, b) {
    var an = a == null || !isFinite(Number(a)) ? null : Number(a);
    var bn = b == null || !isFinite(Number(b)) ? null : Number(b);
    if (an == null && bn == null) return 0;
    if (an == null) return 1;
    if (bn == null) return -1;
    return bn - an;
  }

  function publishedMs(v) {
    if (!v || !v.publishedAt) return null;
    var t = Date.parse(v.publishedAt);
    return isNaN(t) ? null : t;
  }

  function cmpRecent(a, b) {
    var am = publishedMs(a);
    var bm = publishedMs(b);
    if (am != null && bm != null && am !== bm) return bm - am;
    if (am != null && bm == null) return -1;
    if (am == null && bm != null) return 1;
    var ad = a.publishedDays == null ? Infinity : Number(a.publishedDays);
    var bd = b.publishedDays == null ? Infinity : Number(b.publishedDays);
    return ad - bd;
  }

  // 영상 찾기 결과 필터·정렬 (서버 호출 없이 브라우저에서 처리)
  //  sort: performance | contribution | velocity | views | subs | recent
  function filterSearchResults(results, st) {
    var s = st || {};
    var list = (Array.isArray(results) ? results : []).filter(function (v) {
      if (s.format === 'long' && v.isShorts) return false;
      if (s.format === 'shorts' && !v.isShorts) return false;
      if (s.perfGood) {
        var pt = v.performanceTier || perfTier(v.performance);
        if (!(pt === 'GREAT' || pt === 'GOOD')) return false;
      }
      if (s.contribGood) {
        var ct = v.contributionTier || contribTier(v.contribution);
        if (!(ct === 'GREAT' || ct === 'GOOD')) return false;
      }
      if (s.small) {
        if (v.subscribers == null || Number(v.subscribers) > SMALL_SEARCH_MAX) return false;
      }
      return true;
    });
    list.sort(function (a, b) {
      if (s.sort === 'contribution') return cmpMetricDesc(a.contribution, b.contribution) || cmpMetricDesc(a.performance, b.performance);
      if (s.sort === 'velocity') return cmpMetricDesc(a.viewsPerHour, b.viewsPerHour) || cmpMetricDesc(a.views, b.views);
      if (s.sort === 'views') return (Number(b.views) || 0) - (Number(a.views) || 0);
      if (s.sort === 'subs') {
        var as = a.subscribers == null ? Infinity : Number(a.subscribers);
        var bs = b.subscribers == null ? Infinity : Number(b.subscribers);
        if (as !== bs) return as - bs;
        return cmpMetricDesc(a.performance, b.performance);
      }
      if (s.sort === 'recent') return cmpRecent(a, b) || cmpMetricDesc(a.performance, b.performance);
      return cmpMetricDesc(a.performance, b.performance) || cmpMetricDesc(a.contribution, b.contribution) || ((Number(b.views) || 0) - (Number(a.views) || 0));
    });
    return list;
  }

  function buildCopyText(v) {
    var r = v || {};
    var lines = [];
    lines.push('[유튜브 떡상 레이더] ' + (r.title || ''));
    lines.push('· 채널: ' + (r.channelTitle || '–') + (r.subscribers ? ' (구독자 ' + formatCount(r.subscribers) + ')' : ''));
    lines.push('· 조회수: ' + formatNumber(r.views) + '회' + (r.publishedText ? ' · ' + r.publishedText : ''));
    lines.push('· 떡상 지수: ' + (r.index == null ? '–' : Number(r.index).toFixed(2) + ' (' + (gradeInfo(r.grade).label || '') + ')'));
    if (r.keywords && r.keywords.length) lines.push('· 키워드: ' + r.keywords.map(function (k) { return '#' + k; }).join(' '));
    lines.push('· 영상: ' + (r.url || ('https://www.youtube.com/watch?v=' + r.id)));
    return lines.join('\n');
  }

  function youtubeThumb(id) {
    return 'https://i.ytimg.com/vi/' + encodeURIComponent(id) + '/hqdefault.jpg';
  }

  function isValidVideoId(v) {
    return typeof v === 'string' && /^[A-Za-z0-9_-]{11}$/.test(v);
  }

  function isValidChannelId(v) {
    return typeof v === 'string' && /^UC[A-Za-z0-9_-]{22}$/.test(v);
  }

  function safeYoutubeUrl(u, id) {
    var s = String(u == null ? '' : u);
    if (/^https:\/\/www\.youtube\.com\/(watch\?v=|shorts\/)[A-Za-z0-9_-]{11}/.test(s)) return s;
    return 'https://www.youtube.com/watch?v=' + encodeURIComponent(String(id || ''));
  }

  function safeThumb(u, id) {
    var s = String(u == null ? '' : u);
    if (/^https:\/\/[A-Za-z0-9.-]+\//.test(s)) return s;
    return youtubeThumb(id);
  }

  function safeKwUrl(v) {
    var u = String((v && v.kwUrl) || '');
    if (/^https:\/\/kw\.1yeol\.com\/\?q=/.test(u)) return u;
    var q = (v && v.keywords && v.keywords[0]) || String((v && v.title) || '').slice(0, 20) || (v && v.id) || '';
    return 'https://kw.1yeol.com/?q=' + encodeURIComponent(q);
  }

  function csvCell(x) {
    var s = x == null ? '' : String(x);
    // CSV 수식 주입(=, +, -, @) 방지
    if (/^[=+\-@\t\r]/.test(s)) s = "'" + s;
    if (/[",\r\n]/.test(s)) s = '"' + s.replace(/"/g, '""') + '"';
    return s;
  }

  function buildSavedCsv(items) {
    var header = ['저장일시', '수집경로', '제목', '채널', '구독자', '조회수', '좋아요', '댓글', '성과도', '성과도등급', '기여도', '기여도등급', '시간당조회수', '하루조회수', '영상길이', '쇼츠여부', '게시일', '채널개설일', '구독전환효율', '영상URL'];
    var rows = [header.map(csvCell).join(',')];
    var list = Array.isArray(items) ? items : [];
    for (var i = 0; i < list.length; i++) {
      var v = list[i] || {};
      rows.push([
        v.savedAt || '',
        v.savedFrom || '',
        v.title || '',
        v.channelTitle || '',
        v.subscribers == null ? '' : v.subscribers,
        v.views == null ? '' : v.views,
        v.likes == null ? '' : v.likes,
        v.comments == null ? '' : v.comments,
        v.performance == null ? '' : v.performance,
        v.performanceTier || '',
        v.contribution == null ? '' : v.contribution,
        v.contributionTier || '',
        v.viewsPerHour == null ? '' : v.viewsPerHour,
        v.viewsPerDay == null ? '' : v.viewsPerDay,
        v.lengthText || (v.lengthSec ? formatDuration(v.lengthSec) : ''),
        v.isShorts ? '쇼츠' : '롱폼',
        v.publishedAt || v.publishedText || '',
        v.channelPublishedAt || '',
        v.subscriberConversion == null ? '' : v.subscriberConversion,
        v.url || ''
      ].map(csvCell).join(','));
    }
    return '\uFEFF' + rows.join('\r\n') + '\r\n';
  }

  function tierBadgeHtml(label, valueText, tier, tooltip) {
    var t = tier && TIER_LABEL[tier] ? tier : null;
    var tip = tooltip ? ' title="' + escapeHtml(tooltip) + '"' : '';
    if (!t) return '<span class="tier-badge is-na"' + tip + '>' + escapeHtml(label) + ' <b>–</b></span>';
    return '<span class="tier-badge" data-tier="' + t + '"' + tip + '>' + escapeHtml(label) + ' <b>' + escapeHtml(valueText) + '</b> <em>' + escapeHtml(TIER_LABEL[t]) + '</em></span>';
  }

  function resultBadgesHtml(v) {
    var perfT = v.performanceTier || perfTier(v.performance);
    var contribT = v.contributionTier || contribTier(v.contribution);
    var badges = '';
    if (v.performance != null) {
      badges += tierBadgeHtml('성과도', formatRatio(v.performance), perfT,
        '성과도 = 영상 조회수 ÷ 채널 구독자 수 (' + formatNumber(v.views) + ' ÷ ' + (v.subscribers != null ? formatNumber(v.subscribers) : '–') + ')');
    }
    if (v.contribution != null) {
      badges += tierBadgeHtml('기여도', formatRatio(v.contribution), contribT,
        '기여도 = 영상 조회수 ÷ 채널 평균 조회수 (' + formatNumber(v.views) + ' ÷ ' + (v.avgChannelViews != null ? formatNumber(v.avgChannelViews) : '–') + ')');
    }
    if (!badges) badges = '<span class="tier-badge is-na">채널 정보가 없어 지표를 계산할 수 없어요</span>';
    return badges;
  }

  // 영상 찾기·수집한 영상 카드 HTML (모든 동적 값 escapeHtml 처리)
  function resultCardHtml(v, opts) {
    var o = opts || {};
    var rank = Number(o.rank) || 0;
    var saved = Boolean(o.saved);
    var url = safeYoutubeUrl(v.url, v.id);
    var thumb = safeThumb(v.thumbnail, v.id);
    var idAttr = escapeHtml(v.id);
    var fmtTag = v.isShorts
      ? '<span class="sr-format-tag is-shorts">쇼츠</span>'
      : (v.lengthText ? '<span class="sr-format-tag">' + escapeHtml(v.lengthText) + '</span>' : '');
    var channelBits = [escapeHtml(v.channelTitle || '채널 정보 없음')];
    if (v.subscribers != null) channelBits.push('구독자 ' + escapeHtml(formatCount(v.subscribers)));
    if (v.channelPublishedAt) channelBits.push('개설 ' + escapeHtml(formatDateKst(v.channelPublishedAt)));
    var statBits = ['조회수 ' + escapeHtml(formatNumber(v.views))];
    if (v.likes != null) statBits.push('👍 ' + escapeHtml(formatCount(v.likes)));
    if (v.comments != null) statBits.push('💬 ' + escapeHtml(formatCount(v.comments)));
    var when = v.publishedText || (v.publishedAt ? formatDateKst(v.publishedAt) : '');
    if (when) statBits.push(escapeHtml(when));
    var vel = '';
    if (v.viewsPerHour != null) {
      vel = '<p class="sr-velocity">⚡ 시간당 ' + escapeHtml(formatSpeed(v.viewsPerHour)) + '회'
        + (v.viewsPerDay != null ? ' · 하루 ' + escapeHtml(formatSpeed(v.viewsPerDay)) + '회' : '') + '</p>';
    }
    var kw = (v.keywords || []).slice(0, 4).map(function (k) { return '<span class="kw-chip">#' + escapeHtml(k) + '</span>'; }).join('');
    var kwUrl = safeKwUrl(v);
    return (
      '<article class="sr-card" data-id="' + idAttr + '" data-shorts="' + (v.isShorts ? '1' : '0') + '">' +
        '<div class="sr-thumb">' +
          '<a class="sr-thumb-link" href="' + escapeHtml(url) + '" target="_blank" rel="noopener noreferrer" aria-label="' + escapeHtml(v.title) + '">' +
            '<img src="' + escapeHtml(thumb) + '" alt="" loading="lazy" width="480" height="270">' +
            '<span class="vc-play" aria-hidden="true">▶</span>' +
          '</a>' +
          (rank > 0 ? '<span class="sr-rank">' + rank + '</span>' : '') +
          fmtTag +
          '<button type="button" class="sr-save js-save' + (saved ? ' is-on' : '') + '" data-id="' + idAttr + '" aria-pressed="' + (saved ? 'true' : 'false') + '" aria-label="수집하기" title="' + (saved ? '수집 해제' : '수집하기') + '">🔖</button>' +
        '</div>' +
        '<div class="sr-body">' +
          '<div class="sr-badges">' + resultBadgesHtml(v) + '</div>' +
          '<h3 class="sr-title"><a href="' + escapeHtml(url) + '" target="_blank" rel="noopener noreferrer">' + escapeHtml(v.title) + '</a></h3>' +
          '<p class="sr-channel">' + channelBits.join(' · ') + '</p>' +
          '<p class="sr-stats">' + statBits.join(' · ') + '</p>' +
          vel +
          (kw ? '<div class="kw-row">' + kw + '</div>' : '') +
          '<div class="sr-actions">' +
            '<button type="button" class="btn-mini js-detail" data-id="' + idAttr + '">📊 상세 분석</button>' +
            '<button type="button" class="btn-mini js-copy-title" data-id="' + idAttr + '">📋 제목 복사</button>' +
            '<a class="btn-mini btn-mini-ghost" href="' + escapeHtml(url) + '" target="_blank" rel="noopener noreferrer">▶ 보기</a>' +
            '<a class="btn-mini btn-mini-ghost" href="' + escapeHtml(kwUrl) + '" target="_blank" rel="noopener noreferrer">🔍 키워드 판독</a>' +
          '</div>' +
        '</div>' +
      '</article>'
    );
  }

  function channelProfileGridHtml(v) {
    var rows = [
      ['개설일', v.channelPublishedAt ? formatDateKst(v.channelPublishedAt) : '–'],
      ['구독자', v.subscribers != null ? formatCount(v.subscribers) + '명' : '–'],
      ['총 영상 수', v.channelVideoCount != null ? formatNumber(v.channelVideoCount) + '개' : '–'],
      ['총 조회수', v.channelTotalViews != null ? formatCount(v.channelTotalViews) + '회' : '–'],
      ['채널 평균 조회수', v.avgChannelViews != null ? formatCount(v.avgChannelViews) + '회' : '–'],
      ['구독 전환 효율', formatPercent(v.subscriberConversion)],
    ];
    var html = '<div class="modal-stat-grid">';
    for (var i = 0; i < rows.length; i++) {
      html += '<div class="m-stat"><span>' + escapeHtml(rows[i][0]) + '</span><b>' + escapeHtml(rows[i][1]) + '</b></div>';
    }
    return html + '</div>';
  }

  function modalHtml(v) {
    var url = safeYoutubeUrl(v.url, v.id);
    var thumb = safeThumb(v.thumbnail, v.id);
    var saved = isSaved(v.id);
    var perfLine = v.performance != null
      ? formatNumber(v.views) + ' ÷ ' + (v.subscribers != null ? formatNumber(v.subscribers) : '–') + ' = ' + formatRatio(v.performance)
      : '구독자 수가 공개되지 않아 계산할 수 없어요';
    var contribLine = v.contribution != null
      ? formatNumber(v.views) + ' ÷ ' + (v.avgChannelViews != null ? formatNumber(v.avgChannelViews) : '–') + ' = ' + formatRatio(v.contribution)
      : '채널 평균 조회수를 계산할 수 없어요';
    var stats = [
      ['조회수', formatNumber(v.views) + '회'],
      ['구독자', v.subscribers != null ? formatCount(v.subscribers) + '명' : '–'],
      ['좋아요', v.likes != null ? formatNumber(v.likes) : '–'],
      ['댓글', v.comments != null ? formatNumber(v.comments) : '–'],
      ['좋아요율', formatPercent(v.likeRate)],
      ['조회 속도', v.viewsPerHour != null ? '시간당 ' + formatSpeed(v.viewsPerHour) + '회' : '–'],
    ];
    var statsHtml = '<div class="modal-stat-grid">';
    for (var i = 0; i < stats.length; i++) {
      statsHtml += '<div class="m-stat"><span>' + escapeHtml(stats[i][0]) + '</span><b>' + escapeHtml(stats[i][1]) + '</b></div>';
    }
    statsHtml += '</div>';
    var subLine = [];
    if (v.publishedAt) subLine.push(formatDateTimeKst(v.publishedAt) + ' 게시');
    else if (v.publishedText) subLine.push(v.publishedText);
    if (v.lengthText) subLine.push(v.lengthText);
    subLine.push(v.isShorts ? '쇼츠 (≤60초)' : '롱폼 (≥61초)');
    return (
      '<div class="modal-head">' +
        '<a class="modal-thumb" href="' + escapeHtml(url) + '" target="_blank" rel="noopener noreferrer" aria-label="' + escapeHtml(v.title) + '">' +
          '<img src="' + escapeHtml(thumb) + '" alt=""><span class="vc-play" aria-hidden="true">▶</span>' +
        '</a>' +
        '<div class="modal-head-info">' +
          '<h3 id="modal-title" class="modal-title">' + escapeHtml(v.title) + '</h3>' +
          '<p class="modal-channel-line">' + escapeHtml(v.channelTitle || '채널 정보 없음') + (v.channelHandle ? ' <span>' + escapeHtml(v.channelHandle) + '</span>' : '') + '</p>' +
          '<p class="modal-sub">' + escapeHtml(subLine.join(' · ')) + '</p>' +
          '<div class="sr-badges">' + resultBadgesHtml(v) + '</div>' +
        '</div>' +
      '</div>' +
      statsHtml +
      '<div class="modal-formulas">' +
        '<p><b>성과도</b> = 영상 조회수 ÷ max(채널 구독자 수, 1) → ' + escapeHtml(perfLine) + '</p>' +
        '<p><b>기여도</b> = 영상 조회수 ÷ 채널 평균 조회수(총 조회수 ÷ 총 영상 수) → ' + escapeHtml(contribLine) + '</p>' +
        '<p><b>조회 속도</b> = 조회수 ÷ 게시 후 경과 시간(최소 1시간 기준) → ' + escapeHtml(v.viewsPerHour != null ? '시간당 ' + formatSpeed(v.viewsPerHour) + '회 · 하루 ' + formatSpeed(v.viewsPerDay) + '회' : '–') + '</p>' +
      '</div>' +
      '<div class="modal-actions">' +
        '<button type="button" class="btn-mini js-modal-copy">📋 제목 복사</button>' +
        '<button type="button" class="btn-mini js-modal-save' + (saved ? ' is-on' : '') + '" id="modal-save-btn" data-id="' + escapeHtml(v.id) + '" aria-pressed="' + (saved ? 'true' : 'false') + '">🔖 ' + (saved ? '수집됨' : '수집하기') + '</button>' +
        '<a class="btn-mini" href="' + escapeHtml(url) + '" target="_blank" rel="noopener noreferrer">▶ 유튜브에서 보기</a>' +
        '<a class="btn-mini btn-mini-ghost" href="' + escapeHtml(safeKwUrl(v)) + '" target="_blank" rel="noopener noreferrer">🔍 키워드 판독</a>' +
      '</div>' +
      '<div class="modal-channel">' +
        '<h4>채널 프로필</h4>' +
        channelProfileGridHtml(v) +
        '<p class="modal-formula">구독 전환 효율 = 채널 구독자 수 ÷ 채널 총 조회수</p>' +
        (isValidChannelId(v.channelId) ? '<button type="button" class="btn-primary js-channel-popular" data-channel-id="' + escapeHtml(v.channelId) + '">📊 이 채널 인기 영상 보기</button>' : '') +
        '<div id="modal-channel-result" class="modal-channel-result" aria-live="polite"></div>' +
      '</div>' +
      '<p class="modal-footnote">출처: 공식 YouTube Data API v3 · 성과도·기여도·조회 속도는 위 공식으로 계산한 값이며, 노출확률·시청자 연령/성비처럼 유튜브가 공개하지 않는 지표는 표시하지 않아요.</p>'
    );
  }

  function channelPopularHtml(data) {
    var d = data || {};
    var ch = d.channel || {};
    var vids = Array.isArray(d.videos) ? d.videos : [];
    var html = '<div class="ch-pop-head"><strong>' + escapeHtml(ch.title || '채널') + '</strong> <span>구독자 ' + (ch.subscribers != null ? escapeHtml(formatCount(ch.subscribers)) + '명' : '–')
      + ' · 총 영상 ' + (ch.videoCount != null ? escapeHtml(formatNumber(ch.videoCount)) + '개' : '–')
      + ' · 개설 ' + (ch.publishedAt ? escapeHtml(formatDateKst(ch.publishedAt)) : '–') + '</span></div>';
    html += '<p class="ch-pop-scope">' + escapeHtml(d.scope || '최근 업로드 기준 인기 영상') + (d.cached ? ' · 캐시' : '') + '</p>';
    if (!vids.length) return html + '<p class="cc-empty">인기 영상을 불러오지 못했어요.</p>';
    html += '<ol class="ch-pop-list">';
    for (var i = 0; i < vids.length; i++) {
      var v = vids[i] || {};
      html += '<li class="ch-pop-item">' +
        '<a href="' + escapeHtml(safeYoutubeUrl(v.url, v.id)) + '" target="_blank" rel="noopener noreferrer">' +
          '<img src="' + escapeHtml(safeThumb(v.thumbnail, v.id)) + '" alt="" loading="lazy" width="120" height="68">' +
          '<span class="ch-pop-title">' + escapeHtml(v.title || '') + '</span>' +
        '</a>' +
        '<span class="ch-pop-meta">조회수 ' + escapeHtml(formatNumber(v.views)) + ' · ' + escapeHtml(v.publishedText || (v.publishedAt ? formatDateKst(v.publishedAt) : ''))
          + ' ' + tierBadgeHtml('성과도', formatRatio(v.performance), v.performanceTier || perfTier(v.performance), '') + '</span>' +
      '</li>';
    }
    return html + '</ol>';
  }

  // ── DOM helpers ──

  var $ = function (id) { return document.getElementById(id); };

  function setText(id, text) {
    var el = $(id);
    if (el) el.textContent = text;
  }

  function showToast(msg) {
    var el = $('site-toast');
    if (!el) return;
    el.textContent = msg;
    el.classList.add('is-show');
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(function () { el.classList.remove('is-show'); }, 2400);
  }

  function copyTextRaw(text) {
    if (global.navigator && navigator.clipboard && navigator.clipboard.writeText) {
      return navigator.clipboard.writeText(text);
    }
    try {
      var ta = document.createElement('textarea');
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      var ok = document.execCommand('copy');
      document.body.removeChild(ta);
      return ok ? Promise.resolve() : Promise.reject(new Error('copy_failed'));
    } catch (e) {
      return Promise.reject(e);
    }
  }

  function copyTextGeneric(text, okMsg) {
    copyTextRaw(text).then(function () { showToast(okMsg || '복사했어요! 📋'); }, function () { showToast('복사에 실패했어요.'); });
  }

  // ── 렌더: 급상승(레이더) ──

  function renderStats(meta, stats) {
    setText('stat-total', formatNumber(stats.total));
    setText('stat-rising', formatNumber(stats.rising));
    setText('stat-shorts', formatNumber(stats.shorts));
    setText('stat-small', formatNumber(stats.smallChannel));
    var t = meta && meta.generatedAt ? new Date(meta.generatedAt) : null;
    if (t && !isNaN(t.getTime())) {
      var mm = String(t.getMinutes()).padStart(2, '0');
      var hh = String(t.getHours()).padStart(2, '0');
      setText('stat-updated', (t.getMonth() + 1) + '월 ' + t.getDate() + '일 ' + mm + ':' + hh + ' 기준');
      return;
    }
    setText('stat-updated', '–');
  }

  function voteLabel(votes) {
    var v = votes || {};
    return { up: Number(v.up) || 0, mid: Number(v.mid) || 0, down: Number(v.down) || 0 };
  }

  function cardHtml(v, rank) {
    var g = gradeInfo(v.grade);
    var votes = voteLabel(v.votes);
    var my = myVotes[v.id] || '';
    var idx = v.index == null ? '–' : formatIndex(v.index);
    var idxClass = v.index == null ? 'vc-index is-unknown' : (v.index >= RISING_INDEX ? 'vc-index is-hot' : 'vc-index');
    var subText = v.subscribers ? '구독자 ' + formatCount(v.subscribers) : '구독자 –';
    var metaLine = [
      escapeHtml(v.channelTitle || '채널 정보 없음'),
      escapeHtml(subText),
      '조회수 ' + formatNumber(v.views),
      v.publishedText ? escapeHtml(v.publishedText) : '',
    ].filter(Boolean).join(' · ');
    var kindTag = v.isShorts ? '<span class="vc-tag vc-tag-shorts">쇼츠</span>' : (v.lengthText ? '<span class="vc-tag">' + escapeHtml(v.lengthText) + '</span>' : '');
    var catTag = v.category && v.category !== '전체' ? '<span class="vc-tag vc-tag-cat">' + escapeHtml(v.category) + '</span>' : '';
    var kw = (v.keywords || []).slice(0, 4).map(function (k) { return '<span class="kw-chip">#' + escapeHtml(k) + '</span>'; }).join('');
    var saved = isSaved(v.id);
    return (
      '<article class="video-card" data-id="' + escapeHtml(v.id) + '" data-kind="' + (v.isShorts ? 'shorts' : 'long') + '" data-cat="' + escapeHtml(v.category || '전체') + '">' +
        '<div class="vc-thumb">' +
          '<a class="vc-thumb-link" href="' + escapeHtml(v.url) + '" target="_blank" rel="noopener noreferrer" aria-label="' + escapeHtml(v.title) + '">' +
            '<img src="' + escapeHtml(youtubeThumb(v.id)) + '" alt="" loading="lazy" width="480" height="360">' +
            '<span class="vc-play" aria-hidden="true">▶</span>' +
          '</a>' +
          '<span class="vc-rank">' + rank + '</span>' +
          '<span class="' + idxClass + '">' + escapeHtml(idx) + '</span>' +
          kindTag + catTag +
        '</div>' +
        '<div class="vc-body">' +
          '<h3 class="vc-title"><a href="' + escapeHtml(v.url) + '" target="_blank" rel="noopener noreferrer">' + escapeHtml(v.title) + '</a></h3>' +
          '<p class="vc-meta">' + metaLine + '</p>' +
          '<p class="vc-toast" role="status"></p>' +
          '<p class="vc-grade"><span class="grade-pill" data-grade="' + escapeHtml(v.grade || 'CALM') + '">' + (v.grade ? GRADE_EMOJI[v.grade] + ' ' + escapeHtml(g.label) : '구독자 미확인') + '</span>' +
            (v.index != null ? '<span class="vc-index-cap">조회수 ÷ 구독자 = ' + Number(v.index).toFixed(2) + '</span>' : '<span class="vc-index-cap">구독자 수를 확인하면 떡상 지수가 표시돼요</span>') +
          '</p>' +
          (kw ? '<div class="kw-row">' + kw + '</div>' : '') +
          '<div class="vc-actions">' +
            '<button type="button" class="btn-mini js-copy" data-id="' + escapeHtml(v.id) + '">📋 키워드 복사</button>' +
            '<a class="btn-mini" href="' + escapeHtml(v.kwUrl || ('https://kw.1yeol.com/?q=' + encodeURIComponent((v.keywords && v.keywords[0]) || v.title))) + '" target="_blank" rel="noopener noreferrer">🔍 키워드 판독</a>' +
            '<a class="btn-mini btn-mini-ghost" href="' + escapeHtml(v.url) + '" target="_blank" rel="noopener noreferrer">▶ 보기</a>' +
            '<button type="button" class="btn-mini js-save' + (saved ? ' is-on' : '') + '" data-id="' + escapeHtml(v.id) + '" aria-pressed="' + (saved ? 'true' : 'false') + '" title="' + (saved ? '수집 해제' : '수집하기') + '">🔖 <span class="sr-save-label">' + (saved ? '수집됨' : '수집') + '</span></button>' +
          '</div>' +
          '<div class="vc-votes" data-id="' + escapeHtml(v.id) + '">' +
            '<button type="button" class="vote-btn' + (my === 'up' ? ' is-mine' : '') + '" data-vote="up">🔥 떡상각 <b>' + votes.up + '</b></button>' +
            '<button type="button" class="vote-btn' + (my === 'mid' ? ' is-mine' : '') + '" data-vote="mid">👀 지켜봐 <b>' + votes.mid + '</b></button>' +
            '<button type="button" class="vote-btn' + (my === 'down' ? ' is-mine' : '') + '" data-vote="down">💤 글쎄 <b>' + votes.down + '</b></button>' +
          '</div>' +
          '<details class="vc-comments" data-id="' + escapeHtml(v.id) + '">' +
            '<summary>💬 한줄 댓글 <b class="cc-count">' + (Number(v.commentCount) || 0) + '</b></summary>' +
            '<div class="cc-body">' +
              '<ul class="cc-list"><li class="cc-loading">불러오는 중…</li></ul>' +
              '<form class="cc-form" autocomplete="off">' +
                '<input class="cc-nick" type="text" maxlength="12" placeholder="닉네임(선택)" aria-label="닉네임">' +
                '<input class="cc-text" type="text" maxlength="120" placeholder="한줄 댓글을 남겨 보세요 (2~120자)" aria-label="한줄 댓글" required>' +
                '<input class="cc-pw" type="password" inputmode="numeric" maxlength="4" pattern="[0-9]{4}" placeholder="삭제용 4자리 비번" aria-label="삭제용 4자리 비밀번호" required>' +
                '<button type="submit" class="cc-submit">등록</button>' +
              '</form>' +
              '<p class="cc-msg" role="status"></p>' +
            '</div>' +
          '</details>' +
        '</div>' +
      '</article>'
    );
  }

  function renderGrid() {
    var grid = $('video-grid');
    if (!grid) return;
    var list = filterVideos(state.videos, state);
    var html = '';
    for (var i = 0; i < list.length; i++) html += cardHtml(list[i], i + 1);
    grid.innerHTML = html;
    setText('radar-count', formatNumber(list.length) + '개');
    var empty = $('radar-empty');
    if (empty) empty.hidden = list.length > 0;
    var meta = $('radar-meta');
    if (meta) {
      var st = state.meta || {};
      var src = st.source === 'youtube_api' ? 'YouTube Data API v3' : '유튜브 공개 데이터';
      var apiNote = st.youtubeApi && st.youtubeApi !== 'ok' && st.youtubeApi !== 'not_configured' ? ' · YouTube API 상태: ' + st.youtubeApi : '';
      var cachedNote = st.cached ? ' · 캐시' : ' · 방금 갱신';
      meta.textContent = src + ' 기준' + apiNote + cachedNote + ' · 1시간마다 자동 갱신';
    }
  }

  function renderNews(news) {
    var ul = $('news-list');
    if (!ul) return;
    var list = Array.isArray(news) ? news : [];
    if (!list.length) {
      ul.innerHTML = '';
      var e = $('news-empty');
      if (e) e.hidden = false;
      return;
    }
    var e2 = $('news-empty');
    if (e2) e2.hidden = true;
    ul.innerHTML = list.map(function (n) {
      return (
        '<li class="news-item">' +
          '<a href="' + escapeHtml(n.link) + '" target="_blank" rel="noopener noreferrer">' + escapeHtml(n.title) + '</a>' +
          (n.description ? '<p>' + escapeHtml(n.description) + '</p>' : '') +
        '</li>'
      );
    }).join('');
  }

  function renderAll(meta) {
    state.meta = meta;
    state.videos = meta.videos || [];
    renderStats(meta, meta.stats || {});
    renderGrid();
    renderNews(meta.news || []);
  }

  // ── API 통신 ──

  function apiFetch(url, options) {
    return fetch(url, options).then(function (res) {
      return res.json().catch(function () { return { ok: false, error: 'bad_json' }; }).then(function (data) {
        return { status: res.status, data: data };
      });
    });
  }

  function loadRadar() {
    var err = $('radar-error');
    if (err) err.hidden = true;
    var meta = $('radar-meta');
    if (meta) meta.textContent = '불러오는 중…';
    return apiFetch('/api/radar').then(function (r) {
      if (!r.data || !r.data.ok) {
        if (err) {
          err.textContent = (r.data && r.data.message) || '데이터를 불러오지 못했어요. 잠시 후 다시 시도해 주세요.';
          err.hidden = false;
        }
        if (meta) meta.textContent = '불러오기 실패';
        return;
      }
      renderAll(r.data);
    }).catch(function () {
      if (err) {
        err.textContent = '네트워크 오류가 발생했어요. 잠시 후 다시 시도해 주세요.';
        err.hidden = false;
      }
      if (meta) meta.textContent = '불러오기 실패';
    });
  }

  // ── 영상 찾기(키워드 검색) ──

  function showSearchError(msg) {
    var el = $('search-error');
    if (!el) return;
    el.textContent = msg;
    el.hidden = false;
  }

  function hideSearchError() {
    var el = $('search-error');
    if (el) el.hidden = true;
  }

  function setSearchBusy(on) {
    var btn = $('search-submit');
    if (btn) {
      btn.disabled = Boolean(on);
      btn.textContent = on ? '찾는 중…' : '찾기';
    }
  }

  function showSkeleton(on) {
    var sk = $('search-skeleton');
    if (sk) sk.hidden = !on;
    var grid = $('search-grid');
    if (grid) grid.hidden = Boolean(on);
  }

  function skeletonCards(n) {
    var html = '';
    for (var i = 0; i < n; i++) {
      html += '<div class="sk-card" aria-hidden="true"><div class="sk-thumb"></div><div class="sk-line sk-w60"></div><div class="sk-line sk-w90"></div><div class="sk-line sk-w40"></div></div>';
    }
    return html;
  }

  function readSearchControls() {
    var regionEl = $('search-region');
    var periodEl = $('search-period');
    var formatEl = $('search-format');
    var sortEl = $('search-sort');
    if (regionEl && regionEl.value) state.search.region = regionEl.value;
    if (periodEl && periodEl.value) state.search.period = Number(periodEl.value);
    if (formatEl && formatEl.value) state.search.format = formatEl.value;
    if (sortEl && sortEl.value) state.search.sort = sortEl.value;
    var chips = document.querySelectorAll('#search-grade-filters .gf-chip');
    for (var i = 0; i < chips.length; i++) {
      var gf = chips[i].getAttribute('data-gf');
      var on = chips[i].getAttribute('aria-pressed') === 'true';
      if (gf === 'perf-good') state.search.perfGood = on;
      if (gf === 'contrib-good') state.search.contribGood = on;
      if (gf === 'small') state.search.small = on;
    }
  }

  function updateSearchSummary(shownCount) {
    var st = state.search;
    var meta = state.searchMeta;
    var regionLabel = { KR: '한국', US: '미국', JP: '일본' }[st.region] || st.region;
    var periodLabel = { 7: '최근 7일', 30: '최근 30일', 365: '최근 1년', 0: '전체 기간' }[Number(st.period)] || '';
    var sm = $('search-summary');
    if (sm) {
      sm.textContent = (st.q ? '“' + st.q + '”' : '') + ' · ' + regionLabel + ' · ' + periodLabel
        + ' · ' + formatNumber(shownCount) + '개 표시' + (meta && meta.count != null ? ' (수집 ' + formatNumber(meta.count) + '개)' : '');
    }
    var mt = $('search-meta');
    if (!mt) return;
    if (!meta) {
      mt.textContent = state.loading ? '불러오는 중…' : '';
      return;
    }
    var parts = ['공식 YouTube Data API v3 실시간 지표'];
    parts.push(meta.cached ? (meta.stale ? '캐시(임시)' : '캐시') : '방금 갱신');
    if (meta.generatedAt) parts.push(formatDateTimeKst(meta.generatedAt) + ' 기준');
    parts.push('결과 ' + SEARCH_TTL_LABEL + ' 캐시');
    if (meta.quota && meta.quota.searchDailyLimit) {
      parts.push('오늘 무료 검색 ' + Number(meta.quota.searchUsedToday || 0) + '/' + Number(meta.quota.searchDailyLimit) + '회');
    }
    if (meta.stale && meta.notice) parts.push(meta.notice);
    mt.textContent = parts.join(' · ');
  }

  function renderSearchGrid() {
    var grid = $('search-grid');
    if (!grid) return;
    var st = state.search;
    var list = filterSearchResults(state.results, st);
    var html = '';
    for (var i = 0; i < list.length; i++) html += resultCardHtml(list[i], { rank: i + 1, saved: isSaved(list[i].id) });
    grid.innerHTML = html;
    var empty = $('search-empty');
    if (empty) {
      if (list.length === 0) {
        empty.hidden = false;
        if (!state.results.length) {
          empty.textContent = st.q ? ('“' + st.q + '”에 대한 검색 결과가 없어요. 다른 검색어나 기간을 골라 보세요.') : '검색어를 입력하면 유튜브 영상을 찾아 성과도·기여도로 분석해 드려요.';
        } else {
          empty.textContent = '지금 필터에 맞는 영상이 없어요. 필터를 풀거나 다른 정렬을 골라 보세요.';
        }
      } else {
        empty.hidden = true;
      }
    }
    updateSearchSummary(list.length);
  }

  function updateSearchUrl() {
    try {
      if (!global.history || !global.history.replaceState) return;
      var st = state.search;
      var parts = ['q=' + encodeURIComponent(st.q)];
      if (st.region !== 'KR') parts.push('region=' + encodeURIComponent(st.region));
      if (Number(st.period) !== 365) parts.push('period=' + encodeURIComponent(String(st.period)));
      if (st.format !== 'all') parts.push('format=' + encodeURIComponent(st.format));
      if (st.sort !== 'performance') parts.push('sort=' + encodeURIComponent(st.sort));
      global.history.replaceState(null, '', '/?' + parts.join('&'));
    } catch (e) { /* noop */ }
  }

  function finishSearch(reqId, ok) {
    if (reqId !== searchReqId) return;
    state.loading = false;
    setSearchBusy(false);
    showSkeleton(false);
    var grid = $('search-grid');
    if (grid) grid.hidden = false;
    if (!ok) updateSearchSummary(0);
  }

  function fetchSearch(updateUrlFlag) {
    var st = state.search;
    if (!st.q) {
      showSearchError('검색어를 입력해 주세요.');
      var input = $('search-input');
      if (input && input.focus) input.focus();
      return;
    }
    var reqId = ++searchReqId;
    state.loading = true;
    state.results = [];
    state.searchMeta = null;
    hideSearchError();
    var gridEl = $('search-grid');
    if (gridEl) gridEl.innerHTML = '';
    setSearchBusy(true);
    var empty = $('search-empty');
    if (empty) empty.hidden = true;
    showSkeleton(true);
    var sk = $('search-skeleton');
    if (sk && !sk.innerHTML) sk.innerHTML = skeletonCards(6);
    setText('search-meta', '불러오는 중…');
    setText('search-summary', '“' + st.q + '” 검색 중…');
    var qs = 'q=' + encodeURIComponent(st.q) + '&region=' + encodeURIComponent(st.region)
      + '&period=' + encodeURIComponent(String(st.period)) + '&max=30';
    apiFetch('/api/search?' + qs).then(function (r) {
      if (reqId !== searchReqId) return;
      if (!r.data || !r.data.ok) {
        showSearchError((r.data && r.data.message) || '검색 결과를 불러오지 못했어요. 잠시 후 다시 시도해 주세요.');
        state.results = [];
        state.searchMeta = null;
        finishSearch(reqId, false);
        return;
      }
      state.results = Array.isArray(r.data.results) ? r.data.results : [];
      state.searchMeta = r.data;
      renderSearchGrid();
      if (updateUrlFlag) updateSearchUrl();
      finishSearch(reqId, true);
    }).catch(function () {
      if (reqId !== searchReqId) return;
      showSearchError('네트워크 오류가 발생했어요. 잠시 후 다시 시도해 주세요.');
      state.results = [];
      state.searchMeta = null;
      finishSearch(reqId, false);
    });
  }

  function startSearch(q) {
    var nq = String(q == null ? '' : q).replace(/\s+/g, ' ').trim().slice(0, 80);
    if (!nq) {
      showSearchError('검색어를 입력해 주세요.');
      return;
    }
    state.search.q = nq;
    var input = $('search-input');
    if (input) input.value = nq;
    hideSearchError();
    fetchSearch(true);
  }

  // ── 수집한 영상 (localStorage) ──

  function loadSaved() {
    var list = [];
    try {
      var raw = JSON.parse(global.localStorage.getItem(SAVED_KEY) || '[]');
      if (Array.isArray(raw)) {
        list = raw.filter(function (x) { return x && typeof x.id === 'string' && isValidVideoId(x.id); });
      }
    } catch (e) {
      list = [];
    }
    state.saved = list;
  }

  function persistSaved() {
    try {
      global.localStorage.setItem(SAVED_KEY, JSON.stringify(state.saved));
    } catch (e) { /* 저장 공간 부족·시크릿 모드는 조용히 무시 */ }
  }

  function isSaved(id) {
    for (var i = 0; i < state.saved.length; i++) if (state.saved[i].id === id) return true;
    return false;
  }

  function findVideo(id) {
    var i;
    for (i = 0; i < state.results.length; i++) if (state.results[i].id === id) return state.results[i];
    for (i = 0; i < state.saved.length; i++) if (state.saved[i].id === id) return state.saved[i];
    for (i = 0; i < state.videos.length; i++) if (state.videos[i].id === id) return state.videos[i];
    return null;
  }

  function normalizeSaved(v, from) {
    var perf = v.performance != null ? Number(v.performance) : (v.index != null ? Number(v.index) : null);
    var contrib = v.contribution != null ? Number(v.contribution) : null;
    return {
      id: String(v.id),
      title: String(v.title || ''),
      url: String(v.url || ('https://www.youtube.com/watch?v=' + v.id)),
      thumbnail: v.thumbnail || youtubeThumb(v.id),
      channelId: v.channelId || '',
      channelTitle: v.channelTitle || '',
      channelHandle: v.channelHandle || '',
      publishedAt: v.publishedAt || null,
      publishedText: v.publishedText || '',
      publishedDays: v.publishedDays == null ? null : Number(v.publishedDays),
      views: Number(v.views) || 0,
      likes: v.likes == null ? null : Number(v.likes),
      comments: v.comments == null ? null : Number(v.comments),
      lengthSec: Number(v.lengthSec) || 0,
      lengthText: v.lengthText || (v.lengthSec ? formatDuration(v.lengthSec) : ''),
      isShorts: Boolean(v.isShorts),
      subscribers: v.subscribers == null ? null : Number(v.subscribers),
      channelTotalViews: v.channelTotalViews == null ? null : Number(v.channelTotalViews),
      channelVideoCount: v.channelVideoCount == null ? null : Number(v.channelVideoCount),
      avgChannelViews: v.avgChannelViews == null ? null : Number(v.avgChannelViews),
      channelPublishedAt: v.channelPublishedAt || null,
      subscriberConversion: v.subscriberConversion == null ? null : Number(v.subscriberConversion),
      performance: perf,
      contribution: contrib,
      performanceTier: v.performanceTier || perfTier(perf),
      contributionTier: v.contributionTier || contribTier(contrib),
      viewsPerHour: v.viewsPerHour == null ? null : Number(v.viewsPerHour),
      viewsPerDay: v.viewsPerDay == null ? null : Number(v.viewsPerDay),
      likeRate: v.likeRate == null ? null : Number(v.likeRate),
      keywords: Array.isArray(v.keywords) ? v.keywords.slice(0, 6) : [],
      kwUrl: safeKwUrl(v),
      savedAt: new Date().toISOString(),
      savedFrom: from || '',
    };
  }

  function updateSavedUi() {
    var n = state.saved.length;
    setText('saved-count', String(n));
    setText('saved-total', formatNumber(n));
    var all = document.querySelectorAll('.js-save');
    for (var i = 0; i < all.length; i++) {
      var b = all[i];
      var id = b.getAttribute('data-id');
      var on = isSaved(id);
      b.classList.toggle('is-on', on);
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
      b.setAttribute('title', on ? '수집 해제' : '수집하기');
      var lbl = b.querySelector('.sr-save-label');
      if (lbl) lbl.textContent = on ? '수집됨' : '수집';
    }
    var modalBtn = document.querySelector('.js-modal-save');
    if (modalBtn) {
      var mid = modalBtn.getAttribute('data-id');
      var mon = isSaved(mid);
      modalBtn.classList.toggle('is-on', mon);
      modalBtn.setAttribute('aria-pressed', mon ? 'true' : 'false');
      modalBtn.textContent = '🔖 ' + (mon ? '수집됨' : '수집하기');
    }
  }

  function renderSavedGrid() {
    var grid = $('saved-grid');
    if (!grid) return;
    var html = '';
    for (var i = 0; i < state.saved.length; i++) html += resultCardHtml(state.saved[i], { rank: 0, saved: true });
    grid.innerHTML = html;
    var empty = $('saved-empty');
    if (empty) empty.hidden = state.saved.length > 0;
    setText('saved-meta', state.saved.length
      ? '총 ' + formatNumber(state.saved.length) + '개 · 이 브라우저(localStorage)에만 저장 · 서버로 보내지 않아요'
      : '');
    updateSavedUi();
  }

  function toggleSavedById(id, context) {
    if (!id) return;
    var idx = -1;
    for (var i = 0; i < state.saved.length; i++) {
      if (state.saved[i].id === id) { idx = i; break; }
    }
    if (idx >= 0) {
      state.saved.splice(idx, 1);
      persistSaved();
      if (state.tab === 'saved') renderSavedGrid();
      else updateSavedUi();
      showToast('수집을 해제했어요.');
      return;
    }
    var v = findVideo(id);
    if (!v) return;
    var from = context === 'search' ? (state.search.q || '영상 찾기') : context === 'saved' ? '수집함' : '급상승';
    state.saved.unshift(normalizeSaved(v, from));
    persistSaved();
    if (state.tab === 'saved') renderSavedGrid();
    else updateSavedUi();
    showToast('수집한 영상에 저장했어요 🔖');
  }

  function kstStamp() {
    var d = new Date(Date.now() + 9 * 3600 * 1000);
    return '' + d.getUTCFullYear() + pad2(d.getUTCMonth() + 1) + pad2(d.getUTCDate());
  }

  function downloadFile(filename, content, mime) {
    try {
      var blob = new Blob([content], { type: mime });
      var url = URL.createObjectURL(blob);
      var a = document.createElement('a');
      a.href = url;
      a.download = filename;
      a.style.display = 'none';
      document.body.appendChild(a);
      a.click();
      document.body.removeChild(a);
      setTimeout(function () { try { URL.revokeObjectURL(url); } catch (e) { /* noop */ } }, 1500);
    } catch (e) {
      showToast('내보내기에 실패했어요.');
    }
  }

  function exportSavedJson() {
    if (!state.saved.length) { showToast('먼저 영상을 수집해 주세요.'); return; }
    var payload = { site: 'trend.1yeol.com', exportedAt: new Date().toISOString(), count: state.saved.length, items: state.saved };
    downloadFile('trend-saved-videos-' + kstStamp() + '.json', JSON.stringify(payload, null, 2), 'application/json');
    showToast('JSON 파일로 내보냈어요.');
  }

  function exportSavedCsv() {
    if (!state.saved.length) { showToast('먼저 영상을 수집해 주세요.'); return; }
    downloadFile('trend-saved-videos-' + kstStamp() + '.csv', buildSavedCsv(state.saved), 'text/csv;charset=utf-8');
    showToast('CSV 파일로 내보냈어요.');
  }

  function clearSaved() {
    if (!state.saved.length) { showToast('비울 수집 영상이 없어요.'); return; }
    if (global.confirm && !global.confirm('수집한 영상을 모두 비울까요? (되돌릴 수 없어요)')) return;
    state.saved = [];
    persistSaved();
    renderSavedGrid();
    showToast('수집한 영상을 비웠어요.');
  }

  // ── 상세 모달 ──

  function openModal(v) {
    if (!v) return;
    modalVideo = v;
    channelReqId++;
    var content = $('modal-content');
    if (content) content.innerHTML = modalHtml(v);
    var backdrop = $('modal-backdrop');
    if (backdrop) backdrop.hidden = false;
    if (document.body && document.body.classList) document.body.classList.add('modal-open');
    var close = $('modal-close');
    if (close && close.focus) {
      try { close.focus(); } catch (e) { /* noop */ }
    }
  }

  function closeModal() {
    modalVideo = null;
    channelReqId++;
    var backdrop = $('modal-backdrop');
    if (backdrop) backdrop.hidden = true;
    if (document.body && document.body.classList) document.body.classList.remove('modal-open');
  }

  function loadChannelPopular(channelId) {
    if (!isValidChannelId(channelId)) return;
    var reqId = ++channelReqId;
    var box = $('modal-channel-result');
    if (!box) return;
    box.innerHTML = '<p class="cc-loading">채널 인기 영상을 불러오는 중…</p>';
    apiFetch('/api/channel?id=' + encodeURIComponent(channelId)).then(function (r) {
      if (reqId !== channelReqId) return;
      if (!r.data || !r.data.ok) {
        box.innerHTML = '<p class="cc-empty">' + escapeHtml((r.data && r.data.message) || '채널 정보를 불러오지 못했어요.') + '</p>';
        return;
      }
      box.innerHTML = channelPopularHtml(r.data);
    }).catch(function () {
      if (reqId !== channelReqId) return;
      box.innerHTML = '<p class="cc-empty">네트워크 오류가 발생했어요. 잠시 후 다시 시도해 주세요.</p>';
    });
  }

  // ── 레이더 투표·댓글 (기존 기능 유지) ──

  function updateVoteUi(videoId, votes, mine) {
    var wrap = document.querySelector('.vc-votes[data-id="' + videoId + '"]');
    if (!wrap) return;
    ['up', 'mid', 'down'].forEach(function (k) {
      var b = wrap.querySelector('.vote-btn[data-vote="' + k + '"]');
      if (!b) return;
      var n = b.querySelector('b');
      if (n) n.textContent = String((votes && votes[k]) || 0);
      b.classList.toggle('is-mine', mine === k);
    });
  }

  function handleVoteClick(btn) {
    var wrap = btn.closest('.vc-votes');
    if (!wrap) return;
    var videoId = wrap.getAttribute('data-id');
    var vote = btn.getAttribute('data-vote');
    btn.disabled = true;
    apiFetch('/api/vote', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ videoId: videoId, vote: vote }),
    }).then(function (r) {
      btn.disabled = false;
      if (r.data && r.data.ok) {
        updateVoteUi(videoId, r.data.votes, r.data.myVote);
        myVotes[videoId] = r.data.myVote;
        try { localStorage.setItem('tr_my_votes', JSON.stringify(myVotes)); } catch (e) { /* noop */ }
        var v = state.videos.filter(function (x) { return x.id === videoId; })[0];
        if (v) v.votes = r.data.votes;
      } else {
        setCardMsg(wrap.closest('.video-card'), (r.data && r.data.message) || '투표를 저장하지 못했어요.');
      }
    }).catch(function () {
      btn.disabled = false;
    });
  }

  function setCardMsg(card, text) {
    if (!card) return;
    var toast = card.querySelector('.vc-toast');
    if (toast) {
      toast.textContent = text;
      toast.classList.add('is-show');
    }
  }

  function commentItemHtml(c) {
    return (
      '<li class="cc-item" data-cid="' + escapeHtml(c.id) + '">' +
        '<span class="cc-item-nick">' + escapeHtml(c.nickname) + '</span>' +
        '<span class="cc-item-body">' + escapeHtml(c.body) + '</span>' +
        '<button type="button" class="cc-del" data-cid="' + escapeHtml(c.id) + '" title="삭제">✕</button>' +
      '</li>'
    );
  }

  function renderComments(details, comments, count) {
    var list = details.querySelector('.cc-list');
    var cnt = details.querySelector('.cc-count');
    if (cnt) cnt.textContent = String(count == null ? comments.length : count);
    if (!comments.length) {
      list.innerHTML = '<li class="cc-empty">아직 댓글이 없어요. 첫 한줄 댓글을 남겨 보세요!</li>';
      return;
    }
    list.innerHTML = comments.map(commentItemHtml).join('');
  }

  function loadComments(details) {
    var videoId = details.getAttribute('data-id');
    if (!videoId) return;
    var list = details.querySelector('.cc-list');
    if (list) list.innerHTML = '<li class="cc-loading">불러오는 중…</li>';
    apiFetch('/api/comments?videoId=' + encodeURIComponent(videoId)).then(function (r) {
      if (r.data && r.data.ok) renderComments(details, r.data.comments || [], r.data.count);
      else if (list) list.innerHTML = '<li class="cc-empty">댓글을 불러오지 못했어요.</li>';
    }).catch(function () {
      if (list) list.innerHTML = '<li class="cc-empty">댓글을 불러오지 못했어요.</li>';
    });
  }

  function submitComment(form) {
    var details = form.closest('.vc-comments');
    var card = form.closest('.video-card');
    var videoId = details.getAttribute('data-id');
    var nickEl = form.querySelector('.cc-nick');
    var textEl = form.querySelector('.cc-text');
    var pwEl = form.querySelector('.cc-pw');
    var msg = details.querySelector('.cc-msg');
    var payload = {
      videoId: videoId,
      nickname: nickEl ? nickEl.value : '',
      body: textEl ? textEl.value : '',
      password: pwEl ? pwEl.value : '',
    };
    if (msg) { msg.classList.remove('is-show'); msg.textContent = ''; }
    if (!/^[0-9]{4}$/.test(payload.password)) {
      if (msg) { msg.textContent = '삭제용 4자리 비밀번호를 숫자로 입력해 주세요.'; msg.classList.add('is-show'); }
      return;
    }
    apiFetch('/api/comments', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }).then(function (r) {
      if (r.data && r.data.ok) {
        if (textEl) textEl.value = '';
        if (pwEl) pwEl.value = '';
        if (msg) { msg.textContent = '등록했어요!'; msg.classList.add('is-show'); }
        loadComments(details);
        var cnt = details.querySelector('.cc-count');
        if (cnt) cnt.textContent = String(r.data.commentCount || 0);
        var v = state.videos.filter(function (x) { return x.id === videoId; })[0];
        if (v) v.commentCount = r.data.commentCount || 0;
      } else if (msg) {
        msg.textContent = (r.data && r.data.message) || '댓글을 등록하지 못했어요.';
        msg.classList.add('is-show');
      }
    }).catch(function () {
      if (msg) { msg.textContent = '네트워크 오류가 발생했어요.'; msg.classList.add('is-show'); }
    });
    return card;
  }

  function deleteComment(details, cid) {
    var videoId = details.getAttribute('data-id');
    var pw = global.prompt ? global.prompt('등록할 때 정한 4자리 비밀번호를 입력해 주세요.') : null;
    if (pw == null) return;
    var msg = details.querySelector('.cc-msg');
    apiFetch('/api/comments/delete', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ videoId: videoId, id: Number(cid), password: String(pw) }),
    }).then(function (r) {
      if (r.data && r.data.ok) {
        if (msg) { msg.textContent = '삭제했어요.'; msg.classList.add('is-show'); }
        loadComments(details);
      } else if (msg) {
        msg.textContent = (r.data && r.data.message) || '삭제하지 못했어요.';
        msg.classList.add('is-show');
      }
    });
  }

  function copyText(text, card) {
    var done = function (ok) { setCardMsg(card, ok ? '키워드를 복사했어요! 📋' : '복사에 실패했어요.'); };
    if (global.navigator && navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text).then(function () { done(true); }, function () { done(false); });
      return;
    }
    try {
      var ta = document.createElement('textarea');
      ta.value = text;
      document.body.appendChild(ta);
      ta.select();
      var ok = document.execCommand('copy');
      document.body.removeChild(ta);
      done(ok);
    } catch (e) {
      done(false);
    }
  }

  // ── 탭 ──

  function switchTab(name) {
    if (['finder', 'hot', 'saved'].indexOf(name) < 0) name = 'finder';
    state.tab = name;
    var panels = document.querySelectorAll('.tab-panel');
    for (var i = 0; i < panels.length; i++) {
      panels[i].hidden = panels[i].getAttribute('data-panel') !== name;
    }
    var btns = document.querySelectorAll('.tab-btn');
    for (var j = 0; j < btns.length; j++) {
      var on = btns[j].getAttribute('data-tab') === name;
      btns[j].classList.toggle('is-active', on);
      btns[j].setAttribute('aria-selected', on ? 'true' : 'false');
    }
    if (name === 'hot' && !state.radarLoaded) {
      state.radarLoaded = true;
      loadRadar();
    }
    if (name === 'saved') renderSavedGrid();
  }

  // ── 이벤트 ──

  function handleGridClick(ev, context) {
    var t = ev.target;
    if (!t || !t.closest) return;
    var saveBtn = t.closest('.js-save');
    if (saveBtn) {
      ev.preventDefault();
      ev.stopPropagation();
      toggleSavedById(saveBtn.getAttribute('data-id'), context);
      return;
    }
    var copyKw = t.closest('.js-copy');
    if (copyKw) {
      var cid = copyKw.getAttribute('data-id');
      var cv = findVideo(cid);
      if (cv) copyText(buildCopyText(cv), copyKw.closest('.video-card'));
      return;
    }
    var copyTitleBtn = t.closest('.js-copy-title');
    if (copyTitleBtn) {
      var ctitle = copyTitleBtn.closest('.sr-card');
      var tv = ctitle ? findVideo(ctitle.getAttribute('data-id')) : null;
      if (tv) copyTextGeneric(tv.title, '제목을 복사했어요! 📋');
      return;
    }
    var detailBtn = t.closest('.js-detail');
    if (detailBtn) {
      var dcard = detailBtn.closest('.sr-card');
      var dv = dcard ? findVideo(dcard.getAttribute('data-id')) : null;
      if (dv) openModal(dv);
      return;
    }
    if (context === 'search' || context === 'saved') {
      var card = t.closest('.sr-card');
      if (card && !t.closest('a') && !t.closest('button')) {
        var v = findVideo(card.getAttribute('data-id'));
        if (v) openModal(v);
      }
      return;
    }
    // 급상승(레이더) 전용
    var voteBtn = t.closest('.vote-btn');
    if (voteBtn) { handleVoteClick(voteBtn); return; }
    var delBtn = t.closest('.cc-del');
    if (delBtn) {
      var d = delBtn.closest('.vc-comments');
      if (d) deleteComment(d, delBtn.getAttribute('data-cid'));
      return;
    }
  }

  function bindEvents() {
    // 탭
    var tabBtns = document.querySelectorAll('.tab-btn');
    for (var t = 0; t < tabBtns.length; t++) {
      tabBtns[t].addEventListener('click', function () { switchTab(this.getAttribute('data-tab')); });
    }
    var tabLinks = document.querySelectorAll('[data-tab-link]');
    for (var l = 0; l < tabLinks.length; l++) {
      tabLinks[l].addEventListener('click', function (ev) {
        ev.preventDefault();
        switchTab(this.getAttribute('data-tab-link'));
        var anchor = $('tabbar');
        if (anchor && anchor.scrollIntoView) {
          try { anchor.scrollIntoView({ behavior: 'smooth', block: 'start' }); } catch (e) { anchor.scrollIntoView(); }
        }
      });
    }

    // 영상 찾기 폼
    var form = $('search-form');
    if (form) {
      form.addEventListener('submit', function (ev) {
        ev.preventDefault();
        var input = $('search-input');
        startSearch(input ? input.value : '');
      });
    }
    var presets = $('preset-chips');
    if (presets) {
      presets.addEventListener('click', function (ev) {
        var b = ev.target.closest ? ev.target.closest('.preset-chip') : null;
        if (!b) return;
        startSearch(b.getAttribute('data-q'));
      });
    }
    var regionEl = $('search-region');
    var periodEl = $('search-period');
    var onQueryControl = function () {
      readSearchControls();
      if (state.search.q) fetchSearch(true);
    };
    if (regionEl) regionEl.addEventListener('change', onQueryControl);
    if (periodEl) periodEl.addEventListener('change', onQueryControl);
    var formatEl = $('search-format');
    if (formatEl) formatEl.addEventListener('change', function () { readSearchControls(); renderSearchGrid(); updateSearchUrl(); });
    var sortEl = $('search-sort');
    if (sortEl) sortEl.addEventListener('change', function () { readSearchControls(); renderSearchGrid(); updateSearchUrl(); });
    var gf = $('search-grade-filters');
    if (gf) {
      gf.addEventListener('click', function (ev) {
        var b = ev.target.closest ? ev.target.closest('.gf-chip') : null;
        if (!b) return;
        var on = b.getAttribute('aria-pressed') !== 'true';
        b.setAttribute('aria-pressed', on ? 'true' : 'false');
        b.classList.toggle('is-active', on);
        readSearchControls();
        renderSearchGrid();
      });
    }

    // 결과 그리드 (검색·수집·레이더)
    var sgrid = $('search-grid');
    if (sgrid) sgrid.addEventListener('click', function (ev) { handleGridClick(ev, 'search'); });
    var savedGrid = $('saved-grid');
    if (savedGrid) savedGrid.addEventListener('click', function (ev) { handleGridClick(ev, 'saved'); });

    var grid = $('video-grid');
    if (grid) {
      grid.addEventListener('click', function (ev) { handleGridClick(ev, 'radar'); });
      grid.addEventListener('submit', function (ev) {
        var cf = ev.target.closest ? ev.target.closest('.cc-form') : null;
        if (cf) { ev.preventDefault(); submitComment(cf); }
      });
      grid.addEventListener('toggle', function (ev) {
        var d = ev.target;
        if (d && d.classList && d.classList.contains('vc-comments') && d.open) loadComments(d);
      }, true);
    }

    // 수집한 영상 내보내기·비우기
    var ej = $('saved-export-json');
    if (ej) ej.addEventListener('click', exportSavedJson);
    var ec = $('saved-export-csv');
    if (ec) ec.addEventListener('click', exportSavedCsv);
    var clr = $('saved-clear');
    if (clr) clr.addEventListener('click', clearSaved);

    // 모달
    var close = $('modal-close');
    if (close) close.addEventListener('click', closeModal);
    var backdrop = $('modal-backdrop');
    if (backdrop) {
      backdrop.addEventListener('click', function (ev) {
        if (ev.target === backdrop) closeModal();
      });
    }
    var content = $('modal-content');
    if (content) {
      content.addEventListener('click', function (ev) {
        var t = ev.target;
        if (!t || !t.closest) return;
        if (t.closest('.js-modal-copy')) {
          if (modalVideo) copyTextGeneric(modalVideo.title, '제목을 복사했어요! 📋');
          return;
        }
        if (t.closest('.js-modal-save')) {
          if (modalVideo) toggleSavedById(modalVideo.id, 'modal');
          return;
        }
        var chBtn = t.closest('.js-channel-popular');
        if (chBtn) {
          loadChannelPopular(chBtn.getAttribute('data-channel-id'));
          return;
        }
      });
    }
    document.addEventListener('keydown', function (ev) {
      if (ev.key === 'Escape' && modalVideo) closeModal();
    });

    // 급상승(레이더) 필터 — 기존 그대로
    var chips = $('kind-chips');
    if (chips) {
      chips.addEventListener('click', function (ev) {
        var b = ev.target.closest ? ev.target.closest('.chip') : null;
        if (!b) return;
        state.kind = b.getAttribute('data-kind') || 'all';
        var all = chips.querySelectorAll('.chip');
        for (var i = 0; i < all.length; i++) {
          var on = all[i] === b;
          all[i].classList.toggle('is-active', on);
          all[i].setAttribute('aria-selected', on ? 'true' : 'false');
        }
        renderGrid();
      });
    }
    var catSel = $('cat-select');
    if (catSel) catSel.addEventListener('change', function () { state.cat = catSel.value || 'all'; renderGrid(); });
    var radarSort = $('sort-select');
    if (radarSort) radarSort.addEventListener('change', function () { state.sort = radarSort.value || 'index'; renderGrid(); });
  }

  function init() {
    try { myVotes = JSON.parse(localStorage.getItem('tr_my_votes') || '{}') || {}; } catch (e) { myVotes = {}; }
    loadSaved();
    bindEvents();
    updateSavedUi();

    var params = null;
    try { params = new URLSearchParams(global.location.search || ''); } catch (e) { params = null; }
    var setSelect = function (id, val) { var el = $(id); if (el) el.value = val; };
    var q = '';
    if (params) {
      q = (params.get('q') || '').trim();
      var region = params.get('region');
      if (region && ['KR', 'US', 'JP'].indexOf(region) >= 0) setSelect('search-region', region);
      var period = params.get('period');
      if (period && ['7', '30', '365', '0'].indexOf(period) >= 0) setSelect('search-period', period);
      var format = params.get('format');
      if (format && ['all', 'long', 'shorts'].indexOf(format) >= 0) setSelect('search-format', format);
      var sort = params.get('sort');
      if (sort && ['performance', 'contribution', 'velocity', 'views', 'subs', 'recent'].indexOf(sort) >= 0) setSelect('search-sort', sort);
    }
    readSearchControls();
    var input = $('search-input');
    if (q) {
      state.search.q = q;
      if (input) input.value = q;
      fetchSearch(true);
    } else {
      state.search.q = DEFAULT_QUERY;
      if (input) input.value = DEFAULT_QUERY;
      fetchSearch(false);
    }
  }

  if (typeof document !== 'undefined') {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
    else init();
  }

  var core = {
    // 기존 TRCore 계약 유지
    escapeHtml: escapeHtml,
    formatNumber: formatNumber,
    formatCount: formatCount,
    formatIndex: formatIndex,
    gradeFor: gradeFor,
    gradeInfo: gradeInfo,
    matchesKind: matchesKind,
    filterVideos: filterVideos,
    buildCopyText: buildCopyText,
    youtubeThumb: youtubeThumb,
    // 뷰트랩 스타일 지표·검색
    PERF_TIER_MIN: PERF_TIER_MIN,
    CONTRIB_TIER_MIN: CONTRIB_TIER_MIN,
    TIER_LABEL: TIER_LABEL,
    TIER_ORDER: TIER_ORDER,
    perfTier: perfTier,
    contribTier: contribTier,
    formatRatio: formatRatio,
    formatSpeed: formatSpeed,
    formatPercent: formatPercent,
    formatDateKst: formatDateKst,
    formatDateTimeKst: formatDateTimeKst,
    formatDuration: formatDuration,
    filterSearchResults: filterSearchResults,
    resultBadgesHtml: resultBadgesHtml,
    resultCardHtml: resultCardHtml,
    modalHtml: modalHtml,
    channelPopularHtml: channelPopularHtml,
    csvCell: csvCell,
    buildSavedCsv: buildSavedCsv,
    normalizeSaved: normalizeSaved,
    safeYoutubeUrl: safeYoutubeUrl,
    safeThumb: safeThumb,
    safeKwUrl: safeKwUrl,
    isValidChannelId: isValidChannelId,
    skeletonCards: skeletonCards,
    SMALL_SEARCH_MAX: SMALL_SEARCH_MAX,
    DEFAULT_QUERY: DEFAULT_QUERY,
  };
  global.TRCore = core;
})(typeof window !== 'undefined' ? window : this);

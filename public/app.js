/* 📺 유튜브 떡상 레이더 (trend.1yeol.com) — 프론트엔드 코어 */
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

  var state = { kind: 'all', cat: 'all', sort: 'index', videos: [], news: [], meta: null, votes: {} };
  var myVotes = {};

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

  // ── 렌더 ──

  var $ = function (id) { return document.getElementById(id); };

  function setText(id, text) {
    var el = $(id);
    if (el) el.textContent = text;
  }

  function renderStats(meta, stats) {
    setText('stat-total', formatNumber(stats.total));
    setText('stat-rising', formatNumber(stats.rising));
    setText('stat-shorts', formatNumber(stats.shorts));
    setText('stat-small', formatNumber(stats.smallChannel));
    var t = meta && meta.generatedAt ? new Date(meta.generatedAt) : null;
    if (t && !isNaN(t.getTime())) {
      var mm = String(t.getHours()).padStart(2, '0');
      var hh = String(t.getMinutes()).padStart(2, '0');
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
    });
  }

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

  function bindEvents() {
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
    var sortSel = $('sort-select');
    if (sortSel) sortSel.addEventListener('change', function () { state.sort = sortSel.value || 'index'; renderGrid(); });

    var grid = $('video-grid');
    if (grid) {
      grid.addEventListener('click', function (ev) {
        var t = ev.target;
        var copyBtn = t.closest ? t.closest('.js-copy') : null;
        if (copyBtn) {
          var id = copyBtn.getAttribute('data-id');
          var v = state.videos.filter(function (x) { return x.id === id; })[0];
          if (v) copyText(buildCopyText(v), copyBtn.closest('.video-card'));
          return;
        }
        var voteBtn = t.closest ? t.closest('.vote-btn') : null;
        if (voteBtn) { handleVoteClick(voteBtn); return; }
        var delBtn = t.closest ? t.closest('.cc-del') : null;
        if (delBtn) {
          var d = delBtn.closest('.vc-comments');
          if (d) deleteComment(d, delBtn.getAttribute('data-cid'));
          return;
        }
      });
      grid.addEventListener('submit', function (ev) {
        var form = ev.target.closest ? ev.target.closest('.cc-form') : null;
        if (form) { ev.preventDefault(); submitComment(form); }
      });
      grid.addEventListener('toggle', function (ev) {
        var d = ev.target;
        if (d && d.classList && d.classList.contains('vc-comments') && d.open) loadComments(d);
      }, true);
    }
  }

  function init() {
    try { myVotes = JSON.parse(localStorage.getItem('tr_my_votes') || '{}') || {}; } catch (e) { myVotes = {}; }
    bindEvents();
    loadRadar();
  }

  if (typeof document !== 'undefined') {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
    else init();
  }

  var core = {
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
  };
  global.TRCore = core;
})(typeof window !== 'undefined' ? window : this);

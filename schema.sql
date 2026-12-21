-- 📺 유튜브 떡상 레이더 (trend.1yeol.com) — Cloudflare D1 schema
-- 무료 플랜 D1 10개 한도가 찼으므로 새 DB를 만들지 않고 kw-analyzer-db 안에 tr_ 접두어 전용 테이블로 분리한다.

-- tr_videos_cache: 레이더 목록(radar:v1)·채널 구독자 캐시(channels:v1) 1시간~7일 캐싱
CREATE TABLE IF NOT EXISTS tr_videos_cache (
  cache_key TEXT PRIMARY KEY,
  payload TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  expires_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tr_videos_cache_expires ON tr_videos_cache(expires_at);

-- tr_votes: 영상별 투표 (IP 원문 대신 'tr-radar:' + SHA-256 16자 해시만, 영상별 1표)
CREATE TABLE IF NOT EXISTS tr_votes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  video_id TEXT NOT NULL,
  client_key TEXT NOT NULL,
  vote TEXT NOT NULL,
  created_at INTEGER NOT NULL
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_tr_votes_video_client ON tr_votes(video_id, client_key);
CREATE INDEX IF NOT EXISTS idx_tr_votes_video ON tr_votes(video_id);

-- tr_comments: 영상별 한줄 댓글 (4자리 비번은 솔트 + SHA-256 해시만 저장, hidden=삭제 표시)
CREATE TABLE IF NOT EXISTS tr_comments (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  video_id TEXT NOT NULL,
  nickname TEXT NOT NULL,
  body TEXT NOT NULL,
  pw_hash TEXT NOT NULL,
  client_key TEXT NOT NULL,
  created_at INTEGER NOT NULL,
  hidden INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_tr_comments_video ON tr_comments(video_id, hidden);

-- tr_rate_events: 속도 제한용 이벤트 기록 (24시간 지난 행은 정리)
CREATE TABLE IF NOT EXISTS tr_rate_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  client_key TEXT NOT NULL,
  created_at INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tr_rate_events_key ON tr_rate_events(client_key, created_at);

-- tr_api_usage: 날짜(KST)별 외부 API 호출 횟수 기록 (운영 모니터링)
CREATE TABLE IF NOT EXISTS tr_api_usage (
  day TEXT NOT NULL,
  source TEXT NOT NULL,
  calls INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (day, source)
);

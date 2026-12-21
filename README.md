# 📺 유튜브 떡상 레이더 (trend.1yeol.com)

한국 유튜브 급상승·쇼츠 영상을 **떡상 지수(조회수 ÷ 구독자)** 로 보여주는 무료 트렌드 레이더.
Cloudflare Pages Functions + D1(`kw-analyzer-db` 안 `tr_` 접두어 테이블) + 정적 프론트.

## 구조
- `data/site_data.json` — 사이트·애드센스 슬롯·한도·등급·FAQ 단일 원본
- `tools/build_static.py` — `tools/index.template.html` → `public/index.html` · `public/data.js`
- `tools/make_og.py` — `public/og-image.png` (1200×630)
- `functions/api/[[path]].js` — API (health·config·radar·vote·comments·comments/delete)
- `local_server.py` — 로컬 SQLite + HTTP 서버 (테스트·미리보기)
- `schema.sql` — D1 `tr_` 테이블 5종 + 인덱스
- `tests/` — 코어·JS·API·UI 테스트

## 빌드·테스트
```bash
python3 tools/build_static.py
python3 tools/make_og.py
python3 tests/test_core.py && python3 tests/test_functions_js.py && python3 tests/test_api.py
LD_LIBRARY_PATH=/workspace/.libs/usr/lib/x86_64-linux-gnu python3 tests/test_ui.py
```

## API
- `GET /api/health` · `GET /api/config`
- `GET /api/radar` — D1 1시간 캐시. `YOUTUBE_API_KEY`가 활성(YouTube Data API v3)이면 우선 사용, 403이면 공개 유튜브 웹(InnerTube 검색)으로 자동 폴백 + 채널 구독자 수 캐시(24h) + 네이버 뉴스 검색.
- `POST /api/vote` `{videoId, vote: up|mid|down}`
- `GET /api/comments?videoId=…` · `POST /api/comments` `{videoId, nickname, body, password(4자리)}` · `POST /api/comments/delete` `{videoId, id, password}`

## Secrets (Cloudflare Pages production)
`YOUTUBE_API_KEY` · `NAVER_CLIENT_ID` · `NAVER_CLIENT_SECRET` (secret_text, 값은 저장소·로그에 없음)

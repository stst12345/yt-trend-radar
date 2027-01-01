# 📺 유튜브 떡상 레이더 (trend.1yeol.com)

키워드로 유튜브 영상을 찾아 **성과도(조회수 ÷ 구독자)** · **기여도(조회수 ÷ 채널 평균 조회수)** 를 5단계 등급(Great·Good·Normal·Bad·Worst)으로 분석하는 무료 바이럴 리서치 도구.
한국 유튜브 급상승·쇼츠 레이더(떡상 지수), 이슈 뉴스, 수집한 영상(JSON·CSV 내보내기)까지 제공한다.
Cloudflare Pages Functions + D1(`kw-analyzer-db` 안 `tr_` 접두어 테이블) + 정적 프론트.

## 구조
- `data/site_data.json` — 사이트·애드센스 슬롯·한도·등급·5단계 등급표·FAQ 단일 원본
- `tools/build_static.py` — `tools/index.template.html` → `public/index.html` · `public/data.js`
- `tools/make_og.py` — `public/og-image.png` (1200×630)
- `functions/api/[[path]].js` — API (health·config·radar·search·channel·vote·comments·comments/delete)
- `public/app.js` — 탭(영상 찾기·급상승·수집한 영상)·검색·모달·채널 분석·북마크(TRCore 순수 함수 노출)
- `local_server.py` — 로컬 SQLite + HTTP 서버 (기존 레이더 경로 테스트·미리보기)
- `schema.sql` — D1 `tr_` 테이블 5종 + 인덱스 (검색·채널 캐시는 `tr_videos_cache` 의 `search:v1:*` / `channel:v2:*` 키 재사용)
- `tests/` — 코어·JS 단위(QuickJS)·API·UI(Playwright) 테스트

## 빌드·테스트
```bash
python3 tools/build_static.py
python3 tests/test_core.py
python3 tests/test_functions_js.py
python3 tests/test_viewtrap_js.py     # 뷰트랩 업그레이드: 기간 파싱·지표·등급·XSS·CSV
python3 tests/test_api.py
LD_LIBRARY_PATH=/workspace/.libs/usr/lib/x86_64-linux-gnu python3 tests/test_ui.py
LD_LIBRARY_PATH=/workspace/.libs/usr/lib/x86_64-linux-gnu python3 tests/test_finder_ui.py  # 목 API 기반 영상 찾기 UI
```

## API
- `GET /api/health` · `GET /api/config`
- `GET /api/radar` — D1 1시간 캐시. `YOUTUBE_API_KEY`가 활성(YouTube Data API v3)이면 우선 사용, 403이면 공개 유튜브 웹(InnerTube 검색)으로 자동 폴백 + 채널 구독자 수 캐시(24h) + 네이버 뉴스 검색.
- `GET /api/search?q=연말정산&region=KR&period=365&max=30`
  - `region`: `KR` | `US` | `JP`, `period`: `7` | `30` | `365` | `0`(전체), `max`: `10` | `20` | `30` | `50`(기본 30)
  - `search.list`(100 units) + `videos.list`(1) + `channels.list`(1) = 캐시 없는 검색 1회 ≈ **102 units**
  - 결과는 `tr_videos_cache` 에 `search:v1:<region>:<period>:<max>:<normalized q>` 키로 **8시간 캐시** → 같은 검색은 0 units
  - 하루 캐시 없는 검색 60회(6,000 units) 상한 + IP당 1시간 30회 제한, 쿼터 소진 시 만료 캐시(stale) 폴백
  - 각 결과: `performance`(조회수÷구독자), `performanceTier`, `contribution`(조회수÷채널 평균 조회수), `contributionTier`, `viewsPerHour`, `viewsPerDay`, `subscriberConversion`, 채널 프로필 값 등
- `GET /api/channel?id=UC…` — 채널 프로필 + 최근 업로드 50개 중 인기 영상 12개. `channels.list`(1) + `playlistItems.list`(1) + `videos.list`(1) = 3 units, `channel:v2:<id>` 키로 24시간 캐시, 하루 150회 상한
- `POST /api/vote` `{videoId, vote: up|mid|down}`
- `GET /api/comments?videoId=…` · `POST /api/comments` `{videoId, nickname, body, password(4자리)}` · `POST /api/comments/delete` `{videoId, id, password}`

## 쿼터 예산 (무료 10,000 units/일)
- 검색: 최대 60회 × 102 = 6,120 units
- 채널 분석: 최대 150회 × 3 = 450 units
- 급상승 레이더: 24회 × 2 ≈ 48 units
- 합계 최대 약 6,620 units → 3,380 units 여유. 사용량은 `tr_api_usage`(KST 날짜·source별 calls)에 기록.

## Secrets (Cloudflare Pages production)
`YOUTUBE_API_KEY` · `NAVER_CLIENT_ID` · `NAVER_CLIENT_SECRET` (secret_text, 값은 저장소·로그에 없음)

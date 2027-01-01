#!/usr/bin/env python3
"""📺 유튜브 떡상 레이더 — 실제 Chromium UI 종단 테스트 + 대표 스크린샷.

실행:
    LD_LIBRARY_PATH=/workspace/.libs/usr/lib/x86_64-linux-gnu python3 tests/test_ui.py
"""
from __future__ import annotations

import json
import pathlib
import sys
import tempfile
import threading
import time

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from local_server import create_server  # noqa: E402
from tests.fixtures import FakeYouTubeClient, fake_news  # noqa: E402
from playwright.sync_api import sync_playwright  # noqa: E402

SHOTS = ROOT / "screenshots"
SHOTS.mkdir(exist_ok=True)
DATA = json.loads((ROOT / "data" / "site_data.json").read_text(encoding="utf-8"))
SLOTS = DATA["adsense"]["slots"]
NOW = 1797834600000  # 2026-12-21 15:30 KST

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


def wait_until(page, expr, timeout=10.0):
    end = time.time() + timeout
    while time.time() < end:
        try:
            if page.evaluate(expr):
                return True
        except Exception:
            pass
        page.wait_for_timeout(120)
    return False


def main():
    tmp = tempfile.mkdtemp(prefix="tr-ui-")
    srv = create_server(port=0, db_path=pathlib.Path(tmp) / "tr.db", fresh=True, yt=FakeYouTubeClient(),
                        env={}, news_fn=fake_news, now_fn=lambda: NOW)
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(args=["--disable-dev-shm-usage"])
            ctx = browser.new_context(viewport={"width": 1440, "height": 1000}, locale="ko-KR",
                                      permissions=["clipboard-read", "clipboard-write"])
            page = ctx.new_page()
            errors: list[str] = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(base + "/", wait_until="networkidle")
            # 기본 탭은 '영상 찾기' — 기존 급상승(레이더) 검증은 '급상승' 탭을 연 뒤 진행
            page.click("#tab-hot")
            wait_until(page, "document.querySelectorAll('.video-card').length > 0", 12)

            title = page.title()
            check_true("페이지 제목", "유튜브 떡상 레이더" in title, title)
            check("h1", page.locator("h1").first.inner_text(), "유튜브 떡상 레이더")
            n_cards = page.locator(".video-card").count()
            check_true("카드 렌더", n_cards >= 10, str(n_cards))
            check("stat-total", page.locator("#stat-total").inner_text(), str(n_cards))
            count_badge = page.locator("#radar-count").inner_text()
            check_true("radar-count", count_badge.endswith("개"), count_badge)
            check_true("stat-updated", "기준" in page.locator("#stat-updated").inner_text(), page.locator("#stat-updated").inner_text())
            check_true("radar-meta", "1시간마다" in page.locator("#radar-meta").inner_text(), page.locator("#radar-meta").inner_text())

            # 광고 3슬롯
            ins_slots = page.evaluate("Array.from(document.querySelectorAll('ins.adsbygoogle[data-ad-slot]')).map(function(el){return el.getAttribute('data-ad-slot')})")
            check("광고 슬롯 3개", ins_slots, [SLOTS["top"], SLOTS["mid"], SLOTS["bottom"]])
            check_true("adsense 계정 메타", page.locator('meta[name="google-adsense-account"]').count() == 1)

            # 필터
            total = int(page.locator("#stat-total").inner_text())
            rising = int(page.locator("#stat-rising").inner_text())
            shorts = int(page.locator("#stat-shorts").inner_text())
            small = int(page.locator("#stat-small").inner_text())
            page.click('.chip[data-kind="shorts"]')
            page.wait_for_timeout(200)
            check("쇼츠 필터 카드 수", page.locator(".video-card").count(), shorts)
            check("쇼츠 필터 모두 쇼츠", page.locator('.video-card[data-kind="shorts"]').count(), shorts)
            page.click('.chip[data-kind="long"]')
            page.wait_for_timeout(200)
            check("일반 필터 카드 수", page.locator(".video-card").count(), total - shorts)
            page.click('.chip[data-kind="rising"]')
            page.wait_for_timeout(200)
            check("떡상 필터 카드 수", page.locator(".video-card").count(), rising)
            page.click('.chip[data-kind="small"]')
            page.wait_for_timeout(200)
            check("소형 역주행 필터 카드 수", page.locator(".video-card").count(), small)
            page.click('.chip[data-kind="all"]')
            page.wait_for_timeout(200)
            check("전체 필터 복귀", page.locator(".video-card").count(), total)

            page.select_option("#cat-select", "먹방")
            page.wait_for_timeout(200)
            cat_cards = page.locator(".video-card").count()
            check_true("카테고리 먹방", cat_cards > 0 and cat_cards < total, f"{cat_cards}/{total}")
            check("카테고리 먹방 카드만", page.locator('.video-card[data-cat="먹방"]').count(), cat_cards)
            page.select_option("#cat-select", "all")
            page.wait_for_timeout(200)
            page.select_option("#sort-select", "views")
            page.wait_for_timeout(200)
            check("정렬 views 카드 수 유지", page.locator(".video-card").count(), total)
            page.select_option("#sort-select", "index")
            page.wait_for_timeout(200)

            # 첫 카드 요소
            first = page.locator(".video-card").first
            check_true("첫 카드 랭크", first.locator(".vc-rank").inner_text().strip() == "1")
            check_true("첫 카드 지수 배지", first.locator(".vc-index").inner_text().startswith("×"), first.locator(".vc-index").inner_text())
            first_id = first.get_attribute("data-id")
            check_true("첫 카드 제목 링크", first.locator(".vc-title a").get_attribute("href").startswith("https://www.youtube.com/"), first.locator(".vc-title a").get_attribute("href"))
            kw_href = first.locator('.vc-actions a[href^="https://kw.1yeol.com/?q="]').get_attribute("href")
            check_true("키워드 판독 링크", kw_href is not None and "kw.1yeol.com/?q=" in kw_href, str(kw_href))
            check_true("썸네일 이미지", "i.ytimg.com" in (first.locator(".vc-thumb img").get_attribute("src") or ""))

            # 키워드 복사
            first.locator(".js-copy").click()
            page.wait_for_timeout(400)
            clip = page.evaluate("navigator.clipboard.readText()")
            check_true("키워드 복사 클립보드", "[유튜브 떡상 레이더]" in clip and "떡상 지수" in clip, clip[:120])
            check_true("키워드 복사 메시지", "복사했어요" in (first.locator(".vc-toast").text_content() or ""), first.locator(".vc-toast").text_content() or "")

            # 투표
            vote_wrap = page.locator(f'.vc-votes[data-id="{first_id}"]')
            vote_wrap.locator('.vote-btn[data-vote="up"]').click()
            wait_until(page, f"document.querySelector('.vc-votes[data-id=\"{first_id}\"] .vote-btn[data-vote=\"up\"]').classList.contains('is-mine')", 8)
            check_true("투표 is-mine", vote_wrap.locator('.vote-btn[data-vote="up"]').get_attribute("class").find("is-mine") >= 0)
            check("투표 카운트", vote_wrap.locator('.vote-btn[data-vote="up"] b').inner_text(), "1")
            vote_wrap.locator('.vote-btn[data-vote="mid"]').click()
            wait_until(page, f"document.querySelector('.vc-votes[data-id=\"{first_id}\"] .vote-btn[data-vote=\"mid\"]').classList.contains('is-mine')", 8)
            check("투표 변경 up 0", vote_wrap.locator('.vote-btn[data-vote="up"] b').inner_text(), "0")
            check("투표 변경 mid 1", vote_wrap.locator('.vote-btn[data-vote="mid"] b').inner_text(), "1")

            # 한줄 댓글
            details = page.locator(f'.vc-comments[data-id="{first_id}"]')
            details.locator("summary").click()
            wait_until(page, f"!!document.querySelector('.vc-comments[data-id=\"{first_id}\"] .cc-list') && !document.querySelector('.vc-comments[data-id=\"{first_id}\"] .cc-loading')", 8)
            check_true("댓글 빈 목록 안내", "아직 댓글이 없어요" in details.locator(".cc-list").inner_text(), details.locator(".cc-list").inner_text())
            details.locator(".cc-nick").fill("테스터")
            details.locator(".cc-text").fill("좋아요 진짜 떡상각")
            details.locator(".cc-pw").fill("1234")
            details.locator(".cc-submit").click()
            wait_until(page, f"document.querySelector('.vc-comments[data-id=\"{first_id}\"] .cc-list').innerText.indexOf('좋아요 진짜 떡상각') >= 0", 8)
            check_true("댓글 등록 표시", "좋아요 진짜 떡상각" in details.locator(".cc-list").inner_text())
            check("댓글 카운트", details.locator(".cc-count").inner_text(), "1")
            check("댓글 닉네임", details.locator(".cc-item-nick").first.inner_text(), "테스터")

            # 댓글 삭제 (prompt: 1234)
            page.once("dialog", lambda d: d.accept("1234"))
            details.locator(".cc-del").first.click()
            wait_until(page, f"document.querySelector('.vc-comments[data-id=\"{first_id}\"] .cc-list').innerText.indexOf('아직 댓글이 없어요') >= 0", 8)
            check_true("댓글 삭제 후 빈 목록", "아직 댓글이 없어요" in details.locator(".cc-list").inner_text())
            check("댓글 카운트 0", details.locator(".cc-count").inner_text(), "0")

            # 뉴스·가이드·FAQ
            check("뉴스 4건", page.locator(".news-item").count(), 4)
            check("FAQ 6개", page.locator(".faq-item").count(), len(DATA["faq"]))
            check("등급표 4행", page.locator(".grade-table tbody tr").count(), 4)
            check_true("푸터", "trend.1yeol.com" in page.locator(".site-footer").inner_text())

            page.screenshot(path=str(SHOTS / "ui-01-desktop-top.png"))
            page.locator("#radar").scroll_into_view_if_needed()
            page.wait_for_timeout(300)
            page.screenshot(path=str(SHOTS / "ui-02-desktop-radar.png"))
            page.locator("#faq").scroll_into_view_if_needed()
            page.wait_for_timeout(300)
            page.screenshot(path=str(SHOTS / "ui-03-desktop-guide-faq.png"))

            overflow_desktop = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            check_true("데스크톱 가로 넘침 0", overflow_desktop <= 1, str(overflow_desktop))
            check("데스크톱 pageerror 0", len(errors), 0)

            # ── 모바일 390×844 ──
            m = browser.new_context(viewport={"width": 390, "height": 844}, locale="ko-KR", is_mobile=True, has_touch=True)
            mp = m.new_page()
            merr: list[str] = []
            mp.on("pageerror", lambda e: merr.append(str(e)))
            mp.goto(base + "/", wait_until="networkidle")
            mp.click("#tab-hot")
            wait_until(mp, "document.querySelectorAll('.video-card').length > 0", 12)
            check_true("모바일 카드 렌더", mp.locator(".video-card").count() >= 10)
            over_m = mp.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            check_true("모바일 가로 넘침 0 (홈)", over_m <= 1, str(over_m))
            mp.locator('.chip[data-kind="shorts"]').click()
            mp.wait_for_timeout(250)
            over_m2 = mp.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            check_true("모바일 가로 넘침 0 (쇼츠 필터)", over_m2 <= 1, str(over_m2))
            mp.locator('.chip[data-kind="all"]').click()
            mp.wait_for_timeout(250)
            mp.locator(".vc-comments summary").first.click()
            mp.wait_for_timeout(500)
            over_m3 = mp.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            check_true("모바일 가로 넘침 0 (댓글 열림)", over_m3 <= 1, str(over_m3))
            mp.screenshot(path=str(SHOTS / "ui-04-mobile-top.png"))
            mp.locator("#radar").scroll_into_view_if_needed()
            mp.wait_for_timeout(300)
            mp.screenshot(path=str(SHOTS / "ui-05-mobile-radar.png"))
            check("모바일 pageerror 0", len(merr), 0)

            # ── 개인정보 페이지 ──
            pp = ctx.new_page()
            perr: list[str] = []
            pp.on("pageerror", lambda e: perr.append(str(e)))
            r = pp.goto(base + "/privacy", wait_until="networkidle")
            check("privacy 200", r.status, 200)
            check_true("privacy 제목", "개인정보처리방침" in pp.title(), pp.title())
            check("privacy pageerror 0", len(perr), 0)

            # 404
            r404 = pp.goto(base + "/no-such-path", wait_until="networkidle")
            check("404 status", r404.status, 404)
            check_true("404 안내", "404" in pp.locator("h1").inner_text())

            browser.close()
    finally:
        srv.shutdown()
        srv.server_close()

    print(f"\ntest_ui: {passes} PASS, {len(fails)} FAIL")
    if fails:
        sys.exit(1)


if __name__ == "__main__":
    main()

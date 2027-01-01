#!/usr/bin/env python3
"""📺 유튜브 떡상 레이더 (trend.1yeol.com) — 정적 산출물 빌더.

data/site_data.json(단일 원본) + tools/index.template.html →
public/index.html · public/data.js
나머지 정적 파일(privacy.html·robots.txt·sitemap.xml·ads.txt·404.html·_headers·og-image.png)은
public에 직접 둔다.
"""
from __future__ import annotations

import html
import json
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parent.parent
DATA = json.loads((ROOT / "data" / "site_data.json").read_text(encoding="utf-8"))
PUBLIC = ROOT / "public"
TOOLS = ROOT / "tools"

SITE_URL = DATA["site"]["url"].rstrip("/")
ADS = DATA["adsense"]
SLOTS = ADS["slots"]
PH = re.compile(r"\[\[([A-Za-z0-9_.]+)\]\]")


def esc(s: str) -> str:
    return html.escape(str(s), quote=True)


def build_jsonld() -> dict:
    faq = [
        {
            "@type": "Question",
            "name": f["q"],
            "acceptedAnswer": {"@type": "Answer", "text": f["a"]},
        }
        for f in DATA["faq"]
    ]
    return {
        "@context": "https://schema.org",
        "@graph": [
            {
                "@type": "WebApplication",
                "name": DATA["site"]["name"],
                "url": SITE_URL + "/",
                "description": DATA["site"]["description"],
                "applicationCategory": "EntertainmentApplication",
                "operatingSystem": "Any",
                "inLanguage": "ko",
                "isAccessibleForFree": True,
                "browserRequirements": "JavaScript 지원 브라우저",
                "offers": {"@type": "Offer", "price": "0", "priceCurrency": "KRW"},
                "featureList": [
                    "키워드로 유튜브 영상 찾기(국가·기간·롱폼/쇼츠 필터)",
                    "성과도(조회수 ÷ 구독자) 5단계 등급",
                    "기여도(조회수 ÷ 채널 평균 조회수) 5단계 등급",
                    "시간당 조회수(조회 속도) 계산",
                    "영상 상세 분석 모달과 채널 인기 영상 보기",
                    "수집한 영상 저장과 JSON·CSV 내보내기",
                    "한국 유튜브 급상승·떡상 영상 랭킹",
                    "조회수 ÷ 구독자 떡상 지수 계산",
                    "소형 채널 역주행 필터",
                    "쇼츠·일반 영상 필터",
                    "영상별 투표·한줄 댓글",
                    "태그·키워드 원클릭 복사",
                    "키워드 판독기(kw.1yeol.com) 연동",
                ],
            },
            {"@type": "FAQPage", "inLanguage": "ko", "mainEntity": faq},
        ],
    }


def render(template: str, mapping: dict, jsonld: dict) -> str:
    def sub(m):
        key = m.group(1)
        if key not in mapping:
            raise KeyError(f"missing placeholder: {key}")
        return mapping[key]

    out = PH.sub(sub, template)
    out = out.replace("<!--JSONLD-->", json.dumps(jsonld, ensure_ascii=False).replace("</", "<\\/"))
    left = PH.findall(out)
    if left:
        raise ValueError(f"unreplaced placeholders: {left}")
    return out


def build_data_js() -> str:
    payload = {
        "site": DATA["site"],
        "adsense": ADS,
        "limits": DATA["limits"],
        "categories": DATA["categories"],
        "grades": DATA["grades"],
        "tiers": DATA.get("tiers", []),
        "guide": DATA["guide"],
    }
    return (
        "// 📺 유튜브 떡상 레이더 — data/site_data.json에서 생성된 파일 (직접 수정하지 마세요)\n"
        "window.TR_CONFIG = " + json.dumps(payload, ensure_ascii=False) + ";\n"
    )


def main() -> None:
    site = DATA["site"]
    grade_rows = "\n            ".join(
        f'<tr><td><span class="grade-dot" data-grade="{esc(g["id"])}">{esc(g["id"])}</span></td>'
        f'<td><strong>{esc(g["label"])}</strong></td><td>{esc(g["range"])}</td><td>{esc(g["desc"])}</td></tr>'
        for g in DATA["grades"]
    )
    guide_notes = "\n        ".join(f"<li>{esc(n)}</li>" for n in DATA["guide"]["notes"])
    tier_rows = "\n            ".join(
        f'<tr><td><span class="tier-dot" data-tier="{esc(t["id"])}">{esc(t["label"])}</span></td>'
        f'<td>{esc(t["perfRange"])}</td><td>{esc(t["contribRange"])}</td><td>{esc(t["desc"])}</td></tr>'
        for t in DATA.get("tiers", [])
    )
    faq_html = "\n      ".join(
        f'<details class="faq-item"><summary>{esc(f["q"])}</summary><p>{esc(f["a"])}</p></details>'
        for f in DATA["faq"]
    )
    category_options = "\n              ".join(
        f'<option value="{esc(c)}">{esc(c)}</option>' for c in DATA["categories"]
    )
    mapping = {
        "title": esc(site["title"]),
        "description": esc(site["description"]),
        "shortDescription": esc(site["shortDescription"]),
        "canonical": esc(SITE_URL + "/"),
        "ogImage": esc(site["ogImage"]),
        "ad.client": esc(ADS["client"]),
        "ad.top": esc(SLOTS["top"]),
        "ad.mid": esc(SLOTS["mid"]),
        "ad.bottom": esc(SLOTS["bottom"]),
        "categoryOptionsHtml": category_options,
        "gradeRowsHtml": grade_rows,
        "tierRowsHtml": tier_rows,
        "guideNotesHtml": guide_notes,
        "faqHtml": faq_html,
        "formula": esc(DATA["guide"]["formula"]),
    }
    template = (TOOLS / "index.template.html").read_text(encoding="utf-8")
    index_html = render(template, mapping, build_jsonld())
    (PUBLIC / "index.html").write_text(index_html, encoding="utf-8")
    (PUBLIC / "data.js").write_text(build_data_js(), encoding="utf-8")
    print("wrote public/index.html", len(index_html), "bytes")
    print("wrote public/data.js", len(build_data_js()), "bytes")


if __name__ == "__main__":
    main()

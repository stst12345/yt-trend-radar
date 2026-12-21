#!/usr/bin/env python3
"""📺 유튜브 떡상 레이더 — og-image.png (1200×630) 생성."""
from __future__ import annotations

import pathlib
from PIL import Image, ImageDraw, ImageFont

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "public" / "og-image.png"
FONT = "/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.ttf"
MONO = "/usr/share/fonts/pickle-hwp/NotoSansMonoCJKkr-Regular.ttf"


def font(size: int, mono: bool = False) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(MONO if mono else FONT, size)


def main() -> None:
    W, H = 1200, 630
    img = Image.new("RGB", (W, H), "#1b1035")
    d = ImageDraw.Draw(img)
    c0, c1, c2 = (0x14, 0x0B, 0x2E), (0x35, 0x18, 0x6B), (0x6D, 0x28, 0xD9)
    for y in range(H):
        for x in range(0, W, 8):
            tx = (x / W) * 0.60 + (y / H) * 0.40
            if tx < 0.55:
                k = tx / 0.55
                r = int(c0[0] + (c1[0] - c0[0]) * k)
                g = int(c0[1] + (c1[1] - c0[1]) * k)
                b = int(c0[2] + (c1[2] - c0[2]) * k)
            else:
                k = (tx - 0.55) / 0.45
                r = int(c1[0] + (c2[0] - c1[0]) * k)
                g = int(c1[1] + (c2[1] - c1[1]) * k)
                b = int(c1[2] + (c2[2] - c1[2]) * k)
            d.rectangle([x, y, x + 8, y], fill=(r, g, b))

    ov = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    od.ellipse([W - 320, -180, W + 160, 300], fill=(255, 255, 255, 22))
    od.ellipse([-180, H - 240, 240, H + 150], fill=(255, 255, 255, 16))
    # 라이브 레이더 카드
    od.rounded_rectangle([610, 104, 1140, 540], radius=34, fill=(255, 255, 255, 244))
    od.rounded_rectangle([636, 128, 1114, 178], radius=16, fill=(0xED, 0xE7, 0xFB, 255))
    img = Image.alpha_composite(img.convert("RGBA"), ov).convert("RGB")
    d = ImageDraw.Draw(img)

    # 왼쪽 타이틀
    d.text((56, 62), "한국 유튜브 · 쇼츠 실시간 트렌드 · trend.1yeol.com", font=font(25), fill="#c7b8ff")
    d.text((52, 108), "유튜브 떡상", font=font(84), fill="#ffffff")
    d.text((52, 204), "레이더", font=font(84), fill="#ffd76a")
    d.text((58, 322), "조회수 ÷ 구독자 = 떡상 지수", font=font(35), fill="#ffffff")
    d.text((58, 380), "지금 터지는 일반 영상·쇼츠를 한눈에", font=font(28), fill="#e4dcff")
    d.text((58, 422), "소형 채널 역주행 · 떡상 지수 랭킹 · 투표·댓글", font=font(26), fill="#e4dcff")

    chips = ["떡상 지수 랭킹", "쇼츠 필터", "소형 채널 역주행"]
    x = 58
    for c in chips:
        tw = d.textlength(c, font=font(22))
        d.rounded_rectangle([x, 492, x + tw + 38, 542], radius=25, fill=(255, 255, 255), outline=(255, 255, 255))
        d.text((x + 19, 502), c, font=font(22), fill="#3b1d6e")
        x += tw + 50

    d.text((58, 572), "trend.1yeol.com", font=font(30), fill="#ffd76a")

    # 오른쪽 레이더 카드 (랭킹 목업)
    d.text((660, 142), "지금 뜨는 영상  TOP 3", font=font(24), fill="#3b1d6e")
    d.rounded_rectangle([1010, 138, 1094, 170], radius=12, fill="#6d28d9")
    d.text((1052, 154), "LIVE", font=font(16), fill="#ffffff", anchor="mm")

    rows = [
        ("1", "먹방", "×12.4", "대박 떡상", "#ffe9ee", "#b91c3c"),
        ("2", "게임", "×6.8", "떡상", "#fef3c7", "#b45309"),
        ("3", "쇼츠", "×4.2", "떡상", "#fef3c7", "#b45309"),
    ]
    y = 196
    for rank, cat, idx, label, bg, fg in rows:
        d.rounded_rectangle([636, y, 1114, y + 96], radius=18, fill="#faf8ff", outline="#e7e2f2")
        d.rounded_rectangle([652, y + 20, 708, y + 76], radius=14, fill="#6d28d9")
        d.text((680, y + 48), rank, font=font(30), fill="#ffffff", anchor="mm")
        d.rounded_rectangle([730, y + 12, 858, y + 54], radius=12, fill="#1b1035")
        d.text((764, y + 33), cat, font=font(22), fill="#ffd76a", anchor="mm")
        d.rounded_rectangle([870, y + 14, 1004, y + 52], radius=12, fill=bg)
        d.text((937, y + 33), idx, font=font(24, mono=True), fill=fg, anchor="mm")
        d.text((726, y + 60), label, font=font(20), fill="#6b5a8e")
        d.text((1000, y + 60), "조회수 ÷ 구독자", font=font(17), fill="#8c84a6")
        y += 108

    img.save(OUT, "PNG", optimize=True)
    print("wrote", OUT.relative_to(ROOT), img.size)


if __name__ == "__main__":
    main()

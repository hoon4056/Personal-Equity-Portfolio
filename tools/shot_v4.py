#!/usr/bin/env python3
"""요약 페이지 검수 캡처 — 히어로(첫 화면)와 누적 수익률 카드.

모바일 390 · 데스크톱 1440에서 첫 화면과 카드만 잘라 `shots/*-v4*.png`로 남긴다.
전체 페이지 캡처는 이 환경(모바일 에뮬레이션)에서 왼쪽으로 밀려 나오므로,
카드가 화면 안에 오도록 스크롤한 뒤 **뷰포트**를 찍고 PIL로 그 영역만 crop한다.

사용: python3 tools/shot_v4.py [mobile|desktop|all]
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIB = Path("/workspace/work/.cache/chromedeps/lib")
if LIB.exists():
    os.environ["LD_LIBRARY_PATH"] = f"{LIB}:{os.environ.get('LD_LIBRARY_PATH', '')}"
from playwright.sync_api import sync_playwright  # noqa: E402
from PIL import Image  # noqa: E402

url = (ROOT / "site" / "index.html").as_uri()
only = sys.argv[1] if len(sys.argv) > 1 else "all"
SHOTS = ROOT / "shots"


def card_box(page):
    return page.evaluate("""() => {
      const card = [...document.querySelectorAll('.card')].find(c =>
        c.querySelector('h3') && c.querySelector('h3').innerText.includes('누적 수익률'));
      if (!card) return null;
      const r = card.getBoundingClientRect();
      return {x: r.left, y: r.top, w: r.width, h: r.height};
    }""")


def shot_card(page, out: Path, pad=8):
    """카드가 화면 안에 오도록 스크롤한 뒤 뷰포트 캡처 → 카드 영역만 crop."""
    page.evaluate("""() => {
      const card = [...document.querySelectorAll('.card')].find(c =>
        c.querySelector('h3') && c.querySelector('h3').innerText.includes('누적 수익률'));
      card.scrollIntoView({behavior: 'instant', block: 'center'});
    }""")
    page.wait_for_timeout(250)
    box = card_box(page)
    if not box:
        return False
    dsf = page.evaluate("window.devicePixelRatio")
    tmp = SHOTS / "_vp-tmp.png"
    page.screenshot(path=str(tmp))
    im = Image.open(tmp)
    x0 = max(0, int((box["x"] - pad) * dsf))
    y0 = max(0, int((box["y"] - pad) * dsf))
    x1 = min(im.width, int((box["x"] + box["w"] + pad) * dsf))
    y1 = min(im.height, int((box["y"] + box["h"] + pad) * dsf))
    im.crop((x0, y0, x1, y1)).save(out)
    return True


with sync_playwright() as p:
    b = p.chromium.launch()
    for tag, vp, dsf, mob in (("mobile", {"width": 390, "height": 844}, 2, True),
                              ("desktop", {"width": 1440, "height": 1000}, 1, False)):
        if only not in ("all", tag):
            continue
        ctx = b.new_context(viewport=vp, device_scale_factor=dsf, is_mobile=mob, has_touch=mob)
        page = ctx.new_page()
        page.goto(url, wait_until="load")
        page.wait_for_timeout(500)
        page.evaluate("window.scrollTo(0, 0)")
        page.screenshot(path=str(SHOTS / f"{tag}-index-v4.png"))
        shot_card(page, SHOTS / f"{tag}-chart-v4.png")
        # 툴팁: 11-30 지점
        box = page.query_selector(".chart-canvas").bounding_box()
        page.mouse.move(box["x"] + box["width"] * 0.5, box["y"] + box["height"] * 0.55)
        page.wait_for_timeout(300)
        shot_card(page, SHOTS / f"{tag}-chart-v4-tip.png")
        page.mouse.move(2, 2)
        page.wait_for_timeout(200)
        # 다크
        page.click('[data-act="theme"]')
        page.wait_for_timeout(300)
        shot_card(page, SHOTS / f"{tag}-chart-v4-dark.png")
        page.evaluate("window.scrollTo(0, 0)")
        page.wait_for_timeout(150)
        page.screenshot(path=str(SHOTS / f"{tag}-index-v4-dark.png"))
        ctx.close()
    b.close()
(SHOTS / "_vp-tmp.png").unlink(missing_ok=True)
print("ok")

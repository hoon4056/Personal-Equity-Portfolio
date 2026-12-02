#!/usr/bin/env python3
"""site/factsheet.html → site/factsheet.pdf (A4 1장).

인쇄용 CSS(@page A4)를 그대로 쓰므로 화면과 PDF가 같은 레이아웃입니다.
Chromium이 필요하고, 이 환경에는 공유 라이브러리가 없어 LD_LIBRARY_PATH를 붙인다.

사용: python3 build/factsheet_pdf.py
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIB = Path("/workspace/work/.cache/chromedeps/lib")
if LIB.exists():
    os.environ["LD_LIBRARY_PATH"] = f"{LIB}:{os.environ.get('LD_LIBRARY_PATH', '')}"

from playwright.sync_api import sync_playwright  # noqa: E402


def main() -> int:
    html = ROOT / "site" / "factsheet.html"
    pdf = ROOT / "site" / "factsheet.pdf"
    if not html.exists():
        print(f"{html} 없음 — render.py를 먼저 실행하세요")
        return 1
    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--allow-file-access-from-files"])
        page = browser.new_context(viewport={"width": 794, "height": 1123}).new_page()
        page.goto(html.as_uri(), wait_until="load")
        page.emulate_media(media="print")  # 화면용 모바일 재배치를 끄고 A4 1장 레이아웃만 인쇄한다
        try:  # 웹폰트가 붙기 전에 인쇄하면 폴백 서체로 나온다
            page.evaluate("() => document.fonts.ready.then(() => true)")
        except Exception:  # noqa: BLE001
            pass
        page.wait_for_timeout(250)
        height_mm = page.evaluate("() => document.body.scrollHeight / 96 * 25.4")
        # 본문 마지막 행이 하단 각주 영역을 침범하는지 — 넘치면 글자가 겹쳐 숫자가 가려진다.
        layout = page.evaluate("""() => {
          const mm = v => v/96*25.4;
          const foot = document.querySelector('.fs-foot');
          const cols = [...document.querySelectorAll('.fs-col')];
          const bottom = Math.max(...cols.map(c => {
            const kids = [...c.children].filter(e => e.getBoundingClientRect().height > 0);
            return kids.length ? kids[kids.length-1].getBoundingClientRect().bottom : 0;
          }));
          return {gap: mm(foot.getBoundingClientRect().top - bottom),
                  footBottom: mm(foot.getBoundingClientRect().bottom),
                  page: mm(document.querySelector('.sheet').getBoundingClientRect().bottom)};
        }""")
        page.pdf(path=str(pdf), format="A4", print_background=True)
        browser.close()
    # 1장을 넘으면 조용히 넘어가지 않는다
    try:
        import pymupdf as fitz
        pages = fitz.open(pdf).page_count
    except Exception:  # noqa: BLE001
        pages = -1
    print(f"factsheet.pdf · {pdf.stat().st_size:,}B · 페이지 {pages} · 높이 {height_mm:.1f}mm"
          f" · 본문↔각주 여백 {layout['gap']:.1f}mm")
    if layout["gap"] < 0.5:
        print("[fail] 본문이 하단 각주를 침범했습니다(글자 겹침) — factsheet.css 의 여백·폰트를 줄이세요.")
        return 2
    if pages != 1:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

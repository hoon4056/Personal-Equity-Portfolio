#!/usr/bin/env python3
"""로컬 렌더링 검증: 실제 Chromium으로 데스크톱(1280) · 모바일(390) 스크린샷을 찍고 팩트시트 PDF를 뽑는다.

이 환경에는 Chromium 공유 라이브러리가 없어서, 필요한 .so만 워크스페이스에 받아 두고
LD_LIBRARY_PATH로 물려 쓴다(tools/fetch_chromedeps.py).

사용: python3 tools/screens.py [--only index]
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIB = Path("/workspace/work/.cache/chromedeps/lib")
if LIB.exists():
    os.environ["LD_LIBRARY_PATH"] = f"{LIB}:{os.environ.get('LD_LIBRARY_PATH', '')}"

from playwright.sync_api import sync_playwright  # noqa: E402

SHOTS = ROOT / "shots"
PAGES = [
    ("index", "index.html"),
    ("holdings", "holdings/index.html"),
    ("journal", "journal/index.html"),
    ("ips", "ips/index.html"),
    ("about", "about/index.html"),
    ("preinception", "preinception/index.html"),
    ("stock-000660", "holdings/000660/index.html"),
    ("stock-GOOGL", "holdings/GOOGL/index.html"),
]


def file_url(rel: str) -> str:
    return (ROOT / "site" / rel).as_uri()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default=None)
    args = ap.parse_args()
    SHOTS.mkdir(exist_ok=True)
    made = []

    with sync_playwright() as p:
        browser = p.chromium.launch()

        def desk_ctx():
            return browser.new_context(viewport={"width": 1280, "height": 900}, device_scale_factor=1)

        def mob_ctx():
            return browser.new_context(viewport={"width": 390, "height": 844}, device_scale_factor=2,
                                       is_mobile=True, has_touch=True)

        for name, rel in PAGES:
            if args.only and args.only not in name:
                continue
            ctx = desk_ctx()
            page = ctx.new_page()
            page.goto(file_url(rel), wait_until="load")
            page.wait_for_timeout(220)
            out = SHOTS / f"desktop-{name}.png"
            page.screenshot(path=str(out), full_page=True)
            made.append(out)
            if name == "index":
                # 2026-11-29 폰트 통일(Pretendard) 검수본 — 요약 페이지 전체를 같은 이름으로도 남긴다.
                out = SHOTS / "pe-v3-desktop.png"
                page.screenshot(path=str(out), full_page=True)
                made.append(out)
            # 다크 모드 — 모든 탭에서 대비·가독성을 확인한다(헤더 버튼 포함)
            page.click('[data-act="theme"]')
            page.wait_for_timeout(150)
            out = SHOTS / f"desktop-{name}-dark.png"
            page.screenshot(path=str(out), full_page=True)
            made.append(out)
            if name == "index":
                page.click('[data-act="colors"]')
                page.wait_for_timeout(80)
                out = SHOTS / "desktop-index-global.png"
                page.screenshot(path=str(out), full_page=False)
                made.append(out)
                page.click('[data-act="colors"]')
            page.click('[data-act="theme"]')
            page.wait_for_timeout(100)
            ctx.close()

            ctx = mob_ctx()
            page = ctx.new_page()
            page.goto(file_url(rel), wait_until="load")
            page.wait_for_timeout(220)
            out = SHOTS / f"mobile-{name}.png"
            page.screenshot(path=str(out), full_page=True)
            made.append(out)
            if name == "index":
                out = SHOTS / "pe-v3-mobile.png"
                page.screenshot(path=str(out), full_page=True)
                made.append(out)
            if name == "index":
                out = SHOTS / "mobile-index-viewport.png"
                page.screenshot(path=str(out), full_page=False)
                made.append(out)
            if name == "index":
                # 지수 비교 토글도 실제 클릭으로 확인한다(차트에 계열이 나타나는지)
                for key in ("KOSDAQ", "SP500"):
                    el = page.query_selector(f'[data-series-toggle="{key}"]')
                    if el and el.is_enabled():
                        el.click()
                page.wait_for_timeout(150)
                out = SHOTS / "mobile-index-series.png"
                page.screenshot(path=str(out), full_page=False)
                made.append(out)
            page.click('[data-act="theme"]')
            page.wait_for_timeout(150)
            out = SHOTS / f"mobile-{name}-dark.png"
            page.screenshot(path=str(out), full_page=True)
            made.append(out)
            ctx.close()

        browser.close()

    # 팩트시트 PDF는 build/factsheet_pdf.py 한 곳에서만 만든다(인쇄 미디어 고정).
    # 여기서는 그 PDF의 첫 페이지를 육안 검수용 PNG로 옮긴다 — 화면용 모바일 재배치가 섞이지 않는다.
    rc = subprocess.call([sys.executable, "build/factsheet_pdf.py"], cwd=ROOT)
    if rc:
        return rc
    pdf = ROOT / "site" / "factsheet.pdf"
    made.append(pdf)
    try:
        import pymupdf as fitz
        fitz.open(pdf)[0].get_pixmap(dpi=170).save(str(SHOTS / "factsheet.png"))
        made.append(SHOTS / "factsheet.png")
    except Exception as exc:  # noqa: BLE001
        print(f"factsheet.png 생성 실패: {exc}")

    for m in made:
        print(f"{m.relative_to(ROOT)} · {m.stat().st_size:,}B")
    return 0


if __name__ == "__main__":
    sys.exit(main())

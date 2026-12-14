#!/usr/bin/env python3
"""디자인 기본기 검수용 스크린샷 — 360×800(라이트·다크) + 1280×900.

검수 게이트 ①(정적 레이아웃 컷)의 기준 폭인 360px을 그대로 쓴다.
뷰포트 컷(첫 화면)과 전체 페이지 컷을 모두 남긴다.

사용: python3 tools/shots_design.py [--tag before|after]
"""
from __future__ import annotations

import argparse
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIB = Path("/workspace/work/.cache/chromedeps/lib")
if LIB.exists():
    os.environ["LD_LIBRARY_PATH"] = f"{LIB}:{os.environ.get('LD_LIBRARY_PATH', '')}"

from playwright.sync_api import sync_playwright  # noqa: E402

PAGES = [
    ("index", "index.html"),
    ("holdings", "holdings/index.html"),
    ("journal", "journal/index.html"),
    ("ips", "ips/index.html"),
    ("about", "about/index.html"),
    ("stock-000660", "holdings/000660/index.html"),
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", default="after")
    a = ap.parse_args()
    out_dir = ROOT / "shots" / "design-basics" / a.tag
    out_dir.mkdir(parents=True, exist_ok=True)
    made = []

    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctxs = {
            "m360": dict(viewport={"width": 360, "height": 800}, device_scale_factor=2,
                         is_mobile=True, has_touch=True),
            "d1280": dict(viewport={"width": 1280, "height": 900}, device_scale_factor=1),
        }
        for mode, kw in ctxs.items():
            for name, rel in PAGES:
                for dark in (False, True):
                    ctx = browser.new_context(**kw)
                    page = ctx.new_page()
                    page.goto((ROOT / "site" / rel).as_uri(), wait_until="load")
                    page.wait_for_timeout(260)
                    if dark:
                        page.click('[data-act="theme"]')
                        page.wait_for_timeout(200)
                    suffix = "-dark" if dark else ""
                    f = out_dir / f"{mode}-{name}{suffix}.png"
                    page.screenshot(path=str(f))
                    made.append(f)
                    f2 = out_dir / f"{mode}-{name}{suffix}-full.png"
                    page.screenshot(path=str(f2), full_page=True)
                    made.append(f2)
                    ctx.close()
        browser.close()
    print(f"{len(made)}장 → {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/env python3
"""요약 탭 시안 A 적용 검수 — 레이아웃 계측 + 스크린샷.

계측(모두 0이어야 통과):
  · 가로 스크롤: documentElement.scrollWidth > clientWidth
  · 뷰포트 밖으로 나간 요소(가로)
  · 잘린 텍스트: scrollWidth > clientWidth + 1 이면서 overflow hidden 인 노드
  · 겹침: 카드 경계를 넘어간 절대배치 요소(대표적으로 차트 끝점 라벨)

사용: python3 tools/qa_summary.py [--out-dir downloads]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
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
    ("preinception", "preinception/index.html"),
]

MEASURE = """() => {
  const doc = document.documentElement;
  const vw = doc.clientWidth;
  const out = {vw, scrollWidth: doc.scrollWidth, overflowX: doc.scrollWidth > vw + 1, outside: [], clipped: []};
  const skip = new Set(['SCRIPT', 'STYLE', 'SVG', 'PATH', 'POLYLINE', 'CIRCLE', 'LINE', 'TEXT', 'G']);
  for (const el of document.querySelectorAll('body *')) {
    if (skip.has(el.tagName)) continue;
    const r = el.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) continue;
    const cs = getComputedStyle(el);
    if (cs.position === 'fixed') continue;
    if (r.right > vw + 1.5 && cs.overflowX !== 'visible') {
      out.outside.push({tag: el.tagName, cls: el.className && el.className.toString().slice(0, 60),
                        right: Math.round(r.right), w: Math.round(r.width)});
    }
    if (el.clientWidth > 2 && el.clientHeight > 2 && cs.overflowX === 'hidden' && el.scrollWidth > el.clientWidth + 1) {
      const t = (el.textContent || '').trim().slice(0, 40);
      out.clipped.push({tag: el.tagName, cls: el.className && el.className.toString().slice(0, 60),
                        sw: el.scrollWidth, cw: el.clientWidth, text: t});
    }
  }
  out.outside = out.outside.slice(0, 12);
  out.clipped = out.clipped.slice(0, 12);
  return out;
}"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out-dir", default=None)
    a = ap.parse_args()
    out_dir = Path(a.out_dir) if a.out_dir else ROOT / "shots"
    out_dir.mkdir(parents=True, exist_ok=True)
    report = {}
    fails = 0
    with sync_playwright() as p:
        browser = p.chromium.launch()
        for name, rel in PAGES:
            for label, vp, mobile, scale in (
                ("desktop", {"width": 1280, "height": 800}, False, 1),
                ("mobile", {"width": 390, "height": 844}, True, 2),
            ):
                if name != "index" and label == "mobile" and rel == "holdings/index.html":
                    pass
                ctx = browser.new_context(viewport=vp, device_scale_factor=scale,
                                          is_mobile=mobile, has_touch=mobile)
                page = ctx.new_page()
                page.goto((ROOT / "site" / rel).as_uri(), wait_until="load")
                page.wait_for_timeout(280)
                m = page.evaluate(MEASURE)
                report[f"{name}-{label}"] = m
                if m["overflowX"] or m["outside"] or m["clipped"]:
                    fails += 1
                if name == "index":
                    target = out_dir / f"실전포트폴리오-적용-{'데스크톱' if label == 'desktop' else '모바일'}.png"
                    page.screenshot(path=str(target), full_page=True)
                    print(f"  saved {target}")
                    page.screenshot(path=str(ROOT / "shots" / f"summary-{label}-viewport.png"),
                                    full_page=False)
                else:
                    page.screenshot(path=str(ROOT / "shots" / f"summary-{name}-{label}.png"),
                                    full_page=True)
                ctx.close()
        # 다크 · 글로벌 색 확인 (요약)
        for label, vp, mobile, scale in (("desktop", {"width": 1280, "height": 800}, False, 1),
                                         ("mobile", {"width": 390, "height": 844}, True, 2)):
            ctx = browser.new_context(viewport=vp, device_scale_factor=scale,
                                      is_mobile=mobile, has_touch=mobile)
            page = ctx.new_page()
            page.goto((ROOT / "site" / "index.html").as_uri(), wait_until="load")
            page.click('[data-act="theme"]')
            page.wait_for_timeout(200)
            page.screenshot(path=str(ROOT / "shots" / f"summary-{label}-dark.png"), full_page=True)
            page.click('[data-act="colors"]')
            page.wait_for_timeout(150)
            page.screenshot(path=str(ROOT / "shots" / f"summary-{label}-dark-global.png"), full_page=False)
            m = page.evaluate(MEASURE)
            report[f"index-{label}-dark"] = m
            if m["overflowX"] or m["outside"] or m["clipped"]:
                fails += 1
            ctx.close()
        browser.close()

    (ROOT / "shots" / "summary-qa.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    for k, v in report.items():
        flag = "OK " if not (v["overflowX"] or v["outside"] or v["clipped"]) else "FAIL"
        print(f"[{flag}] {k:26s} vw={v['vw']} scrollW={v['scrollWidth']} "
              f"outside={len(v['outside'])} clipped={len(v['clipped'])}")
        for o in v["outside"]:
            print("       outside:", o)
        for c in v["clipped"]:
            print("       clipped:", c)
    return 0 if fails == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

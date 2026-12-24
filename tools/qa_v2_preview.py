#!/usr/bin/env python3
"""딥 다크 v2 미리보기 QA — 레이아웃 계측·인터랙션·숫자 확인·대표 캡처.

사용: python3 tools/qa_v2_preview.py [--shots]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WS = ROOT.parents[1]
HTML = WS / "downloads" / "실전포트폴리오-딥다크-시안.html"
SHOT_DIR = WS / "downloads" / "실전포트폴리오-v2-preview"
DERIVED = ROOT / "build" / "derived" / "2026-12-23.json"
LIB = Path("/workspace/work/.cache/chromedeps/lib")
if LIB.exists():
    os.environ["LD_LIBRARY_PATH"] = f"{LIB}:{os.environ.get('LD_LIBRARY_PATH', '')}"

from playwright.sync_api import sync_playwright  # noqa: E402

VIEWS = ["summary", "holdings", "performance", "journal", "verify", "mandate", "about"]
MEASURE = """() => {
  const doc = document.documentElement;
  const vw = doc.clientWidth;
  const out = {vw, scrollWidth: doc.scrollWidth, overflowX: doc.scrollWidth > vw + 1, outside: [], clipped: []};
  const skip = new Set(['SCRIPT', 'STYLE', 'SVG', 'PATH', 'POLYLINE', 'CIRCLE', 'LINE', 'TEXT', 'G', 'CANVAS', 'DEFS', 'POLYGON']);
  for (const el of document.querySelectorAll('body *')) {
    if (skip.has(el.tagName)) continue;
    const r = el.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) continue;
    const cs = getComputedStyle(el);
    if (cs.position === 'fixed') continue;
    // 가로 스크롤 컨테이너 내부는 페이지 밖으로 나가지 않는다
    let inScroller = false;
    for (let p = el.parentElement; p; p = p.parentElement) {
      const ps = getComputedStyle(p);
      if (ps.overflowX === 'auto' || ps.overflowX === 'scroll') { inScroller = true; break; }
    }
    if (inScroller) continue;
    if (r.right > vw + 1.5 && cs.overflowX !== 'visible') {
      out.outside.push({tag: el.tagName, cls: (el.className || '').toString().slice(0, 60), right: Math.round(r.right), w: Math.round(r.width)});
    }
    if (el.clientWidth > 2 && el.clientHeight > 2 && cs.overflowX === 'hidden' && el.scrollWidth > el.clientWidth + 1) {
      const t = (el.textContent || '').trim().slice(0, 40);
      out.clipped.push({tag: el.tagName, cls: (el.className || '').toString().slice(0, 60), sw: el.scrollWidth, cw: el.clientWidth, text: t});
    }
  }
  out.outside = out.outside.slice(0, 10);
  out.clipped = out.clipped.slice(0, 10);
  return out;
}"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--shots", action="store_true")
    ap.add_argument("--no-shots", action="store_true")
    a = ap.parse_args()
    do_shots = a.shots or a.no_shots is False
    SHOT_DIR.mkdir(parents=True, exist_ok=True)
    url = HTML.as_uri()
    errors, pageerrors, failed = [], [], []
    report = {}
    fails = 0

    with sync_playwright() as p:
        browser = p.chromium.launch()
        # ---------- desktop checks ----------
        ctx = browser.new_context(viewport={"width": 1280, "height": 800}, device_scale_factor=1)
        page = ctx.new_page()
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: pageerrors.append(str(e)))
        page.on("requestfailed", lambda r: failed.append(r.url))
        for v in VIEWS:
            page.goto(url + "#" + v, wait_until="load")
            page.wait_for_timeout(500 if v == "summary" else 250)
            m = page.evaluate(MEASURE)
            report[f"desktop-{v}"] = m
            if m["overflowX"] or m["outside"] or m["clipped"]:
                fails += 1
                print(f"[FAIL] desktop-{v} overflow={m['overflowX']} outside={len(m['outside'])} clipped={len(m['clipped'])}")
                for o in m["outside"]: print("   outside:", o)
                for c in m["clipped"]: print("   clipped:", c)
            else:
                print(f"[ OK ] desktop-{v}")
        # ---- interaction tests ----
        page.goto(url + "#summary", wait_until="load")
        page.wait_for_timeout(500)
        chart = page.locator('.view[data-view="summary"] .chart-canvas').first
        chart.scroll_into_view_if_needed()
        page.evaluate("window.scrollBy(0, -110)")
        page.wait_for_timeout(200)
        box = chart.bounding_box()
        page.mouse.move(box["x"] + box["width"] * 0.55, box["y"] + box["height"] * 0.5)
        page.wait_for_timeout(150)
        tip = page.locator('.view[data-view="summary"] .chart-tip').first
        tip_visible = tip.is_visible() and "포트폴리오" in tip.inner_text()
        print(f"[{' OK ' if tip_visible else 'FAIL'}] chart crosshair tooltip: {tip_visible} · {tip.inner_text()[:60] if tip_visible else ''}")
        if not tip_visible: fails += 1
        chip = page.locator('.view[data-view="summary"] [data-series-toggle="kospi"]').first
        chip.click(); page.wait_for_timeout(80)
        off_ok = page.locator('.view[data-view="summary"] .chart').first.evaluate("el => el.classList.contains('off-kospi') && el.classList.contains('is-drawn')")
        chip.click(); page.wait_for_timeout(80)
        on_ok = page.locator('.view[data-view="summary"] .chart').first.evaluate("el => !el.classList.contains('off-kospi')")
        print(f"[{' OK ' if off_ok and on_ok else 'FAIL'}] chart series toggle off/on: {off_ok}/{on_ok}")
        if not (off_ok and on_ok): fails += 1

        page.goto(url + "#holdings", wait_until="load"); page.wait_for_timeout(300)
        page.locator('[data-sort-btn="contribution"]').click(); page.wait_for_timeout(120)
        first_row = page.locator('table[data-sortable] tbody tr.hrow').first.inner_text()
        sort_ok = "서진시스템" in first_row
        print(f"[{' OK ' if sort_ok else 'FAIL'}] holdings sort by contribution → 서진시스템: {sort_ok}")
        if not sort_ok: fails += 1

        page.goto(url + "#journal", wait_until="load"); page.wait_for_timeout(300)
        page.locator('[data-filter="회고"]').click(); page.wait_for_timeout(100)
        vis_pm = page.locator(".pm-card:not([hidden])").count()
        vis_tl = page.locator(".tl-item:not([hidden])").count()
        f_ok = vis_pm == 1 and vis_tl == 0
        print(f"[{' OK ' if f_ok else 'FAIL'}] journal filter 회고: pm={vis_pm} timeline={vis_tl}")
        if not f_ok: fails += 1
        page.locator('[data-filter="전체"]').click()

        page.goto(url + "#holdings@sec-000660", wait_until="load"); page.wait_for_timeout(600)
        d_open = page.locator("#sec-000660").evaluate("el => el.open")
        view_ok = page.locator('.view[data-view="holdings"]').is_visible()
        print(f"[{' OK ' if d_open and view_ok else 'FAIL'}] deep link opens security detail: open={d_open} view={view_ok}")
        if not (d_open and view_ok): fails += 1

        # ---- key numbers / data consistency ----
        d = json.loads(DERIVED.read_text(encoding="utf-8"))
        full_text = ""
        for v in VIEWS:
            page.goto(url + "#" + v, wait_until="load"); page.wait_for_timeout(120)
            full_text += "\n" + page.locator(".view:not([hidden])").inner_text() + "\n" + page.locator(".view:not([hidden])").text_content()
        must = ["19,732,169", "906.31", "−9.37%", "2026·12·02", "−8.06%p", "+387,608", "16,614,892",
                "17,002,500", "2,729,669", "986.87", "−1.31%", "a861cec98b1a7ea53cfa2429413b5f1b39676d893d3bcd35799e0e0d2f863722",
                "2,584,460", "2,968,667", "2,986,785", "5,885,000", "4,429,800", "3,794,900", "2,892,800",
                "−509,993", "−5.22%", "1,339.50", "8,550"]
        missing = [x for x in must if x not in full_text]
        print(f"[{' OK ' if not missing else 'FAIL'}] key figures present ({len(must)-len(missing)}/{len(must)})", missing)
        if missing: fails += 1

        # ---------- screenshots desktop ----------
        if do_shots:
            def shot(page, name, full=False):
                path = SHOT_DIR / name
                page.screenshot(path=str(path), full_page=full)
                print("  saved", path)

            page.goto(url + "#summary", wait_until="load"); page.wait_for_timeout(700)
            shot(page, "01-desktop-summary-hero.png")
            page.locator(".chart-card").first.scroll_into_view_if_needed(); page.evaluate("window.scrollBy(0, -118)"); page.wait_for_timeout(500)
            # show crosshair in shot
            box = page.locator('.view[data-view="summary"] .chart-canvas').first.bounding_box()
            page.mouse.move(box["x"] + box["width"] * 0.62, box["y"] + box["height"] * 0.5); page.wait_for_timeout(180)
            shot(page, "02-desktop-summary-chart.png")
            page.goto(url + "#holdings", wait_until="load"); page.wait_for_timeout(500)
            page.locator("#sec-000660").evaluate("el => el.open = true"); page.wait_for_timeout(150)
            page.locator("#sec-000660").scroll_into_view_if_needed(); page.wait_for_timeout(200)
            shot(page, "03-desktop-holdings-detail.png")
            page.goto(url + "#verify", wait_until="load"); page.wait_for_timeout(500)
            shot(page, "04-desktop-verify.png")
            page.goto(url + "#performance", wait_until="load"); page.wait_for_timeout(500)
            shot(page, "05-desktop-performance.png")

        ctx.close()

        # ---------- mobile checks ----------
        for label, vp in (("390", {"width": 390, "height": 844}), ("360", {"width": 360, "height": 800})):
            c2 = browser.new_context(viewport=vp, device_scale_factor=2, is_mobile=True, has_touch=True)
            pg = c2.new_page()
            pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            pg.on("pageerror", lambda e: pageerrors.append(str(e)))
            pg.on("requestfailed", lambda r: failed.append(r.url))
            for v in VIEWS:
                pg.goto(url + "#" + v, wait_until="load")
                pg.wait_for_timeout(400 if v == "summary" else 220)
                m = pg.evaluate(MEASURE)
                report[f"mobile{label}-{v}"] = m
                if m["overflowX"] or m["outside"] or m["clipped"]:
                    fails += 1
                    print(f"[FAIL] mobile{label}-{v} overflow={m['overflowX']} outside={len(m['outside'])} clipped={len(m['clipped'])}")
                    for o in m["outside"]: print("   outside:", o)
                    for c in m["clipped"]: print("   clipped:", c)
                else:
                    print(f"[ OK ] mobile{label}-{v}")
            if do_shots and label == "390":
                pg.goto(url + "#summary", wait_until="load"); pg.wait_for_timeout(700)
                pg.screenshot(path=str(SHOT_DIR / "06-mobile-summary.png"), full_page=False)
                pg.locator(".chart-card").first.scroll_into_view_if_needed(); pg.evaluate("window.scrollBy(0, -108)"); pg.wait_for_timeout(500)
                pg.screenshot(path=str(SHOT_DIR / "07-mobile-summary-chart.png"), full_page=False)
                pg.goto(url + "#holdings", wait_until="load"); pg.wait_for_timeout(500)
                pg.screenshot(path=str(SHOT_DIR / "08-mobile-holdings.png"), full_page=False)
                pg.goto(url + "#verify", wait_until="load"); pg.wait_for_timeout(500)
                pg.screenshot(path=str(SHOT_DIR / "09-mobile-verify.png"), full_page=False)
            c2.close()
        browser.close()

    print(f"\nconsole errors: {len(errors)} · pageerrors: {len(pageerrors)} · failed requests: {len(failed)}")
    for e in errors[:10]: print("  console:", e)
    for e in pageerrors[:10]: print("  pageerror:", e)
    for e in failed[:10]: print("  failed:", e)
    if errors or pageerrors or failed:
        fails += 1
    (ROOT / "shots" / "qa_v2_preview.json").parent.mkdir(parents=True, exist_ok=True)
    (ROOT / "shots" / "qa_v2_preview.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
    print("RESULT:", "PASS" if fails == 0 else f"FAIL ({fails})")
    return 0 if fails == 0 else 1


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""디자인 기본기 동작 검사 — 실제 Chromium(터치 흉내)에서 확인한다.

검사
  1. pointerdown 즉시 눌림 표시(is-press)와 scale 적용
  2. pointercancel(스크롤 시작)에서 원복 — 찌그러진 채 멈추지 않는지(WebView 함정 1)
  3. 스크롤 시 헤더 엣지 페이드(is-scrolled)
  4. 가로로 넘치는 표의 가장자리 페이드(can-scroll-right)
  5. 기존 기능 회귀: 테마 전환·정렬·필터·차트 툴팁이 그대로 동작
  6. 콘솔 오류 0

사용: python3 tools/test_design.py
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIB = Path("/workspace/work/.cache/chromedeps/lib")
if LIB.exists():
    os.environ["LD_LIBRARY_PATH"] = f"{LIB}:{os.environ.get('LD_LIBRARY_PATH', '')}"

from playwright.sync_api import sync_playwright  # noqa: E402

fails: list[str] = []


def check(name: str, ok: bool, detail: object = "") -> None:
    print(("  OK   " if ok else "  FAIL ") + name + (f"  {detail}" if detail != "" else ""))
    if not ok:
        fails.append(name)


def main() -> int:
    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 360, "height": 800}, device_scale_factor=2,
                                  is_mobile=True, has_touch=True)
        page = ctx.new_page()
        errors: list[str] = []
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.on("pageerror", lambda e: errors.append(str(e)))

        # ── 1·2. 눌림과 원복 ────────────────────────────────────────────────
        page.goto((ROOT / "site" / "index.html").as_uri(), wait_until="load")
        page.wait_for_timeout(250)
        page.evaluate("window.scrollTo(0, 1200)")
        page.wait_for_timeout(200)
        res = page.evaluate("""async () => {
          const el = document.querySelector('a.sum-link');
          const box = el.getBoundingClientRect();
          const opts = {bubbles: true, pointerType: 'touch', clientX: box.x + 4, clientY: box.y + 4};
          el.dispatchEvent(new PointerEvent('pointerdown', opts));
          const pressedNow = el.classList.contains('is-press');
          await new Promise(r => requestAnimationFrame(() => requestAnimationFrame(r)));
          const scaled = getComputedStyle(el).transform;
          el.dispatchEvent(new PointerEvent('pointercancel', opts));
          const releasedNow = !el.classList.contains('is-press');
          await new Promise(r => setTimeout(r, 220));
          const after = getComputedStyle(el).transform;
          return {pressedNow, releasedNow, scaled, after};
        }""")
        check("pointerdown 즉시 눌림 표시", res["pressedNow"] is True, res)
        check("pointercancel에서 눌림 해제", res["releasedNow"] is True)
        m = res["scaled"][7:].split(",")[0] if res["scaled"].startswith("matrix") else "1"
        check("scale이 rAF로 실제 적용", 0.9 < float(m) < 1.0, res["scaled"])
        check("원복 후 transform 없음", res["after"] in ("none", "", "matrix(1, 0, 0, 1, 0, 0)"), res["after"])


        # ── 2-b. 중단 가능·이전 요소 정리·탭바 페이드 터치 통과 ────────────
        res2 = page.evaluate("""async () => {
          const wait = ms => new Promise(r => setTimeout(r, ms));
          const links = [...document.querySelectorAll('a.sum-link')];
          const a = links[0], b = links[1] || links[0];
          const box = a.getBoundingClientRect();
          const o = {bubbles: true, pointerType: 'touch', clientX: box.x + 4, clientY: box.y + 4};
          a.dispatchEvent(new PointerEvent('pointerdown', o));
          await wait(60);
          a.dispatchEvent(new PointerEvent('pointerup', o));     // 복귀 시작
          await wait(35);
          const mid = getComputedStyle(a).transform;             // 복귀 도중
          a.dispatchEvent(new PointerEvent('pointerdown', o));   // 다시 누름
          await wait(16);
          const after = getComputedStyle(a).transform;
          const jumpTo1 = after.indexOf("matrix(1, 0, 0, 1") === 0;
          a.dispatchEvent(new PointerEvent('pointercancel', o));
          await wait(30);
          const boxB = b.getBoundingClientRect();
          const o2 = {bubbles: true, pointerType: 'touch', clientX: boxB.x + 4, clientY: boxB.y + 4};
          b.dispatchEvent(new PointerEvent('pointerdown', o2));  // 다른 요소를 누름
          await wait(30);
          const aCleared = getComputedStyle(a).transform === 'none' && !a.classList.contains('is-press')
                           && !a.classList.contains('pressing') && !a.classList.contains('is-release');
          b.dispatchEvent(new PointerEvent('pointercancel', o2));
          await wait(200);
          const fade = getComputedStyle(document.querySelector('.tabbar'), '::before').pointerEvents;
          return {mid, jumpTo1, aCleared, fadePe: fade};
        }""")
        check("복귀 중 재터치가 현재값에서 이어짐", not res2["jumpTo1"], res2)
        check("다른 요소 누를 때 이전 요소 원복", res2["aCleared"] is True)
        check("탭바 페이드가 터치를 가로채지 않음", res2["fadePe"] == "none", res2["fadePe"])

        # ── 2-c. 표 안쪽 가로 스크롤에서도 눌림 해제(캡처 단계) ────────────
        page.goto((ROOT / "site" / "holdings" / "index.html").as_uri(), wait_until="load")
        page.wait_for_timeout(250)
        res3 = page.evaluate("""async () => {
          const wait = ms => new Promise(r => setTimeout(r, ms));
          const row = document.querySelector('.tbl a.rowlink') || document.querySelector('.hold-card');
          const w = document.querySelector('.tbl-wrap');
          const box = row.getBoundingClientRect();
          const o = {bubbles: true, pointerType: 'touch', clientX: box.x + 4, clientY: box.y + 4};
          row.dispatchEvent(new PointerEvent('pointerdown', o));
          await wait(40);
          const pressed = row.classList.contains('is-press');
          w.dispatchEvent(new Event('scroll', {bubbles: false}));
          await wait(260);
          return {pressed, cleared: !row.classList.contains('is-press') && !row.classList.contains('pressing')};
        }""")
        check("내부 스크롤에서 눌림 원복", res3["pressed"] and res3["cleared"], res3)

        # ── 3. 스크롤 엣지 페이드 ─────────────────────────────────────────
        page.evaluate("window.scrollTo(0, 400)")
        page.wait_for_timeout(250)
        st = page.evaluate("""() => ({scrolled: document.documentElement.classList.contains('is-scrolled'),
                                      fade: getComputedStyle(document.querySelector('.topbar'), '::after').opacity})""")
        check("스크롤 시 헤더 페이드 표시", st["scrolled"] is True and float(st["fade"]) > 0.9, st)
        page.evaluate("window.scrollTo(0, 0)")
        page.wait_for_timeout(250)
        st0 = page.evaluate("""() => ({scrolled: document.documentElement.classList.contains('is-scrolled'),
                                       fade: getComputedStyle(document.querySelector('.topbar'), '::after').opacity})""")
        check("맨 위에서 페이드 숨김", st0["scrolled"] is False and float(st0["fade"]) < 0.1, st0)

        # ── 4. 가로 표 엣지 페이드 ────────────────────────────────────────
        page.goto((ROOT / "site" / "holdings" / "index.html").as_uri(), wait_until="load")
        page.wait_for_timeout(250)
        tw = page.evaluate("""() => {
          const w = [...document.querySelectorAll('.tbl-wrap')].find(x => x.scrollWidth > x.clientWidth + 4);
          return w ? {cls: w.className, sw: w.scrollWidth, cw: w.clientWidth} : null;
        }""")
        check("넘치는 표에 가장자리 페이드", bool(tw) and "can-scroll-right" in tw["cls"], tw)

        # ── 5. 기존 기능 회귀 ─────────────────────────────────────────────
        page.goto((ROOT / "site" / "index.html").as_uri(), wait_until="load")
        page.wait_for_timeout(200)
        page.click('[data-act="theme"]')
        page.wait_for_timeout(150)
        check("테마 전환", page.evaluate("document.documentElement.dataset.theme") == "dark")
        check("테마 저장", page.evaluate("localStorage.getItem('dl.theme')") == "dark")
        page.click('[data-act="theme"]')
        page.click('[data-act="colors"]')
        page.wait_for_timeout(120)
        check("색 규칙 전환", page.evaluate("document.documentElement.dataset.colors") == "global")

        page.evaluate("window.scrollTo(0, 0)")
        tip = page.evaluate("""async () => {
          const c = document.querySelector('.chart-canvas');
          const r = c.getBoundingClientRect();
          c.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true, pointerType: 'touch',
                            clientX: r.x + r.width * 0.6, clientY: r.y + r.height * 0.5}));
          await new Promise(res => setTimeout(res, 120));
          const t = document.querySelector('.chart-tip');
          return {hidden: t.hidden, text: t.textContent.slice(0, 40)};
        }""")
        check("차트 툴팁 동작", tip["hidden"] is False, tip["text"])

        page.goto((ROOT / "site" / "holdings" / "index.html").as_uri(), wait_until="load")
        page.wait_for_timeout(200)
        sort = page.evaluate("""async () => {
          const b = document.querySelector('[data-sort="ret"]') || document.querySelector('[data-sort]');
          if (!b) return {skip: true};
          const table = document.querySelector(b.dataset.target);
          const before = [...table.tBodies[0].rows].map(r => r.dataset[b.dataset.sort]).join(',');
          b.click();
          await new Promise(r => setTimeout(r, 50));
          const after = [...table.tBodies[0].rows].map(r => r.dataset[b.dataset.sort]).join(',');
          return {skip: false, changed: before !== after, pressed: b.getAttribute('aria-pressed')};
        }""")
        check("표 정렬 동작", sort.get("skip") or (sort["changed"] and sort["pressed"] == "true"), sort)

        page.goto((ROOT / "site" / "journal" / "index.html").as_uri(), wait_until="load")
        page.wait_for_timeout(200)
        filt = page.evaluate("""async () => {
          const chips = [...document.querySelectorAll('[data-filter]')];
          const hit = chips.find(c => c.dataset.filter === '체결');
          const total = document.querySelectorAll('[data-kind]').length;
          hit.click();
          await new Promise(r => setTimeout(r, 50));
          const shown = [...document.querySelectorAll('[data-kind]')].filter(x => !x.hidden).length;
          return {total, shown, pressed: hit.getAttribute('aria-pressed')};
        }""")
        check("일지 필터 동작", filt["shown"] < filt["total"] and filt["pressed"] == "true", filt)

        check("콘솔 오류 0", not errors, errors[:3])
        ctx.close()
        browser.close()

    print(f"\n{'실패 ' + str(len(fails)) + '건: ' + ', '.join(fails) if fails else '전부 통과'}")
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())

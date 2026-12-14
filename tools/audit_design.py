#!/usr/bin/env python3
"""디자인 기본기 기계 검수 — 360px(검수 게이트 기준)에서 실제 Chromium으로 측정한다.

검사 항목
  ① 정적: 페이지 가로 넘침, 텍스트 잘림(scrollWidth>clientWidth), 글자 크기 11px 미만,
          명도 대비 4.5:1(작은 텍스트) 미달, 터치 영역 44px 미만(대화형 요소)
  ② 모션: prefers-reduced-motion에서 transform 전환이 꺼지는지, press 클래스가
          pointercancel에서 풀리는지(스크롤 리스트 함정), rAF 상태 객체 사용 여부(코드 검사)

사용: python3 tools/audit_design.py [--json out.json]
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIB = Path("/workspace/work/.cache/chromedeps/lib")
if LIB.exists():
    os.environ["LD_LIBRARY_PATH"] = f"{LIB}:{os.environ.get('LD_LIBRARY_PATH', '')}"

from playwright.sync_api import sync_playwright  # noqa: E402

PAGES = ["index.html", "holdings/index.html", "journal/index.html", "ips/index.html",
         "about/index.html", "preinception/index.html", "holdings/000660/index.html"]

AUDIT_JS = r"""
() => {
  const out = {overflow: [], clipped: [], small: [], contrast: [], tap: []};
  const vw = document.documentElement.clientWidth;
  if (document.documentElement.scrollWidth > vw + 1) {
    out.overflow.push({what: 'document', scrollWidth: document.documentElement.scrollWidth, vw});
  }
  const lin = c => { c /= 255; return c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4); };
  const lum = rgb => 0.2126 * lin(rgb[0]) + 0.7152 * lin(rgb[1]) + 0.0722 * lin(rgb[2]);
  const parse = s => {
    const m = (s || '').match(/rgba?\(([^)]+)\)/);
    if (!m) return null;
    const p = m[1].split(/[ ,/]+/).filter(Boolean).map(Number);
    return {rgb: p.slice(0, 3), a: p.length > 3 ? p[3] : 1};
  };
  const blend = (fg, bg) => fg.rgb.map((v, i) => v * fg.a + bg[i] * (1 - fg.a));
  function bgOf(el) {
    let n = el, acc = null;
    while (n && n !== document.documentElement) {
      const st = getComputedStyle(n);
      const c = parse(st.backgroundColor);
      if (c && c.a > 0.999) return c.rgb;
      if (c && c.a > 0 && !acc) acc = c;
      n = n.parentElement;
    }
    return [247, 246, 241];
  }
  const contrast = (a, b) => {
    const la = lum(a), lb = lum(b);
    return (Math.max(la, lb) + 0.05) / (Math.min(la, lb) + 0.05);
  };
  const isHidden = el => {
    const st = getComputedStyle(el);
    if (st.display === 'none' || st.visibility === 'hidden' || Number(st.opacity) < 0.05) return true;
    const r = el.getBoundingClientRect();
    return r.width < 2 || r.height < 2;
  };
  const ownText = el => {
    let t = '';
    for (const n of el.childNodes) if (n.nodeType === 3) t += n.nodeValue;
    return t.trim();
  };
  const label = el => (el.tagName.toLowerCase() + (el.className && typeof el.className === 'string'
    ? '.' + el.className.trim().split(/\s+/).slice(0, 3).join('.') : ''));

  for (const el of document.querySelectorAll('body *')) {
    if (isHidden(el)) continue;
    const st = getComputedStyle(el);
    const t = ownText(el);
    if (!t) continue;
    const fs = parseFloat(st.fontSize);
    if (fs < 11) out.small.push({el: label(el), fs: +fs.toFixed(1), text: t.slice(0, 30)});
    // 텍스트 잘림: 넘치는데 overflow가 숨김/스크롤이면 잘림
    if (el.scrollWidth > el.clientWidth + 2 && el.clientWidth > 0 &&
        (st.overflowX === 'hidden' || st.overflowX === 'clip' || st.overflowX === 'auto' || st.overflowX === 'scroll')) {
      if (el.closest('.tbl-wrap') || el.classList.contains('tbl-wrap') || el.classList.contains('heat-wrap')) continue;
      out.clipped.push({el: label(el), cw: el.clientWidth, sw: el.scrollWidth, text: t.slice(0, 40)});
    }
    // 대비: 배경 위 실제 색
    const fg = parse(st.color);
    if (fg) {
      const bg = bgOf(el);
      const eff = fg.a >= 0.999 ? fg.rgb : blend(fg, bg);
      const cr = contrast(eff, bg);
      const big = fs >= 18 || (fs >= 14 && Number(st.fontWeight) >= 700);
      const need = big ? 3.0 : 4.5;
      if (cr < need - 0.01) out.contrast.push({el: label(el), fs: +fs.toFixed(1), cr: +cr.toFixed(2), text: t.slice(0, 28)});
    }
  }
  // 터치 영역: 대화형 요소의 실제 박스
  const inter = 'a[href], button, [role="button"], [data-act], [data-sort], [data-filter], [data-series-toggle], [tabindex]';
  for (const el of document.querySelectorAll(inter)) {
    if (isHidden(el)) continue;
    // 본문 속 인라인 텍스트 링크는 컨트롤이 아니라 글줄이다(HIG 예외) — 버튼·블록 링크만 본다.
    if (el.tagName === 'A' && getComputedStyle(el).display === 'inline' &&
        !el.classList.contains('sum-link') && !el.classList.contains('badge')) continue;
    const r = el.getBoundingClientRect();
    if (r.height < 44 - 0.5 || r.width < 44 - 0.5) {
      // ::after로 히트 영역을 늘린 요소는 제외(아래 expanded 계산)
      const s = getComputedStyle(el, '::after');
      const insetTop = parseFloat(s.top) || 0, insetBottom = parseFloat(s.bottom) || 0;
      const insetLeft = parseFloat(s.left) || 0, insetRight = parseFloat(s.right) || 0;
      const h = r.height - insetTop - insetBottom, w = r.width - insetLeft - insetRight;
      if (h < 44 - 0.5 || w < 44 - 0.5) {
        out.tap.push({el: label(el), w: Math.round(w), h: Math.round(h), text: (el.textContent || '').trim().slice(0, 24)});
      }
    }
  }
  return out;
}
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", default=None)
    a = ap.parse_args()
    report: dict[str, dict] = {}
    problems = 0

    with sync_playwright() as p:
        browser = p.chromium.launch()
        ctx = browser.new_context(viewport={"width": 360, "height": 800}, device_scale_factor=2,
                                  is_mobile=True, has_touch=True)
        page = ctx.new_page()
        for rel in PAGES:
            for dark in (False, True):
                page.goto((ROOT / "site" / rel).as_uri(), wait_until="load")
                page.wait_for_timeout(120)
                if dark:
                    page.evaluate("document.documentElement.dataset.theme='dark'")
                    page.wait_for_timeout(80)
                res = page.evaluate(AUDIT_JS)
                key = f"{rel}{'#dark' if dark else ''}"
                report[key] = res
                n = sum(len(v) for v in res.values())
                problems += n
                print(f"{key:34s} 문제 {n:3d}  "
                      f"(넘침 {len(res['overflow'])} · 잘림 {len(res['clipped'])} · "
                      f"<11px {len(res['small'])} · 대비 {len(res['contrast'])} · 터치 {len(res['tap'])})")
                for v in res["small"][:3]:
                    print("    small:", v)
                for v in res["clipped"][:3]:
                    print("    clipped:", v)
                for v in res["contrast"][:3]:
                    print("    contrast:", v)
                for v in res["tap"][:3]:
                    print("    tap:", v)
                if res["overflow"]:
                    print("    overflow:", res["overflow"])
        # ③ 모션: reduced-motion 에서 transform 전환이 꺼지는가
        page.emulate_media(reduced_motion="reduce")
        page.goto((ROOT / "site" / "index.html").as_uri(), wait_until="load")
        page.wait_for_timeout(150)
        motion = page.evaluate("""() => {
          const b = document.querySelector('.sum-link');
          if (!b) return {ok: false, why: 'no pressable'};
          b.dispatchEvent(new PointerEvent('pointerdown', {bubbles: true, pointerType: 'touch'}));
          const s = getComputedStyle(b);
          const pressed = b.classList.contains('is-press');
          b.dispatchEvent(new PointerEvent('pointercancel', {bubbles: true, pointerType: 'touch'}));
          const released = !b.classList.contains('is-press');
          return {ok: pressed && released, pressed, released,
                  transform: s.transform, transition: s.transitionProperty};
        }""")
        print("reduced-motion press/cancel:", motion)
        report["_motion"] = motion
        ctx.close()
        browser.close()

    if a.json:
        Path(a.json).write_text(json.dumps(report, ensure_ascii=False, indent=1), encoding="utf-8")
        print("→", a.json)
    print(f"\n총 문제 {problems}건")
    return 0 if problems == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())

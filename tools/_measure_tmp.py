#!/usr/bin/env python3
"""임시: 팩트시트 A4 레이아웃 높이 측정 (정산 문제 진단용)."""
import json
import os
import sys
from pathlib import Path

LIB = Path("/workspace/work/.cache/chromedeps/lib")
if LIB.exists():
    os.environ["LD_LIBRARY_PATH"] = f"{LIB}:{os.environ.get('LD_LIBRARY_PATH', '')}"

from playwright.sync_api import sync_playwright

html = Path(sys.argv[1] if len(sys.argv) > 1 else "site/factsheet.html").resolve()
with sync_playwright() as p:
    b = p.chromium.launch(args=["--allow-file-access-from-files"])
    pg = b.new_context(viewport={"width": 794, "height": 1123}).new_page()
    pg.goto(html.as_uri(), wait_until="load")
    pg.emulate_media(media="print")
    pg.evaluate("() => document.fonts.ready.then(()=>true)")
    pg.wait_for_timeout(300)
    out = pg.evaluate("""() => {
      const mm = v => +(v/96*25.4).toFixed(2);
      const r = e => e.getBoundingClientRect();
      const foot = document.querySelector('.fs-foot');
      const body = document.querySelector('.fs-body');
      const cols = [...document.querySelectorAll('.fs-col')];
      return {
        bodyTop: mm(r(body).top), bodyH: mm(r(body).height),
        footTop: mm(r(foot).top), footH: mm(r(foot).height),
        bottom: Math.max(...cols.map(c => mm(r(c).bottom))),
        cols: cols.map(c => ({h: mm(r(c).height), bottom: mm(r(c).bottom),
          secs: [...c.children].map(s => ({cls: s.className, h: mm(r(s).height)}))})),
      };
    }""")
    print(json.dumps(out, ensure_ascii=False, indent=1))
    b.close()

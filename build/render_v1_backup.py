#!/usr/bin/env python3
"""파생 데이터 → 정적 사이트.

화면은 계산하지 않는다. build/derived/{기산일}.json 의 숫자를 문자열로 옮기기만 한다.
그래서 화면에 보이는 숫자와 원장에서 재계산한 숫자가 어긋날 수 없다(verify.py가 확인).

사용: python3 build/render.py
"""
from __future__ import annotations

import html
import json
import math
import shutil
import sys
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402
import factsheet_html  # noqa: E402

ASSETS = Path(__file__).resolve().parent / "assets"

NAV = [
    ("index.html", "요약", "01"),
    ("holdings/index.html", "종목", "02"),
    ("journal/index.html", "일지", "03"),
    ("ips/index.html", "원칙", "04"),
    ("about/index.html", "소개", "05"),
]

SITE_NAME = "이동훈 · 개인 계좌 운용 기록"
SITE_EN = "Donghoon Lee — Personal Equity Record"

BUCKET_COLORS = {"memory_semis": "#1f4a3c", "semi_equipment_parts": "#6b7a4e",
                 "us_platform": "#7d6a86", "cash": "#bdb9a9"}


def esc(s) -> str:
    return html.escape(str(s), quote=True)


def money(n, unit: bool = False) -> str:
    s = C.num(n)
    return f"{s}<span class=\"unit\">원</span>" if unit else s


def pct_span(v, digits: int = 2) -> str:
    cls = "up" if (v or 0) > 0 else ("down" if (v or 0) < 0 else "flat")
    return f'<span class="{cls}">{C.pct(v, digits)}%</span>'


def pp_span(v, digits: int = 2) -> str:
    cls = "up" if (v or 0) > 0 else ("down" if (v or 0) < 0 else "flat")
    return f'<span class="{cls}">{C.pct(v, digits)}%p</span>'


def signed_money_span(v) -> str:
    cls = "up" if (v or 0) > 0 else ("down" if (v or 0) < 0 else "flat")
    return f'<span class="{cls}">{C.signed(v)}</span>'


def pct_cell(v, digits: int = 2) -> str:
    """수익률 셀. 값이 없으면 '—'만 쓰고 '%'를 붙이지 않는다."""
    if v is None:
        return "—"
    cls = "up" if v > 0 else ("down" if v < 0 else "flat")
    return f'<span class="{cls}">{C.pct(v, digits)}%</span>'


def josa(word: str, pair: str) -> str:
    """받침에 맞춰 조사를 붙인다. pair 는 '이가' / '은는' / '을를'."""
    if not word:
        return word
    last = word.strip()[-1]
    code = ord(last)
    if 0xAC00 <= code <= 0xD7A3:
        has_batchim = (code - 0xAC00) % 28 != 0
    else:
        has_batchim = False
    return word + (pair[0] if has_batchim else pair[1])


def kst(ts: str | None) -> str:
    return "—" if not ts else ts[:16].replace("T", " ")


def acct_label(d: dict, aid: str) -> str:
    return next((a["label"] for a in d["accounts"] if a["id"] == aid), aid)


def basis_badge(basis: str) -> str:
    label = {"confirmed": "확정", "fact": "사실", "proposed": "제안"}.get(basis, basis)
    cls = {"confirmed": "ok", "fact": "", "proposed": "warn"}.get(basis, "")
    return f'<span class="badge {cls}">{label}</span>'


def ots_state(seal: dict) -> tuple[str, str, str]:
    """(배지 클래스, 배지 문구, 한 줄 설명)"""
    st = seal.get("ots_status")
    if st == "bitcoin":
        return "ok", "비트코인 봉인", f'블록 #{seal.get("bitcoin_block")}'
    if st == "pending":
        n = len({a.get("calendar") for a in seal.get("attestations", []) if a.get("kind") == "pending"})
        return "warn", "OTS 접수", f"캘린더 {n}곳 · 비트코인 블록 대기"
    if st == "failed":
        return "warn", "봉인 실패", "캘린더 제출 실패 — 재시도 필요"
    return "warn", "봉인 없음", "아직 제출되지 않음"


# --------------------------------------------------------------------------- #
# 공통 껍데기
# --------------------------------------------------------------------------- #
def shell(d: dict, base: str, title: str, desc: str, active: str, body: str,
          page_css: str = "", hero: str = "") -> str:
    seal = d["seal"]
    cls, label, note = ots_state(seal)
    nav_html = "\n".join(
        f'<a href="{base}{href}"{" aria-current=\"page\"" if active == href else ""}>'
        f'<span class="idx">{idx}</span>{name}</a>'
        for href, name, idx in NAV
    )
    tab_html = "\n".join(
        f'<a href="{base}{href}"{" aria-current=\"page\"" if active == href else ""}>'
        f'<span class="tick">{idx}</span><b>{name}</b></a>'
        for href, name, idx in NAV
    )
    return f"""<!doctype html>
<html lang="ko" data-theme="light" data-colors="kr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>{esc(title)}</title>
<meta name="description" content="{esc(desc)}">
<meta name="color-scheme" content="light dark">
<link rel="stylesheet" href="{base}assets/site.css">
<link rel="stylesheet" href="{base}assets/design-basics.css">
{page_css}
<script>(function(){{var r=document.documentElement;try{{var t=localStorage.getItem('dl.theme'),c=localStorage.getItem('dl.colors');if(t)r.dataset.theme=t;if(c)r.dataset.colors=c;}}catch(e){{}}}})();</script>
</head>
<body>
<a class="skip" href="#main">본문으로</a>
<header class="topbar">
  <div class="utilbar">
    <div class="utilbar-in">
      <span class="seal-state">Tamper-evident<i class="dot"></i><b>{label}</b></span>
      <div class="utilbar-right">
        <span><span class="k">기준일</span><span class="v">{d['as_of']}</span></span>
        <span><span class="k">통화</span><span class="v">KRW</span></span>
        <span><span class="k">기준</span><span class="v">순보수·세전</span></span>
      </div>
    </div>
  </div>
  <div class="navbar-in">
    <a class="brand" href="{base}index.html" aria-label="이동훈 · 개인 계좌 운용 기록">
      <span class="brand-mark"><span class="brand-name">이동훈</span><span class="brand-sub">Personal Equity Record</span></span>
    </a>
    <nav class="navtabs" aria-label="주요 문서">
      {nav_html}
    </nav>
    <div class="topbar-tools">
      <button class="seg" type="button" data-act="colors" aria-pressed="false">색 · 한국식</button>
      <button class="seg" type="button" data-act="theme" aria-pressed="false">다크</button>
    </div>
  </div>
</header>
{hero}
<div class="layout">
  <main id="main">
{body}
  </main>
</div>
<footer class="foot">
  <div class="foot-in">
    <div>
      <div class="brand-mark"><span class="brand-name">이동훈</span><span class="brand-sub">Personal Equity Record</span></div>
      <p>{esc(d['disclosures']['disclaimer_footer'])}</p>
    </div>
    <div class="row">
      <span class="lbl">Documents</span>
      <a href="{base}factsheet.html">A4 팩트시트</a>
      <a href="{base}factsheet.pdf">PDF</a>
      <a href="{base}ips/index.html#ots">OTS 검증 절차</a>
      <a href="{base}ips/index.html#method">산출 방법론</a>
      <a href="{base}preinception/index.html">출범 전 기록</a>
      <a href="{base}about/index.html">운용자·제약</a>
    </div>
  </div>
</footer>
<nav class="tabbar" aria-label="하단 메뉴">{tab_html}</nav>
<script src="{base}assets/site.js" defer></script>
</body>
</html>
"""


def section(title: str, aside: str, inner: str, anchor: str = "") -> str:
    aid = f' id="{anchor}"' if anchor else ""
    return f"""<section class="section"{aid}>
  <header class="section-head"><h2>{title}</h2><div class="aside">{aside}</div></header>
  <div class="section-body">
  {inner}
  </div>
</section>"""


# --------------------------------------------------------------------------- #
# 누적 수익률 차트 — HTML 좌표 + 0~100 정규화 SVG 선
#
# 왜 SVG 하나에 다 그리지 않는가: viewBox 폭을 고정하면 좁은 화면에서 글자가
# 같이 줄어든다(680 → 390px 이면 9px 눈금이 4.6px). 그래서 축 눈금·날짜·끝점
# 값은 HTML 텍스트(px 고정)로 얹고, 선만 viewBox 0~100 + preserveAspectRatio=
# none + vector-effect(non-scaling-stroke)로 그린다. 어떤 폭에서도 글자는
# 11~12px, 선은 2px로 남는다. (2026-12-01 사용자 지적: "가독성이 좀 떨어져")
# --------------------------------------------------------------------------- #
WD = ("월", "화", "수", "목", "금", "토", "일")


def date_wd(ds: str) -> str:
    """'2026-12-01' → '12-01 (화)'"""
    try:
        y, m, dd = ds.split("-")
        return f"{m}-{dd} ({WD[date(int(y), int(m), int(dd)).weekday()]})"
    except (ValueError, IndexError):
        return ds


def nice_ticks(lo: float, hi: float, min_n: int = 4, max_n: int = 6) -> list[float]:
    """사람이 읽는 Y축 눈금 — 1·2·2.5·5·10 × 10^k 중 눈금이 4~6개가 되는 첫 간격.

    981·1,011·1,040·1,069 같은 어중간한 값 대신 1,000·1,020·1,040·1,060 을 쓴다.
    """
    span = hi - lo
    if span <= 0:
        return [lo]
    base = math.floor(math.log10(span)) - 2
    for e in range(base, base + 5):
        for m in (1, 2, 2.5, 5, 10):
            step = m * 10 ** e
            first = math.ceil(lo / step) * step
            count = int(math.floor((hi - first) / step + 1e-9)) + 1
            if min_n <= count <= max_n:
                return [round(first + i * step, 6) for i in range(count)]
    return [round(lo, 2), round(hi, 2)]


def chart_cumulative(series: list[dict], comparison: dict | None = None) -> str:
    """누적 수익률 곡선 — 포트폴리오 실선 + BM_A 점선 + 비교 지수(토글).

    기산점이 1개뿐이어도 '빈 상자'로 두지 않는다: 1,000.00 기준선과 다음 정산일을
    보여 주어 화면이 무엇을 기다리는지 읽히게 한다.
    """
    comp_items = {i["key"]: i for i in ((comparison or {}).get("items") or [])}
    comp_keys = [k for k in ("KOSPI", "KOSDAQ", "SP500", "NASDAQ100") if k in comp_items]

    # ── 기산점 하나뿐인 상태 ────────────────────────────────────────────────
    if len(series) < 2:
        s = series[0] if series else {"nav_index": C.NAV_INDEX_BASE, "date": "—"}
        return f"""<div class="chart-wrap chart-empty">
  <div class="cf-row">
    <b class="cf-v">{s['nav_index']:,.2f}</b>
    <span class="cf-k">기산 {s.get('date', '—')} = 1,000.00 · 다음 정산일 →</span>
  </div>
  <div class="note">
    <span>다음 일별 정산(첫 종가)부터 곡선이 그려집니다.</span>
    <span class="tiny">산출: 일별 연결 TWR · 수익률 = (NAV − 입출금) ÷ 전일 NAV − 1</span>
  </div>
</div>"""

    dates = [p["date"] for p in series]
    n = len(series)

    def xp(i: int) -> float:
        return i / (n - 1) * 100

    rows = [{
        "key": "portfolio", "label": "포트폴리오", "sw": "portfolio", "cls": "line-port",
        "v": [p["nav_index"] for p in series],
        "p": [p["twr_cum_pct"] for p in series],
        "nav": [p["nav_krw"] for p in series],
    }]
    if any(p.get("bench_index") is not None for p in series):
        rows.append({"key": "bm", "label": "BM_A", "sw": "bm", "cls": "line-bm",
                     "v": [p.get("bench_index") for p in series],
                     "p": [p.get("bench_cum_pct") for p in series]})
    for k in comp_keys:
        by_date = {pt["date"]: pt for pt in comp_items[k]["points"]}
        rows.append({"key": k.lower(), "label": comp_items[k]["label"],
                     "sw": f"series-{k.lower()}", "cls": f"line-ref series-{k.lower()}",
                     "v": [by_date[d]["index"] if d in by_date else None for d in dates],
                     "p": [by_date[d]["cum_pct"] if d in by_date else None for d in dates]})

    vals = [v for r in rows for v in r["v"] if v is not None]
    data_lo, data_hi = min(vals), max(vals)
    if data_hi - data_lo < 1e-6:
        data_hi, data_lo = data_hi + 1, data_lo - 1
    # 눈금은 여백을 준 정의역 위에서 고른다 — 데이터가 마지막 눈금보다 위로 떠서
    # 축 기준을 잃는 일이 없다(상단 눈금까지 데이터가 모두 안에 들어온다).
    pad = (data_hi - data_lo) * 0.06
    lo, hi = data_lo - pad, data_hi + pad
    ticks = nice_ticks(lo, hi)
    lo = min(lo, ticks[0])
    hi = max(hi, ticks[-1])

    def yp(v: float) -> float:
        """값 → 캔버스 위에서의 %(위가 0)."""
        return (hi - v) / (hi - lo) * 100

    # ── 눈금·기산 기준선 ───────────────────────────────────────────────────
    grid, ylabels = [], []
    for tv in ticks:
        y = yp(tv)
        ylabels.append(f'<span style="top:{y:.2f}%">{tv:,.0f}</span>')
        if abs(tv - C.NAV_INDEX_BASE) < 1e-6:
            ylabels[-1] = f'<span class="base" style="top:{y:.2f}%">{tv:,.0f}</span>'
            continue
        grid.append(f'<i style="top:{y:.2f}%"></i>')
    base_html = ""
    if lo < C.NAV_INDEX_BASE < hi:
        base_html = (f'<div class="chart-base" style="top:{yp(C.NAV_INDEX_BASE):.2f}%">'
                     f'<span>기산 1,000.00</span></div>')

    # ── 선 (면적 → 지수 → 벤치 → 포트폴리오 순으로 겹친다) ─────────────────
    polys = []
    for r in rows:
        pts = [(xp(i), yp(v)) for i, v in enumerate(r["v"]) if v is not None]
        if len(pts) < 2:
            continue
        polys.append(f'<polyline class="{r["cls"]}" data-series="{r["key"]}" points="'
                     + " ".join(f"{a:.2f},{b:.2f}" for a, b in pts) + '"/>')
    port_pts = [(xp(i), yp(v)) for i, v in enumerate(rows[0]["v"]) if v is not None]
    area = ""
    if len(port_pts) >= 2:
        # 면적은 차트 바닥이 아니라 기산 1,000.00 선까지 칠한다 — 기준선 아래 여백을
        # 칠하면 '기산 대비 초과분'이라는 의미가 흐려진다(제미나이 1회차 지적).
        base_y = yp(C.NAV_INDEX_BASE) if lo < C.NAV_INDEX_BASE < hi else 100.0
        area = ('<polygon class="chart-area" points="'
                + f"{port_pts[0][0]:.2f},{base_y:.2f} "
                + " ".join(f"{a:.2f},{b:.2f}" for a, b in port_pts)
                + f' {port_pts[-1][0]:.2f},{base_y:.2f}"/>')
    # ── 데이터 점 (40점 이하는 전부, 그 이상은 시작·끝만) ──────────────────
    dot_idx = list(range(n)) if n <= 40 else [0, n - 1]
    dots = "".join(f'<i style="left:{xp(i):.2f}%;top:{yp(rows[0]["v"][i]):.2f}%"></i>'
                   for i in dot_idx)

    # ── 날짜 눈금 ──────────────────────────────────────────────────────────
    lab = list(range(n)) if n <= 8 else sorted(
        {0, round((n - 1) / 4), round((n - 1) / 2), round((n - 1) * 3 / 4), n - 1})
    xlabels = []
    for i in lab:
        cls = "x-first" if i == 0 else ("x-last" if i == n - 1 else "")
        xlabels.append(f'<span class="{cls}" style="left:{xp(i):.2f}%">{dates[i][5:]}</span>')

    # ── 끝점 값 (오른쪽 여백) ──────────────────────────────────────────────
    # 수익률 %는 위 머리글과 아래 범례에 이미 있으므로 끝점에는 지수값만 남긴다
    # (제미나이 1회차: 동일 수치 중복 · 오른쪽 여백 잠식).
    last_v, last_p = rows[0]["v"][-1], rows[0]["p"][-1]
    end_html = (f'<div class="chart-end"><i style="top:{yp(last_v):.2f}%">'
                f'<b>{last_v:,.2f}</b></i></div>')

    # ── 툴팁 데이터 ────────────────────────────────────────────────────────
    payload = {
        "dates": dates,
        "labels": [date_wd(dd) for dd in dates],
        "domain": [round(lo, 4), round(hi, 4)],
        "rows": [{
            "key": r["key"], "label": r["label"], "sw": r["sw"],
            "v": [None if v is None else round(v, 2) for v in r["v"]],
            "p": [None if v is None else round(v, 4) for v in r["p"]],
            **({"nav": r["nav"]} if r.get("nav") else {}),
        } for r in rows],
    }
    payload_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")

    # 기본으로 켜 둔 선(포트폴리오·BM_A·코스피) 외에는 감춘 상태로 시작한다 —
    # 칩의 aria-pressed 와 실제 화면이 어긋나면 첫 클릭이 아무 일도 하지 않는 것처럼 보인다.
    off = " ".join(f"off-{r['key']}" for r in rows[1:] if r["key"] not in ("bm", "kospi"))
    wrap_cls = f"chart-wrap {off}" if off else "chart-wrap"
    aria = (f"누적 수익률 곡선. {dates[-1]} 포트폴리오 NAV 지수 {last_v:,.2f}, "
            f"기산 대비 {C.pct(last_p)}%.")
    return f"""<div class="{wrap_cls}" data-chart role="img" aria-label="{esc(aria)}">
  <div class="chart-plot">
    <div class="chart-y">{''.join(ylabels)}</div>
    <div class="chart-canvas">
      <div class="chart-grid">{''.join(grid)}</div>
      {base_html}
      <svg class="chart-lines" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
        {area}{''.join(reversed(polys))}
      </svg>
      <div class="chart-dots">{dots}</div>
      <div class="chart-focus"></div>
      <div class="chart-cursor" hidden></div>
      <div class="chart-tip" hidden></div>
    </div>
    {end_html}
    <div class="chart-x">{''.join(xlabels)}</div>
  </div>
  <script type="application/json" class="chart-data">{payload_json}</script>
</div>"""


def pct_cls(v) -> str:
    return "up" if (v or 0) > 0 else ("down" if (v or 0) < 0 else "flat")


def svg_drawdown(dd: list[dict], height: int = 150) -> str:
    if len(dd) < 2:
        return """<div class="chart-empty">
  <b>표본 부족</b>
  <span>표본 1일. 최대 낙폭은 20거래일 누적 후 산출.</span>
</div>"""
    w, h = 680, height
    pad_l, pad_r, pad_t, pad_b = 46, 12, 12, 24
    vals = [p["dd_pct"] for p in dd]
    lo = min(vals + [-0.1])
    hi = 0.0

    def x(i):
        return pad_l + (w - pad_l - pad_r) * i / (len(dd) - 1)

    def y(v):
        return pad_t + (h - pad_t - pad_b) * (hi - v) / (hi - lo)

    pts = " ".join(f"{x(i):.1f},{y(v):.1f}" for i, v in enumerate(vals))
    area = f"{pad_l},{y(0):.1f} " + pts + f" {x(len(dd) - 1):.1f},{y(0):.1f}"
    return f"""<svg class="chart" viewBox="0 0 {w} {h}" role="img" aria-label="낙폭 곡선">
  <line class="zero" x1="{pad_l}" x2="{w - pad_r}" y1="{y(0):.1f}" y2="{y(0):.1f}"/>
  <text class="axis-label" x="{pad_l - 6}" y="{y(0) + 3:.1f}" text-anchor="end">0%</text>
  <text class="axis-label" x="{pad_l - 6}" y="{y(lo) + 3:.1f}" text-anchor="end">{lo:.1f}%</text>
  <polygon class="area" points="{area}"/>
  <polyline class="line-port" points="{pts}"/>
</svg>"""


def meter(value: float, max_abs: float, negative: bool = False) -> str:
    """기여도 막대 — 0을 가운데 두고 양·음으로 갈라 그린다."""
    half = 0 if not max_abs else min(50, abs(value) / max_abs * 50)
    if value >= 0:
        bar = f'<i class="pos" style="left:50%;width:{half:.1f}%"></i>'
    else:
        bar = f'<i class="neg" style="right:50%;width:{half:.1f}%"></i>'
    cls = "up" if value > 0 else ("down" if value < 0 else "flat")
    return (f'<div class="meter"><div class="meter-track dv">{bar}</div>'
            f'<span class="meter-val {cls}">{C.pct(value)}%p</span></div>')


# --------------------------------------------------------------------------- #
# 요약 (/) — 2026-12-07 승인 시안 A
#
# 위계: 상태(메타 띠) → 성과(KPI·곡선) → 구성(자산배분·보유·집중도·리스크)
#       → 무결성(봉인·출범 전). 시안 A 그대로 다만 숫자는 전부
# build/derived/{기산일}.json 에서 문자열로만 옮긴다(화면은 계산하지 않는다).
# 색은 손익에만 상승·하락 토큰(--up/--down)을 쓰고, 자산군은 별도 토큰
# (--cls-*)으로 분리해 "색=손익" 혼동을 막는다. 줄글·상세 표는 하위 탭으로
# 내리고(성과·리스크 → /ips#performance, 기여도 → /holdings#attribution,
# 원장 변경 → /journal#ledger), 요약에는 그 탭으로 가는 링크만 남긴다.
# --------------------------------------------------------------------------- #
BUCKET_CLASS = {"memory_semis": "mem", "semi_equipment_parts": "eq",
                "us_platform": "plat", "cash": "cash"}


def sparkline(values: list, cls: str = "port", dash: bool = False) -> str:
    """KPI 스파크라인 — 값만 정규화해 그린다(축·눈금 없음).

    viewBox 0~100 + preserveAspectRatio=none 이라 어떤 폭에서도 카드 폭을 채우고,
    선 굵기는 vector-effect 로 고정한다(좁은 화면에서 선이 사라지지 않게).
    """
    vals = [v for v in values if v is not None]
    if len(vals) < 2:
        return ""
    lo, hi = min(vals), max(vals)
    if hi - lo < 1e-9:
        mid = (hi + lo) / 2
        lo, hi = mid - 1, mid + 1
    pad = (hi - lo) * 0.14
    lo, hi = lo - pad, hi + pad
    n = len(values)
    pts = " ".join(f"{i / (n - 1) * 100:.2f},{(hi - v) / (hi - lo) * 100:.2f}"
                   for i, v in enumerate(values) if v is not None)
    dash_attr = ' stroke-dasharray="4 3"' if dash else ""
    return (f'<svg class="sum-spark" viewBox="0 0 100 100" preserveAspectRatio="none" '
            f'aria-hidden="true"><polyline class="sp-{cls}" points="{pts}"{dash_attr}/></svg>')


def sparkline_multi(lines: list) -> str:
    """여러 계열을 **같은 세로 눈금**으로 겹쳐 그린다.

    계열마다 따로 정규화하면 두 선의 높이를 비교할 수 없다(같은 1,000 기준인데
    한쪽만 확대되는 착시). 포트폴리오와 BM_A 를 한 SVG 안에서 같은 domain 으로 그린다.
    """
    vals = [v for vs, _, _ in lines for v in vs if v is not None]
    if len(vals) < 2:
        return ""
    lo, hi = min(vals), max(vals)
    if hi - lo < 1e-9:
        mid = (hi + lo) / 2
        lo, hi = mid - 1, mid + 1
    pad = (hi - lo) * 0.14
    lo, hi = lo - pad, hi + pad
    out = []
    for vs, cls, dash in lines:
        n = len(vs)
        pts = " ".join(f"{i / (n - 1) * 100:.2f},{(hi - v) / (hi - lo) * 100:.2f}"
                       for i, v in enumerate(vs) if v is not None)
        dash_attr = ' stroke-dasharray="4 3"' if dash else ""
        out.append(f'<polyline class="sp-{cls}" points="{pts}"{dash_attr}/>')
    return ('<svg class="sum-spark" viewBox="0 0 100 100" preserveAspectRatio="none" '
            f'aria-hidden="true">{"".join(out)}</svg>')


def card_head(title: str, sub: str = "", aside: str = "") -> str:
    s = f'<span class="sum-h-sub">{esc(sub)}</span>' if sub else ""
    a = f'<div class="sum-h-aside">{aside}</div>' if aside else ""
    return f'<div class="sum-card-head"><h2>{title}{s}</h2>{a}</div>'


def performance_inner(d: dict) -> str:
    """성과 · 리스크 상세 — 요약에서 내린 기간표·채워지는 시점·각주·월별·리스크·낙폭.

    /ips#performance 가 이 블록을 싣는다. 요약 탭의 곡선·KPI와 같은 파생 데이터를
    쓰므로 두 화면의 숫자가 어긋날 수 없다.
    """
    t = d["totals"]
    perf = d["performance"]
    day = d.get("day") or {}
    reached = [p["label"] for p in perf["periods"] if p["available"] and p["label"] != "개시 이후"]
    perf_note1 = (f"개시 이후 누적 {C.pct(perf['series'][-1]['twr_cum_pct'])}% "
                  f"(표본 {perf['sample']['days']}일). " +
                  (("도달한 기간: " + "·".join(reached) + ".") if reached
                   else "1개월·3개월·YTD·1년은 기간 미도달 — 값을 만들지 않습니다."))
    if perf["benchmark"]["status"] == "active":
        perf_note2 = (f"벤치마크 기준값 {perf['benchmark']['base_date']} 종가 "
                      f"(KOSPI200 {C.num(perf['benchmark']['base_closes']['KOSPI200'], 2)} · "
                      f"Nasdaq100 {C.num(perf['benchmark']['base_closes']['NASDAQ100'], 2)}). "
                      f"일별 50:50 복원 · Nasdaq100은 매일 기준환율로 원화 환산.")
    else:
        perf_note2 = f"벤치마크: {perf['benchmark_first_expected']} 첫 종가부터 산출. 그전 비교값 없음."

    period_rows = "\n".join(
        f"""<tr><td>{p['label']}</td>
        <td class="num">{C.pct(p['port_pct']) + '%' if p['available'] else '—'}</td>
        <td class="num">{C.pct(p['bench_pct']) + '%' if p.get('bench_pct') is not None else '—'}</td>
        <td class="num">{C.pct(p['diff_pp']) + '%p' if p.get('diff_pp') is not None else '—'}</td>
        <td class="muted small">{esc(p['note'])}</td></tr>"""
        for p in perf["periods"])

    period_tbl = f"""
<div class="tbl-wrap">
<table class="tbl">
  <caption>As of {d['as_of']} · KRW · 순보수(Net of Fees) · 세전(Pre-Tax) · 일별 연결 TWR · 12개월 미만은 연율화하지 않음</caption>
  <thead><tr><th>기간</th><th class="num">포트폴리오</th><th class="num">벤치마크</th><th class="num">차이</th><th>비고</th></tr></thead>
  <tbody>{period_rows}</tbody>
</table>
</div>
<ul class="notes">
  <li><span class="n">1</span><span>{esc(perf_note1)}</span></li>
  <li><span class="n">0</span><span>'당일 변동' {C.signed(day.get('pnl_krw'))}원({C.pct(day.get('pct'))}%)은 {esc(day.get('price_date') or '—')} 종가 기준 <b>보유 잔고 종목</b>의
  {esc(day.get('prev_price_date') or '—')} 종가 대비 평가액 증감 합계입니다. 당일 전량 매도한 종목의 손익과 장중 체결 단가 차이는 빠져 있어,
  계좌 전체의 실제 하루 성과는 일별 TWR {C.pct(d['twr_daily_pct'])}%입니다(TWR에 당일 변동이 포함되지 않습니다).
  기산일 화면의 값은 기산 전 변동으로, 이 계좌의 성과가 아닙니다.</span></li>
  <li><span class="n">2</span><span>{esc(perf_note2)}</span></li>
</ul>"""

    months = [f"{m}월" for m in range(1, 13)]
    years = sorted({m["month"][:4] for m in perf["monthly"]})
    heat_rows = []
    for y in years:
        cells = []
        for m in range(1, 13):
            row = next((x for x in perf["monthly"] if x["month"] == f"{y}-{m:02d}"), None)
            if row:
                cls = "pos" if row["twr_pct"] > 0 else ("neg" if row["twr_pct"] < 0 else "")
                cells.append(f'<td class="{cls}"><span>{C.pct(row["twr_pct"], 1)}</span></td>')
            else:
                cells.append('<td class="empty"><span>·</span></td>')
        ytd = ((1 + perf["series"][-1]["twr_cum_pct"] / 100) - 1) * 100 if y == d["as_of"][:4] else 0.0
        heat_rows.append(f'<tr><th>{y}</th>{"".join(cells)}<td class="empty"><span>{C.pct(ytd, 1)}</span></td></tr>')
    partial = [m for m in perf["monthly"] if m["partial"]]
    heatmap = f"""
<div class="heat-wrap">
<table class="heat">
  <thead><tr><th style="text-align:left">연도</th>{''.join(f'<th>{m}</th>' for m in months)}<th>연간</th></tr></thead>
  <tbody>{''.join(heat_rows)}</tbody>
</table>
</div>
<div class="tiny" style="margin-top:8px">색은 3단(양·0·음)만 씁니다. {esc(', '.join(m['month'][5:] + '월 부분월' for m in partial)) if partial else '완결 월만 표시'}.</div>"""

    monthly_rows = "\n".join(
        f"""<tr><td>{m['month']}{' <span class="tiny">부분</span>' if m['partial'] else ''}</td>
        <td class="num">{C.num(m['begin_nav']) if m['begin_nav'] else '—'}</td>
        <td class="num">{C.num(m['inflow']) if m['inflow'] else '0'}</td>
        <td class="num">{C.num(m['outflow']) if m['outflow'] else '0'}</td>
        <td class="num">{C.num(m['dividend']) if m['dividend'] else '0'}</td>
        <td class="num">{C.num(m['end_nav'])}</td><td class="num">{C.pct(m['twr_pct'])}%</td>
        <td class="num">{C.pct(m['bench_pct']) if m['bench_pct'] is not None else '—'}{'%' if m['bench_pct'] is not None else ''}</td>
        <td class="num">{C.pct(m['excess_pp']) + '%p' if m['excess_pp'] is not None else '—'}</td>
        <td class="num">{m['trades']}</td></tr>"""
        for m in perf["monthly"])
    monthly_tbl = f"""
<div class="tbl-wrap hint">
<table class="tbl stick">
  <caption>월별 상세 — 이 표가 TWR의 증거입니다. 기초NAV·현금흐름·기말NAV가 다 보여야 검산할 수 있습니다.</caption>
  <thead><tr><th>월</th><th class="num">기초NAV</th><th class="num">입금</th><th class="num">출금</th>
  <th class="num">배당</th><th class="num">기말NAV</th><th class="num">월 TWR</th><th class="num">벤치</th>
  <th class="num">초과</th><th class="num">거래</th></tr></thead>
  <tbody>{monthly_rows}</tbody>
</table>
</div>
<div class="tiny" style="margin-top:8px">기산월은 부분월입니다. 기초NAV가 없는 이유는 {d['inception']['date']}가 첫 평가일이기 때문입니다.
입금·출금은 외부 현금흐름만이고, 배당·이자는 외부 흐름이 아니라 수익으로 처리합니다.</div>"""

    risk_rows = "\n".join(
        f"""<tr><td>{esc(r['label'])}</td>
        <td class="num">{('—' if r['value'] is None else (C.pct(r['value'], 2) + r['unit']))}</td>
        <td class="muted small">{esc(r['note'])}</td></tr>"""
        for r in perf["risk"])
    risk_tbl = f"""
<div class="callout warn" style="margin-bottom:10px">
  <b>표본 {perf['sample']['days']}일 — 연율 지표는 계산하지 않습니다.</b>
  12개월 미만 구간의 샤프·정보비율·베타는 통계적 의미가 없습니다. 값을 채우는 대신 비워 둡니다.
</div>
<div class="tbl-wrap">
<table class="tbl">
  <caption>리스크 — 일별 NAV 기준 · 벤치마크 정의는 원칙 문서 참조</caption>
  <thead><tr><th>지표</th><th class="num">값</th><th>비고</th></tr></thead>
  <tbody>{risk_rows}</tbody>
</table>
</div>"""

    soon_curve_row = ("" if len(perf["series"]) >= 2 else
                      f'<tr><td class="name">누적 수익률 곡선 · 벤치마크</td>'
                      f'<td class="nowrap">{perf["benchmark_first_expected"][5:]}(월) 첫 종가부터</td>'
                      f'<td class="muted small">일별 TWR · 포트 / 주 벤치마크 / 섹터 보조선</td></tr>')
    inception_month = int(d["inception"]["date"][5:7])
    soon = f"""
<div class="callout warn" style="margin-bottom:14px">
  <b>표본 {perf['sample']['days']}일 — 아직 계산하지 않는 것.</b>
  비어 있는 칸은 0이 아니라 '계산 전'입니다. 언제 채워지는지만 적습니다.
</div>
<div class="tbl-wrap">
<table class="tbl">
  <caption>표가 비어 있는 항목과, 그 항목이 채워지는 시점입니다. 값은 채우지 않고 시점만 적습니다.</caption>
  <thead><tr><th>항목</th><th>시작</th><th>조건</th></tr></thead>
  <tbody>
    {soon_curve_row}
    <tr><td class="name">월별 수익률 · 월별 상세</td>
      <td class="nowrap">{inception_month}월 마감 이후</td>
      <td class="muted small">기초NAV · 현금흐름 · 기말NAV가 갖춰질 때</td></tr>
    <tr><td class="name">리스크 (MDD · 변동성 · 베타)</td>
      <td class="nowrap">20거래일 뒤</td>
      <td class="muted small">연율 지표는 12개월 전까지 쓰지 않음</td></tr>
    <tr><td class="name">낙폭 곡선</td>
      <td class="nowrap">20거래일 뒤</td>
      <td class="muted small">고점 대비 일별 NAV</td></tr>
  </tbody>
</table>
</div>"""

    if perf["sample"]["days"] < 20:
        return ("<div class='callout warn' style='margin-bottom:14px'><b>표본 "
                f"{perf['sample']['days']}일.</b> 기간별 수익률은 도달한 기간만 적고, "
                "나머지는 값을 만들지 않습니다. 월별·낙폭 표는 20거래일 뒤에 채웁니다.</div>"
                + "<div class='subhead'><b>기간별 수익률</b><span>도달하지 않은 기간은 비웁니다</span></div>"
                + period_tbl + soon + risk_tbl)
    body = period_tbl + "<div class='subhead'><b>월별 수익률</b><span>3단 색 · 부분월 표시</span></div>" + heatmap
    body += "<div class='subhead'><b>월별 상세</b><span>현금흐름 포함</span></div>" + monthly_tbl
    body += "<div class='subhead'><b>리스크</b><span>표본 부족 라벨 고정</span></div>" + risk_tbl
    body += ("<div class='subhead'><b>낙폭</b><span>고점 대비 · 일별</span></div>"
             "<div class='card'>" + svg_drawdown(perf["drawdown"]) + "</div>")
    return body


def render_index(d: dict, base: str) -> str:
    t = d["totals"]
    con = d["concentration"]
    perf = d["performance"]
    seal = d["seal"]
    www = "ips/index.html"
    cls, label, note = ots_state(seal)
    memory = next(b for b in d["buckets"] if b["key"] == "memory_semis")
    semis = next(b for b in d["buckets"] if b["key"] == "semi_equipment_parts")
    us = next(b for b in d["buckets"] if b["key"] == "us_platform")
    cash_b = d["cash_bucket"]
    series = perf["series"]
    latest_row = series[-1]
    latest_twr = latest_row["twr_cum_pct"]
    nav_idx = d.get("nav_index") if d.get("nav_index") is not None else latest_row["nav_index"]
    day = d.get("day") or {}
    ch = d.get("change") or {}
    bench_cum = latest_row.get("bench_cum_pct")
    bench_idx = latest_row.get("bench_index")
    bench_diff = (latest_twr - bench_cum) if bench_cum is not None else None

    # 고점 대비 — 일별 NAV 고점(지수) 대비 현재. 낙폭 시계열의 마지막 값과 같은 수다.
    peak_idx = max(p["nav_index"] for p in series)
    dd_last = perf["drawdown"][-1]["dd_pct"] if perf["drawdown"] else None

    # KPI 1 — 총 운용자산. 전일 대비는 NAV 변화(환율 포함)이고, 보유 종목만의 변동은
    # 환율효과를 빼므로 아래 작은 줄에 따로 적는다(두 수의 의미가 다르다).
    nav_day = ch.get("nav_krw")
    nav_day_pct = ch.get("nav_pct")
    nav_day_html = ""
    if nav_day is not None:
        arrow = "▲" if nav_day > 0 else ("▼" if nav_day < 0 else "·")
        nav_day_html = (f'<span class="{pct_cls(nav_day)}">{arrow} {C.num(abs(nav_day))}</span>'
                        f'<span class="{pct_cls(nav_day_pct)}">{C.pct(nav_day_pct)}%</span>'
                        f'<span>전일</span>')
    day_pnl_line = ""
    if day.get("pnl_krw") is not None:
        day_pnl_line = (f'<div class="sum-kpi-note">보유 종목 {C.signed(day["pnl_krw"])}원 '
                        f'({C.pct(day.get("pct"))}%) · 환율효과 제외</div>')

    # KPI 4 — 보유 평가손익. 막대는 매입원가 대비 손익 비율(부호 그대로).
    pnl_share = (t["pnl_krw"] / t["equity_krw"] * 100) if t["equity_krw"] else 0.0
    pnl_share = max(-100.0, min(100.0, pnl_share))
    pnl_bar = (f'<i class="base" style="width:{100 - abs(pnl_share):.2f}%"></i>'
               f'<i class="{pct_cls(t["pnl_krw"])}" style="width:{abs(pnl_share):.2f}%"></i>')

    kpis = f"""
<section class="sum-kpis" aria-label="핵심 지표">
  <article class="sum-kpi">
    <div class="sum-kpi-head"><span class="sum-kpi-label">총 운용자산</span><span class="sum-kpi-tag">NAV · KRW</span></div>
    <div class="sum-kpi-value">{C.num(t['nav_krw'])}<span class="unit">원</span></div>
    <div class="sum-kpi-sub">{nav_day_html}</div>
    {day_pnl_line}
    <div class="sum-split" aria-hidden="true">
      <i class="eq" style="width:{t['equity_weight_pct']:.2f}%"></i>
      <i class="cash" style="width:{t['cash_weight_pct']:.2f}%"></i>
    </div>
    <div class="sum-kpi-foot">
      <span>주식 {C.num(t['equity_krw'])} ({C.pct(t['equity_weight_pct'], signed=False)}%)</span>
      <span>현금 {C.num(t['cash_krw'])} ({C.pct(t['cash_weight_pct'], signed=False)}%)</span>
    </div>
  </article>

  <article class="sum-kpi">
    <div class="sum-kpi-head"><span class="sum-kpi-label">누적 TWR</span><span class="sum-kpi-tag">기산 1,000</span></div>
    <div class="sum-kpi-value {pct_cls(latest_twr)}">{C.pct(latest_twr)}<span class="unit">%</span></div>
    <div class="sum-kpi-sub"><span>NAV 지수</span><b>{C.num(nav_idx, 2)}</b>
      <span>· 일 {C.pct(d['twr_daily_pct'])}%</span></div>
    {sparkline([p["nav_index"] for p in series], pct_cls(latest_twr))}
    <div class="sum-kpi-foot"><span>기산 {d['inception']['date']} = 1,000.00</span>
      <span>표본 {perf['sample']['days']}일</span></div>
  </article>

  <article class="sum-kpi">
    <div class="sum-kpi-head"><span class="sum-kpi-label">벤치마크 대비</span><span class="sum-kpi-tag">BM_A</span></div>
    <div class="sum-kpi-value {pct_cls(bench_diff)}">{C.pct(bench_diff) if bench_diff is not None else '—'}<span class="unit">%p</span></div>
    <div class="sum-kpi-sub"><span>포트 {C.pct(latest_twr)}%</span><span>·</span>
      <span>BM {C.pct(bench_cum) if bench_cum is not None else '—'}%</span></div>
    {sparkline_multi([([p.get("bench_cum_pct") for p in series], "bm", True),
                      ([p["twr_cum_pct"] for p in series], pct_cls(bench_diff), False)])}
    <div class="sum-kpi-foot"><span>KOSPI200 50% + Nasdaq100 50%</span><span>원화 환산</span></div>
  </article>

  <article class="sum-kpi">
    <div class="sum-kpi-head"><span class="sum-kpi-label">보유 평가손익</span><span class="sum-kpi-tag">미실현</span></div>
    <div class="sum-kpi-value {pct_cls(t['pnl_krw'])}">{C.signed(t['pnl_krw'])}<span class="unit">원</span></div>
    <div class="sum-kpi-sub"><span class="{pct_cls(t['return_pct'])}">{C.pct(t['return_pct'])}%</span>
      <span>· 매입원가 {C.num(t['cost_krw'])}</span></div>
    <div class="sum-split" aria-hidden="true">{pnl_bar}</div>
    <div class="sum-kpi-foot"><span>원가 {C.num(t['cost_krw'])}</span><span>평가 {C.num(t['equity_krw'])}</span></div>
  </article>
</section>"""

    # ── 누적 수익률 곡선 + 사이드 값 ────────────────────────────────────────
    comp = d.get("comparison") or {"items": []}
    chips_live = perf["benchmark_points"] >= 2
    idx_chips = "".join(
        f'<button class="chip chip-line" type="button" data-series-toggle="{i["key"].lower()}" '
        f'{"disabled" if not chips_live else ""} '
        f'aria-pressed="{"true" if i["key"] in ("KOSPI",) and chips_live else "false"}">'
        f'<i class="lg-ref series-{i["key"].lower()}"></i>{esc(i["label"])}'
        f'<b class="chip-v {pct_cls(i["points"][-1]["cum_pct"] if i.get("points") else None)}">'
        f'{C.pct(i["points"][-1]["cum_pct"]) if i.get("points") else "—"}%</b></button>'
        for i in comp["items"] if i["key"] in ("KOSPI", "KOSDAQ", "SP500", "NASDAQ100"))

    chart = f"""
<article class="sum-card">
  {card_head("누적 수익률",
             f"NAV 지수 · 기산 {d['inception']['date']} = 1,000.00",
             f'<div class="chips sum-chips">{idx_chips}</div>')}
  <div class="sum-perf">
    <div class="sum-chart">{chart_cumulative(series, comp)}</div>
    <aside class="sum-perf-side">
      <div class="ps"><span>포트폴리오</span><b>{C.num(nav_idx, 2)}</b>
        <em class="{pct_cls(latest_twr)}">{C.pct(latest_twr)}%</em></div>
      <div class="ps"><span>BM_A</span><b>{C.num(bench_idx, 2) if bench_idx is not None else '—'}</b>
        <em class="{pct_cls(bench_cum)}">{C.pct(bench_cum) if bench_cum is not None else '—'}%</em></div>
      <div class="ps"><span>초과</span><b class="{pct_cls(bench_diff)}">{C.pct(bench_diff) if bench_diff is not None else '—'}%p</b></div>
      <div class="ps small"><span>고점 대비</span>
        <b class="{pct_cls(dd_last)}">{C.pct(dd_last) if dd_last is not None else '—'}%</b>
        <em>{C.num(peak_idx, 2)} → {C.num(nav_idx, 2)}</em></div>
      <a class="sum-link" href="{base}{www}#performance">성과·리스크 상세 →</a>
    </aside>
  </div>
  <div class="legend legend-chart">
    <span><i class="lg-port"></i>포트폴리오 (일별 TWR)</span>
    <span><i class="lg-bm"></i>BM_A · KOSPI200 50% + Nasdaq100 50%</span>
    <span class="lg-note">판정은 BM_A 하나로 · 지수선은 해석용</span>
  </div>
  <div class="tiny chart-note">회색 점선이 판정 기준(BM_A)입니다. 칩으로 켜는 비교 지수는 해석용입니다.</div>
</article>"""

    # ── 자산배분 ────────────────────────────────────────────────────────────
    bucket_rows = []
    for b in d["buckets"]:
        bucket_rows.append(f"""
      <div class="sum-bar">
        <span class="sum-dot cls-{BUCKET_CLASS[b['key']]}"></span>
        <div class="sum-bar-mid">
          <div class="sum-bar-name"><b>{esc(b['label'])}</b><span>{esc(b['desc'].split(',')[0])}</span></div>
          <div class="sum-bar-track"><i class="cls-{BUCKET_CLASS[b['key']]}" style="width:{b['weight_nav_pct']:.2f}%"></i></div>
        </div>
        <span class="sum-bar-pct">{C.pct(b['weight_nav_pct'], signed=False)}%</span>
        <span class="sum-bar-con {pct_cls(b['contribution_pct'])}">{C.pct(b['contribution_pct'])}%p</span>
      </div>""")
    bucket_rows.append(f"""
      <div class="sum-bar">
        <span class="sum-dot cls-cash"></span>
        <div class="sum-bar-mid">
          <div class="sum-bar-name"><b>{esc(cash_b['label'])}</b><span>{esc(cash_b['desc'])}</span></div>
          <div class="sum-bar-track"><i class="cls-cash" style="width:{cash_b['weight_nav_pct']:.2f}%"></i></div>
        </div>
        <span class="sum-bar-pct">{C.pct(cash_b['weight_nav_pct'], signed=False)}%</span>
        <span class="sum-bar-con flat">—</span>
      </div>""")

    # 통화 — 해외 보유의 원화 평가액 합계(파생 값 그대로). 환율효과·합계는 lot 별 값.
    usd_value = sum(c["value_krw"] for c in d["currency_decomposition"])
    usd_w = (usd_value / t["nav_krw"] * 100) if t["nav_krw"] else 0.0
    krw_w = 100 - usd_w
    fx_lots = " · ".join(
        f"{esc(c['name'])} {c['qty']}주 환율효과 {C.signed(c['fx_effect_krw'])}원, 합계 {C.signed(c['total_effect_krw'])}원"
        for c in d["currency_decomposition"]) or "해외 보유 없음"
    acct_stack = "".join(
        f'<i style="width:{a["weight_pct"]:.2f}%;background:var(--cls-{ "cash" if a["id"] == "ACCT_ISA" else "mem"})"></i>'
        for a in d["accounts"] if a["total_krw"])
    acct_legend = " · ".join(
        f'{esc(a["label"])} {C.pct(a["weight_pct"], signed=False)}%'
        for a in d["accounts"] if a["total_krw"])
    alloc = f"""
<article class="sum-card">
  {card_head("자산배분", "버킷 · NAV 대비", '<span class="sum-note">기여도 = 매입원가 대비</span>')}
  <div class="sum-bars">{''.join(bucket_rows)}</div>
  <div class="sum-mini">
    <div class="sum-mini-h"><span>통화</span><b>KRW {C.pct(krw_w, signed=False)}% · USD {C.pct(usd_w, signed=False)}%</b></div>
    <div class="sum-stack"><i style="width:{krw_w:.2f}%;background:var(--cls-cash)"></i>
      <i style="width:{usd_w:.2f}%;background:var(--cls-plat)"></i></div>
    <div class="sum-mini-foot">USD {C.num(usd_value)}원 · {esc(fx_lots)}</div>
  </div>
  <div class="sum-mini">
    <div class="sum-mini-h"><span>계좌</span><b>{acct_legend}</b></div>
    <div class="sum-stack">{acct_stack}</div>
  </div>
  <div class="sum-foot">반도체 밸류체인 {C.pct(con['semis_chain_nav_pct'], signed=False)}% · 현금 {C.num(t['cash_krw'])}원 · 무레버리지 현물
    <a class="sum-link" href="{base}holdings/index.html#attribution">기여도 상세 →</a></div>
</article>"""

    # ── 보유 종목 + 최근 체결 ───────────────────────────────────────────────
    max_w = max(s["weight_nav_pct"] for s in d["securities"]) or 1
    max_c = max(abs(s["contribution_pct"]) for s in d["securities"]) or 1
    hold_rows = []
    for s in d["securities"]:
        accts = " · ".join(acct_label(d, a) for a in s["accounts"])
        accts = "종합+ISA" if set(s["accounts"]) == {"ACCT_MAIN", "ACCT_ISA"} else accts
        c = s["contribution_pct"]
        half = abs(c) / max_c * 50
        bar = (f'<i class="pos" style="left:50%;width:{half:.1f}%"></i>' if c > 0 else
               (f'<i class="neg" style="right:50%;width:{half:.1f}%"></i>' if c < 0 else ""))
        hold_rows.append(f"""
      <div class="sum-h-row">
        <div class="sum-h-name"><span class="sum-dot cls-{BUCKET_CLASS[s['bucket']]}"></span>
          <div><b>{esc(s['name'])}</b><span>{esc(s['ticker'])} · {esc(s['bucket_label'])} · {esc(accts)}</span></div></div>
        <div class="sum-h-w"><b>{C.pct(s['weight_nav_pct'], signed=False)}%</b>
          <span class="sum-h-bar"><i style="width:{s['weight_nav_pct'] / max_w * 100:.1f}%"></i></span></div>
        <div class="sum-h-ret {pct_cls(s['return_pct'])}">{C.pct(s['return_pct'])}%</div>
        <div class="sum-h-con"><b class="{pct_cls(c)}">{C.pct(c)}%p</b>
          <span class="sum-h-dv">{bar}</span></div>
      </div>""")

    recent = sorted(d["transactions"],
                    key=lambda x: (x.get("trade_date") or "", x.get("trade_id") or ""), reverse=True)[:3]
    exec_rows = "".join(
        f"""<div class="sum-exec-row"><span class="d">{esc((x.get('trade_date') or '')[-5:])}</span>
        <span class="tag {'sell' if x.get('side') == 'sell' else ''}">{'매도' if x.get('side') == 'sell' else '매수'}</span>
        <b>{esc(x.get('name'))}</b>
        <span class="m">{x.get('qty')}주 · {'$' + format(x.get('price_local') or 0, ',.2f') if x.get('currency') == 'USD' else C.num(x.get('price_local')) + '원'}</span>
        <span class="v">{C.num(x.get('net_krw'))}원</span></div>"""
        for x in recent)
    holdings_card = f"""
<article class="sum-card">
  {card_head("보유 종목", "비중과 기여도",
             f'<span class="sum-note">{con["securities"]}종목 · {con["positions"]}포지션</span>')}
  <div class="sum-hold">
    <div class="sum-h-row head"><span>종목</span><span>비중</span><span>수익률</span><span>기여도</span></div>
    {''.join(hold_rows)}
  </div>
  <div class="sum-foot">비중 = NAV 대비 · 기여도 = 매입원가 대비 · 합계 {C.pct(t['return_pct'])}%p
    <a class="sum-link" href="{base}holdings/index.html">전체 종목 →</a></div>
  <div class="sum-exec">
    <div class="sum-exec-h">최근 체결<a class="sum-link" href="{base}journal/index.html#exec">일지 →</a></div>
    {exec_rows or '<div class="tiny">체결 기록 없음</div>'}
  </div>
</article>"""

    # ── 집중도 ──────────────────────────────────────────────────────────────
    top1_name = next(s["name"] for s in d["securities"] if s["ticker"] == con["top1_ticker"])
    gauges = [
        ("반도체 밸류체인", con["semis_chain_nav_pct"],
         f"메모리 {C.pct(memory['weight_nav_pct'], signed=False)} + 장비·부품 {C.pct(semis['weight_nav_pct'], signed=False)}",
         "linear-gradient(90deg,var(--cls-mem),var(--cls-eq))"),
        ("Top 3", con["top3_nav_pct"],
         esc(" · ".join(s["name"] for s in sorted(d["securities"], key=lambda s: s["weight_nav_pct"],
                                                  reverse=True)[:3])),
         "linear-gradient(90deg,var(--brass),var(--brass-soft))"),
        ("Top 1", con["top1_nav_pct"], f"{esc(top1_name)} (종합 + ISA 합산)", "var(--brass)"),
        ("현금", con["cash_weight_pct"], "목표 없음 · 무레버리지", "var(--cls-cash)"),
    ]
    g_html = "".join(f"""
      <div class="sum-g">
        <div class="sum-g-top"><span>{esc(name)}</span><b>{C.pct(v, signed=False)}%</b></div>
        <div class="sum-g-track"><i style="width:{max(v, 0.6):.2f}%;background:{bg}"></i></div>
        <div class="sum-g-note">{note}</div>
      </div>""" for name, v, note, bg in gauges)
    conc_card = f"""
<article class="sum-card">
  {card_head("집중도", "", '<span class="sum-note">상한 없음 · 그대로 공시</span>')}
  <div class="sum-gauges">{g_html}</div>
  <a class="sum-link" href="{base}holdings/index.html#concentration">집중도·구성 상세 →</a>
</article>"""

    # ── 리스크 ──────────────────────────────────────────────────────────────
    risk = {r["key"]: r for r in perf["risk"]}
    days = perf["sample"]["days"]
    prog = min(100.0, days / 20 * 100)

    def risk_val(key: str, label: str) -> str:
        r = risk.get(key) or {}
        if r.get("value") is None:
            return f'<div class="sum-risk-cell"><span>{esc(label)}</span><b class="na">—</b><em>계산 전</em></div>'
        return (f'<div class="sum-risk-cell"><span>{esc(label)}</span>'
                f'<b class="{pct_cls(r["value"])}">{C.pct(r["value"])}{esc(r.get("unit") or "")}</b>'
                f'<em>{esc((r.get("note") or "").split("·")[0].strip()[:14])}</em></div>')

    traded = sum(abs(float(x.get("net_krw", 0))) for x in d["transactions"])
    turnover = (traded / t["nav_krw"] * 100) if t["nav_krw"] else 0.0
    risk_card = f"""
<article class="sum-card">
  <div class="sum-card-head sum-risk-head"><h2>리스크</h2>
    <span class="sum-risk-badge">집계 중 {days} / 20 거래일</span></div>
  <div class="sum-risk-prog"><i style="width:{prog:.1f}%"></i></div>
  <div class="sum-risk-grid">
    {risk_val("mdd", "MDD")}
    {risk_val("vol", "변동성(일간)")}
    {risk_val("beta", "베타")}
  </div>
  <div class="sum-risk-live"><span>회전율 <span class="dim">· 개시 이후</span></span>
    <b>{C.pct(turnover, 2, False)}% <span class="dim">체결 {len(d['transactions'])}건</span></b></div>
  <a class="sum-link" href="{base}ips/index.html#performance">리스크 지표 정의 →</a>
</article>"""

    # ── 무결성 · 출범 전 ────────────────────────────────────────────────────
    rev = seal.get("revision") or {}
    rev_badge = f' · {esc(rev.get("snapshot") or "")} 재봉인' if rev.get("snapshot") else ""
    integrity = f"""
<article class="sum-card">
  <div class="sum-seal">
    <div class="sum-seal-badge"><span class="ring">✓</span>
      <span>{label}<em>{esc(note)}</em></span></div>
    <div class="sum-hash"><span class="k">SNAPSHOT SHA-256{rev_badge}</span>{esc(C.short_hash(seal.get("snapshot_hash"), 12))}</div>
    <div class="sum-seal-meta">{esc(kst(seal.get("submitted_at")))} KST 접수<br>
      <a class="sum-link" href="{base}ips/index.html#ots">verify.py 재현 →</a></div>
  </div>
  <div class="tiny" style="margin-top:10px">봉인 대상은 원장과 일별 스냅샷뿐입니다. 원장 변경 서술은 <a class="sum-link" href="{base}journal/index.html#ledger">일지</a>에 있습니다.</div>
</article>"""

    pre = d.get("preinception") or {}
    life = pre.get("broker_lifetime") or {}
    preinc = ""
    if life:
        preinc = f"""
<article class="sum-card">
  <div class="sum-preinc">
    <div>
      <div class="sum-preinc-k">출범 전 계좌 통산 <span>· 기산 이전</span></div>
      <div><span class="sum-preinc-v {pct_cls(life['return_pct'])}">{C.signed(life['amount_krw'])}원</span>
        <span class="sum-preinc-p {pct_cls(life['return_pct'])}">{C.pct(life['return_pct'])}%</span></div>
      <div class="sum-preinc-n">증권사 내 투자수익 · 기산 이후 성과와 별개</div>
    </div>
    <a class="sum-link" href="{base}preinception/index.html">기록 →</a>
  </div>
</article>"""

    body = f"""
<div class="sum">
  <h1 class="sum-title">이동훈 · 개인 계좌 운용 기록 · {d['as_of']} 기준</h1>
  <div class="sum-meta">
    <span>기준일 <b>{d['as_of']}</b> 종가</span>
    <span class="h-sm">통화 <b>KRW</b></span>
    <span class="h-sm">기준 <b>순보수·세전</b></span>
    <span>기산 <b>{d['inception']['date']} = 1,000.00</b></span>
    <span class="sum-dday">표본 {perf['sample']['days']}일</span>
  </div>
  {kpis}
  <div class="sum-row sum-row-a">
    {chart}
    {alloc}
  </div>
  <div class="sum-row sum-row-b">
    {holdings_card}
    <div class="sum-side">{conc_card}{risk_card}</div>
  </div>
  <div class="sum-strips">
    {integrity}
    {preinc}
  </div>
</div>"""
    return shell(d, base, f"{SITE_NAME} · {d['as_of']}",
                 "개인 계좌의 실제 운용 기록. 원장과 스냅샷을 OpenTimestamps로 봉인하고 verify.py로 전 구간을 재현합니다.",
                 "index.html", body)


# --------------------------------------------------------------------------- #
# 종목 (/holdings)
# --------------------------------------------------------------------------- #
def render_holdings(d: dict, base: str) -> str:
    t = d["totals"]
    con = d["concentration"]
    rows = []
    # 당일 체결분을 체결가로 평가한 종목 — '당일 변동'은 그 종목의 시장 등락률일 뿐 보유 손익이 아니다.
    today_cost = {sec["ticker"] for sec in d["securities"]
                  if all(p.get("trade_date") == d["as_of"] and p.get("price_date") != d["as_of"]
                         for p in d["positions"] if p["ticker"] == sec["ticker"])}
    cards = []
    for s in d["securities"]:
        cls = "up" if s["return_pct"] > 0 else ("down" if s["return_pct"] < 0 else "flat")
        accts = ' · '.join(acct_label(d, a) for a in s["accounts"])
        rows.append(f"""<tr data-weight="{s['weight_nav_pct']:.4f}" data-contrib="{s['contribution_pct']:.4f}" data-ret="{s['return_pct']:.4f}">
  <td class="name"><a class="rowlink" href="{base}holdings/{esc(s['ticker'])}/index.html">{esc(s['name'])}</a>
    <span class="tk">{esc(s['ticker'])} · {esc(s['market'])}</span></td>
  <td class="num">{C.pct(s['weight_nav_pct'], signed=False)}%</td>
  <td class="num h-sm">{s['qty']}</td>
  <td class="num h-sm">{C.num(s['avg_price_local']) if s['currency'] == 'KRW' else '$' + f"{s['avg_price_local']:.4f}"}</td>
  <td class="num h-sm">{C.num(s['price_local']) if s['currency'] == 'KRW' else '$' + f"{s['price_local']:.4f}"}</td>
  <td class="num">{pct_cell(s.get('day_change_pct'))}{('<span class="tk"> 체결가 평가</span>') if s['ticker'] in today_cost else ''}</td>
  <td class="num"><span class="{cls}">{C.pct(s['return_pct'])}%</span></td>
  <td class="num">{C.pct(s['contribution_pct'])}%p</td>
  <td class="h-sm"><span class="tag-k">{accts}</span></td>
</tr>""")
        price = (C.num(s['avg_price_local']) + " → " + C.num(s['price_local']) + "원") if s['currency'] == 'KRW' \
            else (f"${s['avg_price_local']:.4f} → ${s['price_local']:.4f}")
        cards.append(f"""<a class="hold-card" href="{base}holdings/{esc(s['ticker'])}/index.html">
  <div class="hc-top"><b>{esc(s['name'])}</b><span class="hc-w">{C.pct(s['weight_nav_pct'], signed=False)}%</span></div>
  <div class="hc-sub">{esc(s['ticker'])} · {esc(s['market'])} · {esc(accts)}</div>
  <div class="hc-nums"><span>{s['qty']}주</span><span>평단 {price}</span>
    <span class="{cls}">{C.pct(s['return_pct'])}%</span><span>기여 {C.pct(s['contribution_pct'])}%p</span>
    <span class="hc-day">당일 {pct_cell(s.get('day_change_pct'))}{(' · 체결가 평가') if s['ticker'] in today_cost else ''}</span></div>
</a>""")
    rows.append(f"""<tr data-weight="{con['cash_weight_pct']:.4f}" data-contrib="0" data-ret="0">
  <td class="name">현금성 자산<span class="tk">종합·ISA 예수금</span></td>
  <td class="num">{C.pct(con['cash_weight_pct'], signed=False)}%</td>
  <td class="num h-sm">—</td><td class="num h-sm">—</td><td class="num h-sm">—</td>
  <td class="num">—</td><td class="num">—</td><td class="num">0.00%p</td><td class="h-sm"><span class="tag-k">CMA · 종합 · ISA</span></td></tr>""")
    cards.append(f"""<div class="hold-card">
  <div class="hc-top"><b>현금성 자산</b><span class="hc-w">{C.pct(con['cash_weight_pct'], signed=False)}%</span></div>
  <div class="hc-sub">예수금 · 주문가능금액 · CMA · 종합 · ISA</div>
  <div class="hc-nums"><span>{C.num(t['cash_krw'])}원</span><span>수익률 없음</span></div>
</div>""")

    stack = "".join(
        f'<span style="width:{b["weight_nav_pct"]:.1f}%;background:{BUCKET_COLORS[b["key"]]}"></span>'
        for b in d["buckets"])
    stack += (f'<span style="width:{d["cash_bucket"]["weight_nav_pct"]:.1f}%;'
              f'background:{BUCKET_COLORS["cash"]}"></span>')
    legend = "".join(
        f'<span><i style="background:{BUCKET_COLORS[b["key"]]}"></i>{esc(b["label"])} '
        f'{C.pct(b["weight_nav_pct"], signed=False)}%</span>' for b in d["buckets"])
    legend += (f'<span><i style="background:{BUCKET_COLORS["cash"]}"></i>현금성 자산 '
               f'{C.pct(d["cash_bucket"]["weight_nav_pct"], signed=False)}%</span>')

    # 계좌 표
    arows = "".join(f"""<tr id="{a['id'].lower()}"><td class="name">{esc(a['label'])}<span class="tk">{esc(a['display_no'])}</span></td>
  <td class="num">{C.num(a['equity_krw'])}</td><td class="num">{C.num(a['cash_krw'])}</td>
  <td class="num">{C.num(a['total_krw'])}</td><td class="num h-sm">{C.num(a['cost_krw'])}</td>
  <td class="num h-sm">{signed_money_span(a['pnl_krw'])}</td>
  <td class="num">{pct_cell(a['return_pct'])}</td>
  <td class="num h-sm">{a['positions']}</td></tr>""" for a in d["accounts"])
    # 계좌 주식 수익률은 원장에서 계산된 값을 그대로 문장에 쓴다(숫자를 손으로 적지 않는다).
    _acct = {a["id"]: a for a in d["accounts"]}
    acct_return_txt = " / ".join(
        f"{_acct[aid]['label']} {C.pct(_acct[aid]['return_pct'])}%"
        for aid in ("ACCT_MAIN", "ACCT_ISA")
        if aid in _acct and _acct[aid].get("return_pct") is not None)

    # ── 기여도 4표: 요약 탭에서 이 페이지로 내린 상세(종목·버킷·통화·계좌) ─────
    sk = next((x for x in d["securities"] if x["ticker"] == "000660"), None)
    skhynix_note = "—"
    if sk and len(sk.get("accounts", [])) > 1:
        parts = []
        for aid in sk["accounts"]:
            lot_pnl = sum(p["pnl_krw"] for p in d["positions"]
                          if p["ticker"] == sk["ticker"] and p["account"] == aid)
            parts.append(f"{acct_label(d, aid)} {C.pct(lot_pnl / t['cost_krw'] * 100)}%p")
        skhynix_note = (f"{sk['name']} 통합 {C.pct(sk['contribution_pct'])}%p는 "
                        + "와 ".join(parts) + "의 합입니다. 같은 종목이라도 계좌가 만든 결과입니다.")

    contrib_rows = "\n".join(
        f"""<tr data-kind="hold"><td class="name">{esc(s['name'])}<span class="tk">{s['ticker']} · {esc(s['bucket_label'])}</span></td>
        <td class="num">{C.pct(s['weight_nav_pct'], signed=False)}%</td>
        <td class="num">{C.pct(s['return_pct'])}%</td>
        <td style="min-width:150px">{meter(s['contribution_pct'], 6.8, s['contribution_pct'] < 0)}</td></tr>"""
        for s in sorted(d["securities"], key=lambda x: x["contribution_pct"], reverse=True))

    attr_sec = f"""
<div class="tbl-wrap">
<table class="tbl">
  <caption>종목별 기여도 — (평가액 − 매입금액) ÷ 총매입금액. 모든 행의 합이 총수익률과 같아야 합니다.</caption>
  <thead><tr><th>종목</th><th class="num">비중</th><th class="num">수익률</th><th>기여도</th></tr></thead>
  <tbody>{contrib_rows}</tbody>
  <tfoot><tr><td>합계</td><td class="num">—</td><td class="num">{C.pct(t['return_pct'])}%</td>
  <td class="num">{C.pct(t['return_pct'])}%p</td></tr></tfoot>
</table>
</div>
<ul class="notes">
  <li><span class="n">1</span><span>{esc(skhynix_note)}</span></li>
  <li><span class="n">2</span><span>비중은 NAV 대비, 기여도는 보유주식 매입원가 대비입니다. 비중 × 수익률로 기여도를 다시 계산하면 맞지 않습니다.</span></li>
</ul>"""

    bucket_rows = "\n".join(
        f"""<tr><td class="name">{esc(b['label'])}</td>
        <td class="num">{C.pct(b['weight_nav_pct'], signed=False)}%</td>
        <td class="num">{C.pct(b['return_pct']) if b['return_pct'] is not None else '—'}%</td>
        <td class="num">{C.pct(b['contribution_pct'])}%p</td>
        <td class="muted small">{esc(b['desc'])}</td></tr>"""
        for b in d["buckets"])
    cash_b = d["cash_bucket"]
    bucket_rows += (f"""<tr><td class="name">{esc(cash_b['label'])}</td>
        <td class="num">{C.pct(cash_b['weight_nav_pct'], signed=False)}%</td><td class="num">—</td>
        <td class="num">0.00%p</td><td class="muted small">예수금·CMA — 수익률 없음</td></tr>""")
    bucket_tbl = f"""
<div class="tbl-wrap">
<table class="tbl">
  <caption>버킷 — 반도체 업황이 만든 몫과 종목 선택이 만든 몫을 나눠 보기 위한 <b>자체 분류</b>입니다(표준 업종분류 GICS·KRX와 다릅니다). 비중은 NAV(현금 포함) 대비.</caption>
  <thead><tr><th>버킷</th><th class="num">비중</th><th class="num">수익률</th><th class="num">기여도</th><th>구성</th></tr></thead>
  <tbody>{bucket_rows}</tbody>
</table>
</div>"""

    cur_rows = "\n".join(
        f"""<tr><td class="name">{esc(c['name'])}<span class="tk">{c['ticker']} · {c['qty']}주{(' · ' + esc(c['trade_date'])) if c.get('trade_date') else ''}</span></td>
        <td class="num">{C.pct(c['return_local_pct'])}%</td>
        <td class="num">{signed_money_span(c['price_effect_krw'])}</td>
        <td class="num">{signed_money_span(c['fx_effect_krw'])}</td>
        <td class="num">{signed_money_span(c['total_effect_krw'])}</td>
        <td class="num">{C.pct(c['return_krw_pct'])}%</td></tr>"""
        for c in d["currency_decomposition"])
    cur_lots = d["currency_decomposition"]
    cur_last = cur_lots[0]["last_price_usd"] if cur_lots else 0.0
    lot_txt = " · ".join(f"{c['qty']}주 평균 ${C.num(c['avg_price_usd'], 4)} (매입환율 {C.num(c['fx_buy'], 2)})"
                        for c in cur_lots)
    fx_txt = " · ".join(f"{c['qty']}주 {C.signed(c['fx_effect_krw'])}원" for c in cur_lots)
    cur_tbl = f"""
<div class="tbl-wrap">
<table class="tbl">
  <caption>통화 분해 — {esc(' · '.join(dict.fromkeys(c['name'] for c in d["currency_decomposition"])) or '해외 보유 없음')}. 단위 원. 증권사 앱의 수익률은 주가(USD) 기준이고, 실제 원화 수익은 환율효과를 포함합니다.</caption>
  <thead><tr><th>종목</th><th class="num">주가수익률(USD)</th><th class="num">주가효과</th>
  <th class="num">환율효과</th><th class="num">합계</th><th class="num">원화수익률</th></tr></thead>
  <tbody>{cur_rows}</tbody>
</table>
</div>
<ul class="notes">
  <li><span class="n">1</span><span>{esc(lot_txt)} → 현재가 ${C.num(cur_last, 4)}, 기준환율 {C.num(d["fx"]["rate"], 2)}원.</span></li>
  <li><span class="n">2</span><span>주가효과는 기준환율로 환산한 매입가 대비, 환율효과는 매입환율과 기준환율의 차이입니다. 이번 기간 환율효과 {esc(fx_txt)}.</span></li>
  <li><span class="n">3</span><span>환율 {C.num(d["fx"]["rate"], 2)}원은 {esc(d["fx"].get("source") or "기준환율")} 값입니다. 해외 종목은 이 환율로 원화 환산하며, 환율 기준일과 주가 기준일이 다를 수 있습니다.</span></li>
</ul>"""
    if not cur_lots:
        # 해외 보유가 0주가 된 날 — 빈 표를 그리지 않고 없다고 적는다.
        cur_tbl = ('<div class="callout"><b>해외 종목 0주.</b> 통화 분해할 행이 없습니다. '
                   '루브릭(RBRK) 19주를 2026-12-11에 전량 매도한 뒤 계좌는 원화 자산만 보유합니다. '
                   '환율은 NAV에 직접 영향이 없고, 다음 해외 매수가 생기면 이 표에 lot 단위로 다시 적습니다.</div>')

    # 계좌 — 손익이 어느 계좌에서 났는가(계좌는 성과 단위가 아니라 태그다)
    acct_attr_rows = "".join(
        f"""<tr><td class="name">{esc(a['label'])}<span class="tk">{esc(a['display_no'])}</span></td>
        <td class="num">{C.num(a['equity_krw'])}</td>
        <td class="num">{signed_money_span(a['pnl_krw'])}</td>
        <td class="num">{pct_cell(a['return_pct'])}</td>
        <td class="num">{C.pct(a['weight_pct'], signed=False)}%</td></tr>"""
        for a in d["accounts"] if a["total_krw"])
    acct_tbl = f"""
<div class="tbl-wrap">
<table class="tbl">
  <caption>계좌 — 같은 종목이라도 계좌가 만들 결과는 다릅니다(태그로서의 계좌). 순자산 비중은 NAV 대비.</caption>
  <thead><tr><th>계좌</th><th class="num">주식 평가</th><th class="num">평가손익</th><th class="num">주식 수익률</th><th class="num">순자산 비중</th></tr></thead>
  <tbody>{acct_attr_rows}</tbody>
</table>
</div>"""

    attribution = section("기여도", "종목 → 버킷 → 통화 → 계좌",
                          "<div class='subhead'><b>종목별</b><span>합계 = 총수익률</span></div>" + attr_sec +
                          "<div class='subhead'><b>버킷</b><span>업황 vs 종목선정</span></div>" + bucket_tbl +
                          "<div class='subhead'><b>통화</b><span>해외 종목</span></div>" + cur_tbl +
                          "<div class='subhead'><b>계좌</b><span>태그로서의 계좌</span></div>" + acct_tbl,
                          "attribution")

    body = f"""
<div class="doc-head">
  <div>
    <p class="eyebrow">Portfolio · 보유 현황</p>
    <h1>보유 종목</h1>
    <div class="sub">통합 종목 {con['securities']}개 · 포지션 {con['positions']}개 · 현금 포함 NAV {C.num(t['nav_krw'])}원</div>
    <div class="doc-meta">
      <span>기준일 <b>{d['as_of']}</b></span><span>가격 <b>{d['price_date']} 종가</b></span>
      <span>환율 <b>{C.num(d["fx"]["rate"], 2)}원</b></span><span>통화 <b>KRW</b></span><span>비중 기준 <b>NAV 대비</b></span>
    </div>
  </div>
  <span class="badge">기산 전 보유분</span>
</div>

<div class="card" id="concentration" style="margin-top:18px">
  <div class="card-head"><h3>구성</h3><div class="aside">비중 = 평가액 ÷ NAV</div></div>
  <div class="stackbar">{stack}</div>
  <div class="legend">{legend}</div>
  <div class="stat-grid three" style="margin-top:20px">
    <div class="stat"><div class="k">Top1</div>
      <div class="v">{C.pct(con['top1_nav_pct'], signed=False)}%</div>
      <div class="n">{esc(next(s['name'] for s in d['securities'] if s['ticker'] == con['top1_ticker']))} · 모니터링</div></div>
    <div class="stat"><div class="k">Top3</div>
      <div class="v">{C.pct(con['top3_nav_pct'], signed=False)}%</div>
      <div class="n">모니터링 지표 · 상한 없음</div></div>
    <div class="stat"><div class="k">반도체·AI 하드웨어</div>
      <div class="v">{C.pct(con['semis_chain_nav_pct'], signed=False)}%</div>
      <div class="n">모니터링 지표 · 상한 없음</div></div>
  </div>
</div>

<div class="subhead"><b>종목 표</b><span id="sort-note">비중 높은 순</span></div>
<div class="chips">
  <button class="chip" type="button" data-sort="weight" data-label="비중" data-target="#holdings-tbl" aria-pressed="true">비중</button>
  <button class="chip" type="button" data-sort="contrib" data-label="기여도" data-target="#holdings-tbl" aria-pressed="false">기여도</button>
  <button class="chip" type="button" data-sort="ret" data-label="수익률" data-target="#holdings-tbl" aria-pressed="false">수익률</button>
</div>
<div class="tbl-wrap only-desktop">
<table class="tbl stick" id="holdings-tbl">
  <caption>수익률은 평단 대비입니다(기산 전 보유분). 평단·현재가는 국내 원 / 해외 USD. 당일 = 전일 종가({esc(d.get('day', {}).get('prev_price_date') or '—')}) 대비 {esc(d.get('day', {}).get('price_date') or '—')} 종가 등락률(환율효과 제외). 계좌 태그는 같은 종목이 있는 계좌를 모두 표시합니다.</caption>
  <thead><tr><th>종목</th><th class="num">비중</th><th class="num h-sm">수량</th><th class="num h-sm">평단</th>
  <th class="num h-sm">현재가</th><th class="num">당일</th><th class="num">수익률</th><th class="num">기여도</th><th class="h-sm">계좌</th></tr></thead>
  <tbody>{''.join(rows)}</tbody>
</table>
</div>
<div class="only-mobile hold-list">{''.join(cards)}</div>
<div class="tiny" style="margin-top:10px">탭하면 종목 페이지로 이동합니다. 수익률은 평단, 기여도는 보유주식 매입원가 대비입니다.</div>
<ul class="notes">
  <li><span class="n">1</span><span>비중은 NAV(현금 포함) 대비입니다. 주식만 기준으로 하면 Top3 {C.pct(con['top3_equity_pct'], signed=False)}%, 반도체 {C.pct(con['semis_chain_equity_pct'], signed=False)}%입니다.</span></li>
  <li><span class="n">2</span><span>통합 종목은 계좌가 달라도 한 행입니다. 계좌별 분해는 종목 페이지 하단에 있습니다.</span></li>
</ul>

{section("계좌 합산", "성과는 통합 기준 · 계좌는 태그", f'''<div class="tbl-wrap hint">
<table class="tbl stick">
  <caption>계좌번호는 끝자리만 표시합니다. 전체 번호는 어디에도 저장하지 않습니다.</caption>
  <thead><tr><th>계좌</th><th class="num">주식 평가</th><th class="num">현금</th><th class="num">순자산</th>
  <th class="num h-sm">매입원가</th><th class="num h-sm">평가손익</th><th class="num">주식 수익률</th><th class="num h-sm">포지션</th></tr></thead>
  <tbody>{arows}</tbody>
  <tfoot><tr><td>합계</td><td class="num">{C.num(t['equity_krw'])}</td><td class="num">{C.num(t['cash_krw'])}</td>
  <td class="num">{C.num(t['nav_krw'])}</td><td class="num h-sm">{C.num(t['cost_krw'])}</td>
  <td class="num h-sm">{signed_money_span(t['pnl_krw'])}</td><td class="num">{C.pct(t['return_pct'])}%</td>
  <td class="num h-sm">{con['positions']}</td></tr></tfoot>
</table>
</div>
<ul class="notes">
  <li><span class="n">1</span><span>{acct_return_txt}는 주식 평가 기준입니다. 현금은 수익률 계산에서 빠지고 순자산에만 더해집니다.</span></li>
  <li><span class="n">2</span><span>금현물 계좌는 0원(잔고 없음)이지만 화면에 있던 그대로 표에 남깁니다.</span></li>
  <li><span class="n">3</span><span>보유주식 매입원가 {C.num(t['cost_krw'])}원 + 미실현 평가손익 {C.signed(t['pnl_krw'])}원 + 예수금 {C.num(t['cash_krw'])}원 = 총 순자산 {C.num(t['nav_krw'])}원. 매도로 실현손익이 생기면 이 '매입원가'는 줄고 현금이 늘어 등식은 유지되지만, 누적 투입원금(net contributed)과는 더 이상 같은 수가 아닙니다.</span></li>
  <li><span class="n">4</span><span>기산(2026-12-02) 브로커 화면에서 자산 요약 탭의 종합이 17,087,475원, 계좌 상세(KRX 시세)가 17,096,025원으로 8,550원 달랐습니다. 원장은 상세 값을 씁니다(방법론 각주).</span></li>
</ul>''', "accounts")}

{attribution}
"""
    return shell(d, base, f"보유 종목 · {d['as_of']}",
                 "통합 종목 기준 보유 표. 비중은 NAV 대비, 수익률은 평단 대비, 기여도는 보유주식 매입원가 대비.",
                 "holdings/index.html", body)


# --------------------------------------------------------------------------- #
# 종목 상세 (/holdings/{ticker})
# --------------------------------------------------------------------------- #
def render_security(d: dict, sec: dict, base: str) -> str:
    ticker = sec["ticker"]
    th = d["theses"].get(ticker, {})
    lots = [p for p in d["positions"] if p["ticker"] == ticker]
    ev_refs = " · ".join(dict.fromkeys(
        x.strip() for l in lots for x in l["evidence_ref"].replace("증빙", "").split("·")))
    acct_rows = "".join(f"""<tr><td class="name">{esc(acct_label(d, l['account']))}
  <span class="tk">{esc(next(a['display_no'] for a in d['accounts'] if a['id'] == l['account']))}</span></td>
  <td class="num">{l['qty']}</td>
  <td class="num">{C.num(l['avg_price_local']) if l['currency'] == 'KRW' else '$' + f"{l['avg_price_local']:.4f}"}</td>
  <td class="num h-sm">{C.num(l['price_local']) if l['currency'] == 'KRW' else '$' + f"{l['price_local']:.4f}"}</td>
  <td class="num h-sm">{C.num(l['cost_krw'])}</td><td class="num">{C.num(l['value_krw'])}</td>
  <td class="num">{pct_cell(l['return_pct'])}</td>
  <td class="num">{C.pct(l['weight_nav_pct'], signed=False)}%</td>
  <td class="muted small h-sm">{esc(l['evidence_ref'])}</td></tr>""" for l in lots)
    total_row = "" if len(lots) <= 1 else f"""<tfoot><tr><td>통합</td><td class="num">{sec['qty']}</td>
  <td class="num">{C.num(sec['avg_price_krw']) if sec['currency'] == 'KRW' else '$' + f"{sec['avg_price_local']:.4f}"}</td>
  <td class="num h-sm">{C.num(sec['price_local']) if sec['currency'] == 'KRW' else '$' + f"{sec['price_local']:.4f}"}</td>
  <td class="num h-sm">{C.num(sec['cost_krw'])}</td><td class="num">{C.num(sec['value_krw'])}</td>
  <td class="num">{pct_cell(sec['return_pct'])}</td><td class="num">{C.pct(sec['weight_nav_pct'], signed=False)}%</td><td></td></tr></tfoot>"""

    curs = [c for c in d["currency_decomposition"] if c["ticker"] == ticker]
    cur_block = ""
    for cur in curs:
        lot_label = (f"{cur['qty']}주 · {cur['trade_date']} 매수" if cur.get("trade_date")
                     else f"{cur['qty']}주 · 기산 전")
        cur_block += f"""
<div class="subhead"><b>통화 분해 — {esc(lot_label)}</b><span>USD → KRW</span></div>
<div class="tbl-wrap"><table class="tbl">
  <caption>{esc(lot_label)}의 주가 효과와 환율 효과를 나눕니다. 브로커 표시 수익률과 실제 원화 수익률은 다릅니다.</caption>
  <thead><tr><th>항목</th><th class="num">값</th><th>산식</th></tr></thead>
  <tbody>
    <tr><td>주가수익률 (USD)</td><td class="num">{C.pct(cur['return_local_pct'])}%</td><td class="muted small">${cur['last_price_usd']:.4f} ÷ ${cur['avg_price_usd']:.4f} − 1</td></tr>
    <tr><td>주가효과</td><td class="num">{signed_money_span(cur['price_effect_krw'])}원</td><td class="muted small">평가액 − 매입가(기준환율 환산)</td></tr>
    <tr><td>환율효과</td><td class="num">{signed_money_span(cur['fx_effect_krw'])}원</td><td class="muted small">(기준환율 − 매입환율) × 매입 외화</td></tr>
    <tr><td>합계</td><td class="num">{signed_money_span(cur['total_effect_krw'])}원</td><td class="muted small">실제 지출 {C.num(cur['cost_krw_actual'])}원 대비</td></tr>
    <tr><td>원화 총수익률</td><td class="num">{pct_span(cur['return_krw_pct'])}</td><td class="muted small">합계 ÷ 실제 지출</td></tr>
  </tbody>
</table></div>"""

    # 상태 배지: 기산 전 보유분과 개시 이후 체결분을 구분한다(같은 종목에 둘 다 있을 수 있다).
    pre_lots = [l for l in lots if l.get("opened_before_inception")]
    post_lots = [l for l in lots if not l.get("opened_before_inception")]
    badges = []
    if pre_lots:
        badges.append('<span class="badge">기산 전 보유</span>')
    if post_lots:
        badges.append('<span class="badge">개시 이후 체결</span>')
    if not th.get("authored_at"):
        badges.append('<span class="badge warn">thesis 미작성</span>')
    elif th.get("status") in ("authored_after_execution", "recorded_within_24h"):
        # 체결 뒤에 정리한 논리 — IPS-5 v1.2는 체결 후 24시간 내 기록을 인정한다. 사실은 배지로 남긴다.
        badges.append('<span class="badge">체결 후 작성 · 24시간 내</span>')
    elif th.get("status") == "recorded_late":
        # 기한(체결일+1일)을 넘겨 쓴 기록 — 위반으로 표시하고 지우지 않는다.
        badges.append('<span class="badge warn">체결 후 작성 · 24시간 초과 (IPS-5 위반)</span>')
    lot_badges = "\n    ".join(badges)

    # 체결 이력: 원장(transactions)의 이 종목 행 + 기산 전 보유 잔량
    txs = [t for t in d.get("transactions", []) if t.get("ticker") == ticker]
    rows = []
    if pre_lots:
        pre_ev = " · ".join(dict.fromkeys(
            x.strip() for l in pre_lots for x in l["evidence_ref"].replace("증빙", "").split("·")))
        rows.append('<tr><td class="muted">—</td><td>기산 전 보유</td>'
                    f'<td class="num">{sum(l["qty"] for l in pre_lots)}</td>'
                    '<td class="num">—</td><td class="muted small">체결일 미기록</td>'
                    f'<td class="muted small">증빙 {esc(pre_ev)}</td></tr>')
    for t in txs:
        side_txt = {"buy": "매수", "sell": "매도"}.get(t.get("side"), esc(t.get("side") or "—"))
        px = C.num(t.get("price_local"), 2) if t.get("currency") == "KRW" else f"${t.get('price_local', 0):,.4f}"
        rows.append(f'<tr><td>{esc(t.get("trade_date"))}</td><td>{side_txt}</td>'
                    f'<td class="num">{t.get("qty")}</td><td class="num">{px}</td>'
                    f'<td class="muted small">{esc(t.get("evidence") or "—")}</td>'
                    f'<td class="muted small">기록 {esc((t.get("recorded_at") or "")[:10] or "—")}</td></tr>')
    trade_rows = "".join(rows) or '<tr><td colspan="6" class="muted">체결 기록 없음</td></tr>'

    thesis_axes = [("사업", th.get("thesis", {}).get("axis_business")),
                   ("밸류에이션", th.get("thesis", {}).get("axis_valuation")),
                   ("촉매", th.get("thesis", {}).get("axis_catalyst"))]
    thesis_rows = "".join(
        f"""<tr><td class="name">{k}</td><td class="muted">{esc(v) if v else '<span class="warn">작성 대기</span>'}</td></tr>"""
        for k, v in thesis_axes)

    # 내재가치 밴드·촉매·Kill Switch — thesis 에 적혀 있으면 그대로 싣고, 없으면 '미설정'으로 공시한다.
    val = th.get("valuation") or {}
    band = val.get("fair_value_band_krw") or []
    if len(band) == 2:
        band_note = (f'<div class="tiny" style="margin-top:8px">{esc(val.get("fair_value_band_note") or "")}</div>'
                     if val.get("fair_value_band_note") else "")
        band_block = f"""<div class="tbl-wrap"><table class="tbl">
  <thead><tr><th>기준 기간</th><th>핵심 가정</th><th class="num">밴드 (원)</th><th class="num">상승여력</th></tr></thead>
  <tbody><tr><td>{esc(val.get('basis_period') or '—')}</td><td class="muted small">{esc(val.get('assumptions') or '—')}</td>
  <td class="num">{C.num(band[0])} ~ {C.num(band[1])}</td>
  <td class="num">{C.pct(val.get('upside_pct')) + '%' if val.get('upside_pct') is not None else '—'}</td></tr></tbody>
</table></div>{band_note}"""
    else:
        band_block = f"""<div class="tbl-wrap"><table class="tbl">
  <thead><tr><th>기준 기간</th><th>핵심 가정</th><th class="num">밴드 (원)</th><th class="num">상승여력</th></tr></thead>
  <tbody><tr><td>미설정</td><td class="muted">—</td><td class="num">—</td><td class="num">—</td></tr></tbody>
</table></div>"""

    cats = th.get("catalysts") or []
    if cats:
        cat_block = """<div class="tbl-wrap"><table class="tbl">
  <thead><tr><th>항목</th><th>상태</th><th>예정 시점</th><th>확인 지표</th></tr></thead><tbody>""" + "".join(
            f'<tr><td>{esc(c.get("event") or "—")}</td><td><span class="badge">예정</span></td>'
            f'<td class="nowrap">{esc(c.get("date") or "—")}</td>'
            f'<td class="muted small">{esc(c.get("note") or "—")}</td></tr>'
            for c in cats) + "</tbody></table></div>"
    else:
        cat_block = """<div class="tbl-wrap"><table class="tbl">
  <thead><tr><th>항목</th><th>상태</th><th>예정 시점</th><th>확인 지표</th></tr></thead>
  <tbody><tr><td class="muted">등록된 촉매 없음</td><td><span class="badge">미등록</span></td><td>—</td><td>—</td></tr></tbody>
</table></div>"""

    ks = th.get("kill_switch") or []
    ks_items = [(k if isinstance(k, str) else str(k.get("condition") or "")) for k in ks]
    if ks_items:
        ks_block = """<div class="tbl-wrap"><table class="tbl">
  <thead><tr><th>반증 조건</th><th>판정</th></tr></thead><tbody>""" + "".join(
            f'<tr><td>{esc(x)}</td><td><span class="badge">미발동</span></td></tr>' for x in ks_items if x) \
            + "</tbody></table></div>"
    else:
        ks_block = """<div class="tbl-wrap"><table class="tbl">
  <thead><tr><th>반증 조건</th><th>확인 방법</th><th>판정</th></tr></thead>
  <tbody><tr><td class="muted">미설정</td><td>—</td><td><span class="badge">미설정</span></td></tr></tbody>
</table></div>"""

    body = f"""
<div class="doc-head">
  <div>
    <p class="eyebrow">Holding · {esc(sec['market'])}</p>
    <h1>{esc(sec['name'])} <span class="ticker-badge">{esc(ticker)}</span></h1>
    <div class="sub">{esc(sec['market'])} · {esc(sec['bucket_label'])} · {esc(' · '.join(next(a['label'] for a in d['accounts'] if a['id'] == x) for x in sec['accounts']))}</div>
    <div class="doc-meta">
      <span>기준일 <b>{d['as_of']}</b></span>
      <span>기준가 <b>{d['price_date']} 종가</b></span>
      <span>통화 <b>{esc(sec['currency'])}</b></span>
      <span>비중 <b>{C.pct(sec['weight_nav_pct'], signed=False)}%</b> (NAV 대비)</span>
    </div>
  </div>
  <div style="display:flex;gap:6px;flex-wrap:wrap;justify-content:flex-end">
    {lot_badges}
  </div>
</div>

<div class="stat-grid" style="margin-top:18px">
  <div class="stat"><div class="k">비중 (NAV)</div><div class="v">{C.pct(sec['weight_nav_pct'], signed=False)}%</div><div class="n">주식 기준 {C.pct(sec['weight_equity_pct'], signed=False)}%</div></div>
  <div class="stat"><div class="k">수익률 (평단)</div><div class="v {('up' if sec['return_pct'] > 0 else 'down')}">{C.pct(sec['return_pct'])}%</div><div class="n">{C.signed(sec['pnl_krw'])}원</div></div>
  <div class="stat"><div class="k">기여도</div><div class="v">{C.pct(sec['contribution_pct'])}%p</div><div class="n">보유주식 매입원가 대비</div></div>
  <div class="stat"><div class="k">당일 변동</div>
    <div class="v {('up' if (sec.get('day_change_pct') or 0) > 0 else ('down' if (sec.get('day_change_pct') or 0) < 0 else 'flat'))}">{C.pct(sec.get('day_change_pct')) if sec.get('day_change_pct') is not None else '—'}%</div>
    <div class="n">{C.signed(sec.get('day_pnl_krw')) if sec.get('day_pnl_krw') is not None else '—'}원 · {esc(sec.get('prev_close_date') or '—')} → {esc(sec.get('price_date') or '—')} 종가</div></div>
</div>

<div class="subhead"><b>보유 내역</b><span>lot 단위 · 원장</span></div>
<div class="tbl-wrap hint"><table class="tbl stick">
  <caption>매입금액이 권위 값이고 평단은 파생 표시값입니다(원 단위 반올림, 해외는 USD).</caption>
  <thead><tr><th>계좌</th><th class="num">수량</th><th class="num">평단</th><th class="num h-sm">현재가</th>
  <th class="num h-sm">매입금액</th><th class="num">평가액</th><th class="num">수익률</th><th class="num">비중</th><th class="h-sm">증빙</th></tr></thead>
  <tbody>{acct_rows}</tbody>
  {total_row}
</table></div>
{cur_block}

{section("투자 논리", "thesis 3축 · 체결 후 24시간 내 기록", f'''
<div class="callout warn">
  <b>{esc(th.get('status_note', '작성 대기'))}</b>
  <div class="small" style="margin-top:6px">{esc(th.get('policy', ''))}</div>
</div>
<div class="tbl-wrap" style="margin-top:12px"><table class="tbl">
  <thead><tr><th>축</th><th>내용</th></tr></thead><tbody>{thesis_rows}</tbody></table></div>
<div class="subhead"><b>내재가치 추정 밴드</b><span>목표가 아님 · 가정 공개</span></div>
{band_block}
<div class="subhead"><b>촉매</b><span>상태 라벨만 · 확률 % 없음</span></div>
{cat_block}
<div class="subhead"><b>Kill Switch</b><span>이게 확인되면 thesis 폐기</span></div>
{ks_block}
''', "thesis")}

{section("체결 이력", "원장 · append-only", f'''
<div class="tbl-wrap"><table class="tbl">
  <caption>이 종목의 체결 기록입니다. 기산 전 매수는 원장에 체결일이 없습니다.</caption>
  <thead><tr><th>날짜</th><th>구분</th><th class="num">수량</th><th class="num">단가</th><th>근거</th><th>기록</th></tr></thead>
  <tbody>{trade_rows}</tbody>
</table></div>
<div class="tiny" style="margin-top:8px">개시 이후 체결부터 날짜·수량·단가·수수료·근거·thesis 해시를 한 행으로 남깁니다.</div>
''', "trades")}
"""
    return shell(d, base, f"{sec['name']} {ticker} · {d['as_of']}",
                 f"{sec['name']} 보유 내역·비중·기여도·투자 논리 상태.",
                 "holdings/index.html", body)


# --------------------------------------------------------------------------- #
# 일지 (/journal)
# --------------------------------------------------------------------------- #
def render_journal(d: dict, base: str) -> str:
    j = d["journal"]
    pm_cards = []
    for pm in j["postmortems"]:
        c = pm["computed"]
        wrong = "".join(
            f"<li><b>{esc(w['kind'])}</b> — {esc(w['text'])}</li>" for w in pm["what_went_wrong"])
        pm_cards.append(f"""
<article class="pm-card" data-kind="회고" id="{esc(pm['id'])}">
  <div class="pm-head">
    <h3>{esc(pm['title'])}</h3>
    <div class="pm-meta">{esc(pm['period'])} · {esc(pm['status'])}{(' · 산출 ' + esc(pm['computed_as_of']) + ' 기준') if pm.get('computed_as_of') else ''}</div>
  </div>
  <div class="grid3" style="margin-bottom:14px">
    <div><div class="tiny">수량</div><div><b>{c['qty']}주</b></div></div>
    <div><div class="tiny">평단</div><div><b>{C.num(c['avg_price_krw'])}원</b></div></div>
    <div><div class="tiny">수익률</div><div>{pct_span(c['return_pct'])} <span class="tiny">기여 {C.pct(c['contribution_pct'])}%p</span></div></div>
  </div>
  <div class="prose">
    <p><b>1. 진입 가설.</b> {esc(pm['entry_hypothesis'])}</p>
    <p><b>2. 무엇이 틀렸나.</b></p>
    <ul>{wrong}</ul>
    <p><b>3. 바꾼 규칙.</b> {esc(pm['rule_changed'])} <span class="tiny">→ {esc(pm['linked_ips_rule'])}</span></p>
  </div>
</article>""")

    tl = []
    for ev in j["events"]:
        kind = {"seal": "봉인", "inception": "리밸런싱", "ips": "봉인", "trade": "체결",
                "adjust": "정산", "relaunch": "기산", "disclosure": "공시"}.get(ev["type"], "기타")
        sealed = " sealed" if ev["type"] in ("seal", "ips") else ""
        tl.append(f"""<li class="{sealed.strip()}" data-kind="{kind}">
  <div class="when">{esc(ev['date'])}</div>
  <h3>{esc(ev['title'])}</h3>
  <p>{esc(ev['text'])}</p>
</li>""")
    tx_rows = "".join(
        f"""<tr><td>{esc(t['trade_date'])}</td><td>{esc(t['account'])}</td><td>{esc(t['ticker'])}</td>
        <td>{esc(t['side'])}</td><td class="num">{t['qty']}</td><td class="num">{C.num(t['price_local'], 2)}</td>
        <td class="num">{C.num(t['net_krw'])}</td><td>{esc((t.get('note') or '')[:40])}</td></tr>"""
        for t in d["transactions"])
    no_tx = not d["transactions"]
    if no_tx:
        tx_rows = ('<tr><td colspan="8" class="muted">체결 기록 없음 — 기산일 이후 매매 0건. 표가 빈 것은 기록이 없기 때문이며, 채우지 않습니다.</td></tr>')
    tx_note = (f"<b>개시 이후 체결 {len(d['transactions'])}건.</b> {d['inception']['date']} 기산 이후 매매가 없는 상태입니다. 표가 비어 있는 것은 기록이 없기 때문이며, 채우지 않습니다."
               if no_tx else
               f"<b>개시 이후 체결 {len(d['transactions'])}건.</b> 원장(ledger/transactions.jsonl)에 기록된 그대로입니다. 체결일과 원장 기록일이 다르면 아래 ‘봉인 지연’ 표에 그대로 적습니다.")

    body = f"""
<div class="doc-head">
  <div>
    <p class="eyebrow">Journal · 결정과 결과</p>
    <h1>매매일지 · 회고</h1>
    <div class="sub">결정과 결과를 같은 자리에. 회고는 규칙 개정으로 이어질 때만 기록.</div>
    <div class="doc-meta"><span>기록 <b>{len(d['transactions'])}건</b></span><span>회고 <b>{len(j['postmortems'])}편</b></span>
    <span>기산 <b>{d['inception']['date']}</b></span></div>
  </div>
</div>

<div class="chips" style="margin-top:18px">
  <button class="chip" type="button" data-filter="전체" aria-pressed="true">전체</button>
  <button class="chip" type="button" data-filter="체결" aria-pressed="false">체결</button>
  <button class="chip" type="button" data-filter="회고" aria-pressed="false">회고</button>
  <button class="chip" type="button" data-filter="리밸런싱" aria-pressed="false">리밸런싱</button>
  <button class="chip" type="button" data-filter="봉인" aria-pressed="false">봉인</button>
</div>

<div class="stack">{''.join(pm_cards)}</div>

<div class="subhead" id="ledger"><b>원장 변경</b><span>이번 봉인에서 무엇이 바뀌었나</span></div>
<div class="callout">
  <b>{esc((d['seal'].get('revision') or {}).get('snapshot') or 'v1')} 기준 — 원장은 지우지 않고 행을 더합니다.</b>
  {esc(d['seal'].get('ledger_change_note') or '이번 봉인에서 원장 변경 없음.')}
  <div class="tiny" style="margin-top:8px">{esc((d['seal'].get('revision') or {}).get('note') or '')}</div>
</div>
<ul class="notes">
  {''.join(f'<li><span class="n">{i}</span><span>{esc(x)}</span></li>' for i, x in enumerate(d.get('state_notes') or [], 1))}
</ul>

<div class="subhead" id="exec"><b>체결</b><span>개시 이후</span></div>
<div class="tbl-wrap hint">
<table class="tbl stick">
  <caption>원장(ledger/transactions.jsonl)에서 그대로 읽은 행입니다. append-only이며 수정은 정정 행 추가로만 합니다.</caption>
  <thead><tr><th>날짜</th><th>계좌</th><th>종목</th><th>구분</th><th class="num">수량</th>
  <th class="num">단가</th><th class="num">금액</th><th>근거</th></tr></thead>
  <tbody>{tx_rows}</tbody>
</table>
</div>
<div class="callout" id="filter-empty" hidden style="margin-top:10px">
  {tx_note}
</div>

{section("타임라인", "결정 → 봉인", f'<ol class="timeline">{"" .join(tl)}</ol>', "timeline")}
"""
    return shell(d, base, f"매매일지 · 회고 · {d['as_of']}",
                 "체결 원장과 3단 회고(가설→오류→규칙). 실패와 위반도 지우지 않습니다.",
                 "journal/index.html", body)


# --------------------------------------------------------------------------- #
# 원칙 (/ips)
# --------------------------------------------------------------------------- #
def render_ips(d: dict, base: str) -> str:
    ips = d["ips"]
    seal = d["seal"]
    cls, label, note = ots_state(seal)
    rules = "".join(f"""<li>
  <span class="rid">{esc(r['id'])}</span>
  <div><span class="sec">{esc(r['section'])}</span><p>{esc(r['text'])}</p></div>
  <div class="basis">{basis_badge(r['basis'])}</div></li>""" for r in ips["rules"])

    def status_cell(c):
        return {
            "ok": '<span class="badge ok">지킴</span>',
            "warn": '<span class="badge warn">확인 필요</span>',
            "none": '<span class="badge">점검 대상 없음</span>',
            "pending": '<span class="badge">산출 전</span>',
        }.get(c["status"], f'<span class="badge">{esc(c["status"])}</span>')

    def actual_cell(c):
        if c["actual"] is None:
            return "—"
        if isinstance(c["actual"], str):
            return esc(c["actual"])
        digits = 2 if isinstance(c["actual"], float) else 0
        return C.num(c["actual"], digits) + esc(c["unit"])

    comp_rows = "".join(f"""<tr>
  <td>{esc(c['id'])} <span class="muted small">{esc(c['label'])}</span>
    <span class="tk" style="display:block;font:11.5px var(--mono);color:var(--text-3);font-weight:400;margin-top:2px">{esc(c['note'])}</span></td>
  <td class="muted small h-sm">{esc(c['metric'])}</td>
  <td class="num">{actual_cell(c)}</td>
  <td class="num">{esc(c['target'])}</td>
  <td>{status_cell(c)}</td>
  <td class="h-sm">{basis_badge(c['basis'])}</td></tr>""" for c in d["compliance"])

    mon_cells = "".join(f"""<div class="stat"><div class="k">{esc(m['label'])}</div>
      <div class="v">{C.pct(m['value'], 2, False)}%</div><div class="n">{esc(m['note'])}</div></div>"""
                        for m in d["monitoring"])

    retired = "".join(f"""<tr><td class="mono" style="white-space:nowrap">{esc(r['id'])}</td>
      <td class="small">{esc(r['former'])}</td>
      <td class="muted small h-sm">{esc(r['reason'])}</td>
      <td><span class="badge">폐지</span></td></tr>""" for r in ips.get("retired", []))

    raw_hash = {}
    for h in ips.get("history", []):
        raw_hash[h["version"]] = h.get("sha256")
    if ips.get("supersedes"):
        raw_hash[ips["supersedes"]["version"]] = ips["supersedes"].get("sha256")
    raw_hash[str(ips["version"])] = d.get("ips_hash")
    version_hash = {k: (C.short_hash(v, 12) if v else None) for k, v in raw_hash.items()}

    ips_rows = []
    for item in sorted(seal.get("ips_items") or [], key=lambda x: x.get("submitted_at") or ""):
        st = item.get("status")
        badge = {"bitcoin": '<span class="badge ok">비트코인 봉인</span>',
                 "pending": '<span class="badge warn">캘린더 접수</span>',
                 "failed": '<span class="badge warn">실패</span>'}.get(st, '<span class="badge">—</span>')
        current = item.get("digest") == d.get("ips_hash")
        ips_rows.append(f"""<tr><td class="mono">{esc(item.get('file'))}
          {'<span class="badge ok">현재</span>' if current else '<span class="badge">보관</span>'}
          <span style="display:block;font-size:11.5px;color:var(--text-3);margin-top:2px">{esc(item.get('ots') or '—')}</span></td>
          <td class="mono h-sm">{esc(C.short_hash(item.get('digest'), 12))}</td>
          <td class="small nowrap">{esc(kst(item.get('submitted_at')))}</td>
          <td>{badge}</td></tr>""")
    ips_seal = "".join(ips_rows)

    rev_rec = d.get("revision_record") or {}
    snap_rows = []
    for item in sorted(seal.get("snapshot_items") or [], key=lambda x: x.get("file") or ""):
        st = item.get("status")
        if st == "bitcoin":
            badge = f'<span class="badge ok">블록 #{item.get("bitcoin_block")}</span>'
        elif st == "pending":
            badge = '<span class="badge warn">캘린더 접수</span>'
        else:
            badge = '<span class="badge">—</span>'
        snap_rows.append(
            f'<tr><td class="mono">{esc(item.get("file"))}</td>'
            f'<td class="mono h-sm">{esc(C.short_hash(item.get("digest"), 12))}</td>'
            f'<td class="small nowrap">{esc(kst(item.get("submitted_at")))}</td>'
            f'<td>{badge}</td></tr>')
    for item in sorted(seal.get("archived_items") or [], key=lambda x: x.get("file") or ""):
        st = item.get("status")
        if st == "bitcoin":
            badge = f'<span class="badge ok">블록 #{item.get("bitcoin_block")}</span>'
        elif st == "pending":
            badge = '<span class="badge warn">캘린더 접수</span>'
        else:
            badge = '<span class="badge">—</span>'
        snap_rows.append(
            f'<tr><td class="mono">{esc(item.get("file"))} <span class="badge">기산 리셋 전</span></td>'
            f'<td class="mono h-sm">{esc(C.short_hash(item.get("digest"), 12))}</td>'
            f'<td class="small nowrap">{esc(kst(item.get("submitted_at")))}</td>'
            f'<td>{badge}</td></tr>')
    daily_seal_block = ""
    if snap_rows:
        daily_seal_block = (
            '<div class="subhead"><b>일별 스냅샷 봉인</b><span>해시 체인 · 날짜마다 한 건</span></div>'
            '<div class="tbl-wrap"><table class="tbl">'
            '<caption>일별 정산 스냅샷의 봉인 기록입니다. 각 스냅샷의 prev_hash는 직전 스냅샷의 객체 해시이고, '
            f'기산 리셋 전 기록은 보존 폴더에서 같은 증명으로 검증됩니다.</caption>'
            '<thead><tr><th>대상</th><th class="h-sm">sha256</th><th>제출 (KST)</th><th>상태</th></tr></thead>'
            f'<tbody>{"".join(snap_rows)}</tbody></table></div>')

    relaunch_block = ""
    rl = d.get("relaunch") or {}
    if rl:
        chain_rows = "".join(
            f'<tr><td class="nowrap">{esc(s["as_of"])}</td><td>{esc(s.get("version", "v1"))}</td>'
            f'<td class="num">{C.num(s["nav_krw"])}</td><td class="num">{C.num(s["nav_index"], 2)}</td>'
            f'<td class="mono h-sm">{esc(C.short_hash(s["object_hash"], 12))}</td></tr>'
            for s in (rl.get("pilot") or {}).get("snapshots", []))
        relaunch_block = (
            '<div class="subhead"><b>기산 리셋</b><span>2026-11-29 파일럿 → 2026-12-02 공식 1일</span></div>'
            '<div class="callout"><b>공식 기산일을 2026-12-02 로 다시 잡았다.</b> '
            f'{esc(rl.get("reason") or "")}'
            ' 이전 기록은 지우지 않고 보존 폴더에 두었고, 새 기산 스냅샷의 prev_hash는 파일럿의 마지막 스냅샷 해시를 잇는다.'
            '</div>'
            '<div class="tbl-wrap"><table class="tbl">'
            '<caption>보존된 파일럿 스냅샷 — 해시 체인과 봉인 증명은 그대로 유효하다.</caption>'
            '<thead><tr><th>기준일</th><th>버전</th><th class="num">NAV (원)</th><th class="num">NAV 지수</th><th>객체 해시</th></tr></thead>'
            f'<tbody>{chain_rows}</tbody></table></div>'
            f'<div class="tiny" style="margin-top:8px">보존 경로 <span class="mono">{esc((rl.get("pilot") or {}).get("archive", ""))}</span></div>'
            '<div class="tiny" style="margin-top:4px">파일럿 12-02 의 NAV 는 알파벳 A 를 5주·3주 두 lot 으로 나누어 각각 원 단위 반올림한 값(21,771,970)이고, 공식 기산은 8주 한 lot 으로 반올림한 값(21,771,971)이다. 1원 차이는 lot 반올림의 차이다.</div>')

    revision_block = ""
    if rev_rec:
        rev_versions = rev_rec.get("versions") or []
        n_ver = len(rev_versions) or 2
        v_chain = " → ".join(v["version"] for v in rev_versions) or "v1 → v2"
        v_last = rev_rec.get("current") or {}
        rev_rows = "".join(
            f'<tr><td>{esc(r["name"])}<span class="tk">{esc(r["ticker"])} · {r["qty"]}주</span></td>'
            f'<td class="num">{C.num(r["v1_close"], 2) if r["v1_close"] < 1000 else C.num(r["v1_close"])}</td>'
            f'<td class="num">{C.num(r["v2_close"], 2) if r["v2_close"] < 1000 else C.num(r["v2_close"])}</td>'
            f'<td class="num">{C.signed(r["delta_krw"])}</td>'
            f'<td class="small">{esc(", ".join(k + " " + (C.num(v, 2) if v < 1000 else C.num(v)) for k, v in (r.get("v2_sources") or {}).items()))}</td></tr>'
            for r in rev_rec.get("per_ticker", []))
        tail_row = (
            '<tfoot><tr><td>합계</td><td class="num" colspan="2">NAV '
            f'{C.num(rev_rec["v1"]["nav_krw"])} · {C.num(rev_rec["v2"]["nav_krw"])}</td>'
            f'<td class="num">{C.signed(rev_rec["delta"]["nav_krw"])}</td>'
            f'<td class="small">{C.pct(rev_rec["delta"]["nav_pct"])}%</td></tr></tfoot>')
        last_note = (f'<li><span class="n">4</span><span>{esc(v_last.get("reason") or "")} '
                     f'현재 버전 {esc(v_last.get("version") or "")}의 prev_hash는 직전 버전 객체 해시입니다.</span></li>'
                     if v_last else "")
        rev_inner = (
            f'<div class="callout warn"><b>기산 스냅샷은 {n_ver}번 봉인되었습니다.</b> '
            f'{esc(rev_rec.get("reason", ""))}'
            f'<div class="tiny" style="margin-top:8px">결정: {esc(rev_rec.get("decided_by", ""))}</div></div>'
            '<div class="tbl-wrap"><table class="tbl">'
            '<caption>종목별 v1(브로커 화면값) · v2(KRX 정규장 확정 종가). 차이는 1원 단위 그대로입니다.</caption>'
            '<thead><tr><th>종목</th><th class="num">v1 종가</th><th class="num">v2 종가</th><th class="num">평가액 차</th><th>v2 소스</th></tr></thead>'
            f'<tbody>{rev_rows}</tbody>{tail_row}</table></div>'
            '<ul class="notes">'
            '<li><span class="n">1</span><span>v1 스냅샷과 증명: <span class="mono">'
            f'{esc(rev_rec["v1"]["snapshot_object_hash"][:16])}…</span> · 블록 #{esc(rev_rec["v1"].get("bitcoin_block") or "—")} '
            '— <span class="mono">superseded/</span>에 보존.</span></li>'
            f'<li><span class="n">2</span><span>해시 체인: {esc(v_chain)}. 각 버전의 prev_hash가 직전 버전 객체 해시를 가리킵니다. '
            '같은 시점의 봉인이므로 NAV 지수는 기산값 1,000.00 그대로입니다.</span></li>'
            f'<li><span class="n">3</span><span>{esc(" · ".join(rev_rec.get("notes", [])))}</span></li>'
            f'{last_note}</ul>')
        revision_block = section("기산 스냅샷 정정", f"{v_chain} · 삭제 없음", rev_inner, "revision")

    ots_atts = "".join(
        f"<tr><td class=\"mono wrap\">{esc(a.get('calendar', a.get('kind'))) }</td>"
        f"<td class=\"small nowrap\">{'캘린더 접수' if a.get('kind') == 'pending' else '비트코인 블록'}</td></tr>"
        for a in seal.get("attestations", []))

    changelog = "".join(
        f"""<tr><td class="mono">v{esc(c['version'])}</td><td>{esc(c['date'])}</td>
        <td>{esc(c['change'])}</td><td class="mono h-sm">{esc(version_hash.get(c['version']) or '—')}</td></tr>"""
        for c in ips["changelog"])

    limits = "".join(f"<li><span class=\"n\">{i}</span><span>{esc(x)}</span></li>"
                     for i, x in enumerate(d["disclosures"]["data_limits"].splitlines(), 1)
                     if x.strip())

    sup = seal.get("superseded") or []
    sup_rows = []
    for x in sup:
        chg = x.get("change") or {}
        if chg.get("nav_krw"):
            delta_txt = f'NAV {C.signed(chg.get("nav_krw"))}원 ({C.pct(chg.get("nav_pct"))}%)'
        elif chg.get("equity_krw") or chg.get("cash_krw"):
            delta_txt = (f'NAV {C.signed(chg.get("nav_krw"))}원 · 주식 {C.signed(chg.get("equity_krw"))}'
                         f' · 현금 {C.signed(chg.get("cash_krw"))}')
        elif chg.get("nav_krw") is not None:
            delta_txt = "숫자 변경 없음"
        else:
            delta_txt = "숫자 변경 없음"
        badge = ('<span class="badge warn">숫자 변경</span>' if x.get("numbers_changed")
                 else '<span class="badge">표기만 변경</span>')
        sup_rows.append(
            f'<tr><td class="small nowrap">{esc(x.get("name") or "이전 제출")}</td>'
            f'<td class="mono h-sm">{esc(C.short_hash(x.get("digest"), 12))}</td>'
            f'<td class="small nowrap">{esc(kst(x.get("submitted_at")))}</td>'
            f'<td>{badge} {esc(delta_txt)}</td>'
            f'<td class="small">{esc(x.get("reason") or "")}</td></tr>')
    superseded_block = ""
    if sup_rows:
        superseded_block = (
            '<div class="subhead"><b>교체·정정된 봉인</b><span>지우지 않고 보존 · 파일은 superseded/</span></div>'
            '<div class="tbl-wrap"><table class="tbl">'
            '<caption>정정으로 대체된 봉인입니다. 이전 스냅샷 파일과 .ots 증명은 삭제하지 않고 보관하며, '
            '새 봉인의 prev_hash가 이전 해시를 잇습니다.</caption>'
            '<thead><tr><th>대상</th><th class="h-sm">sha256</th><th>제출 (KST)</th><th>변경</th><th>사유</th></tr></thead>'
            f'<tbody>{"".join(sup_rows)}</tbody></table></div>')

    # 체결 → 원장 기록 지연 (가장 최근 체결 기준)
    last_tx = max(d["transactions"], key=lambda x: (x.get("trade_date") or "", x.get("trade_id") or ""), default=None)
    tx_lag_txt = "—"
    if last_tx and last_tx.get("recorded_at") and last_tx.get("trade_date"):
        try:
            d0 = datetime.fromisoformat(last_tx["trade_date"])
            d1 = datetime.fromisoformat(last_tx["recorded_at"])
            if d1.tzinfo is not None:
                d1 = d1.replace(tzinfo=None)
            hrs = (d1 - d0).total_seconds() / 3600
            tx_lag_txt = f"{hrs / 24:.1f}일" if hrs >= 24 else f"{hrs:.1f}시간"
        except ValueError:
            tx_lag_txt = "—"

    body = f"""
<div class="doc-head">
  <div>
    <p class="eyebrow">Mandate · 투자 원칙과 방법론</p>
    <h1>투자 원칙 · 방법론</h1>
    <div class="sub">{esc(ips['status_note'])}</div>
    <div class="doc-meta"><span>발효일 <b>{esc(ips['effective_from'])}</b></span>
      <span>버전 <b>v{esc(ips['version'])}</b></span><span>검토 <b>{esc(ips['review_cycle'])}</b></span></div>
  </div>
  <span class="badge ok">v{esc(ips['version'])} 확정</span>
</div>

<div class="callout" style="margin-top:16px">
  <b>비중·섹터 상한 없음.</b> v{esc(ips['version'])} 판본은 확신 있는 소수 종목 집중 투자를 원칙으로 한다.
  단일 종목·Top3·섹터 비중에 인위적 한도를 두지 않는다. 집중도는 아래 '집중도 모니터링'에 매일 숫자로 공시한다.
  v0.1 초안의 정량 한도는 폐지했고, 그 사실과 초안 해시는 '규칙'과 개정 이력에 남겼다.
</div>

{section("규칙", "확정 / 사실 구분", f'''<ul class="rule-list">{rules}</ul>
<div class="subhead"><b>v0.1에서 폐지된 조항</b><span>삭제하지 않고 남깁니다</span></div>
<div class="tbl-wrap"><table class="tbl">
  <caption>초안 시점의 정량 한도입니다. 운용자가 확정한 v{esc(ips['version'])}에서 폐지했습니다.</caption>
  <thead><tr><th>조항</th><th>내용</th><th class="h-sm">폐지 이유</th><th>상태</th></tr></thead>
  <tbody>{retired}</tbody>
</table></div>''', "rules")}

{section("규칙 점검", "원장에서 매일 자동 점검", f'''
<div class="tbl-wrap"><table class="tbl stick">
  <caption>판정 대상은 비중이 아니라 지킬 수 있는 것들입니다. 비중은 상한이 없으므로 판정하지 않고 모니터링합니다.</caption>
  <thead><tr><th>규칙</th><th class="h-sm">점검 기준</th><th class="num">원장 사실</th><th class="num">기준</th><th>상태</th><th class="h-sm">근거</th></tr></thead>
  <tbody>{comp_rows}</tbody>
</table></div>
<div class="subhead"><b>집중도 모니터링</b><span>제한이 아닌 리스크 지표 · 상한 없음</span></div>
<div class="stat-grid">{mon_cells}</div>
<div class="tiny" style="margin-top:8px">비중은 NAV(현금 포함) 대비입니다. 상한이 없으므로 '초과'라는 상태도 만들지 않습니다.
값이 커지면 그 사실이 여기에 그대로 보이고, 줄일지는 thesis와 기회비용으로 판단합니다.</div>
''', "compliance")}

{section("성과 · 리스크", "일별 TWR · 순보수 · 12개월 미만 연율화 금지", performance_inner(d), "performance")}

{section("봉인 · 검증", "OpenTimestamps · 원장과 스냅샷만", f'''
<div class="grid2">
  <div class="card">
    <div class="card-head"><h3>이번 봉인</h3><span class="badge {cls}"><i class="dot"></i>{label}</span></div>
    <table class="tbl">
      <tbody>
        <tr><td class="muted small nowrap">대상</td><td class="mono wrap">{esc(seal.get('snapshot_path') or '—')}</td></tr>
        <tr><td class="muted small nowrap">sha256</td><td class="mono wrap">{esc(seal.get('snapshot_hash') or '—')}</td></tr>
        <tr><td class="muted small nowrap">제출</td><td class="mono">{esc((seal.get('submitted_at') or '—'))}</td></tr>
        <tr><td class="muted small nowrap">상태</td><td>{esc(note)}</td></tr>
        <tr><td class="muted small nowrap">이전 봉인</td><td class="mono wrap">{esc(seal.get('prev_hash') or '없음 (첫 봉인)')}</td></tr>
        <tr><td class="muted small nowrap">정정 이력</td><td class="small">{esc((seal.get('revision') or {}).get('note') or '없음')} <span class="mono">{esc((seal.get('revision') or {}).get('record') or '')}</span></td></tr>
      </tbody>
    </table>
  </div>
  <div class="card">
    <div class="card-head"><h3>캘린더</h3><div class="aside">3곳 동시 제출</div></div>
    <table class="tbl"><tbody>{ots_atts}</tbody></table>
    <p class="tiny" style="margin:10px 0 0">제출 직후에는 '캘린더 접수' 상태입니다. 캘린더가 비트코인 블록에 커밋하면
    블록 높이로 승격되어, 캘린더에 의존하지 않고 해당 시점에 이 해시가 존재했다는 점을 독립 검증할 수 있습니다.</p>
  </div>
</div>
{relaunch_block}
{daily_seal_block}
<div class="subhead"><b>IPS 봉인</b><span>버전별 해시 · 버전은 지우지 않습니다</span></div>
<div class="tbl-wrap"><table class="tbl">
  <caption>IPS를 고칠 때마다 새 파일로 봉인하고, 이전 버전 파일과 증명을 그대로 남깁니다. 바뀐 사실은 해시 차이로 확인됩니다.</caption>
  <thead><tr><th>대상 파일</th><th class="h-sm">sha256</th><th>제출 (KST)</th><th>상태</th></tr></thead>
  <tbody>{ips_seal}</tbody>
</table></div>
<div class="tiny" style="margin-top:8px">현재 버전 파일 <span class="mono">{d['ips_file']}</span>의 해시는 위 표의 '현재' 항목과 같습니다.</div>
{superseded_block}
<div class="subhead"><b>지연 공시</b><span>캡처 → 봉인</span></div>
<div class="tbl-wrap"><table class="tbl">
  <caption>체결·평가에서 봉인까지 걸린 시간을 숨기지 않고 적습니다.</caption>
  <thead><tr><th>단계</th><th>시각 (KST)</th><th class="num">소요</th><th>비고</th></tr></thead>
  <tbody>
    <tr><td>평가 캡처 (KRX 시세)</td><td class="mono">{esc(kst(seal.get('valuation_captured_at')))}</td>
      <td class="num">—</td><td class="muted small">증권사 앱 MY자산 화면</td></tr>
    <tr><td>스냅샷 계산·해시·제출</td><td class="mono">{esc(kst(seal.get('submitted_at')))}</td>
      <td class="num">{seal.get('seal_lag_minutes') if seal.get('seal_lag_minutes') is not None else '—'}분</td>
      <td class="muted small">compute.py --seal → OTS 3 캘린더</td></tr>
    <tr><td>체결 기록 — {esc(last_tx['trade_date'] if last_tx else '—')} 체결</td><td class="mono">{esc(kst((last_tx or {}).get('recorded_at')))}</td>
      <td class="num">{tx_lag_txt}</td>
      <td class="muted small">체결일 → 원장 기록일 · 개시 이후 {len(d['transactions'])}건</td></tr>
  </tbody>
</table></div>
<div class="subhead"><b>검증 방법</b><span>누구나, 로컬에서</span></div>
<div class="card">
  <pre class="mono" style="margin:0;white-space:pre-wrap;font-size:11.5px;line-height:1.7">python3 tools/timestamp.py verify {esc(seal.get('snapshot_path') or 'snapshots/2026-11-29.json')} --ots {esc(seal.get('ots_file') or 'audit/ots/2026-11-29.json.ots')}
python3 tools/timestamp.py verify meta/ips.json --ots audit/ots/ips-v{esc(ips['version'])}.json.ots
python3 build/compute.py --seal    # 원장 → 스냅샷 재계산 (해시가 같아야 통과)
python3 verify.py                  # 원장 → 화면 전 구간 대조
python3 tools/verify_baseline.py   # 브로커 화면 캡처와 1원 대조</pre>
</div>
<ul class="notes">
  <li><span class="n">1</span><span>HTML은 해시하지 않습니다. 화면은 언제든 다시 그릴 수 있고, 증거는 원장과 스냅샷뿐입니다.</span></li>
  <li><span class="n">2</span><span>증빙 스크린샷은 계좌 헤더에 개인정보가 있어 원본을 공개하지 않고 sha256만 공개합니다(meta/evidence.json).</span></li>
  <li><span class="n">3</span><span>봉인 지연: 체결 → 원장 기록 → 제출까지의 시간을 표로 남깁니다.</span></li>
</ul>
''', "ots")}

{section("산출 방법론", "숫자의 조건과 산식", f'''
<div class="prose">
  <p><b>수익률.</b> {esc(d['disclosures']['method_returns'])}</p>
  <p><b>기여도.</b> {esc(d['disclosures']['method_contribution'])}</p>
  <p><b>통화.</b> {esc(d['disclosures']['method_currency'])}</p>
  <p><b>수수료·세금.</b> {esc(d['disclosures']['method_fees'])}</p>
  <p><b>벤치마크.</b> 주 벤치마크는 {esc(d['benchmarks']['primary']['name'])}이며 성과 판정에 씁니다.
  {esc(d['benchmarks']['secondary']['name'])}는 해석용 보조선으로, '종목선정 추정 = 포트폴리오 수익률 − 섹터 기준선'을 한 줄 계산하는 데만 씁니다.
  {esc(d['benchmarks']['hurdle']['name'])}는 리포트에 병기합니다.</p>
  <p><b>가격·환율.</b> 국내는 KRX 정규장 종가, 해외는 미국 정규장 종가(프리·애프터 제외), 환율은 기준환율입니다.
  정규장 종가 계열 두 소스가 0.05% 안에서 일치할 때만 '확인'으로 올리고, 0.3%를 넘게 어긋나면 그날 정산을 보류합니다.</p>
  <p><b>평가 시점.</b> {esc(d['disclosures']['method_timing'])}</p>
</div>
''', "method")}

{section("데이터 한계", "숨기지 않고 먼저 씁니다", f'<ul class="notes">{limits}</ul>', "limits")}

{revision_block}

{section("개정 이력", "Changelog + 해시", f'''
<div class="tbl-wrap"><table class="tbl">
  <thead><tr><th>버전</th><th>날짜</th><th>변경</th><th>해시</th></tr></thead><tbody>{changelog}</tbody></table></div>''', "changelog")}

{section("공시", "GIPS · 면책", f'''
<div class="prose">
  <p>{esc(d['disclosures']['gips'])}</p>
  <p>{esc(d['disclosures']['disclaimer_long'])}</p>
</div>
''', "disclosure")}
"""
    return shell(d, base, f"투자 원칙 · 방법론 · {d['as_of']}",
                 "IPS 초안, 규칙 준수 판정, OpenTimestamps 검증 절차, 산출 방법론과 데이터 한계.",
                 "ips/index.html", body)


# --------------------------------------------------------------------------- #
# 출범 전 기록 (/preinception)
# --------------------------------------------------------------------------- #
def render_preinception(d: dict, base: str) -> str:
    pre = d.get("preinception") or {}
    life = pre.get("broker_lifetime") or {}
    im = pre.get("items_meta") or {}
    items = pre.get("items") or []
    src = pre.get("source") or {}
    bal = pre.get("balance_screen") or {}

    rows = "".join(
        f'<tr><td class="num muted h-sm">{i["i"]}</td><td class="small">{esc(i["category"])}</td>'
        f'<td class="name">{esc(i["name"])}</td>'
        f'<td class="num {pct_cls(i["amount_krw"])}">{C.signed(i["amount_krw"])}</td></tr>'
        for i in items)

    body = f"""
<div class="doc-head">
  <div>
    <p class="eyebrow">Pre-Inception · 출범 전 기록</p>
    <h1>출범 전 계좌 기록</h1>
    <div class="sub">기산({d['inception']['date']}) 이전에 계좌에서 발생한 손익 — 기산 이후 성과와 섞지 않고 그대로 공시합니다.</div>
    <div class="doc-meta">
      <span>내역 기간 <b>{esc(pre.get('period', {}).get('start', '—'))} ~ {esc(pre.get('period', {}).get('end', '—'))}</b></span>
      <span>기산 <b>{d['inception']['date']}</b></span>
      <span>원문 <b>사용자 전달 2026-12-02 18:51 KST</b></span>
      <span>원문 sha256 <b class="mono">{esc(C.short_hash(src.get('sha256'), 12))}</b></span>
    </div>
  </div>
</div>

<div class="stat-grid two" style="margin-top:18px">
  <div class="stat"><div class="k">계좌 통산 손익 (출범 전 포함)</div>
    <div class="v {pct_cls(life.get('return_pct'))}">{C.signed(life.get('amount_krw'))}원</div>
    <div class="n">{C.pct(life.get('return_pct'))}% · 증권사 ‘내 투자수익’ 화면 · {esc(life.get('basis', '').split('—')[0].strip())} · 계좌 전체 이력</div></div>
  <div class="stat"><div class="k">2026-12-02 잔고 (출처 대조)</div>
    <div class="v">{C.num(bal.get('total_net_assets_krw'))}원</div>
    <div class="n">보유 평가 {C.num(bal.get('holdings_value_krw'))} · 예수금 {C.num(bal.get('cash_krw'))} — 사이트는 같은 날 KRX 종가로 다시 평가</div></div>
</div>

<div class="callout" style="margin-top:16px">
  <b>출범 전 계좌 손익은 이 한 값입니다.</b> 증권사 ‘내 투자수익’ 화면이 시간평잔으로 계산한 계좌 통산 손익
  {C.signed(life.get('amount_krw'))}원({C.pct(life.get('return_pct'))}%)이며, 기산 NAV·TWR 에는 넣지 않습니다.
  아래 {im.get('rows')}행은 {esc(pre.get('period', {}).get('start', ''))}~{esc(pre.get('period', {}).get('end', ''))} 개별 손익 내역을 원문 그대로 옮긴 참고 기록입니다.
  항목에 예수금·외화 잔액의 증감이 섞여 있어 단순 합은 계좌 손익이 되지 않으므로 <b>합계를 내지 않습니다.</b>
  공식 수익률 트랙레코드는 {d['inception']['date']} 종가 NAV {C.num(d['totals']['nav_krw'])}원(NAV 지수 1,000.00)을 기산점으로 따로 산출합니다.
</div>

{section("매매 손익 내역", "원문 기재 순 — 같은 종목이 두 번 나오면 그대로 둔다", f'''
<div class="tbl-wrap hint">
<table class="tbl stick">
  <caption>제공 자료의 항목 줄을 순서·표기 그대로 옮겼습니다. 금액 단위 원. 합계는 내지 않습니다.</caption>
  <thead><tr><th class="num">#</th><th>구분</th><th>종목</th><th class="num">손익</th></tr></thead>
  <tbody>{rows}</tbody>
</table>
</div>
<ul class="notes">
  <li><span class="n">1</span><span>예수금·외화 항목은 매매 손익이 아니라 계좌 잔액의 증감으로 표시된 값입니다. 원문 표기를 그대로 두었습니다.</span></li>
  <li><span class="n">2</span><span>같은 종목이 두 번 나오는 것은 원문이 두 구간으로 나누어 적혀 있기 때문이며, 자료에는 구간 표기가 없습니다. 구간을 추정해 합치지 않았습니다.</span></li>
  <li><span class="n">3</span><span>위 두 이유로 단순 합은 계좌 손익이 아니어서 합계를 적지 않습니다. 출범 전 계좌 손익은 위의 증권사 화면값 하나로 공시합니다.</span></li>
</ul>
''', "items")}

{section("공시 기준", "출처·산식·증빙", f'''
<div class="tbl-wrap"><table class="tbl">
  <thead><tr><th style="width:170px">항목</th><th>내용</th></tr></thead>
  <tbody>
    <tr><td class="name nowrap">출처</td><td class="small">사용자가 2026-12-02 18:51 KST 에 전달한 증권사 앱 조회 내역(<span class="mono">{esc(src.get('file', '—'))}</span>). 원문은 저장소에 그대로 보관하며 손대지 않습니다.</td></tr>
    <tr><td class="name nowrap">원문 해시</td><td class="small mono">{esc(src.get('sha256', '—'))} · {C.num(src.get('bytes'))} bytes</td></tr>
    <tr><td class="name nowrap">통산 손익 증빙</td><td class="small">증권사 앱 ‘내 투자수익’ 화면 캡처 — 원본 비공개, sha256 공개, 요청 시 대조(<span class="mono">{esc(life.get('evidence_ref', '—'))}</span>).</td></tr>
    <tr><td class="name nowrap">NAV 반영</td><td class="small">반영하지 않음. 기산 NAV 는 {d['inception']['date']} 종가 기준 {C.num(d['totals']['nav_krw'])}원이고, NAV 지수는 1,000.00 에서 시작합니다.</td></tr>
    <tr><td class="name nowrap">이중계산 방지</td><td class="small">매매 손익 내역은 기산 전에 종료된 거래의 기록입니다. 기산 이후 체결·현금흐름은 원장(transactions·cash_flows)에 따로 남고 서로 겹치지 않습니다.</td></tr>
    <tr><td class="name nowrap">공개 범위</td><td class="small">전액 공개. 계좌번호·전화번호는 어떤 형태로도 표시하지 않습니다.</td></tr>
  </tbody>
</table></div>
<ul class="notes">
  <li><span class="n">1</span><span>{esc(im.get('note') or '')}</span></li>
  <li><span class="n">2</span><span>{esc((pre.get('disclosure') or {}).get('note') or '')}</span></li>
</ul>
<p class="small" style="margin-top:14px"><a href="{base}index.html">← 요약으로</a></p>
''', "basis")}
"""
    return shell(d, base, f"출범 전 기록 · {d['as_of']}",
                 "2026-12-02 기산 이전 계좌의 매매 손익 내역과 계좌 통산 손익. 기산 이후 성과와 분리해 공시합니다.",
                 "preinception/index.html", body)


# --------------------------------------------------------------------------- #
# 소개 (/about)
# --------------------------------------------------------------------------- #
def render_about(d: dict, base: str) -> str:
    t = d["totals"]
    n_days = d["performance"]["sample"]["days"]
    n_tx = len(d["transactions"])
    body = f"""
<div class="doc-head">
  <div>
    <p class="eyebrow">About · 운용자</p>
    <h1>이동훈 <span class="en-inline">Donghoon Lee</span></h1>
    <div class="sub">개인 계좌 운용 기록 — {d['inception']['date'][:4]}년 {int(d['inception']['date'][5:7])}월 개시 · KRW · 순보수 기준</div>
    <div class="doc-meta">
      <span>기산 <b>{d['inception']['date']}</b></span>
      <span>기록 <b>{n_days}일</b></span>
      <span>체결 <b>{n_tx}건</b></span>
      <span>봉인 <b>OpenTimestamps</b></span>
    </div>
  </div>
</div>

<div class="grid2" style="margin-top:20px">
  <div class="card">
    <div class="card-head"><h3>운용자</h3><div class="aside">Profile</div></div>
    <div class="prose about-prose">
      <p>성균관대학교 글로벌경영학과. 현재 공군에서 복무 중이며(2026.05–2028.02), 복무 기간을 운용 기록으로 남긴다.</p>
      <p>국내 반도체 밸류체인과 미국 플랫폼 기업에 집중하는 장기 보유 전략을 쓴다. 종목을 고른 이유와
      반증 조건을 체결 후 24시간 안에 문서로 남기고, 그 문서를 지우지 않는 것을 원칙으로 삼는다.</p>
      <p>기록의 목적은 성과 자랑이 아니라 검증이다. 매일의 평가액·현금흐름·가격 출처·원장 해시를 남기면,
      제3자가 숫자를 처음부터 다시 계산해 같은 결론에 도달할 수 있다.</p>
    </div>
  </div>
  <div class="card">
    <div class="card-head"><h3>운용 원칙</h3><div class="aside">IPS v{esc(d['ips']['version'])} · 요약</div></div>
    <div class="prose about-prose">
      <ul class="about-list">
        <li><b>유니버스</b> 한국·미국 상장 보통주. 레버리지·파생·가상자산은 쓰지 않는다.</li>
        <li><b>집중</b> 비중·섹터 상한을 두지 않는다. 대신 집중도를 매일 숫자로 공시한다.</li>
        <li><b>무레버리지</b> 현물 100%. 신용·미수 없음.</li>
        <li><b>매수</b> thesis 3축과 Kill Switch를 체결 후 24시간 안에 문서로 남긴다.</li>
        <li><b>−25%</b> 가격 손절이 아니라 가설 재검토의 신호로 읽는다.</li>
        <li><b>기록</b> 체결 24시간 내 원장, 일별 스냅샷 해시 체인, OpenTimestamps 봉인.</li>
      </ul>
    </div>
  </div>
</div>

{section("운용 제약", "IPS-7 · 사실 그대로", f'''
<div class="prose about-prose">
  <p>복무 중이라 접속 시간이 정해져 있다. 평일 <b>11:30–21:30</b>(KST)에만 접속할 수 있고, 주문은
  <b>모바일 앱</b>으로만 낸다. 장 시작과 동시에 대응하거나 호가를 보며 체결을 쫓는 방식은 쓸 수 없다.</p>
  <p>이 제약은 회전율을 낮추고 판단을 느리게 만든다. 급락에 즉시 대응할 수 없다는 것은 분명한 약점이고,
  반대로 판단을 미루게 만든다는 점에서는 장기 보유 원칙과 같은 방향을 가리킨다. 기록은 그 조건 위에서 읽어야 한다.</p>
</div>
<div class="stat-grid" style="margin-top:4px">
  <div class="stat"><div class="k">접속 가능 시간</div><div class="v">11:30–21:30</div><div class="n">평일(KST) · 부대 일과 기준</div></div>
  <div class="stat"><div class="k">주문 수단</div><div class="v">모바일</div><div class="n">장중 호가 확인 불가</div></div>
  <div class="stat"><div class="k">기록 일수</div><div class="v">{n_days}일</div><div class="n">기산 {d['inception']['date']} 이후</div></div>
  <div class="stat"><div class="k">체결</div><div class="v">{n_tx}건</div><div class="n">저회전 · 원장 기록</div></div>
</div>
''', "constraints")}

{section("공개 범위", "L1 전체 공개 · 개인정보만 제외", f'''
<div class="tbl-wrap"><table class="tbl">
  <thead><tr><th>항목</th><th>공개</th><th>비고</th></tr></thead>
  <tbody>
    <tr><td>이름</td><td><span class="badge ok">공개</span></td><td>이동훈</td></tr>
    <tr><td>종목·수량·평단·평가액·수익률·비중·기여도</td><td><span class="badge ok">공개</span></td><td>전부</td></tr>
    <tr><td>투자 논리·회고·규칙</td><td><span class="badge ok">공개</span></td><td>작성분에 한함</td></tr>
    <tr><td>계좌번호</td><td><span class="badge warn">끝자리만</span></td><td>종합 *-0 · CMA *-1 · ISA *-2 · 금현물 *-3</td></tr>
    <tr><td>휴대폰 번호</td><td><span class="badge warn">비공개</span></td><td>어떤 형태로도 표시하지 않음</td></tr>
    <tr><td>증권사 명세서 원본</td><td><span class="badge warn">비공개</span></td><td>sha256만 공개, 요청 시 대조</td></tr>
    <tr><td>부대·주둔지·보직·일과표</td><td><span class="badge warn">비공개</span></td><td>복무 기간만 공개</td></tr>
  </tbody>
</table></div>
''', "scope")}

{section("재현", "누구나 같은 숫자를 얻을 수 있게", f'''
<div class="prose about-prose">
  <p>화면의 모든 숫자는 <span class="mono">ledger/</span>의 원장에서 스크립트로 다시 계산된다. 화면은 계산하지 않고
  계산 결과를 문자열로 옮기기만 한다. 손으로 입력한 숫자는 0개다.</p>
</div>
<div class="card"><pre class="mono" style="margin:0;white-space:pre-wrap;font-size:11.5px;line-height:1.75">python3 build/settle.py --date {d['as_of']}   # 시세 수집 → 정산 → 검증 → 해시 체인 → OTS
python3 verify.py --as-of {d['as_of']}      # 원장 → 스냅샷 → 화면 전 구간 재계산 대조
python3 tools/verify_baseline.py            # 브로커 화면 캡처와 1원 대조</pre></div>
<div class="notes" style="margin-top:12px">
  <li><span class="n">1</span><span>저장소는 모의펀드 기록과 코드·데이터·커밋 이력을 공유하지 않는다.</span></li>
  <li><span class="n">2</span><span>2026-11-29~12-02 파일럿 사흘 기록은 지우지 않고 보존했다 — <a href="{base}preinception/index.html">출범 전 기록</a>.</span></li>
</div>
''', "repro")}
"""
    return shell(d, base, f"운용자 · 운용 제약 · {d['as_of']}",
                 "운용자 소개, 운용 원칙·제약(접속 시간·모바일·저회전), 공개 범위와 재현 방법.",
                 "about/index.html", body)


# --------------------------------------------------------------------------- #
# 팩트시트 (A4 1장)
# --------------------------------------------------------------------------- #
def render_factsheet(d: dict, base: str) -> str:
    """A4 1장 팩트시트. 문서 본문은 build/factsheet_html.py 에 있다(공시체 레이아웃)."""
    return factsheet_html.render(d, base)


# --------------------------------------------------------------------------- #
def build(active: str | None = None) -> None:
    active = active or C.latest_snapshot_date() or C.INCEPTION_DATE
    d = C.read_json(C.DERIVED / f"{active}.json")
    out = C.SITE
    if out.exists():
        shutil.rmtree(out)
    (out / "assets").mkdir(parents=True, exist_ok=True)
    for f in ASSETS.iterdir():
        if f.is_file():
            shutil.copy2(f, out / "assets" / f.name)
    # 웹폰트 서브셋(build/fonts.py 산출)은 site/ 를 지울 때 함께 사라진다.
    # 지운 채로 팩트시트 PDF를 인쇄하면 폴백 서체로 넓게 조판돼 1장을 넘는다(2026-12-14).
    font_subset = ASSETS / "fonts" / "pretendard.generated.woff2"
    if font_subset.exists():
        (out / "assets" / "fonts").mkdir(parents=True, exist_ok=True)
        shutil.copy2(font_subset, out / "assets" / "fonts" / "pretendard.woff2")

    pages = {
        "index.html": render_index(d, ""),
        "holdings/index.html": render_holdings(d, "../"),
        "journal/index.html": render_journal(d, "../"),
        "ips/index.html": render_ips(d, "../"),
        "about/index.html": render_about(d, "../"),
        "preinception/index.html": render_preinception(d, "../"),
        "factsheet.html": render_factsheet(d, ""),
    }
    for sec in d["securities"]:
        pages[f"holdings/{sec['ticker']}/index.html"] = render_security(d, sec, "../../")

    for path, html_text in pages.items():
        p = out / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(html_text, encoding="utf-8")

    print(f"페이지 {len(pages)}개 → {out.relative_to(C.ROOT)}")
    for path in sorted(pages):
        print(f"  · {path} ({(out / path).stat().st_size:,}B)")


if __name__ == "__main__":
    import argparse
    _ap = argparse.ArgumentParser()
    _ap.add_argument("--as-of", default=None)
    _a = _ap.parse_args()
    build(_a.as_of)

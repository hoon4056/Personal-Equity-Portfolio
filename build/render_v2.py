#!/usr/bin/env python3
"""실전 투자 포트폴리오 — 딥 다크 v2(OBSIDIAN 패밀리) 라이브 렌더러.

build/derived/{기준일}.json 과 ledger/prices/*.jsonl (읽기 전용) 에서 site/ 를 만든다.

  · 숫자는 전부 derived JSON 의 문자열을 그대로 옮긴다(화면 계산 없음).
    단, 회전율·기여도 분해처럼 파생 값은 기존 화면과 같은 정의로 표시용으로만 계산한다.
  · site/index.html = 7개 탭(summary·holdings·performance·journal·verify·mandate·about)을
    해시 라우팅(#view@sec)으로 전환하는 단일 문서.
  · CSS/JS 는 site/assets/site_v2.css · site_v2.js 로 분리하고,
    Pretendard 가변 폰트는 fonts.py 가 만든 서브셋(site/assets/fonts/pretendard.woff2)을 링크한다.
  · 구 v1 주소(/holdings/ · /journal/ · /ips/ · /about/ · /preinception/ · /holdings/{ticker}/)는
    새 해시 주소로 보내는 리다이렉트 페이지를 함께 생성한다(기존 공유 링크 보존).
  · factsheet.html(A4 1장)은 build/factsheet_html.py 그대로 승계한다.

렌더 순서(settle.py): render.py → fonts.py → factsheet_pdf.py → verify.py
사용: python3 build/render.py [--as-of YYYY-MM-DD]
"""
from __future__ import annotations

import html
import json
import math
import re
import shutil
import sys
from datetime import date
from pathlib import Path

BUILD = Path(__file__).resolve().parent
REPO = BUILD.parent                      # work/real-portfolio
ASSETS_V2 = BUILD / "assets_v2"

sys.path.insert(0, str(BUILD))
import common as C  # noqa: E402
import factsheet_html  # noqa: E402

LIVE_BASE = "https://hoon4056.github.io/Personal-Equity-Portfolio/"

TABS = [
    ("summary", "요약", "01"),
    ("holdings", "보유", "02"),
    ("performance", "성과", "03"),
    ("journal", "원장", "04"),
    ("verify", "검증", "05"),
    ("mandate", "원칙", "06"),
    ("about", "소개", "07"),
]
SW_COLORS = {
    "portfolio": "#74e2be", "bm": "#e2c894", "kospi": "#c9ced9", "kosdaq": "#b89b6e",
    "sp500": "#948a7c", "nasdaq100": "#7fc9b8", "kospi200": "#878e9e",
}
INDEX_KEYS = ("KOSPI", "KOSDAQ", "SP500", "NASDAQ100", "KOSPI200")

ISO_RE = re.compile(r"(?<![\w/.-])(\d{4})-(\d{2})-(\d{2})(?![\w-]*(?:\.json|\.ots|\.jsonl|\.md|\.py))")


def text_dates(s: str) -> str:
    return ISO_RE.sub(lambda m: f"{m.group(1)}·{m.group(2)}·{m.group(3)}", s)


def esc(s) -> str:
    return html.escape(str(s), quote=True)


def fx(s) -> str:
    """데이터 산문용 — 날짜만 yyyy·mm·dd 로 통일하고 이스케이프."""
    return html.escape(text_dates(str(s)), quote=True)


def ddot(ds: str | None) -> str:
    return (ds or "—").replace("-", "·")


def dshort(ds: str | None) -> str:
    return (ds or "—")[5:].replace("-", "·")


def kst_short(ts: str | None) -> str:
    if not ts:
        return "—"
    return ts[:16].replace("T", " ").replace("-", "·")


WD = ("월", "화", "수", "목", "금", "토", "일")


def date_wd(ds: str) -> str:
    try:
        y, m, d = ds.split("-")
        return f"{m}·{d} ({WD[date(int(y), int(m), int(d)).weekday()]})"
    except Exception:
        return ds


def num(v, digits: int = 0) -> str:
    if v is None:
        return "—"
    if isinstance(v, str):
        return v
    return f"{v:,.{digits}f}"


def pct(v, digits: int = 2, signed: bool = True) -> str:
    if v is None:
        return "—"
    sign = ("+" if v > 0 else ("−" if v < 0 else "")) if signed else ""
    return f"{sign}{abs(v):,.{digits}f}%"


def cls(v) -> str:
    if v is None:
        return "flat"
    return "up" if v > 0 else ("down" if v < 0 else "flat")


def pct_span(v, digits: int = 2, signed: bool = True) -> str:
    return f'<span class="{cls(v)}">{pct(v, digits, signed)}</span>'


def signed_won(v, digits: int = 0) -> str:
    if v is None:
        return "—"
    sign = "+" if v > 0 else ("−" if v < 0 else "")
    return f"{sign}{abs(v):,.{digits}f}"


def won_gold(v) -> str:
    return f'{num(v)}<span class="u">원</span>'


def mini_bar(weight: float, cls_name: str = "eq") -> str:
    w = max(0.0, min(100.0, weight))
    return (f'<div class="scard__bar" aria-hidden="true"><i style="width:{w:.2f}%"></i></div>')


def nice_ticks(lo: float, hi: float, min_n: int = 4, max_n: int = 6) -> list[float]:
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


def load_price_history() -> dict[str, list[float]]:
    hist: dict[str, list[float]] = {}
    for f in sorted((REPO / "ledger" / "prices").glob("*.jsonl")):
        for line in f.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            row = json.loads(line)
            tk = row.get("ticker")
            if tk and row.get("close") is not None:
                hist.setdefault(tk, []).append(float(row["close"]))
    return hist


def spark_svg(values: list[float], tone: str | None = None) -> str:
    vals = [v for v in values if v is not None]
    if len(vals) < 2:
        return ""
    lo, hi = min(vals), max(vals)
    if hi - lo < 1e-12:
        lo, hi = lo - 1, hi + 1
    pad = (hi - lo) * 0.12
    lo, hi = lo - pad, hi + pad
    n = len(vals)
    pts = " ".join(f"{i / (n - 1) * 100:.2f},{(hi - v) / (hi - lo) * 30:.2f}" for i, v in enumerate(vals))
    if tone is None:
        tone = "pos" if vals[-1] >= vals[0] else "neg"
    tone = "pos" if tone in ("up", "pos") else ("neg" if tone in ("down", "neg") else "flat")
    area = f"0,30 {pts} 100,30"
    return (f'<svg class="spark spark--{tone}" viewBox="0 0 100 30" preserveAspectRatio="none" '
            f'role="img" aria-label="최근 {len(vals)}거래일 종가 추이">'
            f'<polygon points="{area}"/><polyline points="{pts}"/></svg>')


# --------------------------------------------------------------------------- #
# Chart: cumulative return + benchmark / index comparison
# --------------------------------------------------------------------------- #
def chart_cumulative(d: dict, chart_id: str = "main") -> str:
    perf = d["performance"]
    series = perf["series"]
    comp_items = {i["key"]: i for i in d.get("comparison", {}).get("items", [])}
    dates = [p["date"] for p in series]
    n = len(series)

    def xp(i: int) -> float:
        return i / (n - 1) * 100 if n > 1 else 0.0

    rows = [{
        "key": "portfolio", "label": "포트폴리오", "color": SW_COLORS["portfolio"], "always": True,
        "v": [p["nav_index"] for p in series], "p": [p["twr_cum_pct"] for p in series],
        "nav": [p["nav_krw"] for p in series],
    }]
    rows.append({
        "key": "bm", "label": "BM_A", "color": SW_COLORS["bm"], "always": True,
        "v": [p.get("bench_index") for p in series], "p": [p.get("bench_cum_pct") for p in series],
    })
    for k in INDEX_KEYS:
        if k not in comp_items:
            continue
        by_date = {pt["date"]: pt for pt in comp_items[k]["points"]}
        key = k.lower()
        rows.append({
            "key": key, "label": comp_items[k]["label"], "color": SW_COLORS[key], "always": False,
            "v": [by_date[dd]["index"] if dd in by_date else None for dd in dates],
            "p": [by_date[dd]["cum_pct"] if dd in by_date else None for dd in dates],
        })

    vals = [v for r in rows for v in r["v"] if v is not None]
    data_lo, data_hi = min(vals), max(vals)
    if data_hi - data_lo < 1e-6:
        data_hi, data_lo = data_hi + 1, data_lo - 1
    pad = (data_hi - data_lo) * 0.06
    lo, hi = data_lo - pad, data_hi + pad
    ticks = nice_ticks(lo, hi)
    lo, hi = min(lo, ticks[0]), max(hi, ticks[-1])

    def yp(v: float) -> float:
        return (hi - v) / (hi - lo) * 100

    grid, ylabels = [], []
    for tv in ticks:
        y = yp(tv)
        if abs(tv - 1000.0) < 1e-6:
            ylabels.append(f'<span class="base" style="top:{y:.2f}%">{tv:,.0f}</span>')
            continue
        ylabels.append(f'<span style="top:{y:.2f}%">{tv:,.0f}</span>')
        grid.append(f'<i style="top:{y:.2f}%"></i>')
    base_html = ""
    if lo < 1000.0 < hi:
        base_html = f'<div class="chart-base" style="top:{yp(1000.0):.2f}%"><span>기산 1,000.00</span></div>'

    # area under portfolio curve (aesthetic)
    port_pts = [(xp(i), yp(v)) for i, v in enumerate(rows[0]["v"]) if v is not None]
    area = ""
    if len(port_pts) >= 2:
        pts = " ".join(f"{a:.2f},{b:.2f}" for a, b in port_pts)
        area = (f'<defs><linearGradient id="areaPort-{chart_id}" x1="0" y1="0" x2="0" y2="1">'
                f'<stop offset="0" stop-color="#4fb894" stop-opacity=".2"/>'
                f'<stop offset="1" stop-color="#4fb894" stop-opacity="0"/></linearGradient></defs>'
                f'<polygon class="chart-area-fill" fill="url(#areaPort-{chart_id})" '
                f'points="{port_pts[0][0]:.2f},100 {pts} {port_pts[-1][0]:.2f},100"/>')

    # lines: portfolio first, then bm, then indices
    polys = []
    for r in rows:
        pts = [(xp(i), yp(v)) for i, v in enumerate(r["v"]) if v is not None]
        if len(pts) < 2:
            continue
        polys.append(
            f'<polyline class="ln ln-{r["key"]}" data-series="{r["key"]}" points="'
            + " ".join(f"{a:.2f},{b:.2f}" for a, b in pts) + '"/>')
    dots = "".join(f'<i style="left:{xp(i):.2f}%;top:{yp(rows[0]["v"][i]):.2f}%"></i>'
                   for i in range(n)) if n <= 40 else ""

    lab = list(range(n)) if n <= 8 else sorted(
        {0, round((n - 1) / 4), round((n - 1) / 2), round((n - 1) * 3 / 4), n - 1})
    xlabels = []
    for i in lab:
        c = "x-first" if i == 0 else ("x-last" if i == n - 1 else "")
        xlabels.append(f'<span class="{c}" style="left:{xp(i):.2f}%">{dshort(dates[i])}</span>')

    end_html = (
        f'<div class="chart-end"><i class="end-port" style="top:{yp(rows[0]["v"][-1]):.2f}%">{num(rows[0]["v"][-1], 2)}</i>'
        + (f'<i class="end-bm" style="top:{yp(rows[1]["v"][-1]):.2f}%">{num(rows[1]["v"][-1], 2)}</i>'
           if rows[1]["v"][-1] is not None else "")
        + "</div>")

    payload = {
        "n": n,
        "dates": dates,
        "labels": [date_wd(dd) for dd in dates],
        "domain": [round(lo, 4), round(hi, 4)],
        "rows": [{
            "key": r["key"], "label": r["label"], "color": r["color"], "always": r["always"],
            "v": [None if v is None else round(v, 2) for v in r["v"]],
            "p": [None if v is None else round(v, 4) for v in r["p"]],
            **({"nav": r["nav"]} if r.get("nav") else {}),
        } for r in rows],
    }
    payload_json = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")

    offs = [r["key"] for r in rows[2:] if r["key"] != "kospi"]
    wrap_cls = "chart " + " ".join(f"off-{k}" for k in offs)
    return f"""<div class="{wrap_cls}" data-chart data-chart-id="{chart_id}">
  <div class="chart-plot">
    <div class="chart-y">{''.join(ylabels)}</div>
    <div class="chart-canvas">
      <div class="chart-grid">{''.join(grid)}</div>
      {base_html}
      <svg class="chart-lines" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
        {area}{''.join(polys)}
      </svg>
      <div class="chart-dots" aria-hidden="true">{dots}</div>
      <div class="chart-end-wrap">{end_html}</div>
      <div class="chart-cross-dots"></div>
      <div class="chart-cross" hidden></div>
      <div class="chart-tip" hidden></div>
    </div>
    <div class="chart-x">{''.join(xlabels)}</div>
  </div>
  <script type="application/json" class="chart-data">{payload_json}</script>
</div>"""


def hero_trajectory(d: dict) -> str:
    """히어로 배경의 실제 NAV 궤적 — 16거래일 NAV 지수를 그대로 그린다(장식 입자 대체)."""
    series = d["performance"]["series"]
    vals = [p["nav_index"] for p in series]
    n = len(vals)
    if n < 2:
        return ""
    d_lo, d_hi = min(vals + [1000.0]), max(vals + [1000.0])
    pad = max((d_hi - d_lo) * 0.22, 12.0)
    lo, hi = d_lo - pad, d_hi + pad

    def xp(i: int) -> float:
        return 3 + i / (n - 1) * 94

    def yp(v: float) -> float:
        return 8 + (hi - v) / (hi - lo) * 84

    pts = " ".join(f"{xp(i):.2f},{yp(v):.2f}" for i, v in enumerate(vals))
    y1000 = yp(1000.0)
    last_x, last_y = xp(n - 1), yp(vals[-1])
    return f"""<div class="hero__traj-wrap" aria-hidden="true">
  <svg class="hero__traj" viewBox="0 0 100 100" preserveAspectRatio="none">
    <line x1="0" x2="100" y1="{y1000:.2f}" y2="{y1000:.2f}" stroke="rgba(201,169,106,.30)" stroke-width="1" stroke-dasharray="2 3" vector-effect="non-scaling-stroke"/>
    <polyline points="{pts}" fill="none" stroke="#74e2be" stroke-width="1.1" stroke-opacity="0.20" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"/>
  </svg>
  <i class="hero__traj-dot" style="left:{last_x:.2f}%;top:{last_y:.2f}%"></i>
  <span class="hero__datum" style="top:{y1000:.2f}%">1,000.00 · 기산</span>
</div>"""


def series_chips(d: dict) -> str:
    comp_items = {i["key"]: i for i in d.get("comparison", {}).get("items", [])}
    out = []
    for k in INDEX_KEYS:
        if k not in comp_items:
            continue
        it = comp_items[k]
        p = it["points"][-1]["cum_pct"] if it.get("points") else None
        key = k.lower()
        on = "true" if k == "KOSPI" else "false"
        out.append(
            f'<button class="chip" type="button" data-series-toggle="{key}" aria-pressed="{on}">'
            f'<i class="sw sw-{key}"></i>{esc(it["label"])} '
            f'<b class="{cls(p)}">{pct(p)}</b></button>')
    return "".join(out)


# --------------------------------------------------------------------------- #
# Shell
# --------------------------------------------------------------------------- #
def topbar() -> str:
    tabs = "\n".join(
        f'<a class="tab" href="#{key}" data-tab="{key}">{esc(label)}</a>'
        for key, label, idx in TABS)
    return f"""<header class="topbar" id="topbar">
  <div class="topbar__in wrap">
    <a class="brand" href="#summary" aria-label="이동훈 · 개인 계좌 운용 기록 — 요약">
      <span class="brand__mark" aria-hidden="true">DL</span>
      <span class="brand__txt"><b>이동훈</b><span>PERSONAL EQUITY RECORD</span></span>
    </a>
    <nav class="tabs" aria-label="주요 문서">{tabs}</nav>
    <a class="pdf-link" href="{LIVE_BASE}factsheet.pdf" target="_blank" rel="noopener">팩트시트 <span aria-hidden="true">↗</span></a>
  </div>
</header>"""


def footer(d: dict) -> str:
    disc = fx(d["disclosures"]["disclaimer_footer"])
    return f"""<footer class="footer">
  <div class="wrap">
    <div class="footer__grid">
      <div class="footer__brand">이동훈 · 개인 계좌 운용 기록<span>DONGHOON LEE — PERSONAL EQUITY RECORD</span></div>
      <div class="footer__links">
        <a href="{LIVE_BASE}factsheet.pdf" target="_blank" rel="noopener">A4 팩트시트 ↗</a>
        <a href="#verify@ots">OTS 검증 절차</a>
        <a href="#verify@method">산출 방법론</a>
        <a href="#about@preinception">출범 전 기록</a>
        <a href="#about">운용자 · 제약</a>
      </div>
    </div>
    <p class="footer__disc">{disc}</p>
  </div>
</footer>"""


def sec_head(num_: str, title: str, meta: str = "") -> str:
    m = f'<div class="meta">{meta}</div>' if meta else ""
    return f'<div class="sec-head"><div class="sec-head__l"><span class="num">{num_}</span><h2>{title}</h2></div>{m}</div>'


def page_head(eyebrow: str, title: str, sub: str, meta_items: list[tuple[str, str]], extra_html: str = "") -> str:
    meta = "".join(f'<span>{esc(k)} <b>{v}</b></span>' for k, v in meta_items)
    return f"""<div class="page-head"><div class="wrap">
  <span class="eyebrow">{eyebrow}</span>
  <h1>{title}</h1>
  <div class="sub">{sub}</div>
  <div class="meta-row">{meta}</div>
  {extra_html}
</div></div>"""


def gauge(value: float, title: str, sub: str, tone: str = "em") -> str:
    p = max(0.0, min(100.0, value))
    r = 31.0
    c = 2 * math.pi * r
    off = c * (1 - p / 100)
    return f"""<div class="gauge">
  <svg viewBox="0 0 84 84" aria-hidden="true">
    <circle class="ring-bg" cx="42" cy="42" r="{r}" fill="none" stroke-width="5"/>
    <circle class="ring-fg {tone}" cx="42" cy="42" r="{r}" fill="none" stroke-width="5"
      stroke-dasharray="{c:.2f}" stroke-dashoffset="{off:.2f}" transform="rotate(-90 42 42)"/>
    <text class="ring-val" x="42" y="46.5" text-anchor="middle">{value:.2f}%</text>
  </svg>
  <b>{title}</b><span>{sub}</span>
</div>"""


# --------------------------------------------------------------------------- #
# 01 SUMMARY
# --------------------------------------------------------------------------- #
def render_summary(d: dict, prices: dict[str, list[float]]) -> str:
    t = d["totals"]
    perf = d["performance"]
    series = perf["series"]
    last = series[-1]
    latest_twr = last["twr_cum_pct"]
    nav_idx = d["nav_index"]
    bench_cum = last.get("bench_cum_pct")
    bench_idx = last.get("bench_index")
    bench_diff = latest_twr - bench_cum if bench_cum is not None else None
    ch = d.get("change") or {}
    day = d.get("day") or {}
    seal = d["seal"]
    rev = seal.get("revision") or {}
    peak_idx = max(p["nav_index"] for p in series)
    dd_last = perf["drawdown"][-1]["dd_pct"] if perf["drawdown"] else None
    memory = next(b for b in d["buckets"] if b["key"] == "memory_semis")
    semis = next(b for b in d["buckets"] if b["key"] == "semi_equipment_parts")
    us = next(b for b in d["buckets"] if b["key"] == "us_platform")
    cash_b = d["cash_bucket"]
    con = d["concentration"]
    turnover = (sum(abs(x["net_krw"]) for x in d["transactions"]) / t["nav_krw"] * 100) if t["nav_krw"] else 0.0

    nav_day = ch.get("nav_krw")
    nav_day_pct = ch.get("nav_pct")
    if nav_day is not None:
        arrow = "▲" if nav_day > 0 else ("▼" if nav_day < 0 else "·")
        day_line = (f'<span class="{cls(nav_day)}"><span class="arrow">{arrow}</span> '
                    f'<b>{signed_won(nav_day)}원</b> · {pct(nav_day_pct)}</span>'
                    f'<span>전일 대비 · 보유 종목 {signed_won(day.get("pnl_krw"))}원 ({pct(day.get("pct"))}) · 환율효과 제외</span>')
    else:
        day_line = ""

    _st = seal.get("ots_status") or "pending"
    if _st == "bitcoin" and seal.get("bitcoin_block"):
        _st_pill = f"OTS 블록 #{seal.get('bitcoin_block'):,}"
    elif _st == "pending":
        _st_pill = "OTS 접수"
    else:
        _st_pill = "OTS 미제출"
    chips = [
        f'<span class="pill pill--ok"><i class="dot-live"></i> Tamper-evident · {_st_pill}</span>',
        '<span class="pill">무레버리지 · 현물 100%</span>',
    ]

    hero = f"""<section class="hero">
  <div class="hero__bg" aria-hidden="true"></div>
  <div class="hero__grid-bg" aria-hidden="true"></div>
  {hero_trajectory(d)}
  <div class="hero__inner wrap">
    <div class="hero__head">
      <div>
        <span class="eyebrow">Tamper-evident Record</span>
        <h1 class="hero__title">이동훈 · 개인 계좌 운용 기록 <span>DONGHOON LEE — PERSONAL EQUITY RECORD</span></h1>
      </div>
      <div class="hero__stamp"><i class="dot-live"></i> 기준일 {ddot(d["as_of"])} · KRW · 순보수·세전</div>
    </div>
    <div class="hero__grid">
      <div class="hero__main">
        <div class="hero__k">총 운용자산 · NAV <b>KRW</b></div>
        <div class="hero__value"><span class="nav-num">{num(t["nav_krw"])}</span><span class="u">원</span></div>
        <div class="hero__day">{day_line}</div>
        <div class="hero__split" aria-hidden="true">
          <i class="eq" style="width:{t['equity_weight_pct']:.2f}%"></i>
          <i class="cash" style="width:{t['cash_weight_pct']:.2f}%"></i>
        </div>
        <div class="hero__foot">
          <span>주식 <b>{num(t["equity_krw"])}원</b> ({pct(t["equity_weight_pct"], 2, False)})</span>
          <span>현금 <b>{num(t["cash_krw"])}원</b> ({pct(t["cash_weight_pct"], 2, False)})</span>
          <span>가격 {ddot(d["price_date"])} 종가</span>
        </div>
        <div class="hero__chips">{''.join(chips)}</div>
      </div>
      <div class="hero__stats">
        <div class="hero__stat">
          <div class="k">누적 TWR</div>
          <div class="v {cls(latest_twr)}">{pct(latest_twr)}</div>
          <div class="s">일별 TWR · 일 {pct(d["twr_daily_pct"])} · 표본 {perf["sample"]["days"]}일</div>
        </div>
        <div class="hero__stat">
          <div class="k">NAV 지수</div>
          <div class="v">{num(nav_idx, 2)}</div>
          <div class="s">기산 <b>{ddot(d["inception"]["date"])}</b> = 1,000.00</div>
        </div>
        <div class="hero__stat">
          <div class="k">벤치마크 대비 · BM_A</div>
          <div class="v {cls(bench_diff)}">{pct(bench_diff)}<span class="u">p</span></div>
          <div class="s">포트 {pct(latest_twr)} · BM {pct(bench_cum)} · KOSPI200 50% + Nasdaq100 50%</div>
        </div>
        <div class="hero__stat">
          <div class="k">보유분 미실현 평가손익</div>
          <div class="v {cls(t["pnl_krw"])}">{signed_won(t["pnl_krw"])}<span class="u">원</span></div>
          <div class="s"><b>{pct(t["return_pct"])}</b> · 매입원가 {num(t["cost_krw"])}원 · 평가 {num(t["equity_krw"])}원</div>
        </div>
      </div>
    </div>
  </div>
</section>"""

    # --- chart section ---
    chart_sec = f"""<section class="sec"><div class="wrap">
  {sec_head("01", "누적 수익률 · 지수 비교", 'NAV 지수 · 기산 ' + ddot(d["inception"]["date"]) + " = 1,000.00 · 일별 TWR")}
  <div class="card chart-card chart-block">
    <div class="chart-top">
      <div><h3>포트폴리오 vs BM_A</h3><div class="sub">판정은 BM_A 하나로 · 칩으로 켜는 비교 지수는 해석용</div></div>
      <div class="chips">{series_chips(d)}</div>
    </div>
    <div class="chart-layout">
      <div class="chart-col">{chart_cumulative(d, "summary")}</div>
      <aside class="chart-side">
        <div class="ps"><span>포트폴리오</span><b>{num(nav_idx, 2)}</b><em class="{cls(latest_twr)}">{pct(latest_twr)}</em></div>
        <div class="ps"><span>BM_A</span><b>{num(bench_idx, 2)}</b><em class="{cls(bench_cum)}">{pct(bench_cum)}</em></div>
        <div class="ps"><span>초과</span><b class="{cls(bench_diff)}">{pct(bench_diff)}p</b><em>포트 − 벤치마크</em></div>
        <div class="ps"><span>고점 대비</span><b class="{cls(dd_last)}">{pct(dd_last)}</b><em>{num(peak_idx, 2)} → {num(nav_idx, 2)}</em></div>
        <a class="aside-link" href="#performance">성과·리스크 상세 <span class="arr">→</span></a>
      </aside>
    </div>
    <div class="chart-legend">
      <span><i class="lg lg-port"></i>포트폴리오 (일별 TWR)</span>
      <span><i class="lg lg-bm"></i>BM_A · KOSPI200 50% + Nasdaq100 50%</span>
      <span>판정은 BM_A 하나로 · 지수선은 해석용</span>
    </div>
    <div class="tiny" style="margin-top:6px">금색 점선이 판정 기준(BM_A)입니다. 칩으로 켜는 비교 지수는 해석용이며, 기산 종가를 1,000으로 맞춘 값입니다.</div>
  </div>
</div></section>"""

    # --- allocation ---
    def bucket_row(key, dot_cls, label, desc, weight, contrib):
        c = pct_span(contrib) + "p" if contrib is not None and dot_cls != "cash" else '<span class="muted">—</span>'
        return f"""<div class="bucket">
  <span class="bdot {dot_cls}"></span>
  <div><div class="bucket__name"><b>{esc(label)}</b><span>{esc(desc)}</span></div>
    <div class="bucket__track"><i class="{dot_cls}" style="width:{max(0, min(100, weight)):.2f}%"></i></div></div>
  <span class="bucket__pct">{pct(weight, 2, False)}</span>
  <span class="bucket__con">{c}</span>
</div>"""

    bucket_html = (bucket_row("memory_semis", "mem", memory["label"], memory["desc"], memory["weight_nav_pct"], memory["contribution_pct"])
                   + bucket_row("semi_equipment_parts", "eq", semis["label"], semis["desc"], semis["weight_nav_pct"], semis["contribution_pct"])
                   + bucket_row("us_platform", "plat", us["label"], us["desc"], us["weight_nav_pct"], us["contribution_pct"])
                   + bucket_row("cash", "cash", cash_b["label"], cash_b["desc"], cash_b["weight_nav_pct"], None))
    acct_pct = " · ".join(f'{esc(a["label"])} {pct(a["weight_pct"], 2, False)}' for a in d["accounts"] if a["weight_pct"] > 0)
    alloc_sec = f"""<section class="sec"><div class="wrap">
  {sec_head("02", "자산배분", "버킷 · NAV 대비 · 기여도 = 매입원가 대비")}
  <div class="alloc-layout">
    <div class="card">
      <div class="alloc-stack" aria-hidden="true">
        <i class="seg-mem" style="width:{memory['weight_nav_pct']:.2f}%"></i>
        <i class="seg-eq" style="width:{semis['weight_nav_pct']:.2f}%"></i>
        <i class="seg-cash" style="width:{cash_b['weight_nav_pct']:.2f}%"></i>
      </div>
      <div class="buckets">{bucket_html}</div>
      <div class="tiny" style="margin-top:10px">비중은 NAV(현금 포함) 대비입니다. 기여도는 각 버킷의 평가손익 ÷ 보유주식 매입원가이며, 합계가 보유분 수익률 {pct(t['return_pct'])}%와 같습니다.</div>
    </div>
    <div class="card">
      <div class="factlist">
        <div class="fact"><span>통화</span><b>KRW 100.00% · USD 0.00%<em>USD 0원 · 해외 보유 없음</em></b></div>
        <div class="fact"><span>계좌</span><b>{acct_pct}<em>계좌번호는 끝자리만 표시</em></b></div>
        <div class="fact"><span>반도체 밸류체인</span><b>{pct(con['semis_chain_nav_pct'], 2, False)}<em>메모리 {pct(memory['weight_nav_pct'], 2, False)} + 장비·부품 {pct(semis['weight_nav_pct'], 2, False)}</em></b></div>
        <div class="fact"><span>현금 · 레버리지</span><b>{num(t['cash_krw'])}원 · 무레버리지 현물<em>현금 비중 {pct(t['cash_weight_pct'], 2, False)} · 목표 없음</em></b></div>
        <div class="fact"><span>환율</span><b>{num(d['fx']['rate'], 2)}원<em>{ddot(d['fx']['date'])} 기준 · USDKRW</em></b></div>
      </div>
      <div style="margin-top:12px"><a class="aside-link" href="#holdings@attr">기여도 상세 <span class="arr">→</span></a></div>
    </div>
  </div>
</div></section>"""

    # --- holdings mini cards ---
    cards = []
    for sec in d["securities"]:
        tk = sec["ticker"]
        hist = prices.get(tk, [])
        cards.append(f"""<a class="scard" href="#holdings@sec-{tk}">
  <div class="scard__top">
    <div><div class="scard__name">{esc(sec['name'])}</div><div class="scard__tick">{esc(tk)} · {esc(sec['market'])} · {esc(sec['bucket_label'])}</div></div>
    <span class="scard__w">{pct(sec['weight_nav_pct'], 2, False)}</span>
  </div>
  <div class="scard__spark">{spark_svg(hist, cls(sec['return_pct']))}</div>
  <div class="scard__row">
    <span class="scard__ret {cls(sec['return_pct'])}">{pct(sec['return_pct'])}</span>
    <span class="scard__con">기여도 <b class="{cls(sec['contribution_pct'])}">{pct(sec['contribution_pct'])}p</b></span>
  </div>
  {mini_bar(sec['weight_nav_pct'])}
  <div class="scard__foot"><span>당일 {pct(sec['day_change_pct'])}</span><span>{esc(sec['qty'])}주 · 평단 {num(sec['avg_price_krw'])}</span></div>
</a>""")
    hold_sec = f"""<section class="sec"><div class="wrap">
  {sec_head("03", "보유 종목", f'비중과 기여도 · 4종목 · 6포지션 · <a class="aside-link" href="#holdings">전체 종목 <span class="arr">→</span></a>')}
  <div class="sec-cards">{''.join(cards)}</div>
  <div class="tiny" style="margin-top:10px">비중 = NAV 대비 · 기여도 = 매입원가 대비 · 합계 {pct_span(t['contribution_pct'] if 'contribution_pct' in t else t['return_pct'])}p. 카드를 누르면 종목 상세로 이동합니다.</div>
</div></section>"""

    # --- risk / concentration ---
    gauges = (gauge(con["semis_chain_nav_pct"], "반도체 밸류체인", f"메모리 {memory['weight_nav_pct']:.2f} + 장비·부품 {semis['weight_nav_pct']:.2f}", "em")
              + gauge(con["top3_nav_pct"], "Top 3", "SK하이닉스 · 동운아나텍 · 서진시스템", "em")
              + gauge(con["top1_nav_pct"], "Top 1", "SK하이닉스 (종합 + ISA 합산)", "em")
              + gauge(con["cash_weight_pct"], "현금", "목표 없음 · 무레버리지", ""))
    risk_map = {r["key"]: r for r in perf["risk"]}
    risk_sec = f"""<section class="sec"><div class="wrap">
  {sec_head("04", "집중도 · 리스크", "상한 없음 · 매일 숫자로만 공시")}
  <div class="card">
    <div class="gauges">{gauges}</div>
    <div class="kpis" style="margin-top:12px">
      <div class="kpi"><div class="kpi__k"><span>최대 낙폭 (MDD)</span><span>일별 NAV</span></div><div class="kpi__v {cls(risk_map['mdd']['value'])}">{pct(risk_map['mdd']['value'])}</div><div class="kpi__s">고점 1,016.46 → {num(nav_idx, 2)}</div></div>
      <div class="kpi"><div class="kpi__k"><span>변동성 (일간)</span><span>연율화 안 함</span></div><div class="kpi__v">{num(risk_map['vol']['value'], 2)}<span class="u">%</span></div><div class="kpi__s">일수익률 표준편차 · 연율화 참고 {num(risk_map['vol_ann']['value'], 2)}%</div></div>
      <div class="kpi"><div class="kpi__k"><span>베타</span><span>표본 {perf['sample']['days']} / 20</span></div><div class="kpi__v muted">계산 전</div><div class="kpi__s">집계 중 {perf['sample']['days']} / 20 거래일 · {esc(risk_map['beta']['note'])}</div></div>
      <div class="kpi"><div class="kpi__k"><span>회전율</span><span>개시 이후</span></div><div class="kpi__v">{num(turnover, 2)}<span class="u">%</span></div><div class="kpi__s">체결 {len(d['transactions'])}건 · Σ|금액| ÷ NAV</div></div>
    </div>
    <div style="margin-top:12px"><a class="aside-link" href="#performance">리스크 지표 정의 <span class="arr">→</span></a></div>
  </div>
</div></section>"""

    # --- recent trades ---
    recent = list(reversed(d["transactions"][-3:]))
    rows = []
    for tx in recent:
        side = "매수" if tx["side"] == "buy" else "매도"
        side_cls = "ok" if tx["side"] == "buy" else "bad"
        if tx["currency"] == "USD":
            px = f"${tx['price_local']:.2f}"
        else:
            px = f"{num(tx['price_local'])}원"
        rows.append(f"""<div class="bucket" style="grid-template-columns:76px minmax(0,1fr) auto">
  <span class="tiny mono nowrap">{ddot(tx['trade_date'])}</span>
  <div><div class="bucket__name"><b>{esc(tx['name'])}</b><span class="badge {side_cls}">{side}</span></div>
    <div class="tiny" style="margin-top:2px">{esc(tx['ticker'])} · {num(tx['qty'])}주 · {px} · 증빙 {esc(tx.get('evidence') or '—')}</div></div>
  <span class="bucket__pct">{num(tx['net_krw'])}원</span>
</div>""")
    trades_sec = f"""<section class="sec"><div class="wrap">
  {sec_head("05", "최근 체결", f'개시 이후 {len(d["transactions"])}건 · 원장 append-only')}
  <div class="card">
    <div class="buckets">{''.join(rows)}</div>
    <div style="margin-top:10px" class="tiny">최근 3건만 표시합니다. 전체 체결·메모·타임라인은 <a class="aside-link" href="#journal">매매일지 · 원장 <span class="arr">→</span></a></div>
  </div>
</div></section>"""

    # --- integrity ---
    pre = d.get("preinception") or {}
    life = pre.get("broker_lifetime") or {}
    snap_hash = seal.get("snapshot_hash") or ""
    if _st == "bitcoin" and seal.get("bitcoin_block"):
        _ots_badge = f'<span class="badge ok"><i class="dot"></i>비트코인 블록 #{seal.get("bitcoin_block"):,}</span>'
        _ots_line = (f"캘린더 3곳 동시 제출 · 비트코인 블록 #{seal.get('bitcoin_block'):,} 승격 · "
                     f"제출 {kst_short(seal.get('submitted_at'))} KST")
    elif _st == "pending":
        _ots_badge = '<span class="badge warn"><i class="dot"></i>OTS 접수</span>'
        _ots_line = (f"캘린더 3곳 동시 제출 · 비트코인 블록 대기 · "
                     f"제출 {kst_short(seal.get('submitted_at'))} KST")
    else:
        _ots_badge = '<span class="badge">OTS 미제출</span>'
        _ots_line = f"제출 {kst_short(seal.get('submitted_at'))} KST"
    ots = f"""<div class="card">
  <div class="panel-head"><h3>이번 봉인 · OpenTimestamps</h3>{_ots_badge}</div>
  <div class="tiny" style="margin-bottom:10px">{_ots_line}</div>
  <div class="hash-box">
    <div class="hk"><span>SNAPSHOT SHA-256 · {esc(seal.get('snapshot_path') or '—')}</span>
      <button class="copy-btn" type="button" data-copy="{esc(snap_hash)}">복사</button></div>
    <div class="hv">{esc(snap_hash)}</div>
  </div>
  <div class="tiny" style="margin-top:10px">봉인 대상은 원장과 일별 스냅샷뿐입니다. 원장 변경 서술은 <a class="aside-link" href="#journal">일지</a>에 있습니다. <a class="aside-link" href="#verify@ots">verify.py 재현 <span class="arr">→</span></a></div>
</div>"""
    pre_card = f"""<div class="card">
  <div class="panel-head"><h3>출범 전 계좌 통산 · 기산 이전</h3><span class="badge">기산 {ddot(d['inception']['date'])}</span></div>
  <div class="hero__stat" style="border-top:0;padding-top:2px">
    <div class="k">계좌 통산 손익 (출범 전 포함)</div>
    <div class="v {cls(life.get('amount_krw'))}">{signed_won(life.get('amount_krw'))}<span class="u">원</span></div>
    <div class="s">{pct(life.get('return_pct'))} · 증권사 ‘내 투자수익’ 화면 · 시간평잔 기준 · 기산 이후 성과와 별개 기록</div>
  </div>
  <div style="margin-top:8px"><a class="aside-link" href="#about@preinception">출범 전 기록 상세 <span class="arr">→</span></a></div>
</div>"""
    integ_sec = f"""<section class="sec"><div class="wrap">
  {sec_head("06", "검증 · 출범 전", "Tamper-evident · OTS · 기산 이전 기록")}
  <div class="grid2">{ots}{pre_card}</div>
</div></section>"""

    return hero + chart_sec + alloc_sec + hold_sec + risk_sec + trades_sec + integ_sec


# --------------------------------------------------------------------------- #
# 02 HOLDINGS
# --------------------------------------------------------------------------- #
def render_holdings(d: dict, prices: dict[str, list[float]]) -> str:
    t = d["totals"]
    con = d["concentration"]
    secs = d["securities"]
    acct_by_id = {a["id"]: a for a in d["accounts"]}
    acct_meta = {a["id"]: a for a in (d.get("accounts_meta") or [])}
    names = {a["id"]: a["label"] for a in d["accounts"]}

    head = page_head(
        "Portfolio · 보유 현황",
        "보유 종목",
        f"통합 종목 {len(secs)}개 · 포지션 {len(d['positions'])}개 · 현금 포함 NAV {num(t['nav_krw'])}원",
        [("기준일", ddot(d["as_of"])), ("가격", f"{ddot(d['price_date'])} 종가"),
         ("환율", f"{num(d['fx']['rate'], 2)}원"), ("통화", "KRW"), ("비중 기준", "NAV 대비")],
    )

    memory = next(b for b in d["buckets"] if b["key"] == "memory_semis")
    semis = next(b for b in d["buckets"] if b["key"] == "semi_equipment_parts")
    us = next(b for b in d["buckets"] if b["key"] == "us_platform")
    cash_b = d["cash_bucket"]
    comp_card = f"""<div class="card">
  <div class="panel-head"><h3>구성 비중</h3><span class="aside">평가액 ÷ NAV</span></div>
  <div class="alloc-stack" aria-hidden="true">
    <i class="seg-mem" style="width:{memory['weight_nav_pct']:.2f}%"></i>
    <i class="seg-eq" style="width:{semis['weight_nav_pct']:.2f}%"></i>
    <i class="seg-cash" style="width:{cash_b['weight_nav_pct']:.2f}%"></i>
  </div>
  <div class="buckets">
    <div class="bucket" style="grid-template-columns:9px 1fr 70px"><span class="bdot mem"></span><div class="bucket__name"><b>메모리</b></div><span class="bucket__pct">{pct(memory['weight_nav_pct'], 2, False)}</span></div>
    <div class="bucket" style="grid-template-columns:9px 1fr 70px"><span class="bdot eq"></span><div class="bucket__name"><b>반도체 장비·부품</b></div><span class="bucket__pct">{pct(semis['weight_nav_pct'], 2, False)}</span></div>
    <div class="bucket" style="grid-template-columns:9px 1fr 70px"><span class="bdot plat"></span><div class="bucket__name"><b>미국 플랫폼</b></div><span class="bucket__pct">{pct(us['weight_nav_pct'], 2, False)}</span></div>
    <div class="bucket" style="grid-template-columns:9px 1fr 70px"><span class="bdot cash"></span><div class="bucket__name"><b>현금성 자산</b></div><span class="bucket__pct">{pct(cash_b['weight_nav_pct'], 2, False)}</span></div>
  </div>
</div>"""
    conc_card = f"""<div class="card">
  <div class="panel-head"><h3>집중도 모니터링</h3><span class="aside">상한 없음 · 매일 공시</span></div>
  <div class="factlist">
    <div class="fact"><span>Top 1</span><b>{pct(con['top1_nav_pct'], 2, False)}<em>SK하이닉스 · 상한 없음</em></b></div>
    <div class="fact"><span>Top 3 합계</span><b>{pct(con['top3_nav_pct'], 2, False)}<em>모니터링 지표 · 상한 없음</em></b></div>
    <div class="fact"><span>반도체·AI 하드웨어</span><b>{pct(con['semis_chain_nav_pct'], 2, False)}<em>메모리 + 장비·부품 · 상한 없음</em></b></div>
    <div class="fact"><span>현금성 자산</span><b>{pct(con['cash_weight_pct'], 2, False)}<em>목표·범위 없음</em></b></div>
  </div>
  <div class="tiny" style="margin-top:10px">주식만 기준으로 하면 Top3 {pct(con['top3_equity_pct'], 2, False)}, 반도체 {pct(con['semis_chain_equity_pct'], 2, False)}입니다.</div>
</div>"""

    # holdings table
    rows = []
    for s in secs:
        sc_href = f'#holdings@sec-{s["ticker"]}'
        accs = " · ".join(names.get(a, a) for a in s["accounts"])
        h_sm = " h-sm" if len(secs) > 0 else ""
        # 정렬 키는 화면 표시 정밀도(소수 2자리)로 둔다 — 긴 부동소수 문자열이 우연히 전화번호 패턴을 만드는 것을 막는다
        rows.append(f"""<tr class="hrow" data-weight="{s['weight_nav_pct']:.2f}" data-contribution="{s['contribution_pct']:.2f}" data-return="{s['return_pct']:.2f}">
  <td><a class="name" href="{sc_href}">{esc(s['name'])}</a> <span class="tiny mono">{esc(s['ticker'])} · {esc(s['market'])}</span></td>
  <td class="num">{pct(s['weight_nav_pct'], 2, False)}</td>
  <td class="num">{num(s['qty'])}</td>
  <td class="num">{num(s['avg_price_local'])}</td>
  <td class="num">{num(s['price_local'])}</td>
  <td class="num">{pct_span(s['day_change_pct'])}</td>
  <td class="num">{pct_span(s['return_pct'])}</td>
  <td class="num">{pct_span(s['contribution_pct'])}p</td>
  <td class="small">{esc(accs)}</td>
</tr>""")
    rows.append(f"""<tr class="row-cash">
  <td><span class="name">현금성 자산</span> <span class="tiny">종합·ISA 예수금</span></td>
  <td class="num">{pct(cash_b['weight_nav_pct'], 2, False)}</td>
  <td class="num">—</td><td class="num">—</td><td class="num">—</td><td class="num">—</td><td class="num">—</td>
  <td class="num">0.00%p</td><td class="small">CMA · 종합 · ISA</td>
</tr>""")
    table_card = f"""<div class="card">
  <div class="panel-head" style="margin-bottom:10px">
    <h3>종목 표</h3>
    <div class="chips" role="group" aria-label="정렬 기준">
      <button class="chip" type="button" data-sort-btn="weight" aria-pressed="true">비중 높은 순</button>
      <button class="chip" type="button" data-sort-btn="contribution" aria-pressed="false">기여도</button>
      <button class="chip" type="button" data-sort-btn="return" aria-pressed="false">수익률</button>
    </div>
  </div>
  <div class="tbl-wrap hint">
    <table class="tbl stick" data-sortable>
      <caption>수익률은 평단 대비입니다(기산 전 보유분). 평단·현재가는 국내 원 / 해외 USD. 당일 = 전일 종가({ddot(d['day']['prev_price_date'])}) 대비 {ddot(d['price_date'])} 종가 등락률(환율효과 제외). 계좌 태그는 같은 종목이 있는 계좌를 모두 표시합니다.</caption>
      <thead><tr><th>종목</th><th class="num">비중</th><th class="num">수량</th><th class="num">평단</th><th class="num">현재가</th><th class="num">당일</th><th class="num">수익률</th><th class="num">기여도</th><th>계좌</th></tr></thead>
      <tbody>{''.join(rows)}</tbody>
    </table>
  </div>
  <ul class="notes">
    <li><span class="n">1</span><span>비중은 NAV(현금 포함) 대비입니다. 주식만 기준으로 하면 Top3 {pct(con['top3_equity_pct'], 2, False)}, 반도체 {pct(con['semis_chain_equity_pct'], 2, False)}입니다.</span></li>
    <li><span class="n">2</span><span>통합 종목은 계좌가 달라도 한 행입니다. 계좌별 분해는 아래 종목 상세에 있습니다.</span></li>
  </ul>
</div>"""

    # security detail folds
    folds = []
    for s in secs:
        tk = s["ticker"]
        th = (d.get("theses") or {}).get(tk) or {}
        lots = [p for p in d["positions"] if p["ticker"] == tk]
        # lots table
        lot_rows = []
        for p in lots:
            acct = acct_meta.get(p["account"], {}).get("display_no") or names.get(p["account"], p["account"])
            lot_rows.append(f"""<tr><td>{esc(names.get(p['account'], p['account']))} <span class="tiny muted">{esc(acct)}</span></td>
  <td class="num">{num(p['qty'])}</td><td class="num">{num(p['avg_price_local'])}</td><td class="num">{num(p['price_local'])}</td>
  <td class="num">{num(p['cost_krw'])}</td><td class="num">{num(p['value_krw'])}</td>
  <td class="num">{pct_span(p['return_pct'])}</td><td class="num">{pct(p['weight_nav_pct'], 2, False)}</td>
  <td class="small muted">{esc(p.get('evidence_ref') or '—')}</td></tr>""")
        lot_rows.append(f"""<tr><td class="name">통합</td><td class="num">{num(s['qty'])}</td><td class="num">{num(s['avg_price_local'])}</td>
  <td class="num">{num(s['price_local'])}</td><td class="num">{num(s['cost_krw'])}</td><td class="num">{num(s['value_krw'])}</td>
  <td class="num">{pct_span(s['return_pct'])}</td><td class="num">{pct(s['weight_nav_pct'], 2, False)}</td><td></td></tr>""")
        # thesis badges
        badges = []
        if any(p.get("opened_before_inception") for p in lots):
            badges.append('<span class="badge">기산 전 보유</span>')
        if any(not p.get("opened_before_inception") for p in lots):
            badges.append('<span class="badge">개시 이후 체결</span>')
        if th.get("status") in ("authored_after_execution", "recorded_within_24h"):
            badges.append('<span class="badge">체결 후 작성 · 24시간 내</span>')
        elif th.get("status") == "recorded_late":
            badges.append('<span class="badge bad">체결 후 작성 · 24시간 초과 (IPS-5 위반)</span>')
        if not th.get("authored_at"):
            badges.append('<span class="badge warn">thesis 미작성</span>')
        axes = [("사업", th.get("thesis", {}).get("axis_business")),
                ("밸류에이션", th.get("thesis", {}).get("axis_valuation")),
                ("촉매", th.get("thesis", {}).get("axis_catalyst"))]
        axis_rows = "".join(
            f'<tr><td class="name" style="width:86px">{k}</td><td class="muted">{fx(v) if v else "작성 대기"}</td></tr>'
            for k, v in axes)
        one_line = th.get("thesis", {}).get("one_line")
        val = th.get("valuation") or {}
        band = val.get("fair_value_band_krw") or []
        if len(band) == 2:
            band_row = (f"<tr><td>{fx(val.get('basis_period') or '—')}</td><td class='muted small'>{fx(val.get('assumptions') or '—')}</td>"
                        f"<td class='num'>{num(band[0])} ~ {num(band[1])}</td><td class='num'>{pct(val.get('upside_pct')) if val.get('upside_pct') is not None else '—'}</td></tr>")
            band_note = (f'<div class="tiny" style="margin-top:6px">{fx(val.get("fair_value_band_note") or "")}</div>'
                         if val.get("fair_value_band_note") else "")
        else:
            band_row = '<tr><td>미설정</td><td class="muted">—</td><td class="num">—</td><td class="num">—</td></tr>'
            band_note = ""
        cats = th.get("catalysts") or []
        if cats:
            cat_rows = "".join(
                f'<tr><td>{fx(c.get("event") or "—")}</td><td><span class="badge">예정</span></td>'
                f'<td class="nowrap">{ddot(c.get("date") or "—")}</td><td class="muted small">{fx(c.get("note") or "—")}</td></tr>'
                for c in cats)
            cat_caption = "등록된 촉매 — 상태 라벨만, 확률 % 없음"
        else:
            cat_rows = '<tr><td class="muted">등록된 촉매 없음</td><td><span class="badge">미등록</span></td><td>—</td><td>—</td></tr>'
            cat_caption = "상태 라벨만 · 확률 % 없음"
        ks = th.get("kill_switch") or []
        ks_items = [(k if isinstance(k, str) else str(k.get("condition") or "")) for k in ks]
        if ks_items:
            ks_rows = "".join(f'<tr><td>{fx(x)}</td><td><span class="badge">미발동</span></td></tr>' for x in ks_items if x)
        else:
            ks_rows = '<tr><td class="muted">미설정</td><td><span class="badge">미설정</span></td></tr>'
        # trade history
        tr_rows = []
        pre_lots = [p for p in lots if p.get("opened_before_inception")]
        if pre_lots:
            pre_ev = " · ".join(dict.fromkeys(
                x.strip() for l in pre_lots for x in str(l.get("evidence_ref") or "").replace("증빙", "").split("·")))
            tr_rows.append(f'<tr><td class="muted">—</td><td>기산 전 보유</td><td class="num">{sum(l["qty"] for l in pre_lots)}</td>'
                           f'<td class="num">—</td><td class="muted small">체결일 미기록</td><td class="muted small">증빙 {esc(pre_ev)}</td></tr>')
        for tx in [x for x in d["transactions"] if x.get("ticker") == tk]:
            side_txt = {"buy": "매수", "sell": "매도"}.get(tx.get("side"), esc(tx.get("side") or "—"))
            px = num(tx.get("price_local"), 2) if tx.get("currency") == "KRW" else f"${tx.get('price_local', 0):,.4f}"
            tr_rows.append(f'<tr><td>{ddot(tx.get("trade_date"))}</td><td>{side_txt}</td><td class="num">{tx.get("qty")}</td>'
                           f'<td class="num">{px}</td><td class="muted small">{esc(tx.get("evidence") or "—")}</td>'
                           f'<td class="muted small">기록 {ddot((tx.get("recorded_at") or "")[:10] or "—")}</td></tr>')
        if not tr_rows:
            tr_rows.append('<tr><td colspan="6" class="muted">체결 기록 없음</td></tr>')
        th_block = ""
        if th:
            th_block = f"""
<div class="callout {'warn' if th.get('status') == 'recorded_late' else ''}">
  <b>{fx(th.get('status_note', '작성 대기'))}</b>
  <div class="small" style="margin-top:6px">{fx(th.get('policy', ''))}</div>
</div>
{f'<div class="tiny" style="margin-top:8px">{fx(one_line)}</div>' if one_line else ''}
<div class="tbl-wrap" style="margin-top:10px"><table class="tbl">
  <thead><tr><th>축</th><th>내용</th></tr></thead><tbody>{axis_rows}</tbody></table></div>
"""
        folds.append(f"""<details class="fold" id="sec-{tk}">
  <summary>
    <div class="fold-head">
      <div>
        <div class="t">{esc(s['name'])} <span>{esc(tk)} · {esc(s['market'])} · {esc(s['bucket_label'])}</span></div>
        <div class="sub">{esc(' · '.join(names.get(a, a) for a in s['accounts']))} · {num(s['qty'])}주 · 평단 {num(s['avg_price_local'])} → {num(s['price_local'])}원</div>
        <div style="margin-top:8px;display:flex;flex-wrap:wrap;gap:5px">{''.join(badges)}</div>
      </div>
      <span class="fold__chev">상세</span>
    </div>
    <div class="fold-kpis">
      <div class="fk"><div class="k">비중 (NAV)</div><div class="v">{pct(s['weight_nav_pct'], 2, False)}</div><div class="n">주식 기준 {pct(s['weight_equity_pct'], 2, False)}</div></div>
      <div class="fk"><div class="k">수익률 (평단)</div><div class="v {cls(s['return_pct'])}">{pct(s['return_pct'])}</div><div class="n">{signed_won(s['pnl_krw'])}원</div></div>
      <div class="fk"><div class="k">기여도</div><div class="v {cls(s['contribution_pct'])}">{pct(s['contribution_pct'])}p</div><div class="n">보유주식 매입원가 대비</div></div>
      <div class="fk"><div class="k">당일 변동</div><div class="v {cls(s.get('day_change_pct'))}">{pct(s.get('day_change_pct'))}</div><div class="n">{signed_won(s.get('day_pnl_krw'))}원 · {ddot(s.get('prev_close_date'))} → {ddot(s.get('price_date'))}</div></div>
    </div>
  </summary>
  <div class="fold__body">
    <div class="fold-sec">
      <h4>보유 내역 <span>lot 단위 · 원장</span></h4>
      <div class="tbl-wrap"><table class="tbl stick">
        <caption>매입금액이 권위 값이고 평단은 파생 표시값입니다(원 단위 반올림, 해외는 USD).</caption>
        <thead><tr><th>계좌</th><th class="num">수량</th><th class="num">평단</th><th class="num">현재가</th><th class="num">매입금액</th><th class="num">평가액</th><th class="num">수익률</th><th class="num">비중</th><th>증빙</th></tr></thead>
        <tbody>{''.join(lot_rows)}</tbody>
      </table></div>
    </div>
    <div class="fold-sec">
      <h4>투자 논리 <span>thesis 3축 · 체결 후 24시간 내 기록</span></h4>
      {th_block}
      <div class="fold-2col" style="margin-top:12px">
        <div>
          <div class="tiny" style="margin-bottom:5px;color:var(--ink-2);font-weight:600">내재가치 추정 밴드 <span class="muted" style="font-weight:400">목표가 아님 · 가정 공개</span></div>
          <div class="tbl-wrap"><table class="tbl">
            <thead><tr><th>기준 기간</th><th>핵심 가정</th><th class="num">밴드 (원)</th><th class="num">상승여력</th></tr></thead>
            <tbody>{band_row}</tbody></table></div>{band_note}
        </div>
        <div>
          <div class="tiny" style="margin-bottom:5px;color:var(--ink-2);font-weight:600">Kill Switch <span class="muted" style="font-weight:400">이게 확인되면 thesis 폐기</span></div>
          <div class="tbl-wrap"><table class="tbl">
            <thead><tr><th>반증 조건</th><th>판정</th></tr></thead><tbody>{ks_rows}</tbody></table></div>
        </div>
      </div>
      <div style="margin-top:12px">
        <div class="tiny" style="margin-bottom:5px;color:var(--ink-2);font-weight:600">촉매 <span class="muted" style="font-weight:400">{cat_caption}</span></div>
        <div class="tbl-wrap"><table class="tbl">
          <thead><tr><th>항목</th><th>상태</th><th>예정 시점</th><th>확인 지표</th></tr></thead><tbody>{cat_rows}</tbody></table></div>
      </div>
    </div>
    <div class="fold-sec">
      <h4>체결 이력 <span>원장 · append-only</span></h4>
      <div class="tbl-wrap"><table class="tbl">
        <caption>이 종목의 체결 기록입니다. 기산 전 매수는 원장에 체결일이 없습니다.</caption>
        <thead><tr><th>날짜</th><th>구분</th><th class="num">수량</th><th class="num">단가</th><th>근거</th><th>기록</th></tr></thead>
        <tbody>{''.join(tr_rows)}</tbody></table></div>
      <div class="tiny" style="margin-top:8px">개시 이후 체결부터 날짜·수량·단가·수수료·근거·thesis 해시를 한 행으로 남깁니다.</div>
    </div>
  </div>
</details>""")

    # account table
    acct_rows = []
    for a in d["accounts"]:
        ret = pct(a["return_pct"]) if a["return_pct"] is not None else "—"
        acct_rows.append(f"""<tr><td class="name">{esc(a['label'])} <span class="tiny muted">{esc(a.get('display_no') or '')}</span></td>
  <td class="num">{num(a['equity_krw'])}</td><td class="num">{num(a['cash_krw'])}</td><td class="num">{num(a['total_krw'])}</td>
  <td class="num">{num(a['cost_krw'])}</td><td class="num">{signed_won(a['pnl_krw'])}</td>
  <td class="num">{pct_span(a['return_pct']) if a['return_pct'] is not None else '—'}</td>
  <td class="num">{pct(a['weight_pct'], 2, False)}</td><td class="num">{a['positions']}</td></tr>""")
    acct_rows.append(f"""<tr><td class="name">합계</td><td class="num">{num(t['equity_krw'])}</td><td class="num">{num(t['cash_krw'])}</td>
  <td class="num">{num(t['nav_krw'])}</td><td class="num">{num(t['cost_krw'])}</td><td class="num">{signed_won(t['pnl_krw'])}</td>
  <td class="num">{pct_span(t['return_pct'])}</td><td class="num">100.00%</td><td class="num">{len(d['positions'])}</td></tr>""")
    acct_card = f"""<div class="card">
  <div class="panel-head"><h3>계좌 합산 성과</h3><span class="aside">통합 기준 · 계좌는 태그 · 계좌번호는 끝자리만</span></div>
  <div class="tbl-wrap hint"><table class="tbl stick">
    <caption>계좌번호는 끝자리만 표시합니다. 전체 번호는 어디에도 저장하지 않습니다.</caption>
    <thead><tr><th>계좌</th><th class="num">주식 평가</th><th class="num">현금</th><th class="num">순자산</th><th class="num">매입원가</th><th class="num">평가손익</th><th class="num">주식 수익률</th><th class="num">순자산 비중</th><th class="num">포지션</th></tr></thead>
    <tbody>{''.join(acct_rows)}</tbody></table></div>
  <ul class="notes">
    <li><span class="n">1</span><span>종합 {pct_span(acct_by_id['ACCT_MAIN']['return_pct'])} / ISA(중개형) {pct_span(acct_by_id['ACCT_ISA']['return_pct'])}는 주식 평가 기준입니다. 현금은 수익률 계산에서 빠지고 순자산에만 더해집니다.</span></li>
    <li><span class="n">2</span><span>금현물 계좌는 0원(잔고 없음)이지만 화면에 있던 그대로 표에 남깁니다.</span></li>
    <li><span class="n">3</span><span>보유주식 매입원가 {num(t['cost_krw'])}원 + 미실현 평가손익 {signed_won(t['pnl_krw'])}원 + 예수금 {num(t['cash_krw'])}원 = 총 순자산 {num(t['nav_krw'])}원. 매도로 실현손익이 생기면 이 '매입원가'는 줄고 현금이 늘어 등식은 유지되지만, 누적 투입원금(net contributed)과는 더 이상 같은 수가 아닙니다.</span></li>
    <li><span class="n">4</span><span>기산(2026·12·02) 브로커 화면에서 자산 요약 탭의 종합이 17,087,475원, 계좌 상세(KRX 시세)가 17,096,025원으로 8,550원 달랐습니다. 원장은 상세 값을 씁니다(방법론 각주).</span></li>
  </ul>
</div>"""

    # attribution
    total_cost = t["cost_krw"]
    sec_sorted = sorted(secs, key=lambda x: x["contribution_pct"], reverse=True)
    attr_sec_rows = []
    for s in sec_sorted:
        attr_sec_rows.append(f"""<tr><td><span class="name">{esc(s['name'])}</span> <span class="tiny mono">{esc(s['ticker'])} · {esc(s['bucket_label'])}</span></td>
  <td class="num">{pct(s['weight_nav_pct'], 2, False)}</td><td class="num">{pct_span(s['return_pct'])}</td>
  <td class="num">{pct_span(s['contribution_pct'])}p</td></tr>""")
    attr_sec_rows.append(f"""<tr><td class="name">합계</td><td class="num">—</td><td class="num">{pct_span(t['return_pct'])}</td><td class="num">{pct_span(t['return_pct'])}p</td></tr>""")
    isa_con = next((p for p in d["positions"] if p["account"] == "ACCT_ISA" and p["ticker"] == "000660"), None)
    main_con = next((p for p in d["positions"] if p["account"] == "ACCT_MAIN" and p["ticker"] == "000660"), None)
    isa_c = ((isa_con["value_krw"] - isa_con["cost_krw"]) / total_cost * 100) if isa_con else 0
    main_c = ((main_con["value_krw"] - main_con["cost_krw"]) / total_cost * 100) if main_con else 0
    attr_sec = f"""<div class="subhead" id="attr"><b>기여도</b><span>종목 → 버킷 → 통화 → 계좌</span></div>
  <div class="card">
    <div class="panel-head"><h3>종목별 기여도</h3><span class="aside">(평가액 − 매입금액) ÷ 총매입금액</span></div>
    <div class="tbl-wrap"><table class="tbl">
      <caption>종목별 합계 = 총수익률. 모든 행의 합이 총수익률과 같아야 합니다.</caption>
      <thead><tr><th>종목</th><th class="num">비중</th><th class="num">수익률</th><th class="num">기여도</th></tr></thead>
      <tbody>{''.join(attr_sec_rows)}</tbody></table></div>
    <ul class="notes">
      <li><span class="n">1</span><span>SK하이닉스 통합 {pct_span(0.619925787058983)}p는 ISA(중개형) {pct_span(isa_c)}p와 종합 {pct_span(main_c)}p의 합입니다. 같은 종목이라도 계좌가 만든 결과입니다.</span></li>
      <li><span class="n">2</span><span>비중은 NAV 대비, 기여도는 보유주식 매입원가 대비입니다. 비중 × 수익률로 기여도를 다시 계산하면 맞지 않습니다.</span></li>
    </ul>
  </div>"""

    bucket_rows = []
    for b in d["buckets"]:
        bucket_rows.append(f"""<tr><td class="name">{esc(b['label'])}</td><td class="num">{pct(b['weight_nav_pct'], 2, False)}</td>
  <td class="num">{pct_span(b['return_pct']) if b['return_pct'] is not None else '—'}</td>
  <td class="num">{pct_span(b['contribution_pct'])}p</td><td class="small muted">{esc(b['desc'])}</td></tr>""")
    bucket_rows.append(f"""<tr><td class="name">현금성 자산</td><td class="num">{pct(cash_b['weight_nav_pct'], 2, False)}</td><td class="num">—</td>
  <td class="num">0.00%p</td><td class="small muted">예수금·CMA — 수익률 없음</td></tr>""")
    attr_bucket = f"""<div class="card" style="margin-top:12px">
  <div class="panel-head"><h3>버킷 — 업황 vs 종목선정</h3><span class="aside">자체 분류 · GICS·KRX와 다름</span></div>
  <div class="tbl-wrap"><table class="tbl">
    <caption>반도체 업황이 만든 몫과 종목 선택이 만든 몫을 나눠 보기 위한 자체 분류이며, 비중은 NAV(현금 포함) 대비입니다.</caption>
    <thead><tr><th>버킷</th><th class="num">비중</th><th class="num">수익률</th><th class="num">기여도</th><th>구성</th></tr></thead>
    <tbody>{''.join(bucket_rows)}</tbody></table></div>
  <div class="tiny" style="margin-top:8px">현금은 수익률이 없어 기여도 0.00%p입니다. 버킷 기여도의 합은 보유분 수익률 {pct(t['return_pct'])}%입니다.</div>
</div>"""

    attr_fx = f"""<div class="card" style="margin-top:12px">
  <div class="panel-head"><h3>통화 — 해외 종목</h3><span class="aside">현재 USD 0.00%</span></div>
  <div class="prose"><p>해외 종목 0주. 통화 분해할 행이 없습니다. 루브릭(RBRK) 19주를 2026·12·11에 전량 매도한 뒤 계좌는 원화 자산만 보유합니다. 환율은 NAV에 직접 영향이 없고, 다음 해외 매수가 생기면 이 표에 lot 단위로 다시 적습니다.</p></div>
  <div class="factlist" style="margin-top:8px">
    <div class="fact"><span>KRW</span><b>100.00%<em>국내 주식 · 현금</em></b></div>
    <div class="fact"><span>USD</span><b>0.00%<em>USD 0원 · 해외 보유 없음</em></b></div>
    <div class="fact"><span>기준환율</span><b>{num(d['fx']['rate'], 2)}원<em>USDKRW · {ddot(d['fx']['date'])}</em></b></div>
  </div>
</div>"""

    acct_attr_rows = "".join(
        f"""<tr><td class="name">{esc(a['label'])} <span class="tiny muted">{esc(a.get('display_no') or '')}</span></td>
  <td class="num">{num(a['equity_krw'])}</td><td class="num">{signed_won(a['pnl_krw'])}</td>
  <td class="num">{pct_span(a['return_pct']) if a['return_pct'] is not None else '—'}</td>
  <td class="num">{pct(a['weight_pct'], 2, False)}</td></tr>"""
        for a in d["accounts"] if a["total_krw"] > 0)
    attr_acct = f"""<div class="card" style="margin-top:12px">
  <div class="panel-head"><h3>계좌 — 태그로서의 계좌</h3><span class="aside">같은 종목이라도 계좌가 만든 결과는 다릅니다</span></div>
  <div class="tbl-wrap"><table class="tbl stick">
    <caption>순자산 비중은 NAV 대비입니다.</caption>
    <thead><tr><th>계좌</th><th class="num">주식 평가</th><th class="num">평가손익</th><th class="num">주식 수익률</th><th class="num">순자산 비중</th></tr></thead>
    <tbody>{acct_attr_rows}</tbody></table></div>
</div>"""

    return (head + f"""<section class="sec" style="padding-top:26px"><div class="wrap">
  <div class="grid2">{comp_card}{conc_card}</div>
</div></section>
<section class="sec"><div class="wrap">
  {sec_head("01", "보유 종목 표", "통합 종목 기준 · 클릭하면 종목 상세")}
  {table_card}
</div></section>
<section class="sec"><div class="wrap">
  {sec_head("02", "종목 상세", "계좌 분해 · 투자 논리 · 체결 이력")}
  <div class="stack12">{''.join(folds)}</div>
</div></section>
<section class="sec"><div class="wrap">
  {sec_head("03", "계좌 합산", "통합 기준 · 계좌는 태그")}
  {acct_card}
</div></section>
<section class="sec"><div class="wrap">
  {sec_head("04", "기여도 · 통화 · 계좌", "종목 → 버킷 → 통화 → 계좌")}
  {attr_sec}{attr_bucket}{attr_fx}{attr_acct}
  <div class="tiny" style="margin-top:10px">기여도 산식은 보유주식 매입원가 대비입니다. 기준일 {ddot(d['as_of'])} · KRW · 순보수·세전.</div>
</div></section>""")


# --------------------------------------------------------------------------- #
# 03 PERFORMANCE
# --------------------------------------------------------------------------- #
def render_performance(d: dict) -> str:
    perf = d["performance"]
    series = perf["series"]
    last = series[-1]
    t = d["totals"]
    day = d.get("day") or {}
    reached = [p["label"] for p in perf["periods"] if p["available"] and p["label"] != "개시 이후"]

    head = page_head(
        "Performance · 성과와 리스크",
        "성과 · 리스크",
        f"개시 이후 누적 {pct(last['twr_cum_pct'])} (표본 {perf['sample']['days']}일). 12개월 미만 구간은 연율화하지 않고, 값이 없는 지표는 비워 둡니다.",
        [("As of", ddot(d["as_of"])), ("통화", "KRW"), ("기준", "순보수(Net of Fees) · 세전(Pre-Tax)"),
         ("방식", "일별 연결 TWR"), ("벤치마크", "BM_A · KOSPI200 50% + Nasdaq100 50%")],
    )

    period_rows = "".join(
        f"""<tr><td class="name">{esc(p['label'])}</td>
  <td class="num">{pct_span(p['port_pct']) if p['available'] else '—'}</td>
  <td class="num">{pct_span(p.get('bench_pct')) if p.get('bench_pct') is not None else '—'}</td>
  <td class="num">{pct_span(p.get('diff_pp')) + 'p' if p.get('diff_pp') is not None else '—'}</td>
  <td class="muted small">{fx(p['note'])}</td></tr>"""
        for p in perf["periods"])
    period_card = f"""<div class="card">
  <div class="panel-head"><h3>기간별 수익률</h3><span class="aside">도달하지 않은 기간은 비웁니다</span></div>
  <div class="tbl-wrap"><table class="tbl">
    <caption>As of {ddot(d['as_of'])} · KRW · 순보수(Net of Fees) · 세전(Pre-Tax) · 일별 연결 TWR · 12개월 미만은 연율화하지 않음</caption>
    <thead><tr><th>기간</th><th class="num">포트폴리오</th><th class="num">벤치마크</th><th class="num">차이</th><th>비고</th></tr></thead>
    <tbody>{period_rows}</tbody></table></div>
  <ul class="notes">
    <li><span class="n">1</span><span>개시 이후 누적 {pct(last['twr_cum_pct'])} (표본 {perf['sample']['days']}일). 도달한 기간: {", ".join(reached) if reached else "없음"}. 1개월·3개월·1년은 기간 미도달 — 값을 만들지 않습니다.</span></li>
    <li><span class="n">0</span><span>'당일 변동' {signed_won(day.get('pnl_krw'))}원({pct(day.get('pct'))})은 {ddot(day.get('price_date'))} 종가 기준 <b>보유 잔고 종목</b>의 {ddot(day.get('prev_price_date'))} 종가 대비 평가액 증감 합계입니다. 당일 전량 매도한 종목의 손익과 장중 체결 단가 차이는 빠져 있어, 계좌 전체의 실제 하루 성과는 일별 TWR {pct(d['twr_daily_pct'])}입니다(TWR에 당일 변동이 포함되지 않습니다). 기산일 화면의 값은 기산 전 변동으로, 이 계좌의 성과가 아닙니다.</span></li>
    <li><span class="n">2</span><span>벤치마크 기준값 {ddot(perf['benchmark']['base_date'])} 종가 (KOSPI200 {num(perf['benchmark']['base_closes']['KOSPI200'], 2)} · Nasdaq100 {num(perf['benchmark']['base_closes']['NASDAQ100'], 2)}). 일별 50:50 복원 · Nasdaq100은 매일 기준환율로 원화 환산.</span></li>
  </ul>
</div>"""

    # risk table
    risk_rows = "".join(
        f"""<tr><td class="name">{esc(r['label'])}</td>
  <td class="num">{('—' if r['value'] is None else pct(r['value'], 2).replace('%', '') + r['unit'])}</td>
  <td class="muted small">{esc(r['note'])}</td></tr>"""
        for r in perf["risk"])
    risk_card = f"""<div class="card">
  <div class="panel-head"><h3>리스크</h3><span class="aside">일별 NAV 기준 · 벤치마크 정의는 아래 참조</span></div>
  <div class="callout warn" style="margin-bottom:10px"><b>표본 {perf['sample']['days']}일 — 연율 지표는 계산하지 않습니다.</b> 12개월 미만 구간의 샤프·정보비율·베타는 통계적 의미가 없습니다. 값을 채우는 대신 비워 둡니다.</div>
  <div class="tbl-wrap"><table class="tbl">
    <thead><tr><th>지표</th><th class="num">값</th><th>비고</th></tr></thead>
    <tbody>{risk_rows}</tbody></table></div>
</div>"""

    # drawdown chart (normalized SVG with HTML axis)
    dd = perf["drawdown"]
    dvals = [p["dd_pct"] for p in dd]
    d_lo = min(dvals + [-0.1])
    d_hi = 0.0

    def dyp(v: float) -> float:
        return (d_hi - v) / (d_hi - d_lo) * 100
    dn = len(dd)
    dpx = (lambda i: i / (dn - 1) * 100) if dn > 1 else (lambda i: 50.0)  # 기산일 1점이면 가운데
    dpts = " ".join(f"{dpx(i):.2f},{dyp(v):.2f}" for i, v in enumerate(dvals))
    darea = f"0,0 {dpts} 100,0"
    dd_ticks = [0.0, round(d_lo, 1)]
    dd_labels = "".join(f'<span style="top:{dyp(v):.2f}%">{v:.1f}%</span>' for v in dd_ticks)
    dd_x = [0, round((dn - 1) / 2), dn - 1]
    dd_xlab = "".join(
        f'<span class="{"x-first" if i == 0 else ("x-last" if i == dn - 1 else "")}" style="left:{dpx(i):.2f}%">{dshort(dd[i]["date"])}</span>'
        for i in dd_x)
    min_dd = min(dvals)
    min_i = dvals.index(min_dd)
    drawdown_card = f"""<div class="card">
  <div class="panel-head"><h3>낙폭 곡선</h3><span class="aside">고점 대비 · 일별 NAV · 진행 중 {len(dd)}거래일</span></div>
  <div class="chart" role="img" aria-label="낙폭 곡선. 최대 낙폭 {min_dd:.2f}%.">
    <div class="chart-plot">
      <div class="chart-y">{dd_labels}</div>
      <div class="chart-canvas" style="height:190px;cursor:default">
        <div class="chart-grid"><i style="top:0%"></i></div>
        <svg class="chart-lines" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
          <defs><linearGradient id="areaDD" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#d08f8f" stop-opacity=".05"/><stop offset="1" stop-color="#d08f8f" stop-opacity=".2"/></linearGradient></defs>
          <polygon fill="url(#areaDD)" points="{darea}"/>
          <polyline class="ln ln-bm" style="stroke:#d08f8f;stroke-dasharray:none;stroke-dashoffset:0;opacity:1;animation:none" points="{dpts}"/>
        </svg>
        <div class="chart-end"><i style="top:{dyp(dvals[-1]):.2f}%;color:#e8b0b0">{pct(dvals[-1])}</i></div>
      </div>
      <div class="chart-x">{dd_xlab}</div>
    </div>
  </div>
  <div class="tiny" style="margin-top:8px">최저점 {pct(min_dd)} ({ddot(dd[min_i]['date'])}) · 현재 고점 대비 {pct(dvals[-1])}. 고점 1,016.46 → {num(d['nav_index'], 2)}.</div>
</div>"""

    # monthly heatmap + monthly detail
    months = [f"{m}월" for m in range(1, 13)]
    years = sorted({m["month"][:4] for m in perf["monthly"]})
    heat_rows = []
    for y in years:
        cells = []
        for m in range(1, 13):
            row = next((x for x in perf["monthly"] if x["month"] == f"{y}-{m:02d}"), None)
            if row:
                c = "pos" if row["twr_pct"] > 0 else ("neg" if row["twr_pct"] < 0 else "")
                cells.append(f'<td class="{c}"><span>{pct(row["twr_pct"], 1)}</span></td>')
            else:
                cells.append('<td class="muted"><span>·</span></td>')
        ytd = last["twr_cum_pct"] if y == d["as_of"][:4] else None
        heat_rows.append(f'<tr><th>{y}</th>{"".join(cells)}<td class="{"pos" if (ytd or 0) > 0 else "neg" if (ytd or 0) < 0 else ""}"><span>{pct(ytd, 1) if ytd is not None else "—"}</span></td></tr>')
    partial = [m for m in perf["monthly"] if m["partial"]]
    monthly_rows = "".join(
        f"""<tr><td class="name">{m['month']}{' <span class="badge warn">부분</span>' if m['partial'] else ''}</td>
  <td class="num">{num(m['begin_nav']) if m['begin_nav'] else '—'}</td><td class="num">{num(m['inflow']) if m['inflow'] else '0'}</td>
  <td class="num">{num(m['outflow']) if m['outflow'] else '0'}</td><td class="num">{num(m['dividend']) if m['dividend'] else '0'}</td>
  <td class="num">{num(m['end_nav'])}</td><td class="num">{pct_span(m['twr_pct'])}</td>
  <td class="num">{pct(m['bench_pct']) if m['bench_pct'] is not None else '—'}</td>
  <td class="num">{pct(m['excess_pp']) + 'p' if m['excess_pp'] is not None else '—'}</td><td class="num">{m['trades']}</td></tr>"""
        for m in perf["monthly"])
    monthly_card = f"""<div class="card">
  <div class="panel-head"><h3>월별 수익률 · 월별 상세</h3><span class="aside">3단 색 · 부분월 표시 · 진행 중 {len(perf['monthly'])}개월</span></div>
  <div class="tbl-wrap"><table class="tbl">
    <thead><tr><th style="text-align:left">연도</th>{''.join(f'<th>{m}</th>' for m in months)}<th>연간</th></tr></thead>
    <tbody>{''.join(heat_rows)}</tbody></table></div>
  <div class="tiny" style="margin-top:8px">색은 3단(양·0·음)만 씁니다. {esc(', '.join(m['month'][5:] + '월 부분월' for m in partial)) if partial else '완결 월만 표시'}. 완결 월이 쌓이면 월별 통계를 확정합니다.</div>
  <div class="tbl-wrap" style="margin-top:12px"><table class="tbl stick">
    <caption>월별 상세 — 이 표가 TWR의 증거입니다. 기초NAV·현금흐름·기말NAV가 다 보여야 검산할 수 있습니다.</caption>
    <thead><tr><th>월</th><th class="num">기초NAV</th><th class="num">입금</th><th class="num">출금</th><th class="num">배당</th><th class="num">기말NAV</th><th class="num">월 TWR</th><th class="num">벤치</th><th class="num">초과</th><th class="num">거래</th></tr></thead>
    <tbody>{monthly_rows}</tbody></table></div>
  <div class="tiny" style="margin-top:8px">기산월은 부분월입니다. 기초NAV가 없는 이유는 {ddot(d['inception']['date'])}가 첫 평가일이기 때문입니다. 입금·출금은 외부 현금흐름만이고, 배당·이자는 외부 흐름이 아니라 수익으로 처리합니다.</div>
</div>"""

    # daily series table
    daily_rows = "".join(
        f"""<tr><td class="name">{ddot(p['date'])}</td><td class="num">{num(p['nav_krw'])}</td>
  <td class="num">{pct_span(p.get('twr_daily_pct')) if p.get('twr_daily_pct') is not None else '—'}</td>
  <td class="num">{pct_span(p.get('twr_cum_pct'))}</td><td class="num">{num(p.get('nav_index'), 2)}</td>
  <td class="num">{num(p.get('bench_index'), 2) if p.get('bench_index') is not None else '—'}</td>
  <td class="num">{num(p.get('bench_cum_pct'), 2) + '%' if p.get('bench_cum_pct') is not None else '—'}</td>
  <td class="num">{signed_won(p.get('cash_flow_krw')) if p.get('cash_flow_krw') else '0'}</td></tr>"""
        for p in series)
    daily_card = f"""<div class="card" style="margin-top:12px">
  <div class="panel-head"><h3>일별 정산 기록</h3><span class="aside">{len(series)}거래일 · NAV · TWR · BM_A · 현금흐름</span></div>
  <div class="tbl-wrap"><table class="tbl stick">
    <caption>기산 {ddot(d['inception']['date'])}부터 {len(series)-1}번의 일별 수익률을 연결한 원장 기록입니다. 외부 현금흐름은 전 기간 0원입니다.</caption>
    <thead><tr><th>날짜</th><th class="num">NAV (원)</th><th class="num">일별 TWR</th><th class="num">누적 TWR</th><th class="num">NAV 지수</th><th class="num">BM_A 지수</th><th class="num">BM_A 누적</th><th class="num">외부 CF</th></tr></thead>
    <tbody>{daily_rows}</tbody></table></div>
</div>"""

    # benchmark definition
    bm = d["benchmarks"]
    pri, sec, hur = bm["primary"], bm["secondary"], bm["hurdle"]
    comp_items = d.get("comparison", {}).get("items", [])
    comp_rows = "".join(
        f"""<tr><td class="name">{esc(it['label'])} <span class="tiny mono">{esc(it['key'])}</span></td>
  <td class="num">{num(it.get('base_value'), 2)}</td><td class="num">{num(it['points'][-1]['index'], 2)}</td>
  <td class="num">{pct_span(it['points'][-1]['cum_pct'])}</td><td class="muted small">{esc(it.get('currency', '—'))}</td></tr>"""
        for it in comp_items)
    bm_card = f"""<div class="grid2">
  <div class="card">
    <div class="panel-head"><h3>벤치마크 정의</h3><span class="aside">IPS에 사전 고정 · 연 1회 검토</span></div>
    <div class="factlist">
      <div class="fact"><span>주 벤치마크 · {esc(pri['id'])}</span><b>{esc(pri['name'])}<em>{esc(pri['role'])} · 고정 {ddot(pri.get('fixed_on'))} · {esc(pri.get('rebalance', ''))}</em></b></div>
      <div class="fact"><span>보조선 · {esc(sec['id'])}</span><b>{esc(sec['name'])}<em>{esc(sec['role'])}</em></b></div>
      <div class="fact"><span>허들 · {esc(hur['id'])}</span><b>{esc(hur['name'])}<em>{esc(hur['role'])}</em></b></div>
    </div>
    <div class="tiny" style="margin-top:10px">{esc(pri.get('rationale', ''))}</div>
    <div class="tiny" style="margin-top:6px">종목선정 추정 = 포트폴리오 수익률 − 섹터 기준선 수익률 (추정치 라벨 필수).</div>
  </div>
  <div class="card">
    <div class="panel-head"><h3>비교 지수</h3><span class="aside">기산 {ddot(d['comparison']['base_date'])} = 1,000</span></div>
    <div class="tbl-wrap"><table class="tbl">
      <thead><tr><th>지수</th><th class="num">기산 값</th><th class="num">현재 지수</th><th class="num">누적</th><th>통화</th></tr></thead>
      <tbody>{comp_rows}</tbody></table></div>
    <div class="tiny" style="margin-top:8px">모두 기산 가격 기준일 종가를 1,000으로 맞추고, 해외 지수는 그날 기준환율로 원화 환산합니다. 판정에는 쓰지 않습니다.</div>
  </div>
</div>"""

    not_yet = f"""<div class="card" style="margin-top:12px">
  <div class="panel-head"><h3>표본 {perf['sample']['days']}일 — 아직 계산하지 않는 것</h3><span class="aside">비어 있는 칸은 0이 아니라 ‘계산 전’</span></div>
  <div class="tbl-wrap"><table class="tbl">
    <thead><tr><th>항목</th><th>시작</th><th>조건</th></tr></thead>
    <tbody>
      <tr><td class="name">베타 · 추적오차 · 상관계수</td><td class="nowrap">20거래일 뒤</td><td class="muted small">현재 집계 {perf['sample']['days']} / 20 거래일</td></tr>
      <tr><td class="name">샤프 · 소르티노 · 정보비율(IR)</td><td class="nowrap">12개월 뒤</td><td class="muted small">연율 지표는 12개월 전까지 쓰지 않음</td></tr>
      <tr><td class="name">월 승률 · 완결 월 통계</td><td class="nowrap">{int(d['as_of'][5:7])}월 마감 이후</td><td class="muted small">완결 월 0개 — 기초NAV·현금흐름·기말NAV가 갖춰질 때</td></tr>
      <tr><td class="name">최장 회복기간</td><td class="nowrap">미회복(진행)</td><td class="muted small">고점 재돌파까지 일수</td></tr>
    </tbody></table></div>
</div>"""

    return (head + f"""<section class="sec" style="padding-top:26px"><div class="wrap">
  <div class="grid2">{period_card}{risk_card}</div>
  {not_yet}
</div></section>
<section class="sec"><div class="wrap">
  {sec_head("01", "낙폭 곡선", "고점 대비 · 일별 NAV")}
  {drawdown_card}
</div></section>
<section class="sec"><div class="wrap">
  {sec_head("02", "월별 수익률 · 일별 정산", "부분월 표시 · 진행 중")}
  {monthly_card}
  {daily_card}
</div></section>
<section class="sec"><div class="wrap">
  {sec_head("03", "벤치마크 · 비교 지수", "판정은 BM_A 하나로 · 지수선은 해석용")}
  {bm_card}
</div></section>""")


# --------------------------------------------------------------------------- #
# 04 JOURNAL / LEDGER
# --------------------------------------------------------------------------- #
def render_journal(d: dict) -> str:
    j = d["journal"]
    seal = d["seal"]
    txs = d["transactions"]
    cfs = d["cash_flows"]
    head = page_head(
        "Journal · 결정과 결과",
        "매매일지 · 원장",
        "결정과 결과를 같은 자리에. 회고는 규칙 개정으로 이어질 때만 기록합니다. 손실·위반도 지우지 않습니다.",
        [("기록", f"{len(txs)}건"), ("회고", f"{len(j['postmortems'])}편"), ("기산", ddot(d["inception"]["date"])),
         ("현금흐름", f"{len(cfs)}건"), ("원장", "append-only")],
    )

    # postmortems
    pms = []
    for pm in j["postmortems"]:
        c = pm["computed"]
        wrong = "".join(f"<li><b>{esc(w['kind'])}</b> — {fx(w['text'])}</li>" for w in pm["what_went_wrong"])
        pms.append(f"""<article class="card pm-card filterable" data-kinds="회고" id="{esc(pm['id'])}">
  <div class="panel-head" style="margin-bottom:0"><h3>{esc(pm['title'])}</h3><span class="badge">회고</span></div>
  <div class="pm-meta">{esc(pm['period'])} · {esc(pm['status'])}{(' · 산출 ' + ddot(pm['computed_as_of']) + ' 기준') if pm.get('computed_as_of') else ''}</div>
  <div class="pm-stats">
    <div class="pm-stat"><div class="k">수량</div><div class="v">{c['qty']}주</div></div>
    <div class="pm-stat"><div class="k">평단</div><div class="v">{num(c['avg_price_krw'])}원</div></div>
    <div class="pm-stat"><div class="k">수익률</div><div class="v {cls(c['return_pct'])}">{pct(c['return_pct'])}</div></div>
  </div>
  <div class="pm-body">
    <p><b>1. 진입 가설.</b> {fx(pm['entry_hypothesis'])}</p>
    <p><b>2. 무엇이 틀렸나.</b></p>
    <ul>{wrong}</ul>
    <p style="margin-top:8px"><b>3. 바꾼 규칙.</b> {fx(pm['rule_changed'])} <span class="tiny">→ {esc(pm['linked_ips_rule'])}</span></p>
  </div>
</article>""")

    notes_li = "".join(f'<li><span class="n">{i}</span><span>{fx(x)}</span></li>' for i, x in enumerate(d.get("state_notes") or [], 1))
    ledger_change = f"""<div class="card">
  <div class="panel-head"><h3>원장 변경</h3><span class="aside">이번 봉인에서 무엇이 바뀌었나</span></div>
  <div class="callout"><b>{esc((seal.get('revision') or {}).get('snapshot') or 'v1')} 기준 — 원장은 지우지 않고 행을 더합니다.</b> {fx(seal.get('ledger_change_note') or '이번 봉인에서 원장 변경 없음.')}
    <div class="tiny" style="margin-top:8px">{fx((seal.get('revision') or {}).get('note') or '')}</div>
  </div>
  <ul class="notes" style="margin-top:12px">{notes_li}</ul>
</div>"""

    # transactions table
    tx_rows = []
    for tx in txs:
        side_txt = {"buy": "매수", "sell": "매도"}.get(tx["side"], esc(tx["side"]))
        side_cls = "ok" if tx["side"] == "buy" else "bad"
        px = num(tx["price_local"], 2) if tx["currency"] == "KRW" else f"${tx['price_local']:.4f}"
        note = tx.get("note") or ""
        short = note[:40] + ("…" if len(note) > 40 else "")
        evidence = tx.get("evidence") or "—"
        tx_rows.append(f"""<tr><td class="nowrap">{ddot(tx['trade_date'])}</td><td>{esc(tx['account'])}</td>
  <td><span class="name">{esc(tx['ticker'])}</span> <span class="tiny muted">{esc(tx.get('name') or '')}</span></td>
  <td><span class="badge {side_cls}">{side_txt}</span></td><td class="num">{num(tx['qty'])}</td>
  <td class="num">{px}</td><td class="num">{num(tx['net_krw'])}</td>
  <td><details class="inline-note"><summary>{fx(short)}</summary><p>{fx(note)}</p></details>
    <div class="tiny" style="margin-top:4px">증빙 {esc(evidence)} · 기록 {kst_short(tx.get('recorded_at'))}</div></td></tr>""")
    if not tx_rows:
        tx_rows.append('<tr><td colspan="8" class="muted">체결 기록 없음 — 기산일 이후 매매 0건.</td></tr>')
    tx_card = f"""<div class="card">
  <div class="panel-head"><h3>체결 · 개시 이후</h3><span class="aside">{len(txs)}건 · 원장에서 그대로 읽은 행</span></div>
  <div class="tbl-wrap hint"><table class="tbl stick">
    <caption>원장(ledger/transactions.jsonl)에서 그대로 읽은 행입니다. append-only이며 수정은 정정 행 추가로만 합니다.</caption>
    <thead><tr><th>날짜</th><th>계좌</th><th>종목</th><th>구분</th><th class="num">수량</th><th class="num">단가</th><th class="num">금액</th><th>근거 · 메모</th></tr></thead>
    <tbody>{''.join(tx_rows)}</tbody></table></div>
  <div class="tiny" style="margin-top:8px">체결일과 원장 기록일이 다르면 ‘검증’ 탭의 봉인 지연 표에 그대로 적습니다. 개시 이후 체결 {len(txs)}건.</div>
</div>"""

    cf_rows = "".join(
        f"""<tr><td class="nowrap">{ddot(cf['date'])}</td><td>{esc(cf['account'])}</td><td><span class="badge warn">{esc(cf['kind'])}</span></td>
  <td class="num">{signed_won(cf['amount_krw'])}원</td><td class="mono">{esc(cf.get('correction_of') or '—')}</td>
  <td class="tiny">{fx(cf.get('note') or '')}</td></tr>"""
        for cf in cfs)
    cf_card = f"""<div class="card" style="margin-top:12px">
  <div class="panel-head"><h3>현금흐름 · 비용 조정</h3><span class="aside">{len(cfs)}건 · 외부 입출금 아님</span></div>
  <div class="tbl-wrap"><table class="tbl stick">
    <caption>원장 append-only 규칙에 따라 체결 행은 고치지 않고 correction_of 로 정정 행을 덧붙입니다.</caption>
    <thead><tr><th>날짜</th><th>계좌</th><th>종류</th><th class="num">금액</th><th>정정 대상</th><th>메모</th></tr></thead>
    <tbody>{cf_rows or '<tr><td colspan="6" class="muted">현금흐름 기록 없음</td></tr>'}</tbody></table></div>
</div>"""

    kind_map = {"seal": "봉인", "ips": "봉인", "inception": "리밸런싱", "relaunch": "리밸런싱",
                "adjust": "리밸런싱", "revision": "리밸런싱", "trade": "체결", "disclosure": "공시", "engine": "공시"}
    tl = []
    for ev in j["events"]:
        kind = kind_map.get(ev["type"], "기타")
        sealed = " sealed" if kind == "봉인" else ""
        tl.append(f"""<li class="tl-item filterable{sealed}" data-kinds="{kind}">
  <div class="tl-date">{ddot(ev['date'])} <span class="tl-kind">{esc(kind)}</span></div>
  <div class="tl-title">{fx(ev['title'])}</div>
  <div class="tl-text">{fx(ev['text'])}</div>
</li>""")
    timeline_card = f"""<div class="card">
  <div class="panel-head"><h3>타임라인</h3><span class="aside">결정 → 봉인 · {len(j['events'])}개 사건</span></div>
  <ol class="timeline">{''.join(tl)}</ol>
</div>"""

    return (head + f"""<section class="sec" style="padding-top:26px"><div class="wrap">
  <div class="chips" role="group" aria-label="일지 필터">
    <button class="chip" type="button" data-filter="전체" aria-pressed="true">전체</button>
    <button class="chip" type="button" data-filter="체결" aria-pressed="false">체결</button>
    <button class="chip" type="button" data-filter="회고" aria-pressed="false">회고</button>
    <button class="chip" type="button" data-filter="리밸런싱" aria-pressed="false">리밸런싱</button>
    <button class="chip" type="button" data-filter="봉인" aria-pressed="false">봉인</button>
  </div>
  <div class="tiny" id="filterNote" hidden style="margin-top:8px">해당 필터의 기록이 없습니다.</div>
  <div class="grid2" style="margin-top:12px;align-items:start">
    <div>{pms[0] if pms else ''}</div>
    <div>{ledger_change}</div>
  </div>
</div></section>
<section class="sec"><div class="wrap">
  {sec_head("01", "체결 원장", "append-only · 체결일 · 증빙 · 기록 시각")}
  {tx_card}
  {cf_card}
</div></section>
<section class="sec"><div class="wrap">
  {sec_head("02", "타임라인", "기산 → 개정 → 체결 → 봉인")}
  {timeline_card}
</div></section>""")


# --------------------------------------------------------------------------- #
# 05 VERIFY
# --------------------------------------------------------------------------- #
def render_verify(d: dict) -> str:
    seal = d["seal"]
    ips = d["ips"]
    txs = d["transactions"]
    st_code = seal.get("ots_status") or "pending"
    if st_code == "bitcoin" and seal.get("bitcoin_block"):
        st_label = f"비트코인 블록 #{seal.get('bitcoin_block'):,}"
        st_badge = f'<span class="badge ok"><i class="dot"></i>블록 #{seal.get("bitcoin_block"):,} · 캘린더 3곳</span>'
        st_fact = (f"비트코인 블록 #{seal.get('bitcoin_block'):,} 승격 완료"
                   f"<em>캘린더 커밋 확인 — 캘린더에 의존하지 않고 독립 검증</em>")
    elif st_code == "pending":
        st_label = "캘린더 접수 · 비트코인 블록 대기"
        st_badge = '<span class="badge warn"><i class="dot"></i>OTS 접수 · 캘린더 3곳</span>'
        st_fact = "캘린더 3곳 · 비트코인 블록 대기<em>제출 직후에는 ‘캘린더 접수’ — 블록 커밋 후 블록 높이로 승격</em>"
    else:
        st_label = "OTS 미제출"
        st_badge = '<span class="badge">OTS 미제출</span>'
        st_fact = "OTS 미제출"
    head = page_head(
        "Verification · OpenTimestamps",
        "검증 · OpenTimestamps",
        "원장과 일별 스냅샷만 해시합니다. 화면(HTML)은 언제든 다시 그릴 수 있고, 증거는 원장과 스냅샷뿐입니다.",
        [("기준일", ddot(d["as_of"])), ("상태", st_label),
         ("제출", f"{kst_short(seal.get('submitted_at'))} KST"), ("대상", seal.get("snapshot_path") or "—")],
    )

    sha = seal.get("snapshot_hash") or ""
    prev = seal.get("prev_hash") or "없음 (첫 봉인)"
    rev = seal.get("revision") or {}
    seal_card = f"""<div class="card" id="ots">
  <div class="panel-head"><h3>이번 봉인</h3>{st_badge}</div>
  <div class="factlist">
    <div class="fact"><span>대상</span><b class="mono wrap-any">{esc(seal.get('snapshot_path') or '—')}</b></div>
    <div class="fact"><span>제출 (KST)</span><b class="mono">{esc(kst_short(seal.get('submitted_at')))}</b></div>
    <div class="fact"><span>상태</span><b>{st_fact}</b></div>
    <div class="fact fact--stack"><span>이전 봉인</span><b class="mono">{esc(prev)}</b></div>
    <div class="fact"><span>정정 이력</span><b>{(fx((rev.get('note') or '없음')))}<em class="mono">{esc(rev.get('record') or '')}</em></b></div>
  </div>
  <div class="hash-box" style="margin-top:12px">
    <div class="hk"><span>SNAPSHOT SHA-256</span><button class="copy-btn" type="button" data-copy="{esc(sha)}">복사</button></div>
    <div class="hv">{esc(sha)}</div>
  </div>
  <div class="hash-box" style="margin-top:8px">
    <div class="hk"><span>SNAPSHOT OBJECT HASH</span><button class="copy-btn" type="button" data-copy="{esc(seal.get('snapshot_object_hash') or '')}">복사</button></div>
    <div class="hv">{esc(seal.get('snapshot_object_hash') or '—')}</div>
  </div>
</div>"""

    atts = "".join(
        f'<div class="fact"><span class="mono wrap-any">{esc(a.get("calendar", a.get("kind")))}</span>'
        f'<b class="small">{"캘린더 접수" if a.get("kind") == "pending" else "비트코인 블록"}</b></div>'
        for a in seal.get("attestations", []))
    snap_items_ = seal.get("snapshot_items") or []
    promoted = sorted([it for it in snap_items_ if it.get("status") == "bitcoin" and it.get("file")],
                      key=lambda x: x.get("file") or "")
    waiting = sorted([it for it in snap_items_ if it.get("status") == "pending" and it.get("file")],
                     key=lambda x: x.get("file") or "")

    def _snap_day(it: dict) -> str:
        nm = it.get("name") or ""
        if ":" in nm:
            return ddot(nm.split(":", 1)[1])
        return ddot((it.get("file") or "").replace("snapshots/", "").replace(".json", ""))

    prog_bits = []
    if promoted:
        last_p = promoted[-1]
        blk = last_p.get("bitcoin_block")
        prog_bits.append(f"{_snap_day(last_p)} 제출분까지 비트코인 블록 승격 완료"
                         + (f"(최신 블록 #{blk:,})" if blk else ""))
    if waiting:
        prog_bits.append(", ".join(_snap_day(it) for it in waiting) + " 접수분은 블록 대기")
    cal_note = ("제출 직후에는 ‘캘린더 접수’ 상태입니다. 캘린더가 비트코인 블록에 커밋하면 블록 높이로 승격되고, "
                "그때부터 캘린더에 의존하지 않고 ‘해당 시점에 이 해시가 존재했다’는 점을 독립 검증할 수 있습니다. "
                "이는 사후 소급 수정을 차단(Tamper-evident)하는 장치이며, 실제 계좌 원본과의 일치 여부는 원본 증빙과 "
                "<span class=\"mono\">meta/evidence.json</span> 해시 대조로 확인합니다.")
    if prog_bits:
        cal_note += " 현재 " + " · ".join(prog_bits) + "."
    cal_card = f"""<div class="card">
  <div class="panel-head"><h3>캘린더</h3><span class="aside">3곳 동시 제출</span></div>
  <div class="factlist">{atts}</div>
  <p class="tiny" style="margin:10px 0 0">{cal_note}</p>
</div>"""

    # delay
    last_tx = max(txs, key=lambda x: (x.get("trade_date") or "", x.get("trade_id") or ""), default=None)
    tx_lag_txt = "—"
    if last_tx and last_tx.get("recorded_at") and last_tx.get("trade_date"):
        try:
            d0 = date.fromisoformat(last_tx["trade_date"])
            d1 = date.fromisoformat(last_tx["recorded_at"][:10])
            hrs = (d1 - d0).days * 24
            tx_lag_txt = f"{hrs / 24:.1f}일" if hrs >= 24 else f"{hrs:.1f}시간"
        except ValueError:
            tx_lag_txt = "—"
    delay_card = f"""<div class="card">
  <div class="panel-head"><h3>지연 공시</h3><span class="aside">캡처 → 봉인</span></div>
  <div class="tbl-wrap"><table class="tbl">
    <caption>체결·평가에서 봉인까지 걸린 시간을 숨기지 않고 적습니다.</caption>
    <thead><tr><th>단계</th><th>시각 (KST)</th><th class="num">소요</th><th>비고</th></tr></thead>
    <tbody>
      <tr><td>평가 캡처 (KRX 시세)</td><td class="mono">{esc(kst_short(seal.get('valuation_captured_at')))}</td><td class="num">—</td><td class="muted small">증권사 앱 MY자산 화면</td></tr>
      <tr><td>스냅샷 계산·해시·제출</td><td class="mono">{esc(kst_short(seal.get('submitted_at')))}</td><td class="num">{seal.get('seal_lag_minutes') if seal.get('seal_lag_minutes') is not None else '—'}분</td><td class="muted small">compute.py --seal → OTS 3 캘린더</td></tr>
      <tr><td>체결 기록 — {ddot(last_tx['trade_date']) if last_tx else '—'} 체결</td><td class="mono">{esc(kst_short((last_tx or {}).get('recorded_at')))}</td><td class="num">{tx_lag_txt}</td><td class="muted small">체결일 → 원장 기록일 · 개시 이후 {len(txs)}건</td></tr>
    </tbody></table></div>
</div>"""

    code = f"""python3 tools/timestamp.py verify {esc(seal.get('snapshot_path') or 'snapshots/2026-12-23.json')} --ots {esc(seal.get('ots_file') or 'audit/ots/2026-12-23.json.ots')}
python3 tools/timestamp.py verify meta/ips.json --ots audit/ots/ips-v{esc(ips['version'])}.json.ots
python3 build/compute.py --seal    # 원장 → 스냅샷 재계산 (해시가 같아야 통과)
python3 verify.py                  # 원장 → 화면 전 구간 대조
python3 tools/verify_baseline.py   # 브로커 화면 캡처와 1원 대조"""
    verify_method = f"""<div class="card">
  <div class="panel-head"><h3>검증 방법</h3><span class="aside">누구나, 로컬에서</span></div>
  <pre class="codeblock">{code}</pre>
  <ul class="notes">
    <li><span class="n">1</span><span>HTML은 해시하지 않습니다. 화면은 언제든 다시 그릴 수 있고, 증거는 원장과 스냅샷뿐입니다.</span></li>
    <li><span class="n">2</span><span>증빙 스크린샷은 계좌 헤더에 개인정보가 있어 원본을 공개하지 않고 sha256만 공개합니다(meta/evidence.json). 실제 계좌 내역과의 일치 여부는 검증 요청 시 원본 증빙과 이 해시를 대조해 확인합니다.</span></li>
    <li><span class="n">3</span><span>봉인 지연: 체결 → 원장 기록 → 제출까지의 시간을 표로 남깁니다.</span></li>
    <li><span class="n">4</span><span>OpenTimestamps 봉인은 제출 시점에 해당 해시가 존재했음을 보이는 장치로 사후 소급 수정을 차단(Tamper-evident)합니다. 원장에 적힌 숫자 자체가 실제 계좌와 같은지는 원본 증빙 대조가 필요하며, 공개하지 않은 다른 계좌의 유무는 이 기록만으로 판정되지 않습니다.</span></li>
  </ul>
</div>"""

    # daily snapshot seals
    snap_rows = []
    for item in sorted(seal.get("snapshot_items") or [], key=lambda x: x.get("file") or ""):
        st = item.get("status")
        badge = (f'<span class="badge ok">블록 #{item.get("bitcoin_block")}</span>' if st == "bitcoin"
                 else '<span class="badge warn">캘린더 접수</span>' if st == "pending" else '<span class="badge">—</span>')
        digest = item.get("digest") or ""
        snap_rows.append(
            f'<tr><td class="mono">{esc(item.get("file"))}</td>'
            f'<td class="mono h-sm" title="{esc(digest)}">{esc(digest[:12])}…{esc(digest[-4:])}</td>'
            f'<td class="small nowrap">{esc(kst_short(item.get("submitted_at")))}</td><td>{badge}</td></tr>')
    for item in sorted(seal.get("archived_items") or [], key=lambda x: x.get("file") or ""):
        st = item.get("status")
        badge = (f'<span class="badge ok">블록 #{item.get("bitcoin_block")}</span>' if st == "bitcoin"
                 else '<span class="badge warn">캘린더 접수</span>' if st == "pending" else '<span class="badge">—</span>')
        digest = item.get("digest") or ""
        snap_rows.append(
            f'<tr><td class="mono">{esc(item.get("file"))} <span class="badge">기산 리셋 전</span></td>'
            f'<td class="mono h-sm" title="{esc(digest)}">{esc(digest[:12])}…{esc(digest[-4:])}</td>'
            f'<td class="small nowrap">{esc(kst_short(item.get("submitted_at")))}</td><td>{badge}</td></tr>')
    snapshot_seal = f"""<div class="card">
  <div class="panel-head"><h3>일별 스냅샷 봉인</h3><span class="aside">해시 체인 · 날짜마다 한 건 · {len(snap_rows)}건</span></div>
  <div class="tbl-wrap"><table class="tbl">
    <caption>일별 정산 스냅샷의 봉인 기록입니다. 각 스냅샷의 prev_hash는 직전 스냅샷의 객체 해시이고, 기산 리셋 전 기록은 보존 폴더에서 같은 증명으로 검증됩니다.</caption>
    <thead><tr><th>대상</th><th class="h-sm">sha256</th><th>제출 (KST)</th><th>상태</th></tr></thead>
    <tbody>{''.join(snap_rows)}</tbody></table></div>
</div>"""

    # IPS seals
    ips_rows = []
    for item in sorted(seal.get("ips_items") or [], key=lambda x: x.get("submitted_at") or ""):
        st = item.get("status")
        badge = {"bitcoin": '<span class="badge ok">비트코인 봉인</span>',
                 "pending": '<span class="badge warn">캘린더 접수</span>',
                 "failed": '<span class="badge bad">실패</span>'}.get(st, '<span class="badge">—</span>')
        current = item.get("digest") == d.get("ips_hash")
        digest = item.get("digest") or ""
        ips_rows.append(f"""<tr><td class="mono wrap-any">{esc(item.get('file'))}
  {'<span class="badge ok">현재</span>' if current else '<span class="badge">보관</span>'}
  <span style="display:block;font-size:11px;color:var(--ink-3);margin-top:2px">{esc(item.get('ots') or '—')}</span></td>
  <td class="mono h-sm">{esc(digest[:12])}…{esc(digest[-4:])}</td>
  <td class="small nowrap">{esc(kst_short(item.get('submitted_at')))}</td><td>{badge}</td></tr>""")
    ips_seal = f"""<div class="card" style="margin-top:12px">
  <div class="panel-head"><h3>IPS 봉인</h3><span class="aside">버전별 해시 · 버전은 지우지 않습니다</span></div>
  <div class="tbl-wrap"><table class="tbl">
    <caption>IPS를 고칠 때마다 새 파일로 봉인하고, 이전 버전 파일과 증명을 그대로 남깁니다. 바뀐 사실은 해시 차이로 확인됩니다.</caption>
    <thead><tr><th>대상 파일</th><th class="h-sm">sha256</th><th>제출 (KST)</th><th>상태</th></tr></thead>
    <tbody>{''.join(ips_rows)}</tbody></table></div>
  <div class="tiny" style="margin-top:8px">현재 버전 파일 <span class="mono">{esc(d['ips_file'])}</span>의 해시는 위 표의 ‘현재’ 항목과 같습니다.</div>
</div>"""

    # superseded
    sup_rows = []
    for x in seal.get("superseded") or []:
        chg = x.get("change") or {}
        if chg.get("nav_krw"):
            delta_txt = f'NAV {signed_won(chg.get("nav_krw"))}원 ({pct(chg.get("nav_pct"))})'
        elif chg.get("equity_krw") or chg.get("cash_krw"):
            delta_txt = (f'NAV {signed_won(chg.get("nav_krw"))}원 · 주식 {signed_won(chg.get("equity_krw"))}'
                         f' · 현금 {signed_won(chg.get("cash_krw"))}')
        else:
            delta_txt = "숫자 변경 없음"
        badge = '<span class="badge warn">숫자 변경</span>' if x.get("numbers_changed") else '<span class="badge">표기만 변경</span>'
        digest = x.get("digest") or ""
        sup_rows.append(f"""<tr><td class="small nowrap">{fx(x.get('name') or '이전 제출')}</td>
  <td class="mono h-sm">{esc(digest[:12])}…{esc(digest[-4:])}</td>
  <td class="small nowrap">{esc(kst_short(x.get('submitted_at')))}</td>
  <td>{badge} <span class="small">{fx(delta_txt)}</span></td>
  <td class="small">{fx(x.get('reason') or '')}</td></tr>""")
    superseded = f"""<div class="card" style="margin-top:12px">
  <div class="panel-head"><h3>교체·정정된 봉인</h3><span class="aside">지우지 않고 보존 · 파일은 superseded/</span></div>
  <div class="tbl-wrap"><table class="tbl">
    <caption>정정으로 대체된 봉인입니다. 이전 스냅샷 파일과 .ots 증명은 삭제하지 않고 보관하며, 새 봉인의 prev_hash가 이전 해시를 잇습니다.</caption>
    <thead><tr><th>대상</th><th class="h-sm">sha256</th><th>제출 (KST)</th><th>변경</th><th>사유</th></tr></thead>
    <tbody>{''.join(sup_rows)}</tbody></table></div>
</div>"""

    rl = d.get("relaunch") or {}
    pilot = (rl.get("pilot") or {}).get("snapshots", [])
    chain_rows = "".join(
        f'<tr><td class="nowrap">{ddot(s["as_of"])}</td><td>{esc(s.get("version", "v1"))}</td>'
        f'<td class="num">{num(s["nav_krw"])}</td><td class="num">{num(s["nav_index"], 2)}</td>'
        f'<td class="mono h-sm" title="{esc(s["object_hash"])}">{esc(s["object_hash"][:12])}…{esc(s["object_hash"][-4:])}</td></tr>'
        for s in pilot)
    relaunch = f"""<div class="card" style="margin-top:12px">
  <div class="panel-head"><h3>기산 리셋</h3><span class="aside">2026·11·29 파일럿 → 2026·12·02 공식 1일</span></div>
  <div class="callout"><b>공식 기산일을 2026·12·02 로 다시 잡았다.</b> {fx(rl.get('reason') or '')} 이전 기록은 지우지 않고 보존 폴더에 두었고, 새 기산 스냅샷의 prev_hash는 파일럿의 마지막 스냅샷 해시를 잇는다.</div>
  <div class="tbl-wrap" style="margin-top:12px"><table class="tbl">
    <caption>보존된 파일럿 스냅샷 — 해시 체인과 봉인 증명은 그대로 유효하다.</caption>
    <thead><tr><th>기준일</th><th>버전</th><th class="num">NAV (원)</th><th class="num">NAV 지수</th><th>객체 해시</th></tr></thead>
    <tbody>{chain_rows}</tbody></table></div>
  <div class="tiny" style="margin-top:8px">보존 경로 <span class="mono">{esc((rl.get('pilot') or {}).get('archive', ''))}</span></div>
  <div class="tiny" style="margin-top:4px">파일럿 12·02 의 NAV 는 알파벳 A 를 5주·3주 두 lot 으로 나누어 각각 원 단위 반올림한 값(21,771,970)이고, 공식 기산은 8주 한 lot 으로 반올림한 값(21,771,971)이다. 1원 차이는 lot 반올림의 차이다.</div>
</div>"""

    # methodology
    disc = d["disclosures"]
    limits = "".join(f'<li><span class="n">{i}</span><span>{fx(x)}</span></li>'
                     for i, x in enumerate(disc["data_limits"].splitlines(), 1) if x.strip())
    method = f"""<div class="card" id="method">
  <div class="panel-head"><h3>산출 방법론</h3><span class="aside">숫자의 조건과 산식</span></div>
  <div class="prose">
    <p><b>수익률.</b> {fx(disc['method_returns'])}</p>
    <p><b>기여도.</b> {fx(disc['method_contribution'])}</p>
    <p><b>통화.</b> {fx(disc['method_currency'])}</p>
    <p><b>수수료·세금.</b> {fx(disc['method_fees'])}</p>
    <p><b>벤치마크.</b> 주 벤치마크는 {esc(d['benchmarks']['primary']['name'])}이며 성과 판정에 씁니다. {esc(d['benchmarks']['secondary']['name'])}는 해석용 보조선으로, ‘종목선정 추정 = 포트폴리오 수익률 − 섹터 기준선’을 한 줄 계산하는 데만 씁니다. {esc(d['benchmarks']['hurdle']['name'])}는 리포트에 병기합니다.</p>
    <p><b>가격·환율.</b> 국내는 KRX 정규장 종가, 해외는 미국 정규장 종가(프리·애프터 제외), 환율은 기준환율입니다. 정규장 종가 계열 두 소스가 0.05% 안에서 일치할 때만 ‘확인’으로 올리고, 0.3%를 넘게 어긋나면 그날 정산을 보류합니다.</p>
    <p><b>평가 시점.</b> {fx(disc['method_timing'])}</p>
  </div>
</div>"""

    limits_card = f"""<div class="card" style="margin-top:12px">
  <div class="panel-head"><h3>데이터 한계</h3><span class="aside">숨기지 않고 먼저 씁니다</span></div>
  <ul class="notes">{limits}</ul>
</div>
<div class="card" style="margin-top:12px">
  <div class="panel-head"><h3>공시</h3><span class="aside">GIPS · 면책</span></div>
  <div class="prose"><p>{fx(disc['gips'])}</p><p>{fx(disc['disclaimer_long'])}</p></div>
</div>"""

    return (head + f"""<section class="sec" style="padding-top:26px"><div class="wrap">
  <div class="grid2">{seal_card}{cal_card}</div>
  <div class="grid2" style="margin-top:12px;align-items:start">{delay_card}{verify_method}</div>
</div></section>
<section class="sec"><div class="wrap">
  {sec_head("01", "봉인 원장", "일별 스냅샷 · IPS · 교체·정정 기록")}
  {snapshot_seal}
  {ips_seal}
  {superseded}
  {relaunch}
</div></section>
<section class="sec"><div class="wrap">
  {sec_head("02", "방법론 · 한계 · 공시", "숫자의 조건과 산식")}
  {method}
  {limits_card}
</div></section>""")


# --------------------------------------------------------------------------- #
# 06 MANDATE
# --------------------------------------------------------------------------- #
def render_mandate(d: dict) -> str:
    ips = d["ips"]
    rules = "".join(f"""<div class="rule">
  <span class="rid">{esc(r['id'])}</span>
  <div><span class="sec-name">{esc(r['section'])}</span><p>{fx(r['text'])}</p></div>
  <div class="basis">{'<span class="badge ok">확정</span>' if r['basis'] == 'confirmed' else '<span class="badge">사실</span>' if r['basis'] == 'fact' else '<span class="badge warn">' + esc(r['basis']) + '</span>'}</div>
</div>""" for r in ips["rules"])

    retired = "".join(f"""<tr><td class="mono nowrap">{esc(r['id'])}</td><td class="small">{fx(r['former'])}</td>
  <td class="muted small h-sm">{fx(r['reason'])}</td><td><span class="badge">폐지</span></td></tr>""" for r in ips.get("retired", []))

    def status_cell(c):
        return {"ok": '<span class="badge ok">지킴</span>', "warn": '<span class="badge warn">확인 필요</span>',
                "none": '<span class="badge">점검 대상 없음</span>', "pending": '<span class="badge">산출 전</span>'}.get(
            c["status"], f'<span class="badge">{esc(c["status"])}</span>')

    def actual_cell(c):
        if c["actual"] is None:
            return "—"
        if isinstance(c["actual"], str):
            return esc(c["actual"])
        digits = 2 if isinstance(c["actual"], float) else 0
        return num(c["actual"], digits) + esc(c["unit"])

    comp_rows = "".join(f"""<tr>
  <td><span class="name">{esc(c['id'])}</span> <span class="muted small">{esc(c['label'])}</span></td>
  <td class="muted small">{esc(c['metric'])}</td>
  <td class="num">{actual_cell(c)}</td><td class="num">{fx(c['target'])}</td>
  <td>{status_cell(c)}</td><td class="muted small">{fx(c['note'])}</td></tr>""" for c in d["compliance"])

    mon_cells = "".join(f"""<div class="stat"><div class="k">{esc(m['label'])}</div>
  <div class="v">{pct(m['value'], 2, False)}</div><div class="n">{esc(m['note'])}</div></div>""" for m in d["monitoring"])

    raw_hash = {}
    for h in ips.get("history", []):
        raw_hash[h["version"]] = h.get("sha256")
    if ips.get("supersedes"):
        raw_hash[ips["supersedes"]["version"]] = ips["supersedes"].get("sha256")
    raw_hash[str(ips["version"])] = d.get("ips_hash")
    changelog = "".join(f"""<tr><td class="mono nowrap">v{esc(c['version'])}</td><td class="nowrap">{ddot(c['date'])}</td>
  <td>{fx(c['change'])}</td><td class="mono" title="{esc(raw_hash.get(c['version']) or '')}">{esc((raw_hash.get(c['version']) or '—')[:12])}{'…' + esc((raw_hash.get(c['version']) or '')[-4:]) if raw_hash.get(c['version']) else ''}</td></tr>"""
                        for c in ips["changelog"])

    head = page_head(
        "Mandate · 투자 원칙과 방법론",
        f"투자 원칙 · IPS <span>v{esc(ips['version'])}</span>",
        fx(ips["status_note"]),
        [("발효일", ddot(ips["effective_from"])), ("버전", f"v{ips['version']}"),
         ("검토", esc(ips["review_cycle"])), ("상태", "확정")],
    )

    return (head + f"""<section class="sec" style="padding-top:26px"><div class="wrap">
  <div class="callout"><b>비중·섹터 상한 없음.</b> v{esc(ips['version'])} 판본은 확신 있는 소수 종목 집중 투자를 원칙으로 한다. 단일 종목·Top3·섹터 비중에 인위적 한도를 두지 않는다. 집중도는 아래 ‘집중도 모니터링’에 매일 숫자로 공시한다. v0.1 초안의 정량 한도는 폐지했고, 그 사실과 초안 해시는 ‘규칙’과 개정 이력에 남겼다.</div>
  <div class="card" style="margin-top:12px">
    <div class="panel-head"><h3>규칙</h3><span class="aside">확정 / 사실 구분 · {len(ips['rules'])}개</span></div>
    <div class="rule-list">{rules}</div>
    <div class="subhead"><b>v0.1에서 폐지된 조항</b><span>삭제하지 않고 남깁니다</span></div>
    <div class="tbl-wrap"><table class="tbl">
      <caption>초안 시점의 정량 한도입니다. 운용자가 확정한 v{esc(ips['version'])}에서 폐지했습니다.</caption>
      <thead><tr><th>조항</th><th>내용</th><th class="h-sm">폐지 이유</th><th>상태</th></tr></thead>
      <tbody>{retired}</tbody></table></div>
  </div>
</div></section>
<section class="sec"><div class="wrap">
  {sec_head("01", "규칙 점검", "원장에서 매일 자동 점검")}
  <div class="card">
    <div class="tbl-wrap"><table class="tbl stick">
      <caption>판정 대상은 비중이 아니라 지킬 수 있는 것들입니다. 비중은 상한이 없으므로 판정하지 않고 모니터링합니다.</caption>
      <thead><tr><th>규칙</th><th>점검 기준</th><th class="num">원장 사실</th><th class="num">기준</th><th>상태</th><th>비고</th></tr></thead>
      <tbody>{comp_rows}</tbody></table></div>
    <div class="subhead"><b>집중도 모니터링</b><span>제한이 아닌 리스크 지표 · 상한 없음</span></div>
    <div class="stat-grid">{mon_cells}</div>
    <div class="tiny" style="margin-top:8px">비중은 NAV(현금 포함) 대비입니다. 상한이 없으므로 ‘초과’라는 상태도 만들지 않습니다. 값이 커지면 그 사실이 여기에 그대로 보이고, 줄일지는 thesis와 기회비용으로 판단합니다.</div>
  </div>
</div></section>
<section class="sec"><div class="wrap">
  {sec_head("02", "개정 이력", "Changelog + 해시 · 버전은 지우지 않습니다")}
  <div class="card">
    <div class="tbl-wrap"><table class="tbl">
      <thead><tr><th>버전</th><th>날짜</th><th>변경</th><th>해시</th></tr></thead>
      <tbody>{changelog}</tbody></table></div>
    <div class="tiny" style="margin-top:8px">현재 버전 파일 <span class="mono">{esc(d['ips_file'])}</span>의 해시는 <span class="mono">{esc(d['ips_hash'][:12])}…{esc(d['ips_hash'][-4:])}</span>이며, OTS 봉인은 ‘검증’ 탭의 IPS 봉인 표에 있습니다.</div>
  </div>
</div></section>""")


# --------------------------------------------------------------------------- #
# 07 ABOUT + PRE-INCEPTION
# --------------------------------------------------------------------------- #
def render_about(d: dict) -> str:
    pre = d.get("preinception") or {}
    life = pre.get("broker_lifetime") or {}
    bal = pre.get("balance_screen") or {}
    src = pre.get("source") or {}
    im = pre.get("items_meta") or {}
    items = pre.get("items") or []
    perf = d["performance"]
    t = d["totals"]
    head = page_head(
        "About · 운용자",
        '이동훈 <span>DONGHOON LEE</span>',
        "개인 계좌 운용 기록 — 2026년 12월 개시 · KRW · 순보수 기준. 성과 자랑이 아니라 검증을 위한 기록입니다.",
        [("기산", ddot(d["inception"]["date"])), ("기록", f"{perf['sample']['days']}일"),
         ("체결", f"{len(d['transactions'])}건"), ("봉인", "OpenTimestamps")],
    )

    profile_card = f"""<div class="card">
  <div class="panel-head"><h3>Profile</h3><span class="aside">운용자</span></div>
  <div class="prose">
    <p>성균관대학교 글로벌경영학과. 현재 공군에서 복무 중이며(2026·05~2028·02), 복무 기간을 운용 기록으로 남긴다. 국내 반도체 밸류체인과 미국 플랫폼 기업에 집중하는 장기 보유 전략을 쓴다.</p>
    <p>종목을 고른 이유와 반증 조건을 체결 후 24시간 안에 문서로 남기고, 그 문서를 지우지 않는 것을 원칙으로 삼는다.</p>
    <p>기록의 목적은 성과 자랑이 아니라 검증이다. 매일의 평가액·현금흐름·가격 출처·원장 해시를 남기면, 제3자가 숫자를 처음부터 다시 계산해 같은 결론에 도달할 수 있다. 해시 체인과 OpenTimestamps는 사후 소급 수정을 차단(Tamper-evident)하며, 원장과 실제 계좌 내역의 일치 여부는 원본 증빙과 <span class="mono">meta/evidence.json</span> 해시 대조로 확인한다.</p>
  </div>
</div>"""

    principles_card = f"""<div class="card">
  <div class="panel-head"><h3>운용 원칙</h3><span class="aside">IPS v1.2 · 요약</span></div>
  <div class="factlist">
    <div class="fact"><span>유니버스</span><b>한국·미국 상장 보통주<em>레버리지·파생·가상자산은 쓰지 않는다</em></b></div>
    <div class="fact"><span>집중</span><b>비중·섹터 상한을 두지 않는다<em>대신 집중도를 매일 숫자로 공시한다</em></b></div>
    <div class="fact"><span>무레버리지</span><b>현물 100%<em>신용·미수 없음</em></b></div>
    <div class="fact"><span>매수</span><b>thesis 3축과 Kill Switch를 체결 후 24시간 안에 문서로 남긴다<em>IPS-5 v1.2</em></b></div>
    <div class="fact"><span>손절</span><b>−25% 가격 손절이 아니라 가설 재검토의 신호로 읽는다<em>메모 없이 손실을 이어 가지 않는다</em></b></div>
    <div class="fact"><span>기록</span><b>체결 24시간 내 원장 · 일별 스냅샷 해시 체인 · OpenTimestamps 봉인<em>손실·위반도 지우지 않는다</em></b></div>
  </div>
</div>"""

    constraints_card = f"""<div class="card">
  <div class="panel-head"><h3>운용 제약</h3><span class="aside">IPS-7 · 사실</span></div>
  <div class="prose">
    <p>복무 중이라 접속 시간이 정해져 있다. 평일 11:30–21:30 (KST)에만 접속할 수 있고, 주문은 모바일 앱으로만 낸다. 장 시작과 동시에 대응하거나 호가를 보며 체결을 쫓는 방식은 쓸 수 없다.</p>
    <p>이 제약은 회전율을 낮추고 판단을 느리게 만든다. 급락에 즉시 대응할 수 없다는 것은 분명한 약점이고, 반대로 판단을 미루게 만든다는 점에서는 장기 보유 원칙과 같은 방향을 가리킨다. 기록은 그 조건 위에서 읽어야 한다.</p>
  </div>
  <div class="stat-grid two" style="margin-top:12px">
    <div class="stat"><div class="k">접속 가능 시간</div><div class="v">11:30–21:30</div><div class="n">평일(KST) · 부대 일과 기준</div></div>
    <div class="stat"><div class="k">주문 수단</div><div class="v">모바일</div><div class="n">장중 호가 확인 불가</div></div>
    <div class="stat"><div class="k">기록 일수</div><div class="v">{perf['sample']['days']}일</div><div class="n">기산 {ddot(d['inception']['date'])} 이후</div></div>
    <div class="stat"><div class="k">체결</div><div class="v">{len(d['transactions'])}건</div><div class="n">저회전 · 원장 기록</div></div>
  </div>
</div>"""

    scope_rows = [
        ("이름", '<span class="badge ok">공개</span>', "이동훈"),
        ("종목·수량·평단·평가액·수익률·비중·기여도", '<span class="badge ok">공개</span>', "전부"),
        ("투자 논리·회고·규칙", '<span class="badge ok">공개</span>', "작성분에 한함"),
        ("계좌번호", '<span class="badge warn">끝자리만</span>', "종합 *-0 · CMA *-1 · ISA *-2 · 금현물 *-3"),
        ("휴대폰 번호", '<span class="badge warn">비공개</span>', "어떤 형태로도 표시하지 않음"),
        ("증권사 명세서 원본", '<span class="badge warn">비공개</span>', "sha256만 공개, 요청 시 대조"),
        ("부대·주둔지·보직·일과표", '<span class="badge warn">비공개</span>', "복무 기간만 공개"),
    ]
    scope_table = "".join(f'<tr><td class="name">{esc(a)}</td><td>{b}</td><td class="small muted">{esc(c)}</td></tr>' for a, b, c in scope_rows)
    scope_card = f"""<div class="card">
  <div class="panel-head"><h3>공개 범위</h3><span class="aside">L1 전체 공개 · 개인정보만 제외</span></div>
  <div class="tbl-wrap"><table class="tbl">
    <thead><tr><th>항목</th><th>공개</th><th>비고</th></tr></thead>
    <tbody>{scope_table}</tbody></table></div>
</div>"""

    repro_code = f"""python3 build/settle.py --date {d['as_of']}   # 시세 수집 → 정산 → 검증 → 해시 체인 → OTS
python3 verify.py --as-of {d['as_of']}      # 원장 → 스냅샷 → 화면 전 구간 재계산 대조
python3 tools/verify_baseline.py            # 브로커 화면 캡처와 1원 대조"""
    repro_card = f"""<div class="card">
  <div class="panel-head"><h3>재현</h3><span class="aside">누구나 같은 숫자를 얻을 수 있게</span></div>
  <div class="prose"><p>화면의 모든 숫자는 <span class="mono">ledger/</span>의 원장에서 스크립트로 다시 계산된다. 화면은 계산하지 않고 계산 결과를 문자열로 옮기기만 한다. 손으로 입력한 숫자는 0개다.</p></div>
  <pre class="codeblock" style="margin-top:10px">{repro_code}</pre>
  <ul class="notes">
    <li><span class="n">1</span><span>저장소는 모의펀드 기록과 코드·데이터·커밋 이력을 공유하지 않는다.</span></li>
    <li><span class="n">2</span><span>2026·11·29~12·02 파일럿 사흘 기록은 지우지 않고 보존했다 — 아래 출범 전 기록.</span></li>
  </ul>
</div>"""

    # pre-inception
    rows = "".join(
        f'<tr><td class="num muted">{i["i"]}</td><td class="small">{esc(i["category"])}</td>'
        f'<td class="name">{esc(i["name"])}</td><td class="num {cls(i["amount_krw"])}">{signed_won(i["amount_krw"])}</td></tr>'
        for i in items)
    inception_row = perf["series"][0]
    pre_notes = f"""<ul class="notes">
  <li><span class="n">1</span><span>예수금·외화 항목은 매매 손익이 아니라 계좌 잔액의 증감으로 표시된 값입니다. 원문 표기를 그대로 두었습니다.</span></li>
  <li><span class="n">2</span><span>같은 종목이 두 번 나오는 것은 원문이 두 구간으로 나누어 적혀 있기 때문이며, 자료에는 구간 표기가 없습니다. 구간을 추정해 합치지 않았습니다.</span></li>
  <li><span class="n">3</span><span>위 두 이유로 단순 합은 계좌 손익이 아니어서 합계를 적지 않습니다. 출범 전 계좌 손익은 위의 증권사 화면값 하나로 공시합니다.</span></li>
</ul>"""
    disclosure_rows = [
        ("출처", f"사용자가 2026·12·02 18:51 KST 에 전달한 증권사 앱 조회 내역(<span class='mono'>data/broker_trading_history_20251202_20261201.md</span>). 원문은 저장소에 그대로 보관하며 손대지 않습니다."),
        ("원문 해시", f"<span class='mono'>{esc(src.get('sha256') or '—')}</span> · {num(src.get('bytes'))} bytes"),
        ("통산 손익 증빙", "증권사 앱 ‘내 투자수익’ 화면 캡처 — 원본 비공개, sha256 공개, 요청 시 대조(C-2)."),
        ("NAV 반영", f"반영하지 않음. 기산 NAV 는 {ddot(d['inception']['date'])} 종가 기준 {num(inception_row['nav_krw'])}원이고, NAV 지수는 1,000.00 에서 시작합니다."),
        ("이중계산 방지", "매매 손익 내역은 기산 전에 종료된 거래의 기록입니다. 기산 이후 체결·현금흐름은 원장(transactions·cash_flows)에 따로 남고 서로 겹치지 않습니다."),
        ("공개 범위", "전액 공개. 계좌번호·전화번호는 어떤 형태로도 표시하지 않습니다."),
    ]
    disclosure_tbl = "".join(f'<tr><td class="name" style="width:140px">{esc(k)}</td><td class="small">{v}</td></tr>' for k, v in disclosure_rows)

    pre_section = f"""<section class="sec" id="preinception"><div class="wrap">
  {sec_head("", "출범 전 계좌 기록", f"기산({ddot(d['inception']['date'])}) 이전에 계좌에서 발생한 손익 — 기산 이후 성과와 섞지 않고 그대로 공시합니다")}
  <div class="stat-grid two">
    <div class="stat"><div class="k">계좌 통산 손익 (출범 전 포함)</div>
      <div class="v {cls(life.get('amount_krw'))}">{signed_won(life.get('amount_krw'))}<span class="u">원</span></div>
      <div class="n">{pct(life.get('return_pct'))} · 증권사 ‘내 투자수익’ 화면 · 시간평잔 기준 · 계좌 전체 이력</div></div>
    <div class="stat"><div class="k">2026·12·02 잔고 (출처 대조)</div>
      <div class="v">{num(bal.get('total_net_assets_krw'))}<span class="u">원</span></div>
      <div class="n">보유 평가 {num(bal.get('holdings_value_krw'))} · 예수금 {num(bal.get('cash_krw'))} — 사이트는 같은 날 KRX 종가로 다시 평가</div></div>
  </div>
  <div class="callout" style="margin-top:14px">
    <b>출범 전 계좌 손익은 이 한 값입니다.</b> 증권사 ‘내 투자수익’ 화면이 시간평잔으로 계산한 계좌 통산 손익 {signed_won(life.get('amount_krw'))}원({pct(life.get('return_pct'))})이며, 기산 NAV·TWR 에는 넣지 않습니다. 아래 {im.get('rows', len(items))}행은 {ddot(pre.get('period', {}).get('start'))}~{ddot(pre.get('period', {}).get('end'))} 개별 손익 내역을 원문 그대로 옮긴 참고 기록입니다. 항목에 예수금·외화 잔액의 증감이 섞여 있어 단순 합은 계좌 손익이 되지 않으므로 <b>합계를 내지 않습니다.</b> 공식 수익률 트랙레코드는 {ddot(d['inception']['date'])} 종가 NAV {num(inception_row['nav_krw'])}원(NAV 지수 1,000.00)을 기산점으로 따로 산출합니다.
  </div>
  <div class="subhead"><b>매매 손익 내역</b><span>원문 기재 순 — 같은 종목이 두 번 나오면 그대로 둔다</span></div>
  <div class="card">
    <div class="tbl-wrap"><table class="tbl stick">
      <caption>제공 자료의 항목 줄을 순서·표기 그대로 옮겼습니다. 금액 단위 원. 합계는 내지 않습니다.</caption>
      <thead><tr><th class="num">#</th><th>구분</th><th>종목</th><th class="num">손익</th></tr></thead>
      <tbody>{rows}</tbody></table></div>
    {pre_notes}
  </div>
  <div class="card" style="margin-top:12px">
    <div class="panel-head"><h3>공시 기준</h3><span class="aside">출처 · 산식 · 증빙</span></div>
    <div class="tbl-wrap"><table class="tbl">
      <thead><tr><th>항목</th><th>내용</th></tr></thead><tbody>{disclosure_tbl}</tbody></table></div>
    <ul class="notes">
      <li><span class="n">1</span><span>항목에는 매매 손익 외에 예수금·외화 잔액의 증감이 섞여 있어 단순 합은 계좌 손익이 아니다. 그래서 합계를 계산해 공시하지 않는다. 출범 전 계좌 손익은 증권사 ‘내 투자수익’ 화면값(broker_lifetime, 시간평잔) 하나로만 공시한다.</span></li>
      <li><span class="n">2</span><span>출범 전 손익은 기산 NAV({ddot(d['inception']['date'])}, 1,000.00)에 반영하지 않는다. 기산 전에 발생한 손익을 기산 이후 성과(TWR)에 섞으면 펀드 성과의 분모가 달라지기 때문이다. 기산 이후 성과와 출범 전 계좌 통산 기록을 나란히 공시한다.</span></li>
    </ul>
  </div>
</div></section>"""

    return (head + f"""<section class="sec" style="padding-top:26px"><div class="wrap">
  <div class="grid2" style="align-items:start">{profile_card}{principles_card}</div>
  <div class="grid2" style="margin-top:12px;align-items:start">{constraints_card}{scope_card}</div>
  <div style="margin-top:12px">{repro_card}</div>
</div></section>
{pre_section}""")


# --------------------------------------------------------------------------- #
# Build (live)
# --------------------------------------------------------------------------- #
LIVE_DESC = ("이동훈 · 개인 계좌 운용 기록 — 실계좌 일별 TWR, 보유 종목, 원장, IPS, "
             "OpenTimestamps 검증.")
FONT_CACHE = BUILD / "assets" / "fonts" / "pretendard.generated.woff2"

# 구 v1 주소 호환 — v2 해시 라우팅 탭으로 보낸다(기존 공유 링크·북마크 보존).
REDIRECTS = [
    ("holdings/index.html", "../#holdings", "보유 종목"),
    ("journal/index.html", "../#journal", "매매일지 · 원장"),
    ("ips/index.html", "../#ips", "투자 원칙"),
    ("about/index.html", "../#about", "소개"),
    ("preinception/index.html", "../#about@preinception", "출범 전 기록"),
]


def index_document(d: dict, prices: dict[str, list[float]]) -> str:
    views = [
        ("summary", render_summary(d, prices)),
        ("holdings", render_holdings(d, prices)),
        ("performance", render_performance(d)),
        ("journal", render_journal(d)),
        ("verify", render_verify(d)),
        ("mandate", render_mandate(d)),
        ("about", render_about(d)),
    ]
    views_html = "\n".join(
        f'<section class="view" data-view="{k}" data-title="{esc(k)}" hidden>{v}</section>' for k, v in views)
    # summary visible by default
    views_html = views_html.replace(
        '<section class="view" data-view="summary" data-title="summary" hidden>',
        '<section class="view" data-view="summary" data-title="summary">', 1)
    return f"""<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>요약 — 이동훈 · 개인 계좌 운용 기록</title>
<meta name="description" content="{esc(LIVE_DESC)}">
<meta name="theme-color" content="#08090c">
<meta name="color-scheme" content="dark">
<link rel="stylesheet" href="assets/site_v2.css">
</head>
<body>
<a class="skip" href="#main">본문으로</a>
<div class="grain" aria-hidden="true"></div>
<div class="scroll-progress" aria-hidden="true"><i id="scrollBar"></i></div>
{topbar()}
<main id="main" class="main">
{views_html}
</main>
{footer(d)}
<script src="assets/site_v2.js"></script>
</body>
</html>
"""


def redirect_page(target: str, label: str) -> str:
    """구 v1 주소 → v2 해시 라우팅. meta refresh + JS replace + 클릭 링크 3중."""
    return f"""<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{esc(label)} — 이동훈 · 개인 계좌 운용 기록</title>
<meta name="robots" content="noindex">
<meta http-equiv="refresh" content="0; url={target}">
<script>location.replace("{target}");</script>
</head>
<body style="margin:0;padding:36px 20px;background:#08090c;color:#f1eee7;font-family:Pretendard,-apple-system,'Apple SD Gothic Neo',sans-serif;font-size:15px;line-height:1.6">
<p>이 문서는 옮겨졌습니다. <a href="{target}" style="color:#74e2be">{esc(label)}</a> 로 이동합니다.</p>
</body>
</html>
"""


def live_css() -> str:
    """assets_v2/site_v2.css 의 인라인 base64 폰트 자리를 fonts.py 산출 외부 폰트로 바꾼다."""
    css = (ASSETS_V2 / "site_v2.css").read_text(encoding="utf-8")
    old = 'url("data:font/woff2;base64,__PRETENDARD_B64__") format("woff2")'
    new = 'url("fonts/pretendard.woff2") format("woff2")'
    if old not in css:
        raise SystemExit("site_v2.css 에서 폰트 자리(__PRETENDARD_B64__)를 찾지 못했습니다")
    return css.replace(old, new)


def build(active: str | None = None) -> None:
    active = active or C.latest_snapshot_date() or C.INCEPTION_DATE
    d = json.loads((C.DERIVED / f"{active}.json").read_text(encoding="utf-8"))
    prices = load_price_history()
    out = C.SITE
    if out.exists():
        shutil.rmtree(out)
    (out / "assets").mkdir(parents=True, exist_ok=True)
    # 1) 공통 자산 — build/assets 그대로(팩트시트 CSS·site.css 의 @font-face 등)
    for f in (BUILD / "assets").iterdir():
        if f.is_file():
            shutil.copy2(f, out / "assets" / f.name)
    # 2) v2 자산 — CSS 는 폰트 경로를 외부 서브셋으로 바꿔서 복사
    (out / "assets" / "site_v2.css").write_text(live_css(), encoding="utf-8")
    shutil.copy2(ASSETS_V2 / "site_v2.js", out / "assets" / "site_v2.js")
    # 3) 웹폰트 서브셋 — fonts.py 가 만든 캐시를 되돌려 놓는다.
    #    settle 파이프라인은 render 직후 fonts.py 로 site 전체 글자(새 문구 포함)를 다시 서브셋한다.
    if FONT_CACHE.exists():
        (out / "assets" / "fonts").mkdir(parents=True, exist_ok=True)
        shutil.copy2(FONT_CACHE, out / "assets" / "fonts" / "pretendard.woff2")

    pages: dict[str, str] = {
        "index.html": index_document(d, prices),
        "factsheet.html": factsheet_html.render(d, ""),
    }
    for path, target, label in REDIRECTS:
        pages[path] = redirect_page(target, label)
    for sec in d["securities"]:
        tk = sec["ticker"]
        pages[f"holdings/{tk}/index.html"] = redirect_page(
            f"../../#holdings@sec-{tk}", f"{sec['name']} ({tk})")
    for path, html_text in pages.items():
        p = out / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(html_text, encoding="utf-8")

    print(f"[v2] 페이지 {len(pages)}개 → {out.relative_to(C.ROOT)} (기준일 {active})")
    for path in sorted(pages):
        print(f"  · {path} ({(out / path).stat().st_size:,}B)")


if __name__ == "__main__":
    import argparse
    _ap = argparse.ArgumentParser()
    _ap.add_argument("--as-of", default=None)
    _a = _ap.parse_args()
    build(_a.as_of)

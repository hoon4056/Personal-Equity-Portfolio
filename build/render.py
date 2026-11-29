#!/usr/bin/env python3
"""파생 데이터 → 정적 사이트.

화면은 계산하지 않는다. build/derived/{기산일}.json 의 숫자를 문자열로 옮기기만 한다.
그래서 화면에 보이는 숫자와 원장에서 재계산한 숫자가 어긋날 수 없다(verify.py가 확인).

사용: python3 build/render.py
"""
from __future__ import annotations

import html
import shutil
import sys
from datetime import date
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
{page_css}
<script>(function(){{var r=document.documentElement;try{{var t=localStorage.getItem('dl.theme'),c=localStorage.getItem('dl.colors');if(t)r.dataset.theme=t;if(c)r.dataset.colors=c;}}catch(e){{}}}})();</script>
</head>
<body>
<a class="skip" href="#main">본문으로</a>
<header class="topbar">
  <div class="utilbar">
    <div class="utilbar-in">
      <span class="seal-state">Independent Audit<i class="dot"></i><b>{label}</b></span>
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
# 차트 (인라인 SVG, 계산 없음 — 좌표만 그린다)
# --------------------------------------------------------------------------- #
def svg_cumulative(series: list[dict], height: int = 190) -> str:
    if len(series) < 2:
        s = series[0] if series else {"nav_index": 1000.0, "date": "—"}
        # 기산점만 있는 상태에서도 '빈 상자'가 아니라 기준선이 있는 차트로 그린다.
        w, h = 1160, 132
        pad_l, pad_r, pad_t, pad_b = 4, 92, 18, 24
        base_y = pad_t + (h - pad_t - pad_b) * 0.52
        return f"""<div class="chart-empty">
  <div class="chart-frame">
  <svg class="chart" viewBox="0 0 {w} {h}" role="img" aria-label="누적 수익률 — 기산 기준선 {s['nav_index']:,.2f}">
    <line class="axis" x1="{pad_l}" x2="{w - pad_r}" y1="{pad_t + 6}" y2="{pad_t + 6}"/>
    <line class="zero" x1="{pad_l}" x2="{w - pad_r}" y1="{base_y:.1f}" y2="{base_y:.1f}"/>
    <text class="axis-label" x="{w - pad_r + 8}" y="{base_y + 3:.1f}">1,000.00</text>
    <circle class="dot" cx="{pad_l + 3}" cy="{base_y:.1f}" r="3.5"/>
    <text class="axis-label" x="{pad_l + 3}" y="{h - 6}">기산 {s.get('date', '—')[5:] if s.get('date') else '—'}</text>
    <text class="axis-label" x="{w - pad_r}" y="{h - 6}" text-anchor="end">11-30 첫 종가 →</text>
  </svg>
  </div>
  <div class="note">
    <b>기산점 {s['nav_index']:,.2f}</b>
    <span>2026-11-29 종가 = NAV 1,000.00. 2026-11-30 첫 종가부터 포트폴리오·벤치마크 곡선 산출.</span>
    <span class="tiny">산출: 일별 연결 TWR · 벤치마크 KOSPI200 50% + Nasdaq100 50%(원화 환산) · 일별 종가</span>
  </div>
</div>"""
    w, h = 680, height
    pad_l, pad_r, pad_t, pad_b = 46, 12, 14, 26
    ys = [p["nav_index"] for p in series]
    lo, hi = min(ys), max(ys)
    if hi == lo:
        hi, lo = hi + 1, lo - 1
    span = hi - lo
    lo, hi = lo - span * 0.08, hi + span * 0.08

    def x(i):
        return pad_l + (w - pad_l - pad_r) * i / (len(series) - 1)

    def y(v):
        return pad_t + (h - pad_t - pad_b) * (hi - v) / (hi - lo)

    pts = " ".join(f"{x(i):.1f},{y(p['nav_index']):.1f}" for i, p in enumerate(series))
    grid = []
    for k in range(4):
        v = lo + (hi - lo) * k / 3
        grid.append(f'<line class="axis" x1="{pad_l}" x2="{w - pad_r}" y1="{y(v):.1f}" y2="{y(v):.1f}"/>')
        grid.append(f'<text class="axis-label" x="{pad_l - 6}" y="{y(v) + 3:.1f}" text-anchor="end">{v:,.0f}</text>')
    labels = [0, len(series) - 1] if len(series) <= 4 else [0, len(series) // 2, len(series) - 1]
    for i in labels:
        anchor = "start" if i == 0 else ("end" if i == len(series) - 1 else "middle")
        grid.append(f'<text class="axis-label" x="{x(i):.1f}" y="{h - 8}" text-anchor="{anchor}">{series[i]["date"][5:]}</text>')
    return f"""<svg class="chart" viewBox="0 0 {w} {h}" role="img" aria-label="누적 수익률 곡선">
  {''.join(grid)}
  <polyline class="line-port" points="{pts}"/>
  <circle class="dot" cx="{x(len(series) - 1):.1f}" cy="{y(series[-1]['nav_index']):.1f}" r="3"/>
</svg>"""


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
# 요약 (/)
# --------------------------------------------------------------------------- #
def render_index(d: dict, base: str) -> str:
    t = d["totals"]
    con = d["concentration"]
    perf = d["performance"]
    seal = d["seal"]
    cls, label, note = ots_state(seal)
    semis = next(b for b in d["buckets"] if b["key"] == "semi_equipment_parts")
    memory = next(b for b in d["buckets"] if b["key"] == "memory_semis")
    us = next(b for b in d["buckets"] if b["key"] == "us_platform")
    top3 = sorted(d["securities"], key=lambda s: s["value_krw"], reverse=True)[:3]

    hero = f"""
<section class="hero">
  <div class="hero-in">
    <div class="hero-top">
      <div>
        <p class="eyebrow">Public Record · {d['as_of']} 기준</p>
        <h1>{SITE_NAME}</h1>
        <div class="sub">{SITE_EN}</div>
        <div class="doc-meta">
          <span>기준일 <b>{d['as_of']}</b></span>
          <span>가격 <b>{d['price_date']} 종가</b></span>
          <span>통화 <b>KRW</b></span>
          <span>기준 <b>순보수·세전</b></span>
          <span>기산 <b>{d['inception']['date']} · NAV 1,000.00</b></span>
        </div>
      </div>
      <div class="hero-actions">
        <div class="seal-box">
          <span class="lbl">Independent Audit</span>
          <span class="badge {cls}"><i class="dot"></i>{label}</span>
          <span class="note">{esc(note)}</span>
        </div>
        <a class="btn" href="{base}factsheet.pdf">A4 팩트시트 PDF</a>
      </div>
    </div>
    <div class="kpi-band">
      <div class="kpi-col">
        <div class="kpi-label">Net Asset Value <span class="kr">총 운용자산</span></div>
        <div class="kpi-value">{C.num(t['nav_krw'])}<span class="unit">원</span></div>
        <div class="kpi-sub">주식 평가 {C.num(t['equity_krw'])} ({C.pct(t['equity_weight_pct'], signed=False)}%) ·
          현금·CMA {C.num(t['cash_krw'])} ({C.pct(t['cash_weight_pct'], signed=False)}%)</div>
        <div class="kpi-bar">
          <i class="eq" style="width:{t['equity_weight_pct']:.2f}%"></i>
          <i class="cash" style="width:{t['cash_weight_pct']:.2f}%"></i>
        </div>
        <div class="kpi-split"><span>주식 {C.pct(t['equity_weight_pct'], signed=False)}%</span>
          <span>현금 {C.pct(t['cash_weight_pct'], signed=False)}%</span></div>
      </div>
      <div class="kpi-col">
        <div class="kpi-label">Unrealised P&amp;L <span class="kr">보유분 평가손익</span></div>
        <div class="kpi-num">{signed_money_span(t['pnl_krw'])}<span class="unit">원</span></div>
        <div class="kpi-sub">평단 대비 {C.pct(t['return_pct'])}%</div>
        <div class="kpi-note">기산 전 보유분 · 참고값</div>
      </div>
      <div class="kpi-col">
        <div class="kpi-label">Cumulative TWR <span class="kr">누적 수익률</span></div>
        <div class="kpi-num">{C.pct(0.0)}%</div>
        <div class="kpi-sub">기산일 · 기록 {perf['sample']['days']}일</div>
        <div class="kpi-note">일별 연결 TWR · 순보수</div>
      </div>
      <div class="kpi-col">
        <div class="kpi-label">vs Benchmark <span class="kr">벤치마크 대비</span></div>
        <div class="kpi-num">—</div>
        <div class="kpi-sub">{perf['benchmark_first_expected'][5:]} 첫 종가부터</div>
        <div class="kpi-note">KOSPI200 50 + Nasdaq100 50</div>
      </div>
    </div>
  </div>
</section>
"""

    best = max(d["securities"], key=lambda s: s["contribution_pct"])
    worst = min(d["securities"], key=lambda s: s["contribution_pct"])
    worst_pos = min((p for p in d["positions"] if p["return_pct"] is not None),
                    key=lambda p: p["return_pct"])
    worst_pos_name = f"{acct_label(d, worst_pos['account'])} {worst_pos['name']} {worst_pos['qty']}주"

    misc = f"""
<div class="callout" style="margin-top:12px">
  <b>개시 시점 요약</b>
  최대 기여 {esc(best['name'])} <b class="num">{C.pct(best['contribution_pct'])}%p</b> · 최대 차감 {esc(worst['name'])} <b class="num">{C.pct(worst['contribution_pct'])}%p</b>
  (총 <b class="num">{C.pct(t['return_pct'])}%</b>). 반도체·AI 하드웨어 <b class="num">{C.pct(con['semis_chain_nav_pct'], signed=False)}%</b>.
  개별 포지션 최대 손실 {esc(worst_pos_name)} <b class="num">{C.pct(worst_pos['return_pct'])}%</b>.
  <div class="tiny" style="margin-top:6px">기여도 = 투입원금 대비 · 비중 = NAV 대비 (분모 상이)</div>
</div>"""

    stats = f"""
<div class="stat-grid" style="margin-top:12px">
  <div class="stat"><div class="k">통합 종목</div><div class="v">{con['securities']}</div><div class="n">포지션 {con['positions']}개 · 계좌 3</div></div>
  <div class="stat"><div class="k">Top3 집중도</div><div class="v">{C.pct(con['top3_nav_pct'], signed=False)}%</div><div class="n">SK하이닉스 · 서진시스템 · 동운아나텍</div></div>
  <div class="stat"><div class="k">반도체 밸류체인</div><div class="v">{C.pct(con['semis_chain_nav_pct'], signed=False)}%</div><div class="n">메모리 {C.pct(memory['weight_nav_pct'], signed=False)} + 장비·부품 {C.pct(semis['weight_nav_pct'], signed=False)}</div></div>
  <div class="stat"><div class="k">회전율 (개시 이후)</div><div class="v">0.0%</div><div class="n">체결 {len(d['transactions'])}건</div></div>
</div>"""

    chart = f"""
<div class="card">
  <div class="card-head">
    <h3>누적 수익률 <span class="tiny">기산 2026-11-29 = 1,000.00</span></h3>
    <div class="aside">일별 종가 · 순보수</div>
  </div>
  {svg_cumulative(perf['series'])}
  <div class="legend">
    <span><i style="background:var(--accent)"></i>포트폴리오 (일별 TWR)</span>
    <span><i style="background:var(--text-3)"></i>KOSPI200 50 + Nasdaq100 50</span>
    <span><i style="background:var(--text-3);opacity:.55"></i>KRX 반도체 50 + SOX 50 (해석용)</span>
  </div>
</div>"""

    seal_card = f"""
<div class="card" style="margin-top:12px">
  <div class="card-head">
    <h3>최근 봉인</h3>
    <div class="aside">{d['as_of']} · OpenTimestamps</div>
  </div>
  <div class="seal-strip">
    <div>
      <span class="k">스냅샷 해시 (sha256)</span>
      <span class="v mono">{esc(C.short_hash(seal.get('snapshot_hash'), 12))}</span>
      <span class="n">원장 → 스냅샷 재계산 결과</span>
    </div>
    <div>
      <span class="k">상태</span>
      <span class="v"><span class="badge {cls}"><i class="dot"></i>{label}</span></span>
      <span class="n">{esc(note)}</span>
    </div>
    <div>
      <span class="k">원장 변경</span>
      <span class="v">{esc(seal.get('ledger_change_note') or '—')}</span>
      <span class="n">기산 스냅샷 대비</span>
    </div>
  </div>
</div>"""

    period_rows = "\n".join(
        f"""<tr><td>{p['label']}</td>
        <td class="num">{C.pct(p['port_pct']) + '%' if p['available'] else '—'}</td>
        <td class="num">—</td><td class="num">—</td>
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
  <li><span class="n">1</span><span>기산일 당일 — 누적 0.00%. 1개월·3개월·YTD·1년은 기간 미도달(기록 없음).</span></li>
  <li><span class="n">2</span><span>벤치마크: {perf['benchmark_first_expected']} 첫 종가부터 산출. 그전 비교값 없음.</span></li>
</ul>"""

    months = [f"{m}월" for m in range(1, 13)]
    heat_cells = []
    for m in range(1, 13):
        row = next((x for x in perf["monthly"] if x["month"] == f"2026-{m:02d}"), None)
        if row:
            heat_cells.append(f'<td class="{"pos" if row["twr_pct"] > 0 else ("neg" if row["twr_pct"] < 0 else "")}">'
                              f'<span>{C.pct(row["twr_pct"], 1)}</span></td>')
        else:
            heat_cells.append('<td class="empty"><span>·</span></td>')
    heatmap = f"""
<div class="heat-wrap">
<table class="heat">
  <thead><tr><th style="text-align:left">연도</th>{''.join(f'<th>{m}</th>' for m in months)}<th>연간</th></tr></thead>
  <tbody><tr><th>{d['as_of'][:4]}</th>{''.join(heat_cells)}<td class="empty"><span>{C.pct(0.0, 1)}</span></td></tr></tbody>
</table>
</div>
<div class="tiny" style="margin-top:8px">색은 3단(양·0·음)만 씁니다. 11월은 기산 부분월(1일)입니다.</div>"""

    monthly_rows = "\n".join(
        f"""<tr><td>{m['month']}</td><td class="num">—</td><td class="num">0</td><td class="num">0</td>
        <td class="num">0</td><td class="num">{C.num(m['end_nav'])}</td><td class="num">{C.pct(m['twr_pct'])}%</td>
        <td class="num">—</td><td class="num">—</td><td class="num">{m['trades']}</td></tr>"""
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
<div class="tiny" style="margin-top:8px">기산월은 부분월입니다. 기초NAV가 없는 이유는 11-29이 첫 평가일이기 때문입니다.</div>"""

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
    <tr><td class="name">누적 수익률 곡선 · 벤치마크</td>
      <td class="nowrap">{perf['benchmark_first_expected'][5:]}(월) 첫 종가부터</td>
      <td class="muted small">일별 TWR · 포트 / 주 벤치마크 / 섹터 보조선</td></tr>
    <tr><td class="name">월별 수익률 · 월별 상세</td>
      <td class="nowrap">11월 마감 이후</td>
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
        perf_body = soon + "<div class='subhead'><b>기간별 수익률</b><span>도달하지 않은 기간은 비웁니다</span></div>" + period_tbl
    else:
        perf_body = period_tbl + "<div class='subhead'><b>월별 수익률</b><span>3단 색 · 부분월 표시</span></div>" + heatmap
        perf_body += "<div class='subhead'><b>월별 상세</b><span>현금흐름 포함</span></div>" + monthly_tbl
        perf_body += "<div class='subhead'><b>리스크</b><span>표본 부족 라벨 고정</span></div>" + risk_tbl
        perf_body += "<div class='subhead'><b>낙폭</b><span>고점 대비 · 일별</span></div><div class='card'>" + svg_drawdown(perf["drawdown"]) + "</div>"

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
  <li><span class="n">1</span><span>SK하이닉스 통합 {pp_span(-1.23)}는 종합 +2.98%p와 ISA −4.21%p의 합입니다. 같은 종목이라도 계좌가 만든 결과입니다.</span></li>
  <li><span class="n">2</span><span>비중은 NAV 대비, 기여도는 투입원금 대비입니다. 비중 × 수익률로 기여도를 다시 계산하면 맞지 않습니다.</span></li>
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
  <caption>버킷 — 반도체 업황이 만든 몫과 종목 선택이 만든 몫을 나눠 보기 위한 분류</caption>
  <thead><tr><th>버킷</th><th class="num">비중</th><th class="num">수익률</th><th class="num">기여도</th><th>구성</th></tr></thead>
  <tbody>{bucket_rows}</tbody>
</table>
</div>"""

    cur_rows = "\n".join(
        f"""<tr><td class="name">{esc(c['name'])}<span class="tk">{c['ticker']} · {c['qty']}주</span></td>
        <td class="num">{C.pct(c['return_local_pct'])}%</td>
        <td class="num">{signed_money_span(c['price_effect_krw'])}</td>
        <td class="num">{signed_money_span(c['fx_effect_krw'])}</td>
        <td class="num">{signed_money_span(c['total_effect_krw'])}</td>
        <td class="num">{C.pct(c['return_krw_pct'])}%</td></tr>"""
        for c in d["currency_decomposition"])
    cur_tbl = f"""
<div class="tbl-wrap">
<table class="tbl">
  <caption>통화 분해 — 알파벳 A. 단위 원. 브로커가 보여주는 -4.29%는 주가(USD) 수익률이고, 실제 원화 수익은 환율효과를 포함합니다.</caption>
  <thead><tr><th>종목</th><th class="num">주가수익률(USD)</th><th class="num">주가효과</th>
  <th class="num">환율효과</th><th class="num">합계</th><th class="num">원화수익률</th></tr></thead>
  <tbody>{cur_rows}</tbody>
</table>
</div>
<ul class="notes">
  <li><span class="n">1</span><span>평균단가 $287.2960 → 현재가 $274.9600, 매입환율 1,338.62 → 기준환율 1,342.70.</span></li>
  <li><span class="n">2</span><span>브로커의 원화매입금액 1,928,762원은 기준환율로 재환산한 값입니다. 실제 지출 1,922,901원과의 차이 5,861원이 환율효과입니다.</span></li>
  <li><span class="n">3</span><span>기준환율 1,342.70원은 11-29 18:29 화면의 값이고, 주가는 11-27 종가입니다. 두 기준일이 다릅니다.</span></li>
</ul>"""

    acct_rows = "\n".join(
        f"""<tr><td class="name">{esc(a['label'])}<span class="tk">{esc(a['display_no'])}</span></td>
        <td class="num">{C.num(a['equity_krw'])}</td><td class="num">{C.num(a['cash_krw'])}</td>
        <td class="num">{C.num(a['total_krw'])}</td>
        <td class="num">{C.pct(a['return_pct']) if a['return_pct'] is not None else '—'}%</td></tr>"""
        for a in d["accounts"])
    acct_tbl = f"""
<div class="tbl-wrap">
<table class="tbl">
  <caption>계좌 — 성과는 통합 기준입니다. 계좌는 태그일 뿐이고, 같은 종목이 두 계좌에 있어도 한 종목입니다.</caption>
  <thead><tr><th>계좌</th><th class="num">주식 평가</th><th class="num">현금</th><th class="num">순자산</th><th class="num">주식 수익률</th></tr></thead>
  <tbody>{acct_rows}</tbody>
</table>
</div>"""

    stone = f"""
<div class="stone-band">
  <div class="stone-in">
    <span class="lbl">원금 대사 · Reconciliation</span>
    <span class="r">투입원금 <b>{C.num(t['cost_krw'])}</b> <span class="tiny">주식 매입</span></span>
    <span class="op">+</span>
    <span class="r">평가손익 <b>{C.signed(t['pnl_krw'])}</b></span>
    <span class="op">+</span>
    <span class="r">현금·CMA <b>{C.num(t['cash_krw'])}</b></span>
    <span class="op">=</span>
    <span class="r strong">총 운용자산 <b>{C.num(t['nav_krw'])}</b> <span class="tiny">NAV</span></span>
  </div>
</div>"""

    body = f"""
{stats}
{misc}
<div style="margin-top:30px">{chart}</div>
{seal_card}
{section("성과 · 리스크", "일별 TWR · 순보수 · 12개월 미만 연율화 금지", perf_body, "performance")}
{section("기여도", "종목 → 버킷 → 통화 → 계좌",
  "<div class='subhead'><b>종목별</b><span>합계 = 총수익률</span></div>" + attr_sec +
  "<div class='subhead'><b>버킷</b><span>업황 vs 종목선정</span></div>" + bucket_tbl +
  "<div class='subhead'><b>통화</b><span>해외 종목</span></div>" + cur_tbl +
  "<div class='subhead'><b>계좌</b><span>태그로서의 계좌</span></div>" + acct_tbl, "attribution")}
"""
    return shell(d, base, f"{SITE_NAME} · {d['as_of']}",
                 "개인 계좌의 실제 운용 기록. 원장과 스냅샷을 OpenTimestamps로 봉인하고 verify.py로 전 구간을 재현합니다.",
                 "index.html", body, hero=hero + stone)


# --------------------------------------------------------------------------- #
# 종목 (/holdings)
# --------------------------------------------------------------------------- #
def render_holdings(d: dict, base: str) -> str:
    t = d["totals"]
    con = d["concentration"]
    rows = []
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
    <span class="{cls}">{C.pct(s['return_pct'])}%</span><span>기여 {C.pct(s['contribution_pct'])}%p</span></div>
</a>""")
    rows.append(f"""<tr data-weight="{con['cash_weight_pct']:.4f}" data-contrib="0" data-ret="0">
  <td class="name">현금·CMA<span class="tk">예수금 · 주문가능금액</span></td>
  <td class="num">{C.pct(con['cash_weight_pct'], signed=False)}%</td>
  <td class="num h-sm">—</td><td class="num h-sm">—</td><td class="num h-sm">—</td>
  <td class="num">—</td><td class="num">0.00%p</td><td class="h-sm"><span class="tag-k">CMA · 종합 · ISA</span></td></tr>""")
    cards.append(f"""<div class="hold-card">
  <div class="hc-top"><b>현금·CMA</b><span class="hc-w">{C.pct(con['cash_weight_pct'], signed=False)}%</span></div>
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
    legend += (f'<span><i style="background:{BUCKET_COLORS["cash"]}"></i>현금·CMA '
               f'{C.pct(d["cash_bucket"]["weight_nav_pct"], signed=False)}%</span>')

    # 계좌 표
    arows = "".join(f"""<tr id="{a['id'].lower()}"><td class="name">{esc(a['label'])}<span class="tk">{esc(a['display_no'])}</span></td>
  <td class="num">{C.num(a['equity_krw'])}</td><td class="num">{C.num(a['cash_krw'])}</td>
  <td class="num">{C.num(a['total_krw'])}</td><td class="num h-sm">{C.num(a['cost_krw'])}</td>
  <td class="num h-sm">{signed_money_span(a['pnl_krw'])}</td>
  <td class="num">{pct_cell(a['return_pct'])}</td>
  <td class="num h-sm">{a['positions']}</td></tr>""" for a in d["accounts"])

    body = f"""
<div class="doc-head">
  <div>
    <p class="eyebrow">Portfolio · 보유 현황</p>
    <h1>보유 종목</h1>
    <div class="sub">통합 종목 {con['securities']}개 · 포지션 {con['positions']}개 · 현금 포함 NAV {C.num(t['nav_krw'])}원</div>
    <div class="doc-meta">
      <span>기준일 <b>{d['as_of']}</b></span><span>가격 <b>{d['price_date']} 종가</b></span>
      <span>환율 <b>11-29 화면값</b></span><span>통화 <b>KRW</b></span><span>비중 기준 <b>NAV 대비</b></span>
    </div>
  </div>
  <span class="badge">기산 전 보유분</span>
</div>

<div class="card" style="margin-top:18px">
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
  <caption>수익률은 평단 대비입니다(기산 전 보유분). 평단·현재가는 국내 원 / 해외 USD. 계좌 태그는 같은 종목이 있는 계좌를 모두 표시합니다.</caption>
  <thead><tr><th>종목</th><th class="num">비중</th><th class="num h-sm">수량</th><th class="num h-sm">평단</th>
  <th class="num h-sm">현재가</th><th class="num">수익률</th><th class="num">기여도</th><th class="h-sm">계좌</th></tr></thead>
  <tbody>{''.join(rows)}</tbody>
</table>
</div>
<div class="only-mobile hold-list">{''.join(cards)}</div>
<div class="tiny" style="margin-top:10px">탭하면 종목 페이지로 이동합니다. 수익률은 평단, 기여도는 투입원금 대비입니다.</div>
<ul class="notes">
  <li><span class="n">1</span><span>비중은 NAV(현금 포함) 대비입니다. 주식만 기준으로 하면 Top3 {C.pct(con['top3_equity_pct'], signed=False)}%, 반도체 {C.pct(con['semis_chain_equity_pct'], signed=False)}%입니다.</span></li>
  <li><span class="n">2</span><span>통합 종목은 계좌가 달라도 한 행입니다. 계좌별 분해는 종목 페이지 하단에 있습니다.</span></li>
</ul>

{section("계좌 합산", "성과는 통합 기준 · 계좌는 태그", f'''<div class="tbl-wrap hint">
<table class="tbl stick">
  <caption>계좌번호는 끝자리만 표시합니다. 전체 번호는 어디에도 저장하지 않습니다.</caption>
  <thead><tr><th>계좌</th><th class="num">주식 평가</th><th class="num">현금</th><th class="num">순자산</th>
  <th class="num h-sm">투입원금</th><th class="num h-sm">평가손익</th><th class="num">주식 수익률</th><th class="num h-sm">포지션</th></tr></thead>
  <tbody>{arows}</tbody>
  <tfoot><tr><td>합계</td><td class="num">{C.num(t['equity_krw'])}</td><td class="num">{C.num(t['cash_krw'])}</td>
  <td class="num">{C.num(t['nav_krw'])}</td><td class="num h-sm">{C.num(t['cost_krw'])}</td>
  <td class="num h-sm">{signed_money_span(t['pnl_krw'])}</td><td class="num">{C.pct(t['return_pct'])}%</td>
  <td class="num h-sm">{con['positions']}</td></tr></tfoot>
</table>
</div>
<ul class="notes">
  <li><span class="n">1</span><span>종합 +8.98% / ISA −25.93%는 주식 평가 기준입니다. 현금은 수익률 계산에서 빠지고 순자산에만 더해집니다.</span></li>
  <li><span class="n">2</span><span>금현물 계좌는 0원(잔고 없음)이지만 화면에 있던 그대로 표에 남깁니다.</span></li>
  <li><span class="n">3</span><span>투입원금 {C.num(t['cost_krw'])}원은 주식 매입금액입니다. 여기에 평가손익 {C.signed(t['pnl_krw'])}원과 현금·CMA {C.num(t['cash_krw'])}원을 더해야 순자산 {C.num(t['nav_krw'])}원이 됩니다.</span></li>
  <li><span class="n">4</span><span>증권사 앱의 자산 요약 탭은 종합 17,087,475원, 계좌 상세(KRX 시세)는 17,096,025원으로 8,550원 다릅니다. 원장은 상세 값을 씁니다(방법론 각주).</span></li>
</ul>''', "accounts")}
"""
    return shell(d, base, f"보유 종목 · {d['as_of']}",
                 "통합 종목 기준 보유 표. 비중은 NAV 대비, 수익률은 평단 대비, 기여도는 투입원금 대비.",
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

    cur = next((c for c in d["currency_decomposition"] if c["ticker"] == ticker), None)
    cur_block = ""
    if cur:
        cur_block = f"""
<div class="subhead"><b>통화 분해</b><span>USD → KRW</span></div>
<div class="tbl-wrap"><table class="tbl">
  <caption>브로커 표시 수익률과 실제 원화 수익률은 다릅니다.</caption>
  <thead><tr><th>항목</th><th class="num">값</th><th>산식</th></tr></thead>
  <tbody>
    <tr><td>주가수익률 (USD)</td><td class="num">{C.pct(cur['return_local_pct'])}%</td><td class="muted small">${cur['last_price_usd']:.4f} ÷ ${cur['avg_price_usd']:.4f} − 1</td></tr>
    <tr><td>주가효과</td><td class="num">{signed_money_span(cur['price_effect_krw'])}원</td><td class="muted small">평가액 − 원화매입금액(브로커)</td></tr>
    <tr><td>환율효과</td><td class="num">{signed_money_span(cur['fx_effect_krw'])}원</td><td class="muted small">(기준환율 − 매입환율) × 매입 외화</td></tr>
    <tr><td>합계</td><td class="num">{signed_money_span(cur['total_effect_krw'])}원</td><td class="muted small">실제 지출 {C.num(cur['cost_krw_actual'])}원 대비</td></tr>
    <tr><td>원화 총수익률</td><td class="num">{pct_span(cur['return_krw_pct'])}</td><td class="muted small">합계 ÷ 실제 지출</td></tr>
  </tbody>
</table></div>"""

    thesis_axes = [("사업", th.get("thesis", {}).get("axis_business")),
                   ("밸류에이션", th.get("thesis", {}).get("axis_valuation")),
                   ("촉매", th.get("thesis", {}).get("axis_catalyst"))]
    thesis_rows = "".join(
        f"""<tr><td class="name">{k}</td><td class="muted">{esc(v) if v else '<span class="warn">작성 대기</span>'}</td></tr>"""
        for k, v in thesis_axes)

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
    <span class="badge">기산 전 보유</span>
    <span class="badge warn">thesis 미작성</span>
  </div>
</div>

<div class="stat-grid" style="margin-top:18px">
  <div class="stat"><div class="k">비중 (NAV)</div><div class="v">{C.pct(sec['weight_nav_pct'], signed=False)}%</div><div class="n">주식 기준 {C.pct(sec['weight_equity_pct'], signed=False)}%</div></div>
  <div class="stat"><div class="k">수익률 (평단)</div><div class="v {('up' if sec['return_pct'] > 0 else 'down')}">{C.pct(sec['return_pct'])}%</div><div class="n">{C.signed(sec['pnl_krw'])}원</div></div>
  <div class="stat"><div class="k">기여도</div><div class="v">{C.pct(sec['contribution_pct'])}%p</div><div class="n">투입원금 대비</div></div>
  <div class="stat"><div class="k">보유 기간</div><div class="v">—</div><div class="n">기산 전 보유 · 체결일 미기록</div></div>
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

{section("투자 논리", "thesis 3축 · 매수 전 박제 원칙", f'''
<div class="callout warn">
  <b>{esc(th.get('status_note', '작성 대기'))}</b>
  <div class="small" style="margin-top:6px">{esc(th.get('policy', ''))}</div>
</div>
<div class="tbl-wrap" style="margin-top:12px"><table class="tbl">
  <thead><tr><th>축</th><th>내용</th></tr></thead><tbody>{thesis_rows}</tbody></table></div>
<div class="subhead"><b>내재가치 추정 밴드</b><span>목표가 아님 · 가정 공개</span></div>
<div class="tbl-wrap"><table class="tbl">
  <thead><tr><th>기준 기간</th><th>핵심 가정</th><th class="num">밴드 (원)</th><th class="num">상승여력</th></tr></thead>
  <tbody><tr><td>미설정</td><td class="muted">—</td><td class="num">—</td><td class="num">—</td></tr></tbody>
</table></div>
<div class="subhead"><b>촉매</b><span>상태 라벨만 · 확률 % 없음</span></div>
<div class="tbl-wrap"><table class="tbl">
  <thead><tr><th>항목</th><th>상태</th><th>예정 시점</th><th>확인 지표</th></tr></thead>
  <tbody><tr><td class="muted">등록된 촉매 없음</td><td><span class="badge">미등록</span></td><td>—</td><td>—</td></tr></tbody>
</table></div>
<div class="subhead"><b>Kill Switch</b><span>이게 확인되면 thesis 폐기</span></div>
<div class="tbl-wrap"><table class="tbl">
  <thead><tr><th>반증 조건</th><th>확인 방법</th><th>판정</th></tr></thead>
  <tbody><tr><td class="muted">미설정</td><td>—</td><td><span class="badge">미설정</span></td></tr></tbody>
</table></div>
''', "thesis")}

{section("체결 이력", "원장 · append-only", f'''
<div class="tbl-wrap"><table class="tbl">
  <caption>이 종목의 체결 기록입니다. 기산 전 매수는 원장에 체결일이 없습니다.</caption>
  <thead><tr><th>날짜</th><th>구분</th><th class="num">수량</th><th class="num">단가</th><th>근거</th><th>기록</th></tr></thead>
  <tbody><tr><td class="muted">—</td><td>기산 전 보유</td><td class="num">{sec['qty']}</td>
  <td class="num">—</td><td class="muted small">체결일 미기록</td><td class="muted small">증빙 {esc(ev_refs)}</td></tr></tbody>
</table></div>
<div class="tiny" style="margin-top:8px">개시 이후 체결부터 날짜·수량·단가·수수료·근거·thesis 해시를 한 행으로 남깁니다.</div>
''', "trades")}
"""
    if cur:
        body = body  # 통화 분해는 위에서 이미 붙였다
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
    <div class="pm-meta">{esc(pm['period'])} · {esc(pm['status'])}</div>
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
        kind = {"seal": "봉인", "inception": "리밸런싱", "ips": "봉인"}.get(ev["type"], "기타")
        sealed = " sealed" if ev["type"] in ("seal", "ips") else ""
        tl.append(f"""<li class="{sealed.strip()}" data-kind="{kind}">
  <div class="when">{esc(ev['date'])}</div>
  <h3>{esc(ev['title'])}</h3>
  <p>{esc(ev['text'])}</p>
</li>""")
    tx_rows = "".join(
        f"""<tr><td>{esc(t['trade_date'])}</td><td>{esc(t['account'])}</td><td>{esc(t['ticker'])}</td>
        <td>{esc(t['side'])}</td><td class="num">{t['qty']}</td><td class="num">{C.num(t['price_local'])}</td>
        <td class="num">{C.num(t['net_krw'])}</td><td>{esc((t.get('note') or '')[:40])}</td></tr>"""
        for t in d["transactions"])
    no_tx = not d["transactions"]
    if no_tx:
        tx_rows = ('<tr><td colspan="8" class="muted">체결 기록 없음 — 기산일 이후 매매 0건. 표가 빈 것은 기록이 없기 때문이며, 채우지 않습니다.</td></tr>')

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

<div class="subhead"><b>체결</b><span>개시 이후</span></div>
<div class="tbl-wrap hint">
<table class="tbl stick">
  <caption>원장(ledger/transactions.jsonl)에서 그대로 읽은 행입니다. append-only이며 수정은 정정 행 추가로만 합니다.</caption>
  <thead><tr><th>날짜</th><th>계좌</th><th>종목</th><th>구분</th><th class="num">수량</th>
  <th class="num">단가</th><th class="num">금액</th><th>근거</th></tr></thead>
  <tbody>{tx_rows}</tbody>
</table>
</div>
<div class="callout" id="filter-empty" hidden style="margin-top:10px">
  <b>개시 이후 체결 0건.</b> 기산일(2026-11-29) 이후 매매가 없습니다. 표가 비어 있는 것은 기록이 없기 때문이며, 채우지 않습니다.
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
    <span class="tk" style="display:block;font:10.5px var(--mono);color:var(--text-3);font-weight:400;margin-top:2px">{esc(c['note'])}</span></td>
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

    raw_hash = {"0.1": (ips.get("supersedes") or {}).get("sha256"),
                str(ips["version"]): d.get("ips_hash")}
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
          <span style="display:block;font-size:10.5px;color:var(--text-3);margin-top:2px">{esc(item.get('ots') or '—')}</span></td>
          <td class="mono h-sm">{esc(C.short_hash(item.get('digest'), 12))}</td>
          <td class="small nowrap">{esc(kst(item.get('submitted_at')))}</td>
          <td>{badge}</td></tr>""")
    ips_seal = "".join(ips_rows)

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
    if sup:
        s0 = sup[0]
        superseded_row = (f'<tr><td class="muted small nowrap">교체된 제출</td>'
                          f'<td class="small">{esc(kst(s0.get("submitted_at")))} 제출본은 메타데이터 표기(증권사 앱명) 때문에 '
                          f'숫자를 바꾸지 않고 다시 제출했습니다. 이전 증명은 '
                          f'<span class="mono">{esc(C.short_hash(s0.get("digest"), 12))}</span> 로 보관합니다.</td></tr>')
    else:
        superseded_row = ""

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
  <b>비중·섹터 상한 없음.</b> v{esc(ips['version'])}은 확신 있는 소수 종목 집중 투자를 원칙으로 한다.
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
        {superseded_row}
      </tbody>
    </table>
  </div>
  <div class="card">
    <div class="card-head"><h3>캘린더</h3><div class="aside">3곳 동시 제출</div></div>
    <table class="tbl"><tbody>{ots_atts}</tbody></table>
    <p class="tiny" style="margin:10px 0 0">제출 직후에는 '캘린더 접수' 상태입니다. 캘린더가 비트코인 블록에 커밋하면
    블록 높이로 승격되고, 그때부터 사후 수정이 불가능한 시점 증명이 됩니다.</p>
  </div>
</div>
<div class="subhead"><b>IPS 봉인</b><span>버전별 해시 · 버전은 지우지 않습니다</span></div>
<div class="tbl-wrap"><table class="tbl">
  <caption>IPS를 고칠 때마다 새 파일로 봉인하고, 이전 버전 파일과 증명을 그대로 남깁니다. 바뀐 사실은 해시 차이로 확인됩니다.</caption>
  <thead><tr><th>대상 파일</th><th class="h-sm">sha256</th><th>제출 (KST)</th><th>상태</th></tr></thead>
  <tbody>{ips_seal}</tbody>
</table></div>
<div class="tiny" style="margin-top:8px">현재 버전 파일 <span class="mono">{d['ips_file']}</span>의 해시는 위 표의 '현재' 항목과 같습니다.</div>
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
    <tr><td>체결 기록</td><td>—</td><td class="num">—</td>
      <td class="muted small">개시 이후 {len(d['transactions'])}건</td></tr>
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
  <li><span class="n">3</span><span>봉인 지연: 체결 → 원장 기록 → 제출까지의 시간을 표로 남깁니다. 기산 시점에는 체결 0건입니다.</span></li>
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
  두 소스가 일치할 때만 '확인'으로 올리고, 어긋나면 화면에 '교차검증 대기'를 붙입니다.</p>
</div>
''', "method")}

{section("데이터 한계", "숨기지 않고 먼저 씁니다", f'<ul class="notes">{limits}</ul>', "limits")}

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
# 소개 (/about)
# --------------------------------------------------------------------------- #
def render_about(d: dict, base: str) -> str:
    body = f"""
<div class="doc-head">
  <div>
    <p class="eyebrow">About · 기록의 조건</p>
    <h1>운용자 · 운용 제약</h1>
    <div class="sub">기록의 조건 — 운용자 · 제약 · 공개 범위</div>
  </div>
</div>

<div class="grid2" style="margin-top:18px">
  <div class="card">
    <div class="card-head"><h3>운용자</h3><div class="aside">이동훈</div></div>
    <div class="prose">
      <p>성균관대학교 글로벌경영학과 재학(휴학 중). 공군 현역 복무 2026.05–2028.02.</p>
      <p>기록의 목적: 무엇을 들고 있는지보다, 어떤 규칙으로 판단했고 그 판단을 나중에 반박할 수 있는지.
      매매가 없어도 판단의 근거와 원장의 시점이 남는다.</p>
    </div>
  </div>
  <div class="card">
    <div class="card-head"><h3>운용 제약</h3><div class="aside">IPS-7 · 사실</div></div>
    <div class="prose">
      <ul>
        <li>평일 <b>11:30–21:30</b>(KST)에만 접속할 수 있습니다.</li>
        <li>매매는 <b>모바일 앱</b>으로만 합니다.</li>
        <li>장중 대응이 불가능해 회전율이 낮고 판단이 느립니다.</li>
      </ul>
      <p>단점: 급락 대응 불가, 호가 확인 불가. 장점: 강제된 장기 시야, 기록이 판단보다 앞서지 않음.
      이 기록은 그 조건 위에서 읽어야 한다.</p>
    </div>
  </div>
</div>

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
<div class="prose">
  <p>화면의 모든 숫자는 <span class="mono">ledger/</span>의 원장에서 스크립트로 다시 계산됩니다. 화면은 계산하지 않고,
  계산 결과를 문자열로 옮기기만 합니다. 손으로 입력한 숫자는 0개입니다.</p>
</div>
<div class="card"><pre class="mono" style="margin:0;white-space:pre-wrap;font-size:11.5px;line-height:1.7">python3 build/compute.py --seal   # 원장 → 일별 스냅샷(해시 체인) + 파생 데이터
python3 build/render.py           # 파생 데이터 → 정적 사이트
python3 verify.py                 # 원장 → 스냅샷 → 화면 전 구간 재계산 대조</pre></div>
<div class="notes" style="margin-top:12px">
  <li><span class="n">1</span><span>저장소는 모의펀드 기록과 코드·데이터·커밋 이력을 공유하지 않습니다.</span></li>
  <li><span class="n">2</span><span>공개 저장소와 Pages 주소는 배포 단계에서 연결합니다. 현재 빌드는 로컬에서 완결됩니다.</span></li>
</div>
''', "repro")}
"""
    return shell(d, base, f"운용자 · 운용 제약 · {d['as_of']}",
                 "운용자 소개, 운용 제약(접속 시간·모바일·저회전), 공개 범위와 재현 방법.",
                 "about/index.html", body)


# --------------------------------------------------------------------------- #
# 팩트시트 (A4 1장)
# --------------------------------------------------------------------------- #
def render_factsheet(d: dict, base: str) -> str:
    """A4 1장 팩트시트. 문서 본문은 build/factsheet_html.py 에 있다(공시체 레이아웃)."""
    return factsheet_html.render(d, base)


# --------------------------------------------------------------------------- #
def build() -> None:
    d = C.read_json(C.DERIVED / f"{C.INCEPTION_DATE}.json")
    out = C.SITE
    if out.exists():
        shutil.rmtree(out)
    (out / "assets").mkdir(parents=True, exist_ok=True)
    for f in ASSETS.iterdir():
        if f.is_file():
            shutil.copy2(f, out / "assets" / f.name)

    pages = {
        "index.html": render_index(d, ""),
        "holdings/index.html": render_holdings(d, "../"),
        "journal/index.html": render_journal(d, "../"),
        "ips/index.html": render_ips(d, "../"),
        "about/index.html": render_about(d, "../"),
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
    build()

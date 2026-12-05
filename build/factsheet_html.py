#!/usr/bin/env python3
"""팩트시트(A4 1장) HTML — 운용사 공시체 레이아웃.

숫자는 build/derived/{기산일}.json 에서 그대로 옮긴다(화면은 계산하지 않는다).
문체는 공시체: 명사형 라벨과 단정한 짧은 문장, 설명하는 말투(∼한다·∼합니다) 없음.
레이아웃·서체는 build/assets/factsheet.css 가 갖는다.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402
import html  # noqa: E402

BUCKET_COLORS = {"memory_semis": "#2f5d7c", "semi_equipment_parts": "#5c7a56",
                 "us_platform": "#8a6d8f", "cash": "#b9b6ab"}
SITE_NAME = "이동훈 · 개인 계좌 운용 기록"


def esc(s) -> str:
    return html.escape(str(s), quote=True)


def cls_of(v) -> str:
    if v is None or v == 0:
        return ""
    return "pos" if v > 0 else "neg"


def render(d: dict, base: str = "") -> str:
    t = d["totals"]
    con = d["concentration"]
    perf = d["performance"]
    seal = d["seal"]
    accounts = [a for a in d["accounts"] if a["total_krw"]]
    dec = d["currency_decomposition"]

    tx = d.get("transactions", [])
    n_tx = len(tx)
    flows = d.get("cash_flows", [])
    n_cf = len([f for f in flows if f.get("kind") in ("deposit", "withdraw", "dividend", "interest")])
    n_tr = len([f for f in flows if f.get("kind") == "transfer"]) // 2
    adjs = [f for f in flows if f.get("kind") == "adjustment" and (f.get("date") or "") <= d["as_of"]]
    adj_txt = (" 원인 미확정 정산 차액 "
               + ", ".join(f"{a['date'][5:]} {C.signed(float(a['amount_krw']))}원" for a in adjs)
               + "은 수익으로 반영.") if adjs else ""
    fees = sum((x.get("fee_krw") or 0) + (x.get("tax_krw") or 0) for x in tx)
    traded = sum(abs(float(x.get("net_krw", 0))) for x in tx)
    turnover = traded / t["nav_krw"] * 100 if t["nav_krw"] else 0.0
    twr = next((x["port_pct"] for x in perf["periods"] if x["label"] == "개시 이후"), None)
    latest_row = perf["series"][-1]
    bench_cum = latest_row.get("bench_cum_pct")
    bench_diff = (latest_row["twr_cum_pct"] - bench_cum) if bench_cum is not None else None
    reached = [x["label"] for x in perf["periods"] if x["available"] and x["label"] != "개시 이후"]
    if perf["sample"]["days"] <= 1:
        perf_note = (f"기산일 1일 — 1개월·3개월·YTD·1년은 기간 미도달. "
                     f"벤치마크는 {perf['benchmark_first_expected']} 첫 종가부터 산출.")
    else:
        perf_note = (f"표본 {perf['sample']['days']}일 · 누적 {C.pct(latest_row['twr_cum_pct'])}%."
                     + (" 도달: " + "·".join(reached) + "." if reached else " 기간 미도달.")
                     + (" 벤치마크 일별 50:50 복원." if bench_cum is not None else ""))
    yr = d["as_of"][:4]
    ytd = latest_row["twr_cum_pct"]
    pre = d.get("preinception") or {}
    life = pre.get("broker_lifetime") or {}
    pre_meta = pre.get("items_meta") or {}

    # ── 핵심 지표 ──────────────────────────────────────────────────────────
    nav_rows = [
        ("주식 / 현금성 자산", f"{C.num(t['equity_krw'])} / {C.num(t['cash_krw'])}"),
        ("주식 매입원가 / 평가손익", f"{C.num(t['cost_krw'])} / {C.signed(t['pnl_krw'])}"),
        ("보유분 수익률 (평단)", f"{C.pct(t['return_pct'])}%"),
        ("누적 TWR (개시 이후)", f"{C.pct(twr)}%" if twr is not None else "—"),
        ("계좌 통산 손익 (출범 전 포함)",
         (f"{C.signed(life['amount_krw'])}원 · {C.pct(life['return_pct'])}%") if life else "—"),
        ("벤치마크 대비", (f"{C.pct(bench_diff)}%p" if bench_diff is not None else "—")),
        ("Top1 / Top3", f"{C.pct(con['top1_nav_pct'], 2, False)}% / {C.pct(con['top3_nav_pct'], 2, False)}%"),
        ("반도체·AI 하드웨어", f"{C.pct(con['semis_chain_nav_pct'], 2, False)}%"),
        ("회전율 (개시 이후)", f"{C.pct(turnover, 2, False)}% · 체결 {n_tx}건"),
    ]
    nav_kv = "".join(
        f'<tr><td class="k">{esc(k)}</td><td class="n">{v}</td></tr>' for k, v in nav_rows)

    # ── 섹터 배분 ──────────────────────────────────────────────────────────
    alloc_rows = []
    for b in d["buckets"]:
        w = b["weight_nav_pct"]
        alloc_rows.append(
            f'<tr><td class="lab">{esc(b["label"])}</td>'
            f'<td class="bar"><span class="fs-bar"><i style="width:{w:.2f}%;'
            f'background:{BUCKET_COLORS[b["key"]]}"></i></span></td>'
            f'<td class="val">{C.pct(w, 2, False)}</td></tr>')
    cash = d["cash_bucket"]
    alloc_rows.append(
        f'<tr><td class="lab">{esc(cash["label"])}</td>'
        f'<td class="bar"><span class="fs-bar"><i style="width:{cash["weight_nav_pct"]:.2f}%;'
        f'background:{BUCKET_COLORS["cash"]}"></i></span></td>'
        f'<td class="val">{C.pct(cash["weight_nav_pct"], 2, False)}</td></tr>')
    alloc_rows.append('<tr class="sum"><td class="lab">합계</td><td class="bar"></td>'
                      '<td class="val">100.00</td></tr>')

    # ── 계좌 ────────────────────────────────────────────────────────────────
    acct_rows = "".join(
        f'<tr><td>{esc(a["label"])}' + (f'<span class="tk">주식 {C.num(a["equity_krw"])}</span>' if a["equity_krw"] else '') + '</td>'
        f'<td class="n">{C.num(a["total_krw"])}</td>'
        f'<td class="n">{C.pct(a["weight_pct"], 2, False)}%</td>'
        f'<td class="n">{C.pct(a["return_pct"], 2) + "%" if a["return_pct"] is not None else "—"}</td>'
        f'</tr>' for a in accounts)

    # ── 보유 종목 ───────────────────────────────────────────────────────────
    def _usd_cell(sec: dict) -> str:
        """해외 종목 수익률 칸. 당일 체결분을 체결가로 평가한 날은 USD 수익률을 만들지 않는다."""
        if sec["currency"] != "USD":
            return (f'<td class="n {cls_of(sec["return_pct"])}">{C.pct(sec["return_pct"], 2)}%'
                    f'<span class="cur">KRW</span></td>')
        row = next((x for x in dec if x["ticker"] == sec["ticker"]), None)
        local = row["return_local_pct"] if row else (sec["price_local"] / sec["avg_price_local"] - 1) * 100
        if row and row.get("trade_date") == d["as_of"]:
            label = "체결가 평가"
        else:
            label = f'{C.pct(local, 2)}%<span class="cur">USD</span>'
        return (f'<td class="n {cls_of(sec["return_pct"])}">{label}'
                f' · {C.pct(sec["return_pct"], 2)}%<span class="cur">KRW</span></td>')

    hold_rows = "".join(
        f'<tr><td>{esc(s["name"])}<span class="tk">{esc(s["ticker"])}</span></td>'
        f'<td class="n">{C.pct(s["weight_nav_pct"], 2, False)}%</td>'
        + _usd_cell(s)
        + f'<td class="n {cls_of(s["contribution_pct"])}">{C.pct(s["contribution_pct"], 2)}%p</td>'
        f'</tr>' for s in d["securities"])
    hold_rows += (
        f'<tr><td>현금성 자산<span class="tk">종합·ISA 예수금</span></td>'
        f'<td class="n">{C.pct(con["cash_weight_pct"], 2, False)}%</td>'
        f'<td class="n muted">—</td><td class="n">0.00%p</td></tr>')
    hold_rows += (
        f'<tr class="sum"><td>합계</td><td class="n">100.00%</td>'
        f'<td class="n muted">—</td>'
        f'<td class="n">{C.pct(t["return_pct"], 2)}%p</td></tr>')

    # ── 수익률 기간표 ───────────────────────────────────────────────────────
    period_rows = ""
    for p in perf["periods"]:
        period_rows += (
            f'<tr><td>{esc(p["label"])}</td>'
            f'<td class="n">{C.pct(p["port_pct"]) + "%" if p["port_pct"] is not None else "—"}</td>'
            f'<td class="n muted">{C.pct(p["bench_pct"]) + "%" if p["bench_pct"] is not None else "—"}</td>'
            f'<td class="n muted">{C.pct(p["diff_pp"]) + "%p" if p["diff_pp"] is not None else "—"}</td></tr>')

    # ── 월별 수익률 (2026) ──────────────────────────────────────────────────
    by_month = {m["month"]: m for m in perf["monthly"]}
    heat_cells = ""
    for i in range(1, 13):
        m = by_month.get(f"{d['as_of'][:4]}-{i:02d}")
        if m is None:
            heat_cells += '<td>·</td>'
        else:
            heat_cells += f'<td class="on">{C.pct(m["twr_pct"], 2)}</td>'

    # ── 원칙·검증 ───────────────────────────────────────────────────────────
    ips_version = esc(d["ips"]["version"])
    # 해외(USD) 보유 — 종목별 통화 분해. 특정 종목에 기대지 않고 원장에서 나온 행을 그대로 쓴다.
    dec = d["currency_decomposition"]
    usd_secs = [s for s in d["securities"] if s["currency"] == "USD"]
    cur = dec[0] if dec else None
    sec_cost = sum(s["cost_krw"] for s in usd_secs)
    sec_pnl = sum(s["pnl_krw"] for s in usd_secs)
    cur_split = " · ".join(
        f"{x['name']} {x['qty']}주({'체결 ' + x['trade_date'] if x.get('trade_date') else '기산 전'}): 주가 {C.signed(x['price_effect_krw'])}"
        f" · 환율 {C.signed(x['fx_effect_krw'])} = {C.signed(x['total_effect_krw'])}원(원화 {C.pct(x['return_krw_pct'], 2)}%)"
        for x in dec) or "해외 보유 없음"
    cur_mix = (" · ".join(
        f"{x['name']} {x['qty']}주({'체결 ' + x['trade_date'] if x.get('trade_date') else '기산 전'}): USD {C.pct(x['return_local_pct'], 2)}%, 원화 {C.pct(x['return_krw_pct'], 2)}%"
        for x in dec) + ".") or "해외 보유 없음."
    cur_fx_txt = " · ".join(
        f"{x['ticker']} {C.num(x['fx_buy'], 2)}원" for x in dec) or "—"
    best = max(d["securities"], key=lambda x: x["contribution_pct"])
    worst = min(d["securities"], key=lambda x: x["contribution_pct"])
    isa_lot = next(p for p in d["positions"] if p["account"] == "ACCT_ISA" and p["ticker"] == "000660")
    isa_sec = next(x for x in d["securities"] if x["ticker"] == "000660")
    usd_w = sum(x["weight_nav_pct"] for x in d["securities"] if x["currency"] == "USD")
    krw_w = 100.0 - usd_w
    snap = C.short_hash(seal.get("snapshot_hash"), 8)
    ips_hash = C.short_hash(d.get("ips_hash"), 8)
    # 봉인 상태 문구는 manifest의 실제 상태를 따라간다(접수 → 비트코인 블록 확정).
    _block = seal.get("bitcoin_block")
    _ncal = len(seal.get("attestations", []))
    if seal.get("ots_status") == "bitcoin" and _block:
        seal_head = f"OpenTimestamps · 비트코인 블록 #{_block:,}"
        seal_state = f"캘린더 {_ncal}곳 · 블록 #{_block:,} 확정"
    elif seal.get("ots_status") == "pending":
        seal_head = f"OpenTimestamps 접수 · 캘린더 {_ncal}곳"
        seal_state = f"캘린더 {_ncal}곳 · 블록 대기"
    else:
        seal_head = "OpenTimestamps · 제출 없음"
        seal_state = "미제출"

    return f"""<!doctype html>
<html lang="ko" data-theme="light" data-colors="kr">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>팩트시트 · {SITE_NAME} · {d['as_of']}</title>
<link rel="stylesheet" href="{base}assets/site.css">
<link rel="stylesheet" href="{base}assets/factsheet.css">
</head>
<body class="fs">
<div class="fs-mobilebar">
  <a href="{base}index.html">← 요약</a>
  <a href="{base}factsheet.pdf">A4 PDF로 열기</a>
</div>
<main class="sheet">

  <header class="fs-head">
    <div class="fs-mark">DL</div>
    <div class="fs-title">
      <h1>이동훈 · 개인 계좌 운용 기록</h1>
      <div class="en">Donghoon Lee — Personal Equity Record · 개인 계좌 · 투자 권유 아님</div>
    </div>
    <div class="fs-date">
      <span class="tag">{d['as_of'][:4]}년 {int(d['as_of'][5:7])}월</span>
      <div class="asof">As of {d['as_of']} (KST)</div>
    </div>
  </header>

  <div class="fs-metaline">
    <span>기준일 <b>{d['as_of']}</b></span>
    <span>가격 <b>{d['price_date']} 종가</b></span>
    <span>통화 <b>KRW</b></span>
    <span>기준 <b>순보수 · 세전</b></span>
    <span>기산 <b>{d['inception']['date']} · NAV {C.num(d['inception']['nav_index_base'], 2)}</b></span>
    <span>봉인 <b>{seal_head}</b></span>
  </div>

  <div class="fs-body">
    <div class="fs-col">

      <section class="fs-sec">
        <h2>투자 목적 <span class="as">Investment Objective</span></h2>
        <p class="fs-lead">한국·미국 상장 주식 장기 집중 투자. 판정 벤치마크 <b>KOSPI200 50% + Nasdaq100(원화) 50%</b>,
        목표 3년 초과. 단기 절대수익 목표 없음. 계좌는 태그, 운용 단위는 통합 1개.</p>
      </section>

      <section class="fs-sec">
        <h2>운용 방침 <span class="as">Policy · IPS v{ips_version} 확정</span></h2>
        <table class="fs-policy">
          <tr><td class="k">유니버스</td><td class="v">KOSPI·KOSDAQ, NYSE·Nasdaq 보통주 (레버리지·파생·가상자산·비상장 제외)</td></tr>
          <tr><td class="k">집중도</td><td class="v">단일·Top3·섹터 상한 없음 · 같은 종목 계좌 합산 · 집중도 매일 공시</td></tr>
          <tr><td class="k">매매 규칙</td><td class="v">thesis 3축·Kill Switch 체결 후 24시간 내 기록 · −25%는 가설 재검토 · 현물 100%</td></tr>
          <tr><td class="k">운용 제약</td><td class="v">평일 11:30–21:30 접속 · 모바일 앱 매매 · 장중 대응 불가(저회전)</td></tr>
          <tr><td class="k">기록</td><td class="v">체결 24시간 내 원장 · 일별 스냅샷 해시 체인 · OpenTimestamps 봉인</td></tr>
        </table>
      </section>

      <section class="fs-sec">
        <h2>수익률 <span class="as">Performance · 일별 연결 TWR · 순보수·세전</span></h2>
        <table class="fs-tbl compact">
          <thead><tr><th>기간</th><th class="n">포트폴리오</th><th class="n">벤치마크</th><th class="n">차이</th></tr></thead>
          <tbody>{period_rows}</tbody>
        </table>
        <div class="fs-note-ref">{esc(perf_note)}</div>
      </section>

      <section class="fs-sec">
        <h2>월별 수익률 <span class="as">{yr} · 일별 TWR 연결 · %</span></h2>
        <table class="fs-heat">
          <tr><th class="y">연도</th><th>1</th><th>2</th><th>3</th><th>4</th><th>5</th><th>6</th><th>7</th><th>8</th><th>9</th><th>10</th><th>11</th><th>12</th></tr>
          <tr><td class="y">{yr}</td>{heat_cells}</tr>
        </table>
        <div class="fs-note-ref">{esc(', '.join(f"{m['month'][5:]}월 부분 월" for m in perf['monthly'] if m['partial']) or '완결 월만 표시')} · 연간 {C.pct(ytd, 2)}%.</div>
      </section>

      <section class="fs-sec">
        <h2>보유 종목 <span class="as">Holdings · 비중 = NAV 대비</span></h2>
        <table class="fs-tbl compact">
          <thead><tr><th>종목</th><th class="n">비중</th><th class="n">수익률</th><th class="n">기여도</th></tr></thead>
          <tbody>{hold_rows}</tbody>
        </table>
      </section>

      <section class="fs-sec">
        <h2>운용 기록 <span class="as">Commentary · {d['as_of']}</span></h2>
        <table class="fs-policy">
          <tr><td class="k">기산</td><td class="v">기산 전 보유 {con['positions']}포지션·{con['securities']}종목 · 이후 체결 {n_tx}건 · 외부 현금흐름 {n_cf}건{(' · 계좌 간 내부 이체 ' + str(n_tr) + '건(CF 제외)') if n_tr else ''}</td></tr>
          <tr><td class="k">기여</td><td class="v">최대 기여 {esc(best["name"])} {C.pct(best["contribution_pct"], 2)}%p, 최대 차감 {esc(worst["name"])} {C.pct(worst["contribution_pct"], 2)}%p (총 {C.pct(t["return_pct"], 2)}%p)</td></tr>
          <tr><td class="k">회고</td><td class="v">ISA SK하이닉스 {isa_lot["qty"]}주 {C.pct(isa_lot["return_pct"], 2)}% — 계좌 분산 보유로 통합 노출 {C.pct(isa_sec["weight_nav_pct"], 2, False)}% 확대(IPS-3)</td></tr>
        </table>
      </section>

      <section class="fs-sec">
        <h2>비용·세제 <span class="as">Fees · Tax</span></h2>
        <table class="fs-policy">
          <tr><td class="k">수익률 기준</td><td class="v">순보수(Net of Fees)·세전. 기산 체결 수수료 미기록. ISA 중개형 — 세후 관점은 실현 시점 과세</td></tr>
          <tr><td class="k">거래·환율</td><td class="v">기산 이후 체결 {n_tx}건, 수수료·세금 {C.num(fees)}원 · 매매기준율 {d['fx']['rate']:,.2f}원 · USD 매입환율 {esc(cur_fx_txt)}. 해외 양도세는 확정 전 추정하지 않음</td></tr>
        </table>
      </section>

    </div>

    <div class="fs-col">

      <section class="fs-sec">
        <h2>핵심 지표 <span class="as">Key Facts</span></h2>
        <div class="fs-nav">
          <div class="lab">총 운용자산 (NAV)</div>
          <div class="val">{C.num(t['nav_krw'])}<span class="u">원</span></div>
          <div class="fs-split">
            <i style="width:{t['equity_weight_pct']:.2f}%;background:#2f5d7c"></i>
            <i style="width:{t['cash_weight_pct']:.2f}%;background:#b9b6ab"></i>
          </div>
          <div class="sub">주식 {C.num(t['equity_krw'])} ({C.pct(t['equity_weight_pct'], 2, False)}%) · 현금성 자산 {C.num(t['cash_krw'])} ({C.pct(t['cash_weight_pct'], 2, False)}%)</div>
        </div>
        <table class="fs-kv">{nav_kv}</table>
      </section>

      <section class="fs-sec">
        <h2>섹터 배분 <span class="as">Sector Allocation · 반도체 = 메모리+장비</span></h2>
        <table class="fs-alloc">{''.join(alloc_rows)}</table>
      </section>

      <section class="fs-sec">
        <h2>계좌 <span class="as">Accounts · 성과는 통합 기준</span></h2>
        <table class="fs-tbl acct">
          <thead><tr><th>계좌</th><th class="n">순자산</th><th class="n">비중</th><th class="n">주식 수익률</th></tr></thead>
          <tbody>{acct_rows}</tbody>
        </table>
        <div class="fs-note-ref">잔고 0원 계좌(금현물)는 표기 제외.</div>
      </section>

      <section class="fs-sec">
        <h2>리스크 지표 <span class="as">Risk · 표본 1일</span></h2>
        <p class="fs-quiet">변동성·최대 낙폭·베타·샤프·소르티노·정보비율은 20거래일 누적 후 산출.
        기산일 단일 관측치로는 계산하지 않음(연율화 없음).</p>
      </section>

      <section class="fs-sec">
        <h2>통화 노출 <span class="as">Currency · 환헤지 미실시</span></h2>
        <table class="fs-alloc">
          <tr><td class="lab">KRW (국내 4종목 + 예수금)</td>
            <td class="bar"><span class="fs-bar"><i style="width:{krw_w:.2f}%;background:#2f5d7c"></i></span></td>
            <td class="val">{C.pct(krw_w, 2, False)}</td></tr>
          <tr><td class="lab">USD (미국 주식)</td>
            <td class="bar"><span class="fs-bar"><i style="width:{usd_w:.2f}%;background:#8a6d8f"></i></span></td>
            <td class="val">{C.pct(usd_w, 2, False)}</td></tr>
          <tr class="sum"><td class="lab">합계</td><td class="bar"></td><td class="val">100.00</td></tr>
        </table>
      </section>

      <section class="fs-sec">
        <h2>검증 <span class="as">Verification</span></h2>
        <table class="fs-kv">
          <tr><td class="k">스냅샷 sha256</td><td class="n mono">{snap}</td></tr>
          <tr><td class="k">IPS v{ips_version} sha256</td><td class="n mono">{ips_hash}</td></tr>
          <tr><td class="k">봉인 상태</td><td class="n">{seal_state}</td></tr>
          <tr><td class="k">재현</td><td class="n">원장·스냅샷 전 구간 재계산</td></tr>
        </table>
      </section>

    </div>
  </div>

  <footer class="fs-foot">
    <div class="fs-notes">
      <p><span class="h">산출 기준</span>
      <b>1)</b> 수익률: 일별 연결 TWR(r = (NAV − CF) ÷ 전일NAV − 1). 12개월 미만 연율화 없음.
      <b>2)</b> 비중: 총 운용자산(현금 포함) 대비. 기여도·평가손익: 보유주식 매입원가 대비. 분모 상이. 수익률 열은 국내 KRW, 해외는 현지통화(USD)·원화 병기.
      <b>3)</b> 가격: KRX·미국 정규장 종가 {d['price_date']}. 환율: {esc(d['fx'].get('source') or '기준환율')} {d['fx']['rate']:,.2f}원. 소스 불일치 시 '교차검증 대기'. 미국 정규장이 아직 마감 전인 날의 해외 보유분은 직전 정규장 종가로 평가하고, 그날 체결분은 체결가로 평가한다(시차가 만드는 인위적 손익 방지).
      <b>4)</b> 통화: (1+r_KRW) = (1+r_local) × (1+r_fx). {esc(cur_mix)} 주가효과 = (현재가−평단)×수량×기준환율, 환율효과 = 평단×수량×(기준환율−매입환율). 분해 — {esc(cur_split)}. 기여도·평가손익은 통합 종목 매입원가 {C.num(sec_cost)}원 기준이라 해외 평가손익 {C.signed(sec_pnl)}원(기여 {C.pct(sec_pnl / t['cost_krw'] * 100, 2)}%p)이다. 매입환율은 {esc(cur_fx_txt)}이며, 개시 이후 체결분은 브로커 매매일환율을 그대로 쓰고 기산 전 보유분만 잔고 원화매입금액에서 역산한 표시값이다. 환율효과는 기산 이후 변동분만 계산한다. 당일 체결분을 체결가로 평가한 종목은 주가효과·환율효과·원화수익률이 모두 0으로 표시된다. 수익률 열: 국내 KRW, 해외 현지통화·원화 병기.
      <b>5)</b> 한계: 기록 {perf['sample']['days']}일(기산일 이후), 기산 전 체결일 미기록, 기산 전 보유분의 매입환율은 잔고 원화매입금액에서 역산한 표시값.
      <b>6)</b> 봉인: 원장·스냅샷 sha256을 OpenTimestamps {len(seal.get('attestations', []))}개 캘린더에 제출(HTML 제외). 계좌번호 끝자리만 표기, 명세서 원본 비공개(sha256).
      <b>7)</b> 배당은 수령일 현금흐름으로 TWR 반영(재투자 가정 없음, 기산 이후 0건).{esc(adj_txt)} 환헤지 미실시(환노출 100%). {int(d['as_of'][5:7])}월은 부분 월(1일).
      <b>8)</b> 출범 전 기록: 기산 이전 계좌 통산 손익은 증권사 '내 투자수익' 화면값 {C.signed(life['amount_krw']) if life else '—'}원({C.pct(life['return_pct']) if life else '—'}%, 시간평잔)이다. {pre.get('period', {}).get('start', '—')}~{pre.get('period', {}).get('end', '—')} 매매 손익 내역 {pre_meta.get('rows', 0)}행은 원문 그대로 옮긴 참고 기록이며, 예수금·외화 잔액 증감이 섞여 있어 합계를 내지 않는다. 어느 쪽도 기산 NAV·TWR에 반영하지 않는다(별도 공시).
      </p>
      <p><span class="h">유의사항</span>
      본 자료는 개인 계좌의 운용 기록. 투자 권유 아님. 수익률은 일별 종가 기준 시간가중수익률(TWR), 순보수·세전.
      GIPS(Global Investment Performance Standards) 준수 주장 아님 — 개인 단일 계좌, 복합(composite) 미구성, 운용 기간 5년 미만.
      과거 성과는 미래 수익을 보장하지 않음.</p>
    </div>
    <div class="fs-footrow">
      <span>자료원: 자체 계좌 원장(ledger) {d['as_of']} 스냅샷 · 가격 {d['price_date']} 종가 · 환율 {d['fx']['rate']:,.2f}원 · OpenTimestamps 봉인</span>
      <span>IPS v{ips_version} · 스냅샷 <span class="mono">{snap}</span> · 캘린더 {len(seal.get('attestations', []))}곳 · 개시 이후 체결 {n_tx}건</span>
    </div>
  </footer>

</main>
</body>
</html>
"""

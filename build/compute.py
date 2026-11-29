#!/usr/bin/env python3
"""원장 → 일별 스냅샷 → 화면용 파생 데이터.

역할
  * ledger/ 의 체결·기산 보유·가격을 읽어 평가액·수익률·기여도·집중도·리스크를 계산한다.
  * `--seal` 을 주면 snapshots/{as_of}.json 을 해시 체인으로 만들어 쓴다(이미 있으면 대조만).
  * 결과는 build/derived/{as_of}.json 하나로 떨어지고, 화면(render.py)은 이 파일만 읽는다.
    숫자를 만드는 코드가 둘이 되지 않게 하려는 것이며, 화면은 계산하지 않는다.

사용
  python3 build/compute.py            # 계산만, 요약 출력
  python3 build/compute.py --seal     # 스냅샷 봉인 + 계산
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import OrderedDict
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

BUCKETS = OrderedDict([
    ("memory_semis", {"label": "메모리", "order": 1,
                      "desc": "DRAM·HBM·낸드 등 메모리 반도체"}),
    ("semi_equipment_parts", {"label": "반도체 장비·부품", "order": 2,
                              "desc": "장비·케이스·부품, 팹리스 IC"}),
    ("us_platform", {"label": "미국 플랫폼", "order": 3,
                     "desc": "미국 상장 플랫폼·광고"}),
])
SEMIS = {"memory_semis", "semi_equipment_parts"}
BUCKET_OF = {}  # ticker → bucket (원장에서 채운다)


# --------------------------------------------------------------------------- #
# 입력
# --------------------------------------------------------------------------- #
def load_inputs() -> dict:
    lots = C.read_jsonl(C.LEDGER / "holdings_inception.jsonl")
    prices = {r["ticker"]: r for r in
              C.read_jsonl(C.LEDGER / "prices" / f"{C.INCEPTION_DATE}.jsonl")
              if "ticker" in r}
    fx = next(r for r in
              C.read_jsonl(C.LEDGER / "prices" / f"{C.INCEPTION_DATE}.jsonl")
              if r.get("fx_pair") == "USDKRW")
    return {
        "lots": lots,
        "prices": prices,
        "fx": fx,
        "accounts": C.read_json(C.META / "accounts.json")["accounts"],
        "accounts_meta_at": C.read_json(C.META / "accounts.json").get("captured_at"),
        "ips": C.read_json(C.META / "ips.json"),
        "benchmarks": C.read_json(C.META / "benchmarks.json"),
        "journal": C.read_json(C.META / "journal.json"),
        "evidence": C.read_json(C.META / "evidence.json"),
        "disclosures": parse_disclosures(C.META / "disclosures.md"),
        "theses": {p.stem: C.read_json(p) for p in sorted((C.META / "theses").glob("*.json"))},
        "transactions": C.read_jsonl(C.LEDGER / "transactions.jsonl"),
        "cash_flows": C.read_jsonl(C.LEDGER / "cash_flows.jsonl"),
    }


def parse_disclosures(path: Path) -> dict:
    """`## key` 로 나뉜 마크다운 → {key: 본문}."""
    out: dict[str, str] = {}
    key = None
    buf: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            if key:
                out[key] = "\n".join(buf).strip()
            key, buf = line[3:].strip(), []
        elif key:
            buf.append(line)
    if key:
        out[key] = "\n".join(buf).strip()
    return out


# --------------------------------------------------------------------------- #
# 평가
# --------------------------------------------------------------------------- #
def value_positions(inp: dict) -> list[dict]:
    """lot 단위 평가. 원화 종목은 수량×종가, 해외는 수량×USD종가×기준환율."""
    fx = inp["fx"]["rate"]
    rows = []
    for lot in inp["lots"]:
        BUCKET_OF[lot["ticker"]] = lot["bucket"]
        price = inp["prices"][lot["ticker"]]
        if lot["currency"] == "KRW":
            value = lot["qty"] * price["close"]
            usd_value = None
        else:
            usd_value = round(lot["qty"] * price["close"], 2)
            value = round(usd_value * fx)
        pnl = value - lot["cost_krw"]
        rows.append({
            **{k: lot[k] for k in ("lot_id", "account", "ticker", "name", "market",
                                   "currency", "bucket", "qty", "cost_krw",
                                   "avg_price_local", "evidence_ref")},
            "price_local": price["close"],
            "price_date": price["price_date"],
            "price_source": price["source"],
            "price_crosscheck": price["crosscheck"],
            "value_usd": usd_value,
            "value_krw": value,
            "pnl_krw": pnl,
            "return_pct": pnl / lot["cost_krw"] * 100,
        })
    return rows


def aggregate(positions: list[dict], accounts: list[dict], fx_rate: float) -> dict:
    equity = sum(p["value_krw"] for p in positions)
    cash = sum(a["cash_krw"] for a in accounts)
    nav = equity + cash
    cost = sum(p["cost_krw"] for p in positions)
    pnl = equity - cost

    for p in positions:
        p["weight_nav_pct"] = p["value_krw"] / nav * 100
        p["weight_equity_pct"] = p["value_krw"] / equity * 100
        p["contribution_pct"] = p["pnl_krw"] / cost * 100

    # 통합 종목
    securities = []
    for ticker, group in group_by(positions, "ticker").items():
        qty = sum(p["qty"] for p in group)
        sec_cost = sum(p["cost_krw"] for p in group)
        sec_value = sum(p["value_krw"] for p in group)
        sec_pnl = sec_value - sec_cost
        securities.append({
            "ticker": ticker,
            "name": group[0]["name"],
            "market": group[0]["market"],
            "currency": group[0]["currency"],
            "bucket": group[0]["bucket"],
            "bucket_label": BUCKETS[group[0]["bucket"]]["label"],
            "qty": qty,
            "cost_krw": sec_cost,
            "value_krw": sec_value,
            "pnl_krw": sec_pnl,
            "return_pct": sec_pnl / sec_cost * 100,
            "avg_price_krw": sec_cost / qty,
            "avg_price_local": (sec_cost / qty) if group[0]["currency"] == "KRW"
                               else sum(p["avg_price_local"] * p["qty"] for p in group) / qty,
            "price_local": group[0]["price_local"],
            "weight_nav_pct": sec_value / nav * 100,
            "weight_equity_pct": sec_value / equity * 100,
            "contribution_pct": sec_pnl / cost * 100,
            "accounts": sorted({p["account"] for p in group}),
            "lots": [p["lot_id"] for p in group],
            "opened_before_inception": all(p.get("opened_before_inception", False) for p in group),
            "price_crosscheck": group[0]["price_crosscheck"],
        })
    securities.sort(key=lambda s: s["value_krw"], reverse=True)

    # 계좌
    acct_rows = []
    for a in accounts:
        lots = [p for p in positions if p["account"] == a["id"]]
        a_equity = sum(p["value_krw"] for p in lots)
        a_cost = sum(p["cost_krw"] for p in lots)
        a_pnl = a_equity - a_cost
        acct_rows.append({
            "id": a["id"], "label": a["label"], "kind": a["kind"],
            "display_no": a["display_no"], "cash_kind": a["cash_kind"],
            "equity_krw": a_equity, "cash_krw": a["cash_krw"],
            "total_krw": a_equity + a["cash_krw"],
            "cost_krw": a_cost, "pnl_krw": a_pnl,
            "return_pct": (a_pnl / a_cost * 100) if a_cost else None,
            "weight_pct": (a_equity + a["cash_krw"]) / nav * 100,
            "positions": len(lots),
            "evidence_ref": a["evidence_ref"],
            "note": a.get("note", ""),
        })

    # 버킷
    buckets = []
    for key, meta in BUCKETS.items():
        grp = [p for p in positions if p["bucket"] == key]
        b_value = sum(p["value_krw"] for p in grp)
        b_cost = sum(p["cost_krw"] for p in grp)
        buckets.append({
            "key": key, "label": meta["label"], "desc": meta["desc"], "order": meta["order"],
            "value_krw": b_value, "cost_krw": b_cost, "pnl_krw": b_value - b_cost,
            "return_pct": ((b_value - b_cost) / b_cost * 100) if b_cost else None,
            "weight_nav_pct": b_value / nav * 100,
            "weight_equity_pct": b_value / equity * 100,
            "contribution_pct": (b_value - b_cost) / cost * 100,
            "tickers": [p["ticker"] for p in grp],
        })
    cash_bucket = {"key": "cash", "label": "현금·CMA", "desc": "예수금·CMA", "order": 4,
                   "value_krw": cash, "cost_krw": cash, "pnl_krw": 0, "return_pct": None,
                   "weight_nav_pct": cash / nav * 100, "weight_equity_pct": None,
                   "contribution_pct": 0.0, "tickers": []}

    semis_value = sum(p["value_krw"] for p in positions if p["bucket"] in SEMIS)
    top = sorted(securities, key=lambda s: s["value_krw"], reverse=True)
    concentration = {
        "positions": len(positions),
        "securities": len(securities),
        "top1_nav_pct": top[0]["weight_nav_pct"],
        "top3_nav_pct": sum(s["weight_nav_pct"] for s in top[:3]),
        "top1_equity_pct": top[0]["weight_equity_pct"],
        "top3_equity_pct": sum(s["weight_equity_pct"] for s in top[:3]),
        "top1_ticker": top[0]["ticker"],
        "semis_chain_nav_pct": semis_value / nav * 100,
        "semis_chain_equity_pct": semis_value / equity * 100,
        "cash_weight_pct": cash / nav * 100,
        "equity_weight_pct": equity / nav * 100,
    }

    return {
        "equity_krw": equity, "cash_krw": cash, "nav_krw": nav,
        "cost_krw": cost, "pnl_krw": pnl, "return_pct": pnl / cost * 100,
        "equity_weight_pct": equity / nav * 100,
        "cash_weight_pct": cash / nav * 100,
        "positions": positions, "securities": securities, "accounts": acct_rows,
        "buckets": buckets, "cash_bucket": cash_bucket, "concentration": concentration,
        "fx_rate": fx_rate,
    }


def group_by(rows: list[dict], key: str) -> dict:
    out: dict = OrderedDict()
    for r in rows:
        out.setdefault(r[key], []).append(r)
    return out


# --------------------------------------------------------------------------- #
# 통화 분해
# --------------------------------------------------------------------------- #
def currency_decomposition(positions: list[dict], total_cost: float) -> list[dict]:
    rows = []
    for p in positions:
        if p["currency"] == "KRW":
            continue
        lot = next(l for l in C.read_jsonl(C.LEDGER / "holdings_inception.jsonl")
                   if l["lot_id"] == p["lot_id"])
        actual_cost = lot.get("cost_krw_actual", p["cost_krw"])
        price_effect = p["value_krw"] - p["cost_krw"]        # 주가(USD) 효과
        fx_effect = p["cost_krw"] - actual_cost               # 매입환율→기준환율
        total = p["value_krw"] - actual_cost                  # 실제 지출 대비
        rows.append({
            "ticker": p["ticker"], "name": p["name"], "lot_id": p["lot_id"],
            "qty": p["qty"],
            "avg_price_usd": lot["avg_price_local"], "last_price_usd": p["price_local"],
            "fx_buy": lot["fx_buy"], "fx_base": None,
            "cost_usd": lot["cost_usd"], "value_usd": p["value_usd"],
            "cost_krw_broker": p["cost_krw"], "cost_krw_actual": actual_cost,
            "value_krw": p["value_krw"],
            "price_effect_krw": price_effect,
            "fx_effect_krw": fx_effect,
            "total_effect_krw": total,
            "return_local_pct": (p["price_local"] / lot["avg_price_local"] - 1) * 100,
            "return_fx_pct": (p["value_krw"] / (p["value_usd"] * lot["fx_buy"]) - 1) * 100,
            "return_krw_pct": total / actual_cost * 100,
            "contribution_pct": total / total_cost * 100,
        })
    return rows


# --------------------------------------------------------------------------- #
# 성과(일별 연결 TWR)
# --------------------------------------------------------------------------- #
def load_snapshots() -> list[dict]:
    snaps = []
    for p in sorted(C.SNAPSHOTS.glob("*.json")):
        snaps.append(C.read_json(p))
    return sorted(snaps, key=lambda s: s["as_of"])


def performance(snaps: list[dict], benchmarks: dict) -> dict:
    base = snaps[0]["nav"]["nav_krw"] if snaps else None
    series = []
    for s in snaps:
        idx = s["nav"]["nav_krw"] / base * C.NAV_INDEX_BASE
        series.append({
            "date": s["as_of"],
            "nav_krw": s["nav"]["nav_krw"],
            "nav_index": idx,
            "twr_cum_pct": (idx / C.NAV_INDEX_BASE - 1) * 100,
            "bench_index": None,
            "bench_cum_pct": None,
        })
    for i, row in enumerate(series):
        row["twr_daily_pct"] = None if i == 0 else (row["nav_index"] / series[i - 1]["nav_index"] - 1) * 100

    latest = series[-1]
    n = len(series)
    periods = []
    for label, target in (("1개월", 30), ("3개월", 91), ("YTD", None), ("1년", 365)):
        periods.append({
            "label": label, "port_pct": None, "bench_pct": None, "diff_pp": None,
            "available": False,
            "note": "기록 없음" if n < 2 else "기간 미도달",
        })
    periods.append({
        "label": "개시 이후", "port_pct": latest["twr_cum_pct"], "bench_pct": None,
        "diff_pp": None, "available": True, "note": f"기록 {n}일",
    })

    # 월별 상세 — 기산월은 부분월
    monthly = []
    for s in snaps:
        ym = s["as_of"][:7]
        row = next((m for m in monthly if m["month"] == ym), None)
        if row is None:
            monthly.append({"month": ym, "begin_nav": None, "inflow": 0, "outflow": 0,
                            "dividend": 0, "end_nav": s["nav"]["nav_krw"],
                            "twr_pct": 0.0, "bench_pct": None, "excess_pp": None,
                            "trades": 0, "partial": True, "days": 1})
        else:
            row["end_nav"] = s["nav"]["nav_krw"]
            row["days"] += 1
            row["twr_pct"] = (s["nav"]["nav_krw"] / row["begin_nav"] - 1) * 100 if row["begin_nav"] else 0.0
    for m in monthly:
        m["twr_pct"] = 0.0 if m["partial"] and m["begin_nav"] is None else m["twr_pct"]

    drawdown = []
    peak = None
    for row in series:
        peak = row["nav_index"] if peak is None else max(peak, row["nav_index"])
        drawdown.append({"date": row["date"], "dd_pct": (row["nav_index"] / peak - 1) * 100})

    daily = [r["twr_daily_pct"] for r in series if r["twr_daily_pct"] is not None]
    risk = risk_metrics(daily, drawdown)

    return {
        "series": series,
        "periods": periods,
        "monthly": monthly,
        "drawdown": drawdown,
        "risk": risk,
        "sample": {"days": n, "first": series[0]["date"], "last": latest["date"]},
        "benchmark_status": benchmarks["series"]["status"],
        "benchmark_first_expected": benchmarks["series"]["first_expected_date"],
    }


def risk_metrics(daily: list[float], drawdown: list[dict]) -> list[dict]:
    def stdev(xs):
        if len(xs) < 2:
            return None
        m = sum(xs) / len(xs)
        return (sum((x - m) ** 2 for x in xs) / (len(xs) - 1)) ** 0.5

    n = len(daily)
    # 기산점 1개만 있으면 낙폭은 '0%'가 아니라 '계산 불가'다.
    mdd = min((d["dd_pct"] for d in drawdown), default=None) if len(drawdown) >= 2 else None
    sd = stdev(daily)
    rows = [
        {"key": "mdd", "label": "최대 낙폭 (MDD)", "value": mdd, "unit": "%",
         "note": "일별 NAV 고점 대비" if mdd is not None else "표본 부족 (n=1)"}, 
        {"key": "vol", "label": "일간 변동성", "value": sd, "unit": "%",
         "note": "일수익률 표준편차 (연율화 안 함)"},
        {"key": "vol_ann", "label": "연변동성", "value": (sd * 252 ** 0.5) if sd is not None else None,
         "unit": "%", "note": "252거래일 미만 — 참고값" if n < 252 else ""},
        {"key": "downside", "label": "하방편차", "value": None, "unit": "%", "note": "기준 0%"},
        {"key": "beta", "label": "베타", "value": None, "unit": "",
         "note": f"복합 벤치마크 · 표본 {n}일"},
        {"key": "sharpe", "label": "샤프", "value": None, "unit": "",
         "note": "rf = 91일 CD, 표본 부족"},
        {"key": "sortino", "label": "소르티노", "value": None, "unit": "", "note": "하방 기준 0%"},
        {"key": "ir", "label": "정보비율 (IR)", "value": None, "unit": "",
         "note": "12개월 미만 — 표시하지 않음"},
        {"key": "win_month", "label": "월 승률", "value": None, "unit": "", "note": "완결 월 0개"},
        {"key": "recovery", "label": "최장 회복기간", "value": None, "unit": "일", "note": "미회복 구간 없음"},
    ]
    return rows


# --------------------------------------------------------------------------- #
# IPS 점검 (v1.0 — 비중·섹터 상한 없음)
# --------------------------------------------------------------------------- #
# 상한을 두지 않는 것이 v1.0의 규칙이므로 '초과/준수' 판정을 만들지 않는다.
# 원장에서 사실만 세고(signals), 규칙별로 '지켰는지 확인할 수 있는 것'만 점검한다.
MARKET_OK = {"KOSPI", "KOSDAQ", "NASDAQ", "NYSE"}


def signals(inp: dict, agg: dict) -> dict:
    """규칙 점검에 쓰는 원장 사실. 판정이 아니라 사실만 모은다."""
    lots, tx = inp["lots"], inp["transactions"]
    memos = inp["journal"]["postmortems"]

    universe_out = [l["lot_id"] for l in lots if l.get("market") not in MARKET_OK]
    leverage = [l["lot_id"] for l in lots if l.get("instrument", "stock") != "stock"]
    leverage += [t.get("trade_id") or f"{t.get('trade_date')}:{t.get('ticker')}"
                 for t in tx
                 if t.get("instrument", "stock") != "stock" or t.get("credit")
                 or t.get("side") in ("margin_buy", "short_sell")]

    buys = [t for t in tx if t.get("side") == "buy"]
    buys_without_thesis = [t for t in buys if not t.get("thesis_ref")]

    late = []
    for t in tx:
        rec, td = t.get("recorded_at"), t.get("trade_date")
        if not rec or not td:
            continue
        try:
            gap = (datetime.fromisoformat(rec) - datetime.fromisoformat(td)).total_seconds() / 3600
        except ValueError:
            continue
        if gap > 24:
            late.append(t.get("trade_id") or f"{td}:{t.get('ticker')}")

    minus25 = []
    labels = {a["id"]: a["label"] for a in inp["accounts"]}
    for p in agg["positions"]:
        if p["return_pct"] > -25:
            continue
        memo = next((m["id"] for m in memos
                     if m["ticker"] == p["ticker"] and m["account"] == p["account"]), None)
        minus25.append({"lot_id": p["lot_id"], "ticker": p["ticker"], "account": p["account"],
                        "account_label": labels.get(p["account"], p["account"]),
                        "name": p["name"], "return_pct": p["return_pct"], "memo_id": memo})

    return {
        "universe_out": universe_out,
        "leverage": leverage,
        "buys": len(buys),
        "buys_without_thesis": len(buys_without_thesis),
        "late_records": late,
        "minus25": minus25,
        "minus25_without_memo": [m["lot_id"] for m in minus25 if not m["memo_id"]],
        "transactions": len(tx),
        "cash_flows": len(inp["cash_flows"]),
    }


def compliance(sig: dict, ips: dict) -> list[dict]:
    """원칙 점검표. status: ok(지킴) / none(점검 대상 없음) / warn(확인 필요) / pending(산출 전)."""
    def row(cid: str, label: str, metric: str, actual, unit: str, target: str,
            status: str, note: str) -> dict:
        basis = next((r["basis"] for r in ips["rules"] if r["id"] == cid), "confirmed")
        return {"id": cid, "label": label, "metric": metric, "actual": actual,
                "unit": unit, "target": target, "status": status, "basis": basis, "note": note}

    n_out, n_lev = len(sig["universe_out"]), len(sig["leverage"])
    hit, no_memo = sig["minus25"], sig["minus25_without_memo"]
    if sig["buys"] == 0:
        thesis_status, thesis_note = "none", "개시 이후 매수 0건 — 점검할 체결이 없음"
    elif sig["buys_without_thesis"]:
        thesis_status, thesis_note = "warn", f"매수 {sig['buys']}건 중 사전 thesis 없음"
    else:
        thesis_status, thesis_note = "ok", f"매수 {sig['buys']}건 전부 thesis 기록 있음"

    if sig["transactions"] == 0:
        rec_status, rec_note = "none", "개시 이후 체결 0건 — 점검할 기록이 없음"
    elif sig["late_records"]:
        rec_status, rec_note = "warn", f"24시간 초과 기록 {len(sig['late_records'])}건"
    else:
        rec_status, rec_note = "ok", f"체결 {sig['transactions']}건 전부 24시간 안에 기록"

    if no_memo:
        hit_status = "warn"
        hit_note = "메모 없이 −25%에 머문 lot " + ", ".join(no_memo)
    elif hit:
        hit_status = "ok"
        hit_note = " · ".join(f"{m['account_label']} {m['name']} {C.pct(m['return_pct'])}% → 회고 {m['memo_id']}"
                              for m in hit)
    else:
        hit_status, hit_note = "none", "−25% 도달 종목 없음"

    return [
        row("IPS-2", "유니버스 밖 자산", "보유 lot", n_out, "건", "0건",
            "ok" if n_out == 0 else "warn",
            "ETF·파생·가상자산·비상장 없음" if n_out == 0 else ", ".join(sig["universe_out"])),
        row("IPS-4", "신용·미수·파생·레버리지", "원장 기록", n_lev, "건", "0건",
            "ok" if n_lev == 0 else "warn",
            "현물 100% — 신용·미수·레버리지 체결 0건" if n_lev == 0 else ", ".join(sig["leverage"])),
        row("IPS-5", "사전 thesis 없는 매수", "체결", sig["buys_without_thesis"], "건", "0건",
            thesis_status, thesis_note),
        row("IPS-6", "−25% 도달 종목의 가설 재검토", "도달 lot", len(hit), "건", "전부 메모",
            hit_status, hit_note),
        row("IPS-8", "체결 24시간 내 원장 기록", "미기록 체결", 0 if not sig["late_records"] else len(sig["late_records"]),
            "건", "0건", rec_status, rec_note),
        row("IPS-9", "기산점 고정", "NAV 지수", C.NAV_INDEX_BASE, "", C.num(C.NAV_INDEX_BASE, 2),
            "ok", "2026-11-29 종가 = 1,000.00"),
        row("IPS-1", "벤치마크 초과 (개시 이후)", "초과수익", None, "%p", "기준선 0%p",
            "pending", "표본 1일 — 첫 거래일(11-30) 종가부터 산출"),
    ]


def monitoring(agg: dict) -> list[dict]:
    """집중도 — 상한이 아니라 매일 공시하는 리스크 지표."""
    con = agg["concentration"]
    top1 = next(s for s in agg["securities"] if s["ticker"] == con["top1_ticker"])
    return [
        {"key": "top1", "label": "Top1", "value": con["top1_nav_pct"], "unit": "%",
         "note": f"{top1['name']} · 상한 없음"},
        {"key": "top3", "label": "Top3 합계", "value": con["top3_nav_pct"], "unit": "%",
         "note": "상한 없음"},
        {"key": "semis", "label": "반도체·AI 하드웨어", "value": con["semis_chain_nav_pct"],
         "unit": "%", "note": "메모리 + 장비·부품 · 상한 없음"},
        {"key": "cash", "label": "현금·CMA", "value": con["cash_weight_pct"],
         "unit": "%", "note": "목표·범위 없음"},
    ]


# --------------------------------------------------------------------------- #
# 스냅샷
# --------------------------------------------------------------------------- #
def build_snapshot(inp: dict, agg: dict) -> dict:
    ledger_hashes = {}
    for p in sorted(C.LEDGER.rglob("*.jsonl")):
        ledger_hashes[str(p.relative_to(C.ROOT))] = C.sha256_file(p)
    snap = {
        "snapshot_id": f"snap_{C.INCEPTION_DATE}",
        "as_of": C.INCEPTION_DATE,
        "valuation": {
            "price_date": inp["prices"]["000660"]["price_date"],
            "basis": "증권사 앱 MY자산 '계좌 평가 금액 상세 (KRX 시세)' 캡처",
            "market_note": "2026-11-29은 일요일 휴장 — 직전 거래일(11-27) 종가로 평가",
            "fx": {"pair": "USDKRW", "rate": inp["fx"]["rate"], "source": inp["fx"]["source"]},
        },
        "inception": {"date": C.INCEPTION_DATE, "nav_index_base": C.NAV_INDEX_BASE},
        "nav": {
            "equity_krw": agg["equity_krw"], "cash_krw": agg["cash_krw"],
            "nav_krw": agg["nav_krw"], "nav_index": C.NAV_INDEX_BASE,
            "cost_krw": agg["cost_krw"], "pnl_krw": agg["pnl_krw"],
            "return_pct_preinception": agg["return_pct"],
        },
        "accounts": [{k: a[k] for k in ("id", "label", "display_no", "equity_krw",
                                        "cash_krw", "total_krw", "cost_krw",
                                        "pnl_krw", "return_pct")} for a in agg["accounts"]],
        "positions": [{k: p[k] for k in ("lot_id", "account", "ticker", "qty",
                                         "avg_price_local", "currency", "cost_krw",
                                         "price_local", "value_krw", "pnl_krw",
                                         "return_pct")} for p in agg["positions"]],
        "ledger_hashes": ledger_hashes,
        "prev_hash": None,
    }
    return C.seal_object(snap)


def write_snapshot(inp: dict, agg: dict) -> tuple[dict, str]:
    path = C.SNAPSHOTS / f"{C.INCEPTION_DATE}.json"
    fresh = build_snapshot(inp, agg)
    if path.exists():
        existing = C.read_json(path)
        if existing.get("hash") != fresh["hash"]:
            return existing, "differs"
        return existing, "unchanged"
    C.write_json(path, fresh)
    return fresh, "written"


# --------------------------------------------------------------------------- #
# 조립
# --------------------------------------------------------------------------- #
def build() -> dict:
    inp = load_inputs()
    positions = value_positions(inp)
    agg = aggregate(positions, inp["accounts"], inp["fx"]["rate"])
    sig = signals(inp, agg)
    snaps = load_snapshots()

    derived = {
        "as_of": C.INCEPTION_DATE,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "inception": {"date": C.INCEPTION_DATE, "nav_index_base": C.NAV_INDEX_BASE},
        "currency": "KRW",
        "fee_basis": "net_of_fees",
        "price_date": inp["prices"]["000660"]["price_date"],
        "valuation_basis": "증권사 앱 MY자산 캡처 (KRX 시세 상세)",
        "totals": {k: agg[k] for k in ("equity_krw", "cash_krw", "nav_krw", "cost_krw",
                                       "pnl_krw", "return_pct", "equity_weight_pct",
                                       "cash_weight_pct")},
        "positions": agg["positions"],
        "securities": agg["securities"],
        "accounts": agg["accounts"],
        "buckets": agg["buckets"],
        "cash_bucket": agg["cash_bucket"],
        "concentration": agg["concentration"],
        "currency": "KRW",
        "fx": inp["fx"],
        "currency_decomposition": currency_decomposition(agg["positions"], agg["cost_krw"]),
        "performance": performance(snaps, inp["benchmarks"]),
        "signals": sig,
        "compliance": compliance(sig, inp["ips"]),
        "monitoring": monitoring(agg),
        "ips_hash": C.sha256_file(C.META / "ips.json"),
        "ips_file": "meta/ips.json",
        "prices": inp["prices"],
        "transactions": inp["transactions"],
        "cash_flows": inp["cash_flows"],
        "journal": inp["journal"],
        "theses": inp["theses"],
        "ips": inp["ips"],
        "benchmarks": inp["benchmarks"],
        "evidence": inp["evidence"],
        "disclosures": inp["disclosures"],
        "accounts_meta": inp["accounts"],
    }
    derived["accounts_meta_at"] = inp.get("accounts_meta_at")

    # 봉인 정보
    snap_path = C.SNAPSHOTS / f"{C.INCEPTION_DATE}.json"
    manifest_path = C.AUDIT / "ots" / "manifest.json"
    derived["seal"] = {
        "snapshot_path": f"snapshots/{C.INCEPTION_DATE}.json",
        "snapshot_hash": C.sha256_file(snap_path) if snap_path.exists() else None,
        "ots_file": None, "ots_status": "not_submitted", "attestations": [],
        "submitted_at": None, "bitcoin_block": None,
    }
    if manifest_path.exists():
        man = C.read_json(manifest_path)
        derived["seal"].update({
            "ots_file": man.get("ots"),
            "ots_status": man.get("status", "unknown"),
            "attestations": man.get("attestations", []),
            "submitted_at": man.get("submitted_at"),
            "bitcoin_block": man.get("bitcoin_block"),
            "digest": man.get("digest"),
            "ledger_change_note": man.get("ledger_change_note"),
            "superseded": man.get("superseded", []),
            "ips_items": [i for i in man.get("items", []) if str(i.get("name", "")).startswith("ips")],
        })
    if snap_path.exists():
        snap = C.read_json(snap_path)
        derived["seal"]["snapshot_object_hash"] = snap.get("hash")
        derived["seal"]["prev_hash"] = snap.get("prev_hash")
        derived["seal"]["ledger_hashes"] = snap.get("ledger_hashes", {})

    # 봉인 지연: 화면 캡처 시각 → OTS 제출 시각
    captured = inp["accounts_meta_at"] if "accounts_meta_at" in inp else None
    derived["seal"]["valuation_captured_at"] = captured
    lag = None
    if captured and derived["seal"].get("submitted_at"):
        try:
            t0 = datetime.fromisoformat(captured)
            t1 = datetime.fromisoformat(derived["seal"]["submitted_at"])
            lag = round((t1 - t0).total_seconds() / 60)
        except ValueError:
            lag = None
    derived["seal"]["seal_lag_minutes"] = lag
    derived["valuation_captured_at"] = captured
    return derived


def summary(d: dict) -> str:
    t = d["totals"]
    c = d["concentration"]
    return "\n".join([
        f"기산일 {d['as_of']} · 가격 {d['price_date']} 종가 · IPS v{d['ips']['version']} ({d['ips']['status']})",
        f"주식 {C.kwr(t['equity_krw'])} + 현금 {C.kwr(t['cash_krw'])} = NAV {C.kwr(t['nav_krw'])}",
        f"투입원금 {C.kwr(t['cost_krw'])} · 평가손익 {C.signed(t['pnl_krw'])} ({C.pct(t['return_pct'])}%)",
        f"모니터링(상한 없음): 현금 {C.pct(c['cash_weight_pct'], signed=False)}% · Top1 {C.pct(c['top1_nav_pct'], signed=False)}%"
        f" · Top3 {C.pct(c['top3_nav_pct'], signed=False)}% · 반도체 {C.pct(c['semis_chain_nav_pct'], signed=False)}%",
        f"원칙 점검: " + ", ".join(f"{x['id']}={x['status']}" for x in d["compliance"]),
    ])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--seal", action="store_true", help="스냅샷 파일을 봉인해 쓴다")
    args = ap.parse_args()

    inp = load_inputs()
    positions = value_positions(inp)
    agg = aggregate(positions, inp["accounts"], inp["fx"]["rate"])
    if args.seal:
        snap, state = write_snapshot(inp, agg)
        print(f"[seal] {state} · hash {snap['hash'][:16]}…")
    d = build()
    out = C.DERIVED / f"{C.INCEPTION_DATE}.json"
    C.write_json(out, d)
    print(summary(d))
    print(f"→ {out.relative_to(C.ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

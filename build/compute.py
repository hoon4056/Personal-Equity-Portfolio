#!/usr/bin/env python3
"""원장 → 일별 스냅샷 → 화면용 파생 데이터.

역할
  * ledger/ 의 기산 보유·체결·현금흐름·가격을 읽어 `--as-of` 날짜의 평가액·수익률·기여도·집중도·리스크를 계산한다.
  * `--seal` 을 주면 snapshots/{as_of}.json 을 해시 체인(직전 스냅샷 hash → prev_hash)으로 만들어 쓴다
    (이미 있으면 대조만 하고 새로 덮어쓰지 않는다).
  * 결과는 build/derived/{as_of}.json 하나로 떨어지고, 화면(render.py)은 이 파일만 읽는다.
    숫자를 만드는 코드가 둘이 되지 않게 하려는 것이며, 화면은 계산하지 않는다.

일별 정산
  * 보유 수량·평단·예수금은 원장(기산 lot + transactions.jsonl + cash_flows.jsonl)에서 `--as-of` 까지 재구성한다.
    매도는 FIFO 로 lot 을 깎고, 매수는 새 lot(T{n})을 만든다.
  * NAV 지수는 NAV 비율이 아니라 **일별 TWR 연결**이다: r_t = (NAV_t − CF_t)/NAV_{t−1} − 1, index_t = index_{t−1}(1+r_t).
    CF 는 외부 입출금만이며 배당·이자는 NAV 에 남겨 수익률에 들어간다.
  * 벤치마크(BM_A)는 ledger/benchmarks/{date}.jsonl 로 KOSPI200 50% + Nasdaq100(원화) 50% 를 매일 50:50 복원해 연결한다.

사용
  python3 build/compute.py                       # 기산일 계산 (요약 출력)
  python3 build/compute.py --as-of 2026-11-30     # 그 날짜 계산
  python3 build/compute.py --as-of 2026-11-30 --seal   # 스냅샷 봉인 + 계산
  python3 build/compute.py --revision v2          # 기산 스냅샷 재봉인(v1 보존, 사유 기록)
"""
from __future__ import annotations

import argparse
import json
import sys
from collections import OrderedDict
from datetime import date, datetime, timedelta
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
def load_inputs(as_of: str) -> dict:
    prices, fx, price_rows = C.load_prices(as_of)
    if fx is None or fx.get("rate") is None:
        raise SystemExit(f"[fail] {as_of} 환율(USDKRW) 행이 없습니다: {C.prices_path(as_of)}")
    accounts_all = C.read_json(C.META / "accounts.json")
    return {
        "as_of": as_of,
        "lots": C.read_jsonl(C.LEDGER / "holdings_inception.jsonl"),
        "transactions": C.read_jsonl(C.LEDGER / "transactions.jsonl"),
        "cash_flows": C.read_jsonl(C.LEDGER / "cash_flows.jsonl"),
        "prices": prices,
        "price_rows": price_rows,
        "fx": fx,
        "accounts_base": accounts_all["accounts"],
        "accounts_meta_at": accounts_all.get("captured_at"),
        "ips": C.read_json(C.META / "ips.json"),
        "benchmarks": C.read_json(C.META / "benchmarks.json"),
        "journal": C.read_json(C.META / "journal.json"),
        "evidence": C.read_json(C.META / "evidence.json"),
        "disclosures": parse_disclosures(C.META / "disclosures.md"),
        "theses": {p.stem: C.read_json(p) for p in sorted((C.META / "theses").glob("*.json"))},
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
# 원장 상태 재구성 (기산 lot + 체결 + 현금흐름 → as_of 보유·예수금)
# --------------------------------------------------------------------------- #
def state_asof(inp: dict) -> dict:
    as_of = inp["as_of"]
    lots: list[dict] = [{**dict(l), "source": "inception"} for l in inp["lots"]]
    cash = {a["id"]: a["cash_krw"] for a in inp["accounts_base"]}
    notes: list[str] = []
    seq = 0

    for t in sorted(inp["transactions"], key=lambda r: (r.get("trade_date", ""), r.get("trade_id", ""))):
        td = t.get("trade_date")
        if not td or td > as_of:
            continue
        acct, ticker = t.get("account"), t.get("ticker")
        qty, net = int(t.get("qty", 0)), float(t.get("net_krw", 0))
        side = t.get("side")
        if side == "buy":
            seq += 1
            currency = t.get("currency", "KRW")
            cost_usd = round(t.get("gross_krw", net) / (t["fx_rate"] or inp["fx"]["rate"]), 2) \
                if currency != "KRW" else None
            lots.append({
                "lot_id": t.get("lot_id") or f"T{seq}",
                "account": acct, "ticker": ticker, "name": t.get("name", ticker),
                "market": t.get("market", ""), "currency": currency,
                "bucket": t.get("bucket") or BUCKET_OF.get(ticker) or next(
                    (l["bucket"] for l in inp["lots"] if l["ticker"] == ticker), "semi_equipment_parts"),
                "qty": qty, "avg_price_local": t.get("price_local"),
                "cost_krw": round(net), "cost_usd": cost_usd,
                "fx_buy": t.get("fx_rate"), "fx_base": None,
                "opened_before_inception": False,
                "evidence_ref": t.get("evidence") or "", "source": "transaction",
                "trade_id": t.get("trade_id"), "trade_date": td,
            })
            cash[acct] = cash.get(acct, 0) - net
            notes.append(f"{td} {acct} {ticker} 매수 {qty}주 · 현금 {C.signed(-round(net))}원")
        elif side == "sell":
            remaining = qty
            for lot in sorted((l for l in lots if l["account"] == acct and l["ticker"] == ticker
                               and l["qty"] > 0), key=lambda l: l["lot_id"]):
                if remaining <= 0:
                    break
                take = min(remaining, lot["qty"])
                removed = round(lot["cost_krw"] * take / lot["qty"]) if lot["qty"] else 0
                lot["qty"] -= take
                lot["cost_krw"] -= removed
                if lot.get("cost_usd") is not None and lot["qty"] + take:
                    usd_removed = round(lot["cost_usd"] * take / (lot["qty"] + take), 2)
                    lot["cost_usd"] = round(lot["cost_usd"] - usd_removed, 2)
                remaining -= take
            if remaining > 0:
                notes.append(f"{td} {acct} {ticker} 매도 {qty}주 중 {remaining}주를 원장에서 찾지 못함")
            cash[acct] = cash.get(acct, 0) + net
            notes.append(f"{td} {acct} {ticker} 매도 {qty}주 · 현금 {C.signed(round(net))}원")

    for f in sorted(inp["cash_flows"], key=lambda r: r.get("date", "")):
        if f.get("date", "") > as_of:
            continue
        acct = f.get("account")
        amt = float(f.get("amount_krw", 0))
        cash[acct] = cash.get(acct, 0) + amt
        notes.append(f"{f['date']} {acct} {f.get('kind')} {C.signed(round(amt))}원")

    active = [l for l in lots if l["qty"] > 0]
    accounts = [{**a, "cash_krw": round(cash.get(a["id"], 0))} for a in inp["accounts_base"]]
    return {"lots": active, "accounts": accounts, "notes": notes}


def external_flow(as_of: str, flows: list[dict]) -> float:
    """그 날짜의 외부 현금흐름(입금 +, 출금 −). 배당·이자는 수익으로 본다."""
    return sum(float(f.get("amount_krw", 0)) for f in flows
               if f.get("date") == as_of and f.get("kind") in C.EXTERNAL_FLOW_KINDS)


# --------------------------------------------------------------------------- #
# 평가
# --------------------------------------------------------------------------- #
def value_positions(inp: dict, state: dict) -> list[dict]:
    """lot 단위 평가. 원화 종목은 수량×종가, 해외는 수량×USD종가×기준환율."""
    fx = inp["fx"]["rate"]
    rows = []
    for lot in state["lots"]:
        BUCKET_OF[lot["ticker"]] = lot["bucket"]
        price = inp["prices"].get(lot["ticker"])
        if price is None or price.get("close") is None:
            raise SystemExit(f"[fail] {inp['as_of']} {lot['ticker']} 종가가 확정되지 않았습니다 "
                             f"(crosscheck={price.get('crosscheck') if price else 'missing'})")
        # 당일 체결분인데 그 종목의 종가 기준일이 오늘보다 앞서면(해외 정규장 미마감)
        # 종가가 아니라 체결가(장부가)로 평가한다 — 시차가 만드는 인위적 손익을 막는다.
        same_day_trade = (lot.get("trade_date") == inp["as_of"]
                          and price.get("price_date") != inp["as_of"])
        if same_day_trade:
            value = lot["cost_krw"]
            usd_value = round(lot["qty"] * price["close"], 2) if lot["currency"] != "KRW" else None
            priced = False
        elif lot["currency"] == "KRW":
            value = lot["qty"] * price["close"]
            usd_value = None
            priced = True
        else:
            usd_value = round(lot["qty"] * price["close"], 2)
            value = round(usd_value * fx)
            priced = True
        pnl = value - lot["cost_krw"]
        prev = price.get("prev_close")
        prev_date = price.get("prev_close_date")
        traded_later = bool(lot.get("trade_date") and prev_date and lot["trade_date"] > prev_date)
        if not priced:
            # 당일 체결분을 체결가로 평가한 날 — 평가액이 움직이지 않았으므로 당일 변동 0.
            day_pnl = 0
        elif prev:
            # 전일 종가 기준일 이후에 산 lot 은 매수 전 가격이 내 것이 아니다 — 매수가 대비 변동으로 계산한다.
            base = lot["avg_price_local"] if traded_later else prev
            day_pnl = lot["qty"] * (price["close"] - base) * (1 if lot["currency"] == "KRW" else fx)
        else:
            day_pnl = None
        rows.append({
            **{k: lot.get(k) for k in ("lot_id", "account", "ticker", "name", "market",
                                       "currency", "bucket", "qty", "cost_krw",
                                       "avg_price_local", "evidence_ref", "trade_date")},
            "opened_before_inception": lot.get("opened_before_inception", False),
            "price_local": price["close"],
            "prev_close": prev,
            "prev_close_date": price.get("prev_close_date"),
            "day_change_pct": price.get("change_pct"),
            "day_pnl_krw": round(day_pnl) if day_pnl is not None else None,
            "price_date": price.get("price_date"),
            "price_source": price.get("source"),
            "price_crosscheck": price.get("crosscheck"),
            "value_usd": usd_value,
            "value_krw": value,
            "valued_at_cost": not priced,
            "pnl_krw": pnl,
            "return_pct": pnl / lot["cost_krw"] * 100 if lot["cost_krw"] else None,
        })
    return rows


def aggregate(positions: list[dict], accounts: list[dict], fx_rate: float) -> dict:
    equity = sum(p["value_krw"] for p in positions)
    cash = sum(a["cash_krw"] for a in accounts)
    nav = equity + cash
    cost = sum(p["cost_krw"] for p in positions)
    pnl = equity - cost

    for p in positions:
        p["weight_nav_pct"] = p["value_krw"] / nav * 100 if nav else None
        p["weight_equity_pct"] = p["value_krw"] / equity * 100 if equity else None
        p["contribution_pct"] = p["pnl_krw"] / cost * 100 if cost else None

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
            "return_pct": sec_pnl / sec_cost * 100 if sec_cost else None,
            "avg_price_krw": sec_cost / qty if qty else None,
            "avg_price_local": (sec_cost / qty) if group[0]["currency"] == "KRW"
                               else sum(p["avg_price_local"] * p["qty"] for p in group) / qty,
            "price_local": group[0]["price_local"],
            "price_date": group[0]["price_date"],
            "prev_close": group[0].get("prev_close"),
            "prev_close_date": group[0].get("prev_close_date"),
            "day_change_pct": group[0].get("day_change_pct"),
            "day_pnl_krw": (sum(p["day_pnl_krw"] for p in group
                                if p.get("day_pnl_krw") is not None)
                            if all(p.get("day_pnl_krw") is not None for p in group) else None),
            "day_contribution_pct": None,
            "weight_nav_pct": sec_value / nav * 100 if nav else None,
            "weight_equity_pct": sec_value / equity * 100 if equity else None,
            "contribution_pct": sec_pnl / cost * 100 if cost else None,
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
            "weight_pct": (a_equity + a["cash_krw"]) / nav * 100 if nav else None,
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
            "weight_nav_pct": b_value / nav * 100 if nav else None,
            "weight_equity_pct": b_value / equity * 100 if equity else None,
            "contribution_pct": (b_value - b_cost) / cost * 100 if cost else None,
            "tickers": [p["ticker"] for p in grp],
        })
    cash_bucket = {"key": "cash", "label": "현금성 자산", "desc": "종합·ISA 예수금", "order": 4,
                   "value_krw": cash, "cost_krw": cash, "pnl_krw": 0, "return_pct": None,
                   "weight_nav_pct": cash / nav * 100 if nav else None, "weight_equity_pct": None,
                   "contribution_pct": 0.0, "tickers": []}

    semis_value = sum(p["value_krw"] for p in positions if p["bucket"] in SEMIS)
    top = sorted(securities, key=lambda s: s["value_krw"], reverse=True)
    concentration = {
        "positions": len(positions),
        "securities": len(securities),
        "top1_nav_pct": top[0]["weight_nav_pct"] if top else 0.0,
        "top3_nav_pct": sum(s["weight_nav_pct"] for s in top[:3]),
        "top1_equity_pct": top[0]["weight_equity_pct"] if top else 0.0,
        "top3_equity_pct": sum(s["weight_equity_pct"] for s in top[:3]),
        "top1_ticker": top[0]["ticker"] if top else None,
        "semis_chain_nav_pct": semis_value / nav * 100 if nav else 0.0,
        "semis_chain_equity_pct": semis_value / equity * 100 if equity else 0.0,
        "cash_weight_pct": cash / nav * 100 if nav else 0.0,
        "equity_weight_pct": equity / nav * 100 if nav else 0.0,
    }

    day_pnl = (sum(p["day_pnl_krw"] for p in positions
                   if p.get("day_pnl_krw") is not None)
               if positions and all(p.get("day_pnl_krw") is not None for p in positions) else None)
    prev_equity = equity - day_pnl if day_pnl is not None else None
    day_pct = (day_pnl / prev_equity * 100) if (day_pnl is not None and prev_equity) else None
    for sec in securities:
        sec["day_contribution_pct"] = (sec["day_pnl_krw"] / cost * 100) if (sec.get("day_pnl_krw") is not None and cost) else None

    return {
        "equity_krw": equity, "cash_krw": cash, "nav_krw": nav,
        "cost_krw": cost, "pnl_krw": pnl,
        "day_pnl_krw": day_pnl, "day_pnl_pct": day_pct,
        "prev_equity_krw": prev_equity,
        "prev_price_date": sorted({p.get("prev_close_date") for p in positions if p.get("prev_close_date")})[-1]
                           if any(p.get("prev_close_date") for p in positions) else None,
        "price_date_cur": sorted({p.get("price_date") for p in positions if p.get("price_date")})[-1]
                          if any(p.get("price_date") for p in positions) else None,
        "return_pct": pnl / cost * 100 if cost else 0.0,
        "equity_weight_pct": equity / nav * 100 if nav else 0.0,
        "cash_weight_pct": cash / nav * 100 if nav else 0.0,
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
def currency_decomposition(positions: list[dict], total_cost: float, inp: dict) -> list[dict]:
    lots = {l["lot_id"]: l for l in inp["lots"]}
    rows = []
    for p in positions:
        if p["currency"] == "KRW":
            continue
        lot = lots.get(p["lot_id"])
        if lot is None:  # 개시 이후 매수분: 매입환율이 실제 지출이다
            tx = next((t for t in inp["transactions"] if t.get("lot_id") == p["lot_id"]), {})
            fx_buy = tx.get("fx_rate") or inp["fx"]["rate"]
            avg, qty = p["avg_price_local"], p["qty"]
            cost_usd = round(qty * avg, 2)
            # 기산 lot 과 같은 분해: 주가효과는 기준환율로 환산한 매입가 대비, 환율효과는 매입환율과 기준환율의 차이.
            broker = round(cost_usd * inp["fx"]["rate"])
            actual = p["cost_krw"]
            if p.get("valued_at_cost"):
                # 당일 체결분을 체결가로 평가한 날 — 아직 평가손익이 없다(모든 효과 0).
                broker, price_effect, fx_effect, total = actual, 0, 0, 0
            else:
                price_effect = p["value_krw"] - broker
                fx_effect = broker - actual
                total = p["value_krw"] - actual
            rows.append({
                "ticker": p["ticker"], "name": p["name"], "lot_id": p["lot_id"], "qty": qty,
                "avg_price_usd": avg, "last_price_usd": p["price_local"],
                "fx_buy": fx_buy, "fx_base": inp["fx"]["rate"],
                "cost_usd": cost_usd, "value_usd": p["value_usd"],
                "cost_krw_broker": broker, "cost_krw_actual": actual,
                "value_krw": p["value_krw"], "price_effect_krw": price_effect,
                "fx_effect_krw": fx_effect, "total_effect_krw": total,
                "return_local_pct": ((p["price_local"] / avg - 1) * 100 if avg else 0.0) if not p.get("valued_at_cost") else 0.0,
                "return_fx_pct": ((inp["fx"]["rate"] / fx_buy - 1) * 100 if fx_buy else 0.0) if not p.get("valued_at_cost") else 0.0,
                "return_krw_pct": (total / actual * 100 if actual else 0.0),
                "contribution_pct": total / total_cost * 100,
                "trade_date": p.get("trade_date"),
                "note": "개시 이후 매수분 — 매입환율이 실제 지출이므로 환율효과는 매입환율↔기준환율 차이",
            })
            continue
        actual_cost = lot.get("cost_krw_actual", p["cost_krw"])
        price_effect = p["value_krw"] - p["cost_krw"]        # 주가(USD) 효과
        fx_effect = p["cost_krw"] - actual_cost               # 매입환율→기준환율
        total = p["value_krw"] - actual_cost                  # 실제 지출 대비
        rows.append({
            "ticker": p["ticker"], "name": p["name"], "lot_id": p["lot_id"],
            "qty": p["qty"],
            "avg_price_usd": lot["avg_price_local"], "last_price_usd": p["price_local"],
            "fx_buy": lot["fx_buy"], "fx_base": inp["fx"]["rate"],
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
def load_snapshots(upto: str | None = None) -> list[dict]:
    snaps = [C.read_json(C.SNAPSHOTS / f"{d}.json") for d in C.snapshot_dates()]
    if upto:
        snaps = [s for s in snaps if s["as_of"] <= upto]
    return sorted(snaps, key=lambda s: s["as_of"])


def twr_series(snaps: list[dict], flows: list[dict]) -> list[dict]:
    """스냅샷 목록 → NAV 지수·일별 TWR. 기산 스냅샷의 nav_index 를 시작값으로 쓴다."""
    series: list[dict] = []
    for i, s in enumerate(snaps):
        if i == 0:
            idx = C.NAV_INDEX_BASE
            daily = None
        else:
            prev = series[i - 1]
            cf = external_flow(s["as_of"], flows)
            r = ((s["nav"]["nav_krw"] - cf) / prev["nav_krw"] - 1) if prev["nav_krw"] else 0.0
            idx = prev["nav_index"] * (1 + r)
            daily = r * 100
        series.append({
            "date": s["as_of"],
            "nav_krw": s["nav"]["nav_krw"],
            "nav_index": idx,
            "twr_cum_pct": (idx / C.NAV_INDEX_BASE - 1) * 100,
            "twr_daily_pct": daily,
            "cash_flow_krw": external_flow(s["as_of"], flows),
            "price_date": s.get("valuation", {}).get("price_date"),
        })
    return series


def benchmark_series(upto: str | None = None) -> dict:
    """BM_A(KOSPI200 50% + Nasdaq100 원화 50%, 매일 50:50 복원) 지수.

    기준값은 기산 스냅샷의 가격 기준일(첫 벤치마크 행) 종가다. 기산 이전 시세는 쓰지 않는다.
    """
    dates = sorted(p.stem for p in (C.LEDGER / "benchmarks").glob("*.jsonl"))
    dates = [d for d in dates if d >= C.INCEPTION_DATE]
    if upto:
        dates = [d for d in dates if d <= upto]
    rows = []
    for d in dates:
        bench = {r["index"]: r for r in C.load_benchmarks(d) if r.get("close") is not None}
        if "KOSPI200" not in bench or "NASDAQ100" not in bench:
            continue
        fx = None
        try:
            _, fxrow, _ = C.load_prices(d)
            fx = (fxrow or {}).get("rate")
        except ValueError:
            fx = None
        rows.append({"date": d, "kospi200": bench["KOSPI200"]["close"],
                     "ndx": bench["NASDAQ100"]["close"],
                     "kospi200_ref": bench["KOSPI200"].get("price_date"),
                     "fx": fx,
                     "extra": {k: v["close"] for k, v in bench.items()}})
    if not rows:
        return {"status": "empty", "points": [], "base_date": None}
    rows.sort(key=lambda r: r["date"])
    base = rows[0]
    idx = C.NAV_INDEX_BASE
    points = [{"date": base["date"], "index": idx, "daily_pct": None,
               "kospi200": base["kospi200"], "ndx": base["ndx"], "fx": base["fx"]}]
    for prev, cur in zip(rows, rows[1:]):
        rk = cur["kospi200"] / prev["kospi200"] - 1 if prev["kospi200"] else 0.0
        if prev["ndx"] and cur["ndx"]:
            r_usd = cur["ndx"] / prev["ndx"] - 1
            r_fx = (cur["fx"] / prev["fx"] - 1) if (prev["fx"] and cur["fx"]) else 0.0
            rn = (1 + r_usd) * (1 + r_fx) - 1
        else:
            rn = 0.0
        r = 0.5 * rk + 0.5 * rn
        idx = idx * (1 + r)
        points.append({"date": cur["date"], "index": idx, "daily_pct": r * 100,
                       "kospi200_r": rk * 100, "ndx_krw_r": rn * 100,
                       "kospi200": cur["kospi200"], "ndx": cur["ndx"], "fx": cur["fx"]})
    return {"status": "active", "points": points, "base_date": points[0]["date"],
            "base_closes": {"KOSPI200": base["kospi200"], "NASDAQ100": base["ndx"],
                            "USDKRW": base["fx"]}}


COMPARISON_LABELS = {"KOSPI": "코스피", "KOSDAQ": "코스닥", "SP500": "S&P500",
                     "NASDAQ100": "나스닥100", "KOSPI200": "코스피200"}
COMPARISON_ORDER = ["KOSPI", "KOSDAQ", "SP500", "NASDAQ100", "KOSPI200"]


def comparison_series(upto: str | None = None) -> dict:
    """대표 지수 비교 시계열 — 기산 가격 기준일 종가를 1,000으로 맞춘다.

    해외 지수는 그날 기준환율로 원화 환산한다(포트폴리오와 같은 축). 성과 판정에는 쓰지 않는다.
    """
    dates = sorted(p.stem for p in (C.LEDGER / "benchmarks").glob("*.jsonl"))
    dates = [d for d in dates if d >= C.INCEPTION_DATE]
    if upto:
        dates = [d for d in dates if d <= upto]
    raw: dict[str, list[dict]] = {}
    for d in dates:
        try:
            _, fxrow, _ = C.load_prices(d)
            fx = (fxrow or {}).get("rate")
        except ValueError:
            fx = None
        for r in C.load_benchmarks(d):
            if r.get("close") is None or r.get("index") not in COMPARISON_LABELS:
                continue
            value = r["close"] * fx if (r.get("currency") == "USD" and fx) else r["close"]
            raw.setdefault(r["index"], []).append({"date": d, "value": value,
                                                   "local_close": r["close"],
                                                   "fx": fx if r.get("currency") == "USD" else None})
    items = []
    for key in COMPARISON_ORDER:
        if key not in raw:
            continue
        pts = sorted(raw[key], key=lambda x: x["date"])
        base = pts[0]["value"]
        points = []
        for i, pt in enumerate(pts):
            idx = C.NAV_INDEX_BASE * pt["value"] / base if base else C.NAV_INDEX_BASE
            daily = None
            if i > 0 and pts[i - 1]["value"]:
                daily = (pt["value"] / pts[i - 1]["value"] - 1) * 100
            points.append({"date": pt["date"], "index": idx,
                           "cum_pct": (idx / C.NAV_INDEX_BASE - 1) * 100, "daily_pct": daily})
        items.append({"key": key, "label": COMPARISON_LABELS[key],
                      "currency": "KRW" if key in ("KOSPI", "KOSDAQ", "KOSPI200") else "USD→KRW",
                      "base_date": pts[0]["date"], "base_value": base,
                      "points": points,
                      "cum_pct": points[-1]["cum_pct"]})
    return {"base_date": items[0]["base_date"] if items else None, "items": items}


def performance(snaps: list[dict], benchmarks: dict, flows: list[dict],
                bench: dict) -> dict:
    series = twr_series(snaps, flows)
    # 벤치마크는 최소 두 점(기준값 + 첫 거래일)이 있어야 '대비'를 말할 수 있다.
    # 한 점뿐이면 벤치 수익률은 아직 측정되지 않은 것이므로 값을 붙이지 않는다.
    bench_by_date = {p["date"]: p for p in bench["points"]} if len(bench["points"]) >= 2 else {}

    for row in series:
        b = bench_by_date.get(row["date"]) or (bench_by_date.get(row["price_date"]) if row.get("price_date") else None)
        if b:
            row["bench_index"] = b["index"]
            row["bench_cum_pct"] = (b["index"] / C.NAV_INDEX_BASE - 1) * 100
        else:
            row["bench_index"] = None
            row["bench_cum_pct"] = None
        # 벤치마크도 같은 '가격 기준일'로 맞춘다: 스냅샷의 price_date 에 대응하는 벤치마크 점
        pd_point = bench_by_date.get(row["price_date"]) if row.get("price_date") else None
        if pd_point and row["bench_index"] is None:
            row["bench_index"] = pd_point["index"]
            row["bench_cum_pct"] = (pd_point["index"] / C.NAV_INDEX_BASE - 1) * 100

    latest = series[-1] if series else {"twr_cum_pct": 0.0, "date": None, "nav_index": C.NAV_INDEX_BASE}
    n = len(series)

    def period(label: str, days: int | None) -> dict:
        if n < 2:
            return {"label": label, "port_pct": None, "bench_pct": None, "diff_pp": None,
                    "available": False, "note": "기록 없음"}
        if days is None:  # YTD
            start = f"{latest['date'][:4]}-01-01"
            then = next((r for r in series if r["date"] >= start), None)
        else:
            cutoff = (date.fromisoformat(latest["date"]) - timedelta(days=days)).isoformat()
            then = next((r for r in reversed(series) if r["date"] <= cutoff), None)
        if then is None or then["date"] == latest["date"]:
            return {"label": label, "port_pct": None, "bench_pct": None, "diff_pp": None,
                    "available": False, "note": "기간 미도달"}
        port = ((1 + latest["twr_cum_pct"] / 100) / (1 + then["twr_cum_pct"] / 100) - 1) * 100
        bp = None
        if latest.get("bench_cum_pct") is not None and then.get("bench_cum_pct") is not None:
            bp = ((1 + latest["bench_cum_pct"] / 100) / (1 + then["bench_cum_pct"] / 100) - 1) * 100
        return {"label": label, "port_pct": port, "bench_pct": bp,
                "diff_pp": (port - bp) if (bp is not None) else None,
                "available": True, "note": f"{then['date']} 기준"}

    periods = [period("1개월", 30), period("3개월", 91), period("YTD", None), period("1년", 365)]
    periods.append({
        "label": "개시 이후", "port_pct": latest["twr_cum_pct"],
        "bench_pct": latest.get("bench_cum_pct"),
        "diff_pp": (latest["twr_cum_pct"] - latest["bench_cum_pct"])
                   if latest.get("bench_cum_pct") is not None else None,
        "available": True, "note": f"기록 {n}일 · 기산 {series[0]['date']}",
    })

    # 월별 상세
    monthly: list[dict] = []
    for i, s in enumerate(snaps):
        ym = s["as_of"][:7]
        row = next((m for m in monthly if m["month"] == ym), None)
        cf = external_flow(s["as_of"], flows)
        income = sum(float(f.get("amount_krw", 0)) for f in flows
                     if f.get("date") == s["as_of"] and f.get("kind") in C.INCOME_FLOW_KINDS)
        day_ret = series[i]["twr_daily_pct"]
        bench_pt = next((p for p in bench["points"] if p["date"] == s["as_of"]), None)
        if row is None:
            begin = series[i - 1]["nav_krw"] if i > 0 else None
            monthly.append({"month": ym, "begin_nav": begin, "inflow": 0, "outflow": 0,
                            "dividend": 0, "end_nav": s["nav"]["nav_krw"],
                            "twr_pct": 0.0, "bench_pct": None, "excess_pp": None,
                            "trades": 0, "partial": ym == C.INCEPTION_DATE[:7],
                            "days": 1, "ret_product": 1.0})
            row = monthly[-1]
        else:
            row["end_nav"] = s["nav"]["nav_krw"]
            row["days"] += 1
        if i > 0:
            if cf > 0:
                row["inflow"] += cf
            elif cf < 0:
                row["outflow"] += -cf
            row["dividend"] += income
            row["ret_product"] *= (1 + (day_ret or 0.0) / 100)
            row["twr_pct"] = (row["ret_product"] - 1) * 100
        if bench_pt:
            row["bench_pct"] = (bench_pt["index"] / C.NAV_INDEX_BASE - 1) * 100
        row["trades"] = sum(1 for t in C.read_jsonl(C.LEDGER / "transactions.jsonl")
                            if (t.get("trade_date") or "")[:7] == ym)
    for m in monthly:
        # 기산월은 기초NAV가 없지만 월 수익률은 기산일 이후 일별 수익의 곱이다(기산일 자체는 0).
        m["excess_pp"] = (m["twr_pct"] - m["bench_pct"]) if m["bench_pct"] is not None else None

    drawdown = []
    peak = None
    for row in series:
        peak = row["nav_index"] if peak is None else max(peak, row["nav_index"])
        drawdown.append({"date": row["date"], "dd_pct": (row["nav_index"] / peak - 1) * 100})

    daily = [r["twr_daily_pct"] for r in series if r["twr_daily_pct"] is not None]
    risk = risk_metrics(daily, drawdown, series)

    first_expected = benchmarks.get("series", {}).get("first_expected_date", "2026-11-30")
    return {
        "series": series,
        "periods": periods,
        "monthly": monthly,
        "drawdown": drawdown,
        "risk": risk,
        "sample": {"days": n, "first": series[0]["date"] if series else None,
                   "last": latest["date"], "daily_returns": len(daily)},
        "benchmark_status": "active" if bench["status"] == "active" else benchmarks.get("series", {}).get("status", "empty"),
        "benchmark_first_expected": first_expected,
        "benchmark": {"status": bench["status"], "base_date": bench.get("base_date"),
                      "base_closes": bench.get("base_closes"), "points": bench["points"]},
        "secondary_status": "pending",
        "benchmark_points": len(bench["points"]),
    }


def risk_metrics(daily: list[float], drawdown: list[dict], series: list[dict]) -> list[dict]:
    def stdev(xs):
        if len(xs) < 2:
            return None
        m = sum(xs) / len(xs)
        return (sum((x - m) ** 2 for x in xs) / (len(xs) - 1)) ** 0.5

    n = len(daily)
    # 기산점 1개만 있으면 낙폭은 '0%'가 아니라 '계산 불가'다.
    mdd = min((d["dd_pct"] for d in drawdown), default=None) if len(drawdown) >= 2 else None
    sd = stdev(daily)

    # 벤치마크가 있으면 베타·추적오차를 일별로 계산한다(12개월 미만은 참고값 라벨).
    beta = te = corr = None
    bench_pairs = []
    for prev, cur in zip(series, series[1:]):
        if cur.get("bench_cum_pct") is None or prev.get("bench_cum_pct") is None:
            continue
        rb = ((1 + cur["bench_cum_pct"] / 100) / (1 + prev["bench_cum_pct"] / 100) - 1) * 100
        bench_pairs.append((cur["twr_daily_pct"], rb))
    if len(bench_pairs) >= 20:
        xs = [p[1] for p in bench_pairs]
        ys = [p[0] for p in bench_pairs]
        mxs, mys = sum(xs) / len(xs), sum(ys) / len(ys)
        cov = sum((x - mxs) * (y - mys) for x, y in zip(xs, ys)) / (len(xs) - 1)
        var = sum((x - mxs) ** 2 for x in xs) / (len(xs) - 1)
        if var:
            beta = cov / var
        diffs = [y - x for x, y in zip(xs, ys)]
        te = stdev(diffs)
        sdx, sdy = stdev(xs), stdev(ys)
        if sdx and sdy:
            corr = cov / (sdx * sdy)

    rows = [
        {"key": "mdd", "label": "최대 낙폭 (MDD)", "value": mdd, "unit": "%",
         "note": "일별 NAV 고점 대비" if mdd is not None else "표본 부족 (n=1)"},
        {"key": "vol", "label": "일간 변동성", "value": sd, "unit": "%",
         "note": "일수익률 표준편차 (연율화 안 함)" if sd is not None else "표본 부족 (n<2)"},
        {"key": "vol_ann", "label": "연변동성", "value": (sd * 252 ** 0.5) if sd is not None else None,
         "unit": "%", "note": "252거래일 미만 — 참고값" if n < 252 else ""},
        {"key": "downside", "label": "하방편차", "value": stdev([x for x in daily if x < 0]) if len([x for x in daily if x < 0]) >= 2 else None,
         "unit": "%", "note": "기준 0% · 음의 일수익률만"},
        {"key": "beta", "label": "베타", "value": beta, "unit": "",
         "note": (f"복합 벤치마크 · 표본 {len(bench_pairs)}일 — 12개월 미만 참고값" if beta is not None
                  else f"복합 벤치마크 · 표본 {len(bench_pairs)}일 (20거래일 후 계산)")},
        {"key": "te", "label": "추적오차 (TE)", "value": te, "unit": "%",
         "note": "일별 초과수익 표준편차 · 연율화 안 함" if te is not None else "20거래일 후 계산"},
        {"key": "corr", "label": "상관계수", "value": corr, "unit": "",
         "note": "일별 벤치마크 대비" if corr is not None else "20거래일 후 계산"},
        {"key": "sharpe", "label": "샤프", "value": None, "unit": "",
         "note": "rf = 91일 CD · 12개월 미만 계산하지 않음"},
        {"key": "sortino", "label": "소르티노", "value": None, "unit": "", "note": "하방 기준 0% · 12개월 미만 미산출"},
        {"key": "ir", "label": "정보비율 (IR)", "value": None, "unit": "",
         "note": "12개월 미만 — 표시하지 않음"},
        {"key": "win_month", "label": "월 승률", "value": None, "unit": "", "note": "완결 월 0개"},
        {"key": "recovery", "label": "최장 회복기간", "value": None, "unit": "일",
         "note": "미회복 구간 없음" if (mdd is None or mdd == 0) else "미회복(진행)"},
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
    lots = inp["lots"]
    # 그 날짜까지의 체결만 센다 — 미래 날짜 체결이 과거 스냅샷 점검에 섞이지 않게.
    tx = [t for t in inp["transactions"] if (t.get("trade_date") or "") <= inp["as_of"]]
    memos = inp["journal"]["postmortems"]

    universe_out = [l["lot_id"] for l in lots if l.get("market") not in MARKET_OK]
    leverage = [l["lot_id"] for l in lots if l.get("instrument", "stock") != "stock"]
    leverage += [t.get("trade_id") or f"{t.get('trade_date')}:{t.get('ticker')}"
                 for t in tx
                 if t.get("instrument", "stock") != "stock" or t.get("credit")
                 or t.get("side") in ("margin_buy", "short_sell")]

    buys = [t for t in tx if t.get("side") == "buy"]
    # IPS-5 (v1.2): 매수 논리 기록은 체결 후 24시간 안이면 인정한다.
    # 체결 시각(ts_kst)이 원장에 없어 날짜로 센다 — 체결일 또는 다음 날에 쓴 기록까지가 24시간 안이다.
    as_of_day = date.fromisoformat(inp["as_of"])
    thesis_state = {"on_time": [], "late": [], "missing": [], "pending": []}
    for t in buys:
        td = t.get("trade_date")
        tid = t.get("trade_id") or f"{td}:{t.get('ticker')}"
        if not td:
            continue
        th = (inp["theses"] or {}).get(t.get("ticker")) or {}
        authored = th.get("authored_at")
        try:
            authored_day = date.fromisoformat(str(authored)[:10]) if authored else None
        except ValueError:
            authored_day = None
        trade_day = date.fromisoformat(td)
        if authored_day is None and t.get("thesis_ref"):
            thesis_state["on_time"].append(tid)          # 시각 없는 참조 — 기록 있음으로 본다
        elif authored_day is not None and authored_day <= trade_day + timedelta(days=1):
            thesis_state["on_time"].append(tid)
        elif authored_day is not None:
            thesis_state["late"].append(tid)             # 기록은 있으나 24시간 초과
        elif as_of_day > trade_day + timedelta(days=1):
            thesis_state["missing"].append(tid)          # 24시간이 지나도 기록 없음
        else:
            thesis_state["pending"].append(tid)          # 기한 내 — 아직 쓸 수 있다
    buys_without_thesis = thesis_state["late"] + thesis_state["missing"]

    late = []
    for t in tx:
        rec, td = t.get("recorded_at"), t.get("trade_date")
        if not rec or not td:
            continue
        try:
            rec_dt = datetime.fromisoformat(rec)
            if rec_dt.tzinfo is not None:  # 기록 시각은 KST 오프셋, 거래일은 날짜 — 벽시계로 비교
                rec_dt = rec_dt.replace(tzinfo=None)
            ts = t.get("ts_kst")
            if ts:
                anchor = datetime.fromisoformat(str(ts))
                if anchor.tzinfo is not None:
                    anchor = anchor.replace(tzinfo=None)
                gap = (rec_dt - anchor).total_seconds() / 3600
            else:
                # 체결 시각이 원장에 없으면 날짜로 센다 — IPS-5 와 같은 기준(체결일 또는 다음 날 기록까지).
                # 자정을 24시간의 기점으로 삼으면 체결 다음 날 오후에 적은 기록이 실제 24시간 안인데도
                # 위반으로 잡히므로(2026-12-07 NET 매도·RBRK 18주), 시각이 없는 행은 날짜 단위로 본다.
                gap = (rec_dt.date() - (date.fromisoformat(td) + timedelta(days=1))).days * 24
        except ValueError:
            continue
        if gap > 24:
            late.append(t.get("trade_id") or f"{td}:{t.get('ticker')}")

    minus25 = []
    labels = {a["id"]: a["label"] for a in inp["accounts_base"]}
    for p in agg["positions"]:
        if p["return_pct"] is None or p["return_pct"] > -25:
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
        "thesis": thesis_state,
        "late_records": late,
        "minus25": minus25,
        "minus25_without_memo": [m["lot_id"] for m in minus25 if not m["memo_id"]],
        "transactions": len([t for t in tx if (t.get("trade_date") or "") <= inp["as_of"]]),
        "cash_flows": len([f for f in inp["cash_flows"] if (f.get("date") or "") <= inp["as_of"]]),
    }


def compliance(sig: dict, ips: dict, as_of: str, bench_cum: float | None,
               port_cum: float) -> list[dict]:
    """원칙 점검표. status: ok(지킴) / none(점검 대상 없음) / warn(확인 필요) / pending(산출 전)."""
    def row(cid: str, label: str, metric: str, actual, unit: str, target: str,
            status: str, note: str) -> dict:
        basis = next((r["basis"] for r in ips["rules"] if r["id"] == cid), "confirmed")
        return {"id": cid, "label": label, "metric": metric, "actual": actual,
                "unit": unit, "target": target, "status": status, "basis": basis, "note": note}

    n_out, n_lev = len(sig["universe_out"]), len(sig["leverage"])
    hit, no_memo = sig["minus25"], sig["minus25_without_memo"]
    th_state = sig["thesis"]
    if sig["buys"] == 0:
        thesis_status, thesis_note = "none", "개시 이후 매수 0건 — 점검할 체결이 없음"
    else:
        note = f"매수 {sig['buys']}건 — 24시간 내 기록 {len(th_state['on_time'])}건"
        if th_state["pending"]:
            note += f" · 기한 내 대기 {len(th_state['pending'])}건({', '.join(th_state['pending'])})"
        if th_state["late"]:
            note += f" · 24시간 초과 기록 {len(th_state['late'])}건"
        if th_state["missing"]:
            note += f" · 미기록 {len(th_state['missing'])}건"
        thesis_status = "warn" if sig["buys_without_thesis"] else "ok"
        thesis_note = note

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

    if bench_cum is None:
        ips1_status, ips1_note = "pending", f"벤치마크 기준값 대기 — 기준일 {as_of} 스냅샷에 벤치마크 없음"
        ips1_actual = None
    else:
        # IPS-1은 3년 목표다. 초과/미달을 판정하지 않고 참고값만 싣는다.
        ips1_status = "pending"
        ips1_actual = port_cum - bench_cum
        ips1_note = f"3년 목표 — 표본 부족, 참고값 (포트 {C.pct(port_cum)}% vs 벤치 {C.pct(bench_cum)}%)"

    return [
        row("IPS-2", "유니버스 밖 자산", "보유 lot", n_out, "건", "0건",
            "ok" if n_out == 0 else "warn",
            "ETF·파생·가상자산·비상장 없음" if n_out == 0 else ", ".join(sig["universe_out"])),
        row("IPS-4", "신용·미수·파생·레버리지", "원장 기록", n_lev, "건", "0건",
            "ok" if n_lev == 0 else "warn",
            "현물 100% — 신용·미수·레버리지 체결 0건" if n_lev == 0 else ", ".join(sig["leverage"])),
        row("IPS-5", "체결 후 24시간 내 thesis 기록", "24시간 초과·미기록 매수",
            sig["buys_without_thesis"], "건", "0건", thesis_status, thesis_note),
        row("IPS-6", "−25% 도달 종목의 가설 재검토", "도달 lot", len(hit), "건", "전부 메모",
            hit_status, hit_note),
        row("IPS-8", "체결 24시간 내 원장 기록", "미기록 체결", 0 if not sig["late_records"] else len(sig["late_records"]),
            "건", "0건", rec_status, rec_note),
        row("IPS-9", "기산점 고정", "NAV 지수", C.NAV_INDEX_BASE, "", C.num(C.NAV_INDEX_BASE, 2),
            "ok", f"{C.INCEPTION_DATE} 종가 = 1,000.00"),
        row("IPS-1", "벤치마크 초과 (개시 이후)", "초과수익", ips1_actual, "%p", "기준선 0%p",
            ips1_status, ips1_note),
    ]


def monitoring(agg: dict) -> list[dict]:
    """집중도 — 상한이 아니라 매일 공시하는 리스크 지표."""
    con = agg["concentration"]
    top1 = next((s for s in agg["securities"] if s["ticker"] == con["top1_ticker"]), None)
    return [
        {"key": "top1", "label": "Top1", "value": con["top1_nav_pct"], "unit": "%",
         "note": f"{top1['name'] if top1 else '—'} · 상한 없음"},
        {"key": "top3", "label": "Top3 합계", "value": con["top3_nav_pct"], "unit": "%",
         "note": "상한 없음"},
        {"key": "semis", "label": "반도체·AI 하드웨어", "value": con["semis_chain_nav_pct"],
         "unit": "%", "note": "메모리 + 장비·부품 · 상한 없음"},
        {"key": "cash", "label": "현금성 자산", "value": con["cash_weight_pct"],
         "unit": "%", "note": "목표·범위 없음"},
    ]


# --------------------------------------------------------------------------- #
# 스냅샷
# --------------------------------------------------------------------------- #
def ledger_hashes(as_of: str) -> dict:
    """원장 파일별 **기준일 시점 해시** — 그 날짜까지의 행만으로 계산한다.

    파일 전체를 해시하면 원장이 자랄 때마다 과거 스냅샷의 해시가 어긋난다(2026-12-02 발견).
    그래서 행 단위로 `기준일 이하`만 골라 정규화한 뒤 해시한다. 파일 이름이 기준일인
    가격·벤치마크 파일은 as_of 이후 파일을 아예 넣지 않는다.
    """
    out: dict[str, str] = {}
    for p in sorted(C.LEDGER.rglob("*.jsonl")):
        rel = str(p.relative_to(C.ROOT))
        if p.parent.name in ("prices", "benchmarks") and p.stem > as_of:
            continue
        rows = C.read_jsonl(p)
        kept = []
        for r in rows:
            d = r.get("trade_date") or r.get("date")
            if d is None or d <= as_of:
                kept.append(r)
        payload = "\n".join(json.dumps(r, ensure_ascii=False, sort_keys=True,
                                       separators=(",", ":")) for r in kept)
        out[rel] = C.sha256_bytes(payload.encode("utf-8"))
    return out


def relaunch_record() -> dict | None:
    """공식 기산 리셋 기록(data/relaunch_{기산일}.json) — 있으면 새 사슬의 머리가 이전 기산을 잇는다."""
    path = C.ROOT / "data" / f"relaunch_{C.INCEPTION_DATE}.json"
    return C.read_json(path) if path.exists() else None


def build_snapshot(inp: dict, agg: dict, rev: dict | None = None,
                   nav_index: float = C.NAV_INDEX_BASE, prev: dict | None = None,
                   prev_hash: str | None = None) -> dict:
    as_of = inp["as_of"]
    price_dates = sorted({r.get("price_date") for r in inp["price_rows"] if r.get("price_date")})
    snap = {
        "snapshot_id": f"snap_{as_of}",
        "as_of": as_of,
        "version": (rev or {}).get("version", "v1"),
        "valuation": {
            "price_date": price_dates[-1] if price_dates else None,
            "basis": (rev or {}).get("basis") or "KRX 정규장 확정 종가 · 정규장 종가(해외) · 매매기준율(환율)",
            "market_note": (rev or {}).get("market_note") or "",
            "fx": {"pair": "USDKRW", "rate": inp["fx"]["rate"], "source": inp["fx"]["source"]},
        },
        "inception": {"date": C.INCEPTION_DATE, "nav_index_base": C.NAV_INDEX_BASE},
        "nav": {
            "equity_krw": agg["equity_krw"], "cash_krw": agg["cash_krw"],
            "nav_krw": agg["nav_krw"], "nav_index": nav_index,
            "cost_krw": agg["cost_krw"], "pnl_krw": agg["pnl_krw"],
            "return_pct_preinception": agg["return_pct"],
        },
        "settlement": {
            "cash_flow_krw": external_flow(as_of, inp["cash_flows"]),
            "daily_return_pct": None,
            "prev_nav_krw": prev["nav"]["nav_krw"] if prev else None,
            "trade_count": len([t for t in inp["transactions"] if t.get("trade_date") == as_of]),
        },
        "accounts": [{k: a[k] for k in ("id", "label", "display_no", "equity_krw",
                                        "cash_krw", "total_krw", "cost_krw",
                                        "pnl_krw", "return_pct")} for a in agg["accounts"]],
        "positions": [{k: p[k] for k in ("lot_id", "account", "ticker", "qty",
                                         "avg_price_local", "currency", "cost_krw",
                                         "price_local", "value_krw", "pnl_krw",
                                         "return_pct")} for p in agg["positions"]],
        "ledger_hashes": ledger_hashes(as_of),
        "ledger_hash_method": "rows_at_or_before_date",
        "prev_snapshot": prev["as_of"] if prev else None,
        "prev_hash": prev_hash if prev_hash is not None else (prev["hash"] if prev else None),
    }
    if prev is None and not rev:
        rec = relaunch_record()
        if rec:
            snap["epoch"] = {
                "id": f"{as_of}-relaunch",
                "prior_inception": rec.get("prior_inception"),
                "prior_snapshot": {"as_of": rec["pilot"]["dates"][-1],
                                  "object_hash": rec["pilot"]["last_object_hash"],
                                  "file": rec["pilot"]["archive"] + "snapshots/"
                                          + rec["pilot"]["dates"][-1] + ".json"},
                "record": f"data/relaunch_{as_of}.json",
                "reason": rec.get("reason"),
            }
    if rev:
        snap["revision"] = rev
    if prev:
        cf = external_flow(as_of, inp["cash_flows"])
        snap["settlement"]["daily_return_pct"] = (
            (agg["nav_krw"] - cf) / prev["nav"]["nav_krw"] - 1) * 100 if prev["nav"]["nav_krw"] else 0.0
    return C.seal_object(snap)


def write_snapshot(inp: dict, agg: dict, revision: dict | None = None) -> tuple[dict, str]:
    as_of = inp["as_of"]
    path = C.snapshot_path(as_of)
    prior = load_snapshots(as_of)
    if prior and prior[-1]["as_of"] == as_of:
        prior = prior[:-1]
    prev = prior[-1] if prior else None
    prev_hash = None
    if revision and not revision.get("resupersede"):
        # 같은 시점의 정정(기산 스냅샷) — 지수는 기산 기준값 그대로, 체인만 이전 버전 해시를 잇는다.
        nav_index = C.NAV_INDEX_BASE
        prev_hash = revision.get("supersedes_hash")
        prev = None
    elif prev is None:
        nav_index = C.NAV_INDEX_BASE
        rec = relaunch_record()
        if rec:
            # 기산 리셋: 파일럿의 마지막 스냅샷 해시를 이어 새 사슬의 머리를 만든다(지우지 않고 잇는다).
            prev_hash = rec["pilot"]["last_object_hash"]
    else:
        cf = external_flow(as_of, inp["cash_flows"])
        r = ((agg["nav_krw"] - cf) / prev["nav"]["nav_krw"] - 1) if prev["nav"]["nav_krw"] else 0.0
        nav_index = prev["nav"]["nav_index"] * (1 + r)
    fresh = build_snapshot(inp, agg, rev=revision, nav_index=nav_index, prev=prev,
                           prev_hash=prev_hash)
    if path.exists():
        existing = C.read_json(path)
        if existing.get("hash") != fresh["hash"]:
            return existing, "differs"
        return existing, "unchanged"
    C.write_json(path, fresh)
    return fresh, "written"


def revision_for(as_of: str) -> dict | None:
    """기산 스냅샷 재봉인(v2) 정보. data/snapshot_revisions/{date}.json 이 있으면 그 내용을 쓴다."""
    path = C.ROOT / "data" / "snapshot_revisions" / f"{as_of}.json"
    if not path.exists():
        return None
    rev = C.read_json(path)
    # 정정이 여러 번 이어지면 current 가 현재 봉인의 필드를 갖는다(v2 는 초기 정정 기록).
    return (rev.get("current", {}).get("snapshot_fields")
            or rev.get("v2", {}).get("snapshot_fields") or None)


# --------------------------------------------------------------------------- #
# 조립
# --------------------------------------------------------------------------- #
def build(as_of: str | None = None, revision: dict | None = None) -> dict:
    as_of = as_of or C.INCEPTION_DATE
    inp = load_inputs(as_of)
    state = state_asof(inp)
    positions = value_positions(inp, state)
    agg = aggregate(positions, state["accounts"], inp["fx"]["rate"])
    sig = signals(inp, agg)

    snaps = load_snapshots(as_of)
    if not any(s["as_of"] == as_of for s in snaps):
        prior = [s for s in snaps if s["as_of"] < as_of]
        prev = prior[-1] if prior else None
        if prev is None:
            nav_index = C.NAV_INDEX_BASE
        else:
            cf = external_flow(as_of, inp["cash_flows"])
            r = ((agg["nav_krw"] - cf) / prev["nav"]["nav_krw"] - 1) if prev["nav"]["nav_krw"] else 0.0
            nav_index = prev["nav"]["nav_index"] * (1 + r)
        series = twr_series(prior, inp["cash_flows"])
        last_cum = series[-1]["twr_cum_pct"] if series else 0.0
        cur_cum = (nav_index / C.NAV_INDEX_BASE - 1) * 100
        snaps = prior + [{"as_of": as_of, "nav": {"nav_krw": agg["nav_krw"], "nav_index": nav_index},
                          "valuation": {"price_date": inp["price_rows"][0].get("price_date")}}]
    else:
        cur = next(s for s in snaps if s["as_of"] == as_of)
        nav_index = cur["nav"]["nav_index"]

    bench = benchmark_series(as_of)
    perf = performance(snaps, inp["benchmarks"], inp["cash_flows"], bench)
    latest = perf["series"][-1]

    derived = {
        "as_of": as_of,
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "inception": {"date": C.INCEPTION_DATE, "nav_index_base": C.NAV_INDEX_BASE},
        "currency": "KRW",
        "fee_basis": "net_of_fees",
        "price_date": snaps[-1]["valuation"].get("price_date") or inp["price_rows"][0].get("price_date"),
        "valuation_basis": "KRX 정규장 확정 종가 (국내) · 정규장 종가 (해외) · 매매기준율 (환율)",
        "totals": {k: agg[k] for k in ("equity_krw", "cash_krw", "nav_krw", "cost_krw",
                                       "pnl_krw", "return_pct", "equity_weight_pct",
                                       "cash_weight_pct", "day_pnl_krw", "day_pnl_pct",
                                       "prev_equity_krw")},
        "nav_index": nav_index,
        "twr_cum_pct": latest["twr_cum_pct"],
        "twr_daily_pct": latest["twr_daily_pct"],
        "positions": agg["positions"],
        "securities": agg["securities"],
        "accounts": agg["accounts"],
        "buckets": agg["buckets"],
        "cash_bucket": agg["cash_bucket"],
        "concentration": agg["concentration"],
        "fx": inp["fx"],
        "currency_decomposition": currency_decomposition(agg["positions"], agg["cost_krw"], inp),
        "performance": perf,
        "day": {"price_date": agg["price_date_cur"], "prev_price_date": agg["prev_price_date"],
                "pnl_krw": agg["day_pnl_krw"], "pct": agg["day_pnl_pct"]},
        "comparison": comparison_series(as_of),
        "state_notes": state["notes"],
        "signals": sig,
        "compliance": compliance(sig, inp["ips"], as_of, latest.get("bench_cum_pct"),
                                 latest["twr_cum_pct"]),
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
        "accounts_meta": state["accounts"],
    }
    derived["accounts_meta_at"] = inp.get("accounts_meta_at")

    # 기산 스냅샷 정정 기록(v1→v2) — 있으면 화면이 사유·종목별 차이를 그대로 보여준다
    rev_path = C.ROOT / "data" / "snapshot_revisions" / f"{C.INCEPTION_DATE}.json"
    derived["revision_record"] = C.read_json(rev_path) if rev_path.exists() else None
    # 기산 리셋 기록과 출범 전 기록 — 화면은 이 두 파일의 숫자만 옮긴다
    derived["relaunch"] = relaunch_record()
    pre_path = C.META / "preinception.json"
    derived["preinception"] = C.read_json(pre_path) if pre_path.exists() else None

    # 전일 대비 변화(있을 때만)
    if len(perf["series"]) >= 2:
        prev_row = perf["series"][-2]
        derived["change"] = {
            "prev_date": prev_row["date"],
            "nav_krw": agg["nav_krw"] - prev_row["nav_krw"],
            "nav_pct": ((agg["nav_krw"] - prev_row["nav_krw"]) / prev_row["nav_krw"] * 100)
                       if prev_row["nav_krw"] else None,
            "twr_pct": latest["twr_daily_pct"],
            "cash_flow_krw": latest["cash_flow_krw"],
        }
    else:
        derived["change"] = None

    # 봉인 정보
    snap_path = C.snapshot_path(as_of)
    man = C.manifest()
    item = C.seal_item(as_of, man) or {}
    derived["seal"] = {
        "snapshot_path": f"snapshots/{as_of}.json",
        "snapshot_hash": C.sha256_file(snap_path) if snap_path.exists() else None,
        "ots_file": item.get("ots"), "ots_status": item.get("status", "not_submitted"),
        "attestations": item.get("attestations", []),
        "submitted_at": item.get("submitted_at"), "bitcoin_block": item.get("bitcoin_block"),
        "digest": item.get("digest"),
        "ledger_change_note": man.get("ledger_change_note"),
        "superseded": man.get("superseded", []),
        "revision": man.get("revision"),
        "ips_items": [i for i in man.get("items", []) if str(i.get("name", "")).startswith("ips")],
        "snapshot_items": [i for i in man.get("items", []) if str(i.get("name", "")).startswith("snapshot")],
        "archived_items": man.get("archived", []),
        "manifest_relaunch": man.get("relaunch"),
    }
    if snap_path.exists():
        snap = C.read_json(snap_path)
        derived["seal"]["snapshot_object_hash"] = snap.get("hash")
        derived["seal"]["prev_hash"] = snap.get("prev_hash")
        derived["seal"]["prev_snapshot"] = snap.get("prev_snapshot")
        derived["seal"]["ledger_hashes"] = snap.get("ledger_hashes", {})
        derived["seal"]["snapshot_version"] = snap.get("version", "v1")
        # 정정 스냅샷이면 스냅샷의 revision(사유)과 manifest revision(기록 파일·요약)을 합쳐
        # 화면의 '정정 이력' 줄이 비지 않게 한다(2026-12-05 — v2·v3 재봉인에서 '없음'으로 보이던 문제).
        snap_rev = snap.get("revision")
        if snap_rev:
            merged = dict(derived["seal"].get("revision") or {})
            merged.update({k: v for k, v in snap_rev.items() if k not in ("note", "record")})
            merged["note"] = snap_rev.get("reason") or merged.get("note")
            merged.setdefault("record", f"data/snapshot_revisions/{as_of}.json")
            derived["seal"]["revision"] = merged
        else:
            derived["seal"]["revision"] = derived["seal"]["revision"]

    # 봉인 지연: 화면 캡처 시각 → OTS 제출 시각
    captured = inp.get("accounts_meta_at")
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


def agg_date_txt(d: dict) -> str:
    day = d.get("day") or {}
    return f"{day.get('prev_price_date') or '—'} → {day.get('price_date') or '—'} 종가"


def summary(d: dict) -> str:
    t = d["totals"]
    c = d["concentration"]
    perf = d["performance"]
    bench = perf["series"][-1].get("bench_cum_pct")
    return "\n".join([
        f"기준일 {d['as_of']} · 가격 {d['price_date']} 종가 · IPS v{d['ips']['version']} ({d['ips']['status']})"
        f" · 스냅샷 {d['seal'].get('snapshot_version', 'v1')}",
        f"주식 {C.kwr(t['equity_krw'])} + 현금 {C.kwr(t['cash_krw'])} = NAV {C.kwr(t['nav_krw'])}"
        f" · 지수 {d['nav_index']:,.2f}",
        f"누적 TWR {C.pct(d['twr_cum_pct'])}% · 일일 {C.pct(d['twr_daily_pct']) if d['twr_daily_pct'] is not None else '—'}%"
        f" · 벤치마크 {C.pct(bench) if bench is not None else '—'}%"
        f" · 표본 {perf['sample']['days']}일",
        f"당일 변동 {C.signed(t['day_pnl_krw']) if t['day_pnl_krw'] is not None else '—'}원"
        f" ({C.pct(t['day_pnl_pct']) if t['day_pnl_pct'] is not None else '—'}%)"
        f" · {agg_date_txt(d)}",
        f"투입원금 {C.kwr(t['cost_krw'])} · 평가손익 {C.signed(t['pnl_krw'])} ({C.pct(t['return_pct'])}%)",
        f"모니터링(상한 없음): 현금 {C.pct(c['cash_weight_pct'], signed=False)}% · Top1 {C.pct(c['top1_nav_pct'], signed=False)}%"
        f" · Top3 {C.pct(c['top3_nav_pct'], signed=False)}% · 반도체 {C.pct(c['semis_chain_nav_pct'], signed=False)}%",
        "원칙 점검: " + ", ".join(f"{x['id']}={x['status']}" for x in d["compliance"]),
    ])


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--as-of", default=None, help="기준일 YYYY-MM-DD (기본: 기산일)")
    ap.add_argument("--seal", action="store_true", help="스냅샷 파일을 봉인해 쓴다")
    ap.add_argument("--revision", default=None, help="기산 스냅샷 재봉인 버전(v2 등). data/snapshot_revisions/{기산일}.json 참조")
    args = ap.parse_args()

    as_of = args.as_of or C.INCEPTION_DATE
    if as_of < C.INCEPTION_DATE:
        print(f"[fail] 기준일이 기산일({C.INCEPTION_DATE})보다 앞섭니다: {as_of}", file=sys.stderr)
        return 2

    revision = revision_for(as_of) if args.revision else None
    inp = load_inputs(as_of)
    state = state_asof(inp)
    positions = value_positions(inp, state)
    agg = aggregate(positions, state["accounts"], inp["fx"]["rate"])
    # 1차: 스냅샷을 쓰기 전에 계산 경로를 한 번 완주한다(계산이 깨진 채로 봉인하지 않기 위해)
    build(as_of, revision=revision)
    if args.seal:
        snap, st = write_snapshot(inp, agg, revision=revision)
        print(f"[seal] {as_of} {st} · version {snap.get('version')} · hash {snap['hash'][:16]}…")
    d = build(as_of, revision=revision)
    out = C.DERIVED / f"{as_of}.json"
    C.write_json(out, d)
    print(summary(d))
    print(f"→ {out.relative_to(C.ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

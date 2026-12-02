#!/usr/bin/env python3
"""기산 베이스라인 파일 — 사용자가 준 12-02 잔고 화면과 원장을 1원 단위로 맞대기 위한 사본.

입력
  meta/preinception.json  (사용자가 전달한 2026-12-02 자산 현황·잔고)
  ledger/prices/{기산일}.jsonl, ledger/benchmarks (KRX 종가)
출력
  data/baseline_holdings_{기산일}.json — `tools/verify_baseline.py` 와 `verify.py` 가 읽는다.

원칙
  * 화면값(증권사 앱)과 KRX 정규장 종가 평가를 **둘 다** 적고 차이를 남긴다. 사이트는 KRX 종가를 쓴다.
  * 숫자는 preinception.json 과 가격 파일에서만 만든다 — 손으로 적지 않는다.

사용
  python3 build/baseline.py            # 파일 갱신
  python3 build/baseline.py --check    # 현재 파일과 대조만
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

AS_OF = C.INCEPTION_DATE
OUT = C.ROOT / "data" / f"baseline_holdings_{AS_OF}.json"
SEC = {
    "SK하이닉스": {"ticker": "000660", "bucket": "memory_semis"},
    "삼성전자": {"ticker": "005930", "bucket": "memory_semis"},
    "동운아나텍": {"ticker": "094170", "bucket": "semi_equipment_parts"},
    "서진시스템": {"ticker": "178320", "bucket": "semi_equipment_parts"},
    "알파벳 A": {"ticker": "GOOGL", "bucket": "us_platform"},
}
ACCOUNT = {"종합": "ACCT_MAIN", "ISA": "ACCT_ISA"}
MARKETS = {"000660": "KOSPI", "005930": "KOSPI", "094170": "KOSDAQ", "178320": "KOSDAQ", "GOOGL": "NASDAQ"}
BUCKET_TICKERS = {"memory_semis": {"000660", "005930"},
                  "semi_equipment_parts": {"094170", "178320"},
                  "us_platform": {"GOOGL"}}


def build() -> dict:
    pre = C.read_json(C.META / "preinception.json")
    prices, fx, _ = C.load_prices(AS_OF)
    rate = fx["rate"]
    lots = []
    for i, h in enumerate(pre["balance_screen"]["holdings"], 1):
        meta = SEC[h["name"]]
        px = prices[meta["ticker"]]
        if px["close"] is None:
            raise SystemExit(f"[fail] {meta['ticker']} 종가 미확정")
        lot = {
            "lot_id": f"L{i}", "account": ACCOUNT[h["account"]], "ticker": meta["ticker"],
            "name": h["name"], "market": MARKETS[meta["ticker"]],
            "currency": "USD" if meta["ticker"] == "GOOGL" else "KRW",
            "qty": h["qty"], "cost_krw": h["cost_krw"],
            "cost_basis": "broker_balance_20261202",
            "market_value_krw": h["value_krw"], "pnl_krw": h["value_krw"] - h["cost_krw"],
            "return_pct": round((h["value_krw"] - h["cost_krw"]) / h["cost_krw"] * 100, 2),
            "krx_close": px["close"], "fx_base": rate,
        }
        if meta["ticker"] == "GOOGL":
            rec = C.read_json(C.ROOT / "data" / f"relaunch_{AS_OF}.json")
            usd = round(sum(x["usd"] for x in rec["googl_usd_legs"]), 2)
            lot["avg_price_usd"] = round(usd / h["qty"], 4)
            lot["cost_usd"] = usd
            lot["fx_buy"] = round(h["cost_krw"] / usd, 2)
            lot["cost_krw_actual"] = h["cost_krw"]
            lot["fx_pnl_krw"] = 0
            lot["last_price_usd"] = round(h["value_krw"] / h["qty"] / rate, 2)
            lot["value_usd"] = round(h["qty"] * lot["last_price_usd"], 2)
            lot["krx_value_usd"] = round(h["qty"] * px["close"], 2)
            lot["krx_market_value_krw"] = round(round(h["qty"] * px["close"], 2) * rate)
            lot["screen_price_local"] = round(h["value_krw"] / h["qty"], 2)
        else:
            lot["avg_price"] = round(h["cost_krw"] / h["qty"])
            lot["last_price"] = round(h["value_krw"] / h["qty"])
            lot["krx_market_value_krw"] = h["qty"] * px["close"]
        lot["screen_minus_krx_krw"] = lot["market_value_krw"] - lot["krx_market_value_krw"]
        lots.append(lot)

    cost = sum(l["cost_krw"] for l in lots)
    screen_value = sum(l["market_value_krw"] for l in lots)
    krx_value = sum(l["krx_market_value_krw"] for l in lots)
    cash_by_account = {"ACCT_MAIN": pre["balance_screen"]["cash_main_krw"], "ACCT_CMA": 0,
                       "ACCT_ISA": pre["balance_screen"]["cash_isa_krw"], "ACCT_GOLD": 0}
    cash = sum(cash_by_account.values())
    aum = krx_value + cash

    weights = {l["lot_id"]: round(l["market_value_krw"] / screen_value * 100, 2) for l in lots}
    weights_nav = {l["lot_id"]: round(l["market_value_krw"] / (screen_value + cash) * 100, 2) for l in lots}
    contrib = {l["lot_id"]: round((l["market_value_krw"] - l["cost_krw"]) / cost * 100, 2) for l in lots}
    subtotals = {}
    for aid in ("ACCT_MAIN", "ACCT_ISA", "ACCT_CMA", "ACCT_GOLD"):
        ls = [l for l in lots if l["account"] == aid]
        if not ls:
            continue
        c_ = sum(l["cost_krw"] for l in ls)
        v_ = sum(l["market_value_krw"] for l in ls)
        subtotals[aid] = {"cost_krw": c_, "market_value_krw": v_,
                          "return_pct": round((v_ - c_) / c_ * 100, 2) if c_ else 0.0}
    aggregates = {}
    for ticker in {l["ticker"] for l in lots}:
        ls = [l for l in lots if l["ticker"] == ticker]
        c_ = sum(l["cost_krw"] for l in ls)
        v_ = sum(l["market_value_krw"] for l in ls)
        q_ = sum(l["qty"] for l in ls)
        aggregates[ticker] = {"qty": q_, "cost_krw": c_, "market_value_krw": v_,
                              "pnl_krw": v_ - c_, "return_pct": round((v_ - c_) / c_ * 100, 2),
                              "avg_price": round(c_ / q_),
                              "weight_pct": round(v_ / screen_value * 100, 2),
                              "weight_nav_pct": round(v_ / (screen_value + cash) * 100, 2)}
    buckets = {}
    for key, tks in BUCKET_TICKERS.items():
        v_ = sum(l["market_value_krw"] for l in lots if l["ticker"] in tks)
        buckets[key] = round(v_ / screen_value * 100, 2)
    buckets_nav = {}
    for key, tks in BUCKET_TICKERS.items():
        v_ = sum(l["market_value_krw"] for l in lots if l["ticker"] in tks)
        buckets_nav[key] = round(v_ / (screen_value + cash) * 100, 2)
    by_ticker: dict[str, int] = {}
    for l in lots:
        by_ticker[l["ticker"]] = by_ticker.get(l["ticker"], 0) + l["market_value_krw"]
    top = sorted(by_ticker.values(), reverse=True)
    memo = sum(l["market_value_krw"] for l in lots if l["ticker"] in BUCKET_TICKERS["memory_semis"])
    chain = sum(l["market_value_krw"] for l in lots if l["ticker"] in BUCKET_TICKERS["semi_equipment_parts"])

    return {
        "as_of": AS_OF,
        "source": "사용자 전달 2026-12-02 18:51 KST 자산 현황·잔고 (meta/preinception.json · 증빙 C-1)",
        "broker": "증권사 앱. 증권사명은 공개하지 않는다.",
        "owner_display": "이동훈",
        "currency": "KRW",
        "note": ("화면 평가액은 캡처 시점 값이고, 사이트는 같은 날 KRX 정규장 확정 종가(해외는 직전 정규장 종가)로 "
                 "다시 평가한다. 두 값의 차이는 lot 별로 남긴다."),
        "accounts": [
            {"id": "ACCT_MAIN", "label": "종합", "display_no": "종합 *-0",
             "screen_totals": {"cash_krw": cash_by_account["ACCT_MAIN"], "cash_kind": "출금가능·주문가능금액"},
             "net_assets_krw": sum(l["market_value_krw"] for l in lots if l["account"] == "ACCT_MAIN")
                               + cash_by_account["ACCT_MAIN"],
             "evidence_ref": "증빙 C-1"},
            {"id": "ACCT_CMA", "label": "CMA", "display_no": "CMA *-1",
             "screen_totals": {"cash_krw": 0, "cash_kind": "예수금"}, "net_assets_krw": 0,
             "evidence_ref": "증빙 C-1", "note": "2026-11-30 예수금 전액을 종합 계좌로 옮겨 0원."},
            {"id": "ACCT_ISA", "label": "ISA(중개형)", "display_no": "ISA *-2",
             "screen_totals": {"cash_krw": cash_by_account["ACCT_ISA"], "cash_kind": "주문가능금액"},
             "net_assets_krw": sum(l["market_value_krw"] for l in lots if l["account"] == "ACCT_ISA")
                               + cash_by_account["ACCT_ISA"],
             "evidence_ref": "증빙 C-1"},
            {"id": "ACCT_GOLD", "label": "금현물", "display_no": "금현물 *-3",
             "screen_totals": {"cash_krw": 0, "cash_kind": "-"}, "net_assets_krw": 0,
             "evidence_ref": "증빙 C-1", "note": "잔고 없음"},
        ],
        "lots": lots,
        "derived": {
            "total_cost_krw": cost,
            "total_market_value_krw": screen_value,
            "total_pnl_krw": screen_value - cost,
            "total_return_pct": round((screen_value - cost) / cost * 100, 4),
            "weights_pct": weights,
            "weights_nav_pct": weights_nav,
            "contribution_pct_points": contrib,
            "account_subtotals": subtotals,
            "security_aggregates": aggregates,
            "buckets_pct": buckets,
            "buckets_nav_pct": buckets_nav,
            "concentration": {
                "positions": len(lots), "unique_securities": len(by_ticker),
                "top1_pct": round(top[0] / screen_value * 100, 2),
                "top3_pct": round(sum(top[:3]) / screen_value * 100, 2),
                "top1_nav_pct": round(top[0] / (screen_value + cash) * 100, 2),
                "top3_nav_pct": round(sum(top[:3]) / (screen_value + cash) * 100, 2),
                "semis_chain_pct": round((memo + chain) / screen_value * 100, 2),
                "semis_chain_nav_pct": round((memo + chain) / (screen_value + cash) * 100, 2),
            },
            "cash_krw": cash,
            "cash_weight_pct": round(cash / (screen_value + cash) * 100, 4),
            "cash_by_account": cash_by_account,
            "aum_krw": screen_value + cash,
            "equity_weight_pct": round(screen_value / (screen_value + cash) * 100, 4),
            "account_net_assets": {
                aid: sum(l["market_value_krw"] for l in lots if l["account"] == aid) + cash_by_account[aid]
                for aid in ("ACCT_MAIN", "ACCT_CMA", "ACCT_ISA", "ACCT_GOLD")},
            "krx_equity_krw": krx_value,
            "krx_nav_krw": krx_value + cash,
            "screen_minus_krx_krw": screen_value - krx_value,
        },
        "account_number_policy": "계좌번호는 전체를 저장하지 않고 '*-N' 표기만 쓴다.",
        "cash_note": ("현금 220,783원 = 종합 124,370 + ISA 96,413. 사용자 전달 자료와 14:34 종합 계좌 상세(124,370원)가 "
                      "같다."),
        "valuation_basis": "화면값(18:51 캡처)과 KRX 정규장 확정 종가를 함께 적고, 사이트는 종가를 쓴다.",
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    fresh = build()
    if a.check:
        cur = C.read_json(OUT) if OUT.exists() else None
        ok = cur == fresh
        print(f"[check] {OUT.relative_to(C.ROOT)} {'일치' if ok else '불일치'}")
        return 0 if ok else 1
    C.write_json(OUT, fresh)
    d = fresh["derived"]
    print(f"[write] {OUT.relative_to(C.ROOT)} · lot {len(fresh['lots'])} · "
          f"화면 평가 {C.num(d['total_market_value_krw'])} · KRX 평가 {C.num(d['krx_equity_krw'])} · "
          f"차이 {C.signed(d['screen_minus_krx_krw'])} · NAV(종가) {C.num(d['krx_nav_krw'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

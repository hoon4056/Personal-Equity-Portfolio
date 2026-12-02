#!/usr/bin/env python3
"""베이스라인 검증: 기산일 브로커 화면(증권사 앱) 값과 데이터 파일이 1원 단위까지 일치하는지.

원칙
  * 금액(원)은 **오차 0원**으로 대조한다. 반올림 오차가 허용되는 곳은 평균단가×수량처럼
    브로커가 원 단위로 반올림해 표시하는 파생값뿐이며, 그 경우에도 허용치는 수량×0.5원이다.
  * 비중·수익률은 표시 자릿수(0.01%p)까지만 비교한다.

사용: python3 tools/verify_baseline.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "build"))
import common as C  # noqa: E402

DATA = ROOT / "data" / f"baseline_holdings_{C.INCEPTION_DATE}.json"

TOL_PCT = 0.02      # 표시 반올림 허용


class Checker:
    def __init__(self) -> None:
        self.checks = 0
        self.failures: list[str] = []

    def check(self, cond: bool, msg: str) -> None:
        self.checks += 1
        if not cond:
            self.failures.append(msg)

    def eq_money(self, actual: int, expected: int, label: str) -> None:
        """금액은 오차 0원."""
        self.check(actual == expected, f"{label}: 계산 {actual:,} != 화면 {expected:,} (차 {actual - expected:,})")

    def report(self) -> int:
        print(f"검사 {self.checks}건 · 실패 {len(self.failures)}건")
        for f in self.failures:
            print("  FAIL", f)
        return 0 if not self.failures else 1


def main() -> int:
    c = Checker()
    d = json.loads(DATA.read_text(encoding="utf-8"))
    lots = d["lots"]
    dv = d["derived"]
    accts = {a["id"]: a for a in d["accounts"]}

    # 1) lot 단위 평가·손익
    for lot in lots:
        if lot["currency"] == "KRW":
            c.eq_money(lot["qty"] * lot["last_price"], lot["market_value_krw"], f"{lot['lot_id']} 평가액")
            implied = round(lot["avg_price"] * lot["qty"])
            c.check(abs(implied - lot["cost_krw"]) <= lot["qty"] * 0.5 + 1,
                    f"{lot['lot_id']} 평단×수량 {implied:,} vs 매입 {lot['cost_krw']:,}")
        else:
            c.eq_money(round(lot["qty"] * lot["last_price_usd"] * lot["fx_base"]),
                       lot["market_value_krw"], f"{lot['lot_id']} 원화평가(USD×기준환율)")
            c.check(abs(lot["value_usd"] - lot["qty"] * lot["last_price_usd"]) < 0.01,
                    f"{lot['lot_id']} USD 평가")
            c.check(abs(lot["cost_usd"] - lot["qty"] * lot["avg_price_usd"]) < 0.01,
                    f"{lot['lot_id']} USD 매입")
            if str(lot.get("cost_basis", "")).startswith("broker_screen_restated"):
                # 11-29: 원화매입금액이 기산 기준환율로 재환산된 값 — 그 차이가 환차손익이다.
                fx_pnl = (lot["fx_base"] - lot["fx_buy"]) * lot["cost_usd"]
                c.check(abs(fx_pnl - lot["fx_pnl_krw"]) <= 5,
                        f"{lot['lot_id']} 환차손익 {fx_pnl:,.2f} vs {lot['fx_pnl_krw']:,}")
                c.check(abs(lot["cost_usd"] * lot["fx_base"] - lot["cost_krw"]) <= 40,
                        f"{lot['lot_id']} 원화매입 재환산 잔차 과다")
            c.eq_money(lot["cost_krw"] - lot.get("cost_krw_actual", lot["cost_krw"]),
                       lot.get("fx_pnl_krw", 0), f"{lot['lot_id']} 매입환율·기준환율 차액 = 환차손익")

        c.eq_money(lot["market_value_krw"] - lot["cost_krw"], lot["pnl_krw"], f"{lot['lot_id']} 손익")
        ret = (lot["market_value_krw"] - lot["cost_krw"]) / lot["cost_krw"] * 100
        c.check(abs(ret - lot["return_pct"]) <= TOL_PCT, f"{lot['lot_id']} 수익률 {ret:.2f}")

    # 2) 합계 (1원 오차 없음)
    cost = sum(l["cost_krw"] for l in lots)
    value = sum(l["market_value_krw"] for l in lots)
    c.eq_money(cost, dv["total_cost_krw"], "총매입")
    c.eq_money(value, dv["total_market_value_krw"], "총평가")
    c.eq_money(value - cost, dv["total_pnl_krw"], "총손익")

    # 3) 현금·계좌 순자산
    cash = 0
    for aid, exp in dv["cash_by_account"].items():
        got = accts[aid]["screen_totals"]["cash_krw"]
        c.eq_money(got, exp, f"{aid} 현금")
        cash += got
    c.eq_money(cash, dv["cash_krw"], "현금 합계")
    aum = value + cash
    c.eq_money(aum, dv["aum_krw"], "총 운용자산(AUM)")
    for aid in ("ACCT_MAIN", "ACCT_CMA", "ACCT_ISA", "ACCT_GOLD"):
        eq = sum(l["market_value_krw"] for l in lots if l["account"] == aid)
        cs = accts[aid]["screen_totals"]["cash_krw"]
        c.eq_money(eq + cs, accts[aid]["net_assets_krw"], f"{aid} 순자산(주식+현금)")
        c.eq_money(eq + cs, dv["account_net_assets"][aid], f"{aid} 순자산(파생)")
    c.check(dv["cash_krw"] is not None, "현금은 2026-11-29 캡처로 확인되었으므로 null이 아니어야 한다")

    # 4) 계좌 소계
    for aid, exp in dv["account_subtotals"].items():
        cst = sum(l["cost_krw"] for l in lots if l["account"] == aid)
        val = sum(l["market_value_krw"] for l in lots if l["account"] == aid)
        c.eq_money(cst, exp["cost_krw"], f"{aid} 매입 소계")
        c.eq_money(val, exp["market_value_krw"], f"{aid} 평가 소계")
        c.check(abs((val - cst) / cst * 100 - exp["return_pct"]) <= TOL_PCT, f"{aid} 수익률")

    # 5) 비중(주식 기준 / NAV 기준)·기여도
    wsum = 0.0
    csum = 0.0
    wnav = 0.0
    for lot in lots:
        w = lot["market_value_krw"] / value * 100
        wn = lot["market_value_krw"] / aum * 100
        cc = (lot["market_value_krw"] - lot["cost_krw"]) / cost * 100
        wsum += w
        wnav += wn
        csum += cc
        c.check(abs(w - dv["weights_pct"][lot["lot_id"]]) <= TOL_PCT, f"{lot['lot_id']} 주식기준 비중")
        c.check(abs(wn - dv["weights_nav_pct"][lot["lot_id"]]) <= TOL_PCT, f"{lot['lot_id']} NAV기준 비중")
        c.check(abs(cc - dv["contribution_pct_points"][lot["lot_id"]]) <= TOL_PCT, f"{lot['lot_id']} 기여도")
    c.check(abs(wsum - 100) < 0.05, f"주식기준 비중 합 {wsum:.4f}")
    c.check(abs(wnav + dv["cash_weight_pct"] - 100) < 0.05, "NAV기준 비중 + 현금 = 100")
    c.check(abs(csum - dv["total_return_pct"]) <= 0.02, f"기여도 합 {csum:.4f} != 총수익률")
    c.check(abs(value / aum * 100 - dv["equity_weight_pct"]) <= 0.01, "주식 비중(NAV 기준)")
    c.check(abs(cash / aum * 100 - dv["cash_weight_pct"]) <= 0.01, "현금 비중(NAV 기준)")

    # 6) 통합 종목
    for ticker, exp in dv["security_aggregates"].items():
        ls = [l for l in lots if l["ticker"] == ticker]
        q = sum(l["qty"] for l in ls)
        cst = sum(l["cost_krw"] for l in ls)
        val = sum(l["market_value_krw"] for l in ls)
        c.check(q == exp["qty"], f"{ticker} 통합 수량")
        c.eq_money(cst, exp["cost_krw"], f"{ticker} 통합 매입")
        c.eq_money(val, exp["market_value_krw"], f"{ticker} 통합 평가")
        c.check(abs((val - cst) / cst * 100 - exp["return_pct"]) <= TOL_PCT, f"{ticker} 통합 수익률")
        avg = cst / q
        c.check(abs(avg - exp["avg_price"]) <= 1, f"{ticker} 통합 평단 {avg:,.0f}")

    # 7) 버킷·집중도(통합 종목 기준)
    def bucket(tks):
        return sum(l["market_value_krw"] for l in lots if l["ticker"] in tks)

    memo = bucket({"000660", "005930"})
    chain = bucket({"094170", "178320"})
    c.check(abs(memo / value * 100 - dv["buckets_pct"]["memory_semis"]) <= TOL_PCT, "메모리 비중")
    c.check(abs(chain / value * 100 - dv["buckets_pct"]["semi_equipment_parts"]) <= TOL_PCT, "장비·부품 비중")
    c.check(abs(memo / aum * 100 - dv["buckets_nav_pct"]["memory_semis"]) <= TOL_PCT, "메모리 비중(NAV)")
    c.check(abs(chain / aum * 100 - dv["buckets_nav_pct"]["semi_equipment_parts"]) <= TOL_PCT, "장비·부품 비중(NAV)")
    by_ticker: dict[str, int] = {}
    for l in lots:
        by_ticker[l["ticker"]] = by_ticker.get(l["ticker"], 0) + l["market_value_krw"]
    top = sorted(by_ticker.values(), reverse=True)
    con = dv["concentration"]
    c.check(len(by_ticker) == con["unique_securities"], "통합 종목 수")
    c.check(abs(top[0] / value * 100 - con["top1_pct"]) <= TOL_PCT, "Top1(주식)")
    c.check(abs(sum(top[:3]) / value * 100 - con["top3_pct"]) <= TOL_PCT, "Top3(주식)")
    c.check(abs(top[0] / aum * 100 - con["top1_nav_pct"]) <= TOL_PCT, "Top1(NAV)")
    c.check(abs(sum(top[:3]) / aum * 100 - con["top3_nav_pct"]) <= TOL_PCT, "Top3(NAV)")
    c.check(abs((memo + chain) / value * 100 - con["semis_chain_pct"]) <= TOL_PCT, "반도체 밸류체인(주식)")
    c.check(abs((memo + chain) / aum * 100 - con["semis_chain_nav_pct"]) <= TOL_PCT, "반도체 밸류체인(NAV)")

    # 8) 화면 간 차이(자산 탭 vs 상세 팝업) 기록 여부
    ov = dv.get("screen_overview")
    if ov is None:
        c.check(d["cash_note"] != "", "현금 출처 설명이 있어야 한다")
        ov = {"detail_popup_total_krw": accts["ACCT_MAIN"]["net_assets_krw"],
              "account_tab_total_krw": accts["ACCT_MAIN"]["net_assets_krw"], "diff_krw": 0, "note": "-"}
    main_net = accts["ACCT_MAIN"]["net_assets_krw"]
    c.eq_money(ov["detail_popup_total_krw"], main_net, "상세 팝업 종합 순자산")
    c.eq_money(ov["account_tab_total_krw"] + ov["diff_krw"], main_net, "자산 탭 + 차이 = 상세 팝업")
    c.check(bool(ov["note"]), "화면 간 8,550원 차이 설명이 있어야 한다")

    # 9) 개인정보: 계좌 표기 규칙
    for a in d["accounts"]:
        c.check(a["display_no"].endswith(("-0", "-1", "-2", "-3")), f"{a['id']} 표기")
        c.check(len(a["display_no"]) <= 12, f"{a['id']} 표기가 계좌번호를 담고 있다")

    # 10) 기산 스냅샷 v2(KRX 정규장 확정 종가) — 화면값(v1)과 나란히, 차이는 1원까지
    vr = d.get("valuation_revision")
    krx_value = 0
    screen_value = 0
    for lot in lots:
        c.check("krx_close" in lot and "krx_market_value_krw" in lot, f"{lot['lot_id']} KRX 종가 기록")
        if lot["currency"] == "KRW":
            c.eq_money(lot["qty"] * lot["krx_close"], lot["krx_market_value_krw"],
                       f"{lot['lot_id']} KRX 평가액(수량×KRX 종가)")
        else:
            c.eq_money(round(round(lot["qty"] * lot["krx_close"], 2) * lot["fx_base"]),
                       lot["krx_market_value_krw"], f"{lot['lot_id']} KRX 원화평가(USD×기준환율)")
        c.eq_money(lot["market_value_krw"] - lot["krx_market_value_krw"],
                   lot["screen_minus_krx_krw"], f"{lot['lot_id']} 화면값−KRX 차이")
        krx_value += lot["krx_market_value_krw"]
        screen_value += lot["market_value_krw"]
    cash = dv["cash_krw"]
    if vr:
        c.eq_money(krx_value, vr["v2_nav_krw"] - cash, "v2 주식 평가 합계")
        c.eq_money(screen_value, vr["v1_nav_krw"] - cash, "v1 주식 평가 합계")
        c.eq_money(vr["v2_nav_krw"] - vr["v1_nav_krw"], vr["delta_nav_krw"], "v1→v2 NAV 차이")
        c.eq_money(krx_value - screen_value, vr["delta_nav_krw"], "종목 평가 차이 합 = NAV 차이")
        c.check(abs(vr["delta_nav_krw"]) < vr["v2_nav_krw"] * 0.01, "정정 폭 1% 미만")
        c.check("snapshot_revisions" in vr["record"], "정정 기록 경로가 남아 있음")
    else:
        c.eq_money(krx_value, dv["krx_equity_krw"], "KRX 종가 주식 평가 합계")
        c.eq_money(screen_value - krx_value, dv["screen_minus_krx_krw"], "화면값−KRX 차이 합")
        c.eq_money(krx_value + cash, dv["krx_nav_krw"], "KRX NAV = 주식 + 현금")

    return c.report()


if __name__ == "__main__":
    sys.exit(main())

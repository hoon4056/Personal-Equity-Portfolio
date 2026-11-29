#!/usr/bin/env python3
"""원장 → 스냅샷 → 화면 전 구간 재검산.

이 스크립트는 build/compute.py 를 import 하지 않는다. 같은 원장에서 산식을 **다시 구현**해
계산하고, 그 결과를 ① 브로커 화면 베이스라인 ② 봉인된 스냅샷 ③ 화면이 읽는 파생 데이터
④ 실제 HTML 문자열 ⑤ OTS 증명과 차례로 대조한다. 하나라도 어긋나면 종료코드 1.

사용: python3 verify.py [--quiet]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "build"))
sys.path.insert(0, str(ROOT / "tools"))
import common as C  # noqa: E402  (해시·표시 형식만 공유)

BUCKETS = {"memory_semis": "메모리", "semi_equipment_parts": "반도체 장비·부품",
           "us_platform": "미국 플랫폼"}
SEMIS = {"memory_semis", "semi_equipment_parts"}


class V:
    def __init__(self, quiet: bool = False) -> None:
        self.n = 0
        self.bad: list[str] = []
        self.quiet = quiet
        self.sections: dict[str, int] = {}

    def section(self, name: str) -> None:
        self.sections[name] = 0

    def ok(self, cond: bool, msg: str) -> bool:
        self.n += 1
        if not cond:
            self.bad.append(msg)
        return cond

    def eq(self, a, b, msg: str, tol=0) -> bool:
        if isinstance(a, float) or isinstance(b, float):
            return self.ok(abs(float(a) - float(b)) <= tol + 1e-9, f"{msg}: {a} != {b} (허용 {tol})")
        return self.ok(a == b, f"{msg}: {a} != {b}")

    def report(self) -> int:
        print(f"\n검사 {self.n}건 · 실패 {len(self.bad)}건")
        for b in self.bad:
            print("  FAIL", b)
        return 0 if not self.bad else 1


# --------------------------------------------------------------------------- #
# 1. 원장 읽기·스키마
# --------------------------------------------------------------------------- #
def load_ledger(v: V) -> dict:
    v.section("원장")
    lots = C.read_jsonl(C.LEDGER / "holdings_inception.jsonl")
    tx = C.read_jsonl(C.LEDGER / "transactions.jsonl")
    flows = C.read_jsonl(C.LEDGER / "cash_flows.jsonl")
    prices = {}
    fx = None
    for row in C.read_jsonl(C.LEDGER / "prices" / f"{C.INCEPTION_DATE}.jsonl"):
        if row.get("fx_pair") == "USDKRW":
            fx = row
        else:
            prices[row["ticker"]] = row
    accounts = C.read_json(C.META / "accounts.json")["accounts"]
    evidence = {e["ref"]: e for e in C.read_json(C.META / "evidence.json")["items"]}

    v.ok(len(lots) == 6, f"기산 보유 lot 수 {len(lots)}")
    ids = [l["lot_id"] for l in lots]
    v.ok(len(ids) == len(set(ids)), "lot_id 중복")
    required = {"lot_id", "account", "ticker", "qty", "cost_krw", "currency", "evidence_ref"}
    for l in lots:
        missing = required - set(l)
        v.ok(not missing, f"{l.get('lot_id')} 필수 필드 누락 {missing}")
        v.ok(l["ticker"] in prices, f"{l['lot_id']} 가격 없음 {l['ticker']}")
        refs = [r.strip().removeprefix("증빙").strip() for r in l["evidence_ref"].split("·")]
        for r in refs:
            v.ok(r in evidence, f"{l['lot_id']} 증빙 참조 {r} 가 evidence.json 에 없음")
        v.ok(l.get("opened_before_inception") is True, f"{l['lot_id']} 기산 전 보유 플래그")
    v.ok(fx is not None, "USDKRW 환율 행 없음")
    acct_ids = {a["id"] for a in accounts}
    for l in lots:
        v.ok(l["account"] in acct_ids, f"{l['lot_id']} 계좌 미정의 {l['account']}")
    for a in accounts:
        v.ok(re.fullmatch(r"[가-힣()A-Za-z ]+ \*-\d", a["display_no"]) is not None,
             f"{a['id']} 표기 규칙 위반: {a['display_no']}")
        v.ok(a["cash_krw"] is not None, f"{a['id']} 현금이 null")
    v.ok(len(tx) == 0 and len(flows) == 0, f"기산일 이후 체결 {len(tx)}건 / 현금흐름 {len(flows)}건")
    return {"lots": lots, "tx": tx, "flows": flows, "prices": prices, "fx": fx,
            "accounts": accounts, "evidence": evidence}


# --------------------------------------------------------------------------- #
# 2. 독립 재계산
# --------------------------------------------------------------------------- #
def recompute(L: dict) -> dict:
    fx = L["fx"]["rate"]
    pos = []
    for l in L["lots"]:
        close = L["prices"][l["ticker"]]["close"]
        if l["currency"] == "KRW":
            value = l["qty"] * close
        else:
            value = round(round(l["qty"] * close, 2) * fx)
        pos.append({**l, "price": close, "value": value,
                    "pnl": value - l["cost_krw"],
                    "ret": (value - l["cost_krw"]) / l["cost_krw"] * 100})
    equity = sum(p["value"] for p in pos)
    cash = sum(a["cash_krw"] for a in L["accounts"])
    nav = equity + cash
    cost = sum(p["cost_krw"] for p in pos)
    pnl = equity - cost
    for p in pos:
        p["w_equity"] = p["value"] / equity * 100
        p["w_nav"] = p["value"] / nav * 100
        p["contrib"] = p["pnl"] / cost * 100

    secs: dict[str, dict] = {}
    for p in pos:
        s = secs.setdefault(p["ticker"], {"qty": 0, "cost": 0, "value": 0, "bucket": p["bucket"],
                                         "name": p["name"], "accounts": set()})
        s["qty"] += p["qty"]
        s["cost"] += p["cost_krw"]
        s["value"] += p["value"]
        s["accounts"].add(p["account"])
    for s in secs.values():
        s["pnl"] = s["value"] - s["cost"]
        s["ret"] = s["pnl"] / s["cost"] * 100
        s["w_nav"] = s["value"] / nav * 100
        s["w_equity"] = s["value"] / equity * 100
        s["contrib"] = s["pnl"] / cost * 100

    bucket_val = {k: sum(p["value"] for p in pos if p["bucket"] == k) for k in BUCKETS}
    bucket_cost = {k: sum(p["cost_krw"] for p in pos if p["bucket"] == k) for k in BUCKETS}
    top = sorted((s["value"] for s in secs.values()), reverse=True)
    con = {
        "positions": len(pos), "securities": len(secs),
        "top1_nav": top[0] / nav * 100, "top3_nav": sum(top[:3]) / nav * 100,
        "top1_equity": top[0] / equity * 100, "top3_equity": sum(top[:3]) / equity * 100,
        "semis_nav": sum(bucket_val[k] for k in SEMIS) / nav * 100,
        "semis_equity": sum(bucket_val[k] for k in SEMIS) / equity * 100,
        "cash_w": cash / nav * 100, "equity_w": equity / nav * 100,
    }
    return {"pos": pos, "securities": secs, "equity": equity, "cash": cash, "nav": nav,
            "cost": cost, "pnl": pnl, "ret": pnl / cost * 100,
            "bucket_val": bucket_val, "bucket_cost": bucket_cost, "con": con}


# --------------------------------------------------------------------------- #
# 3. 베이스라인·스냅샷·파생 대조
# --------------------------------------------------------------------------- #
def check_baseline(v: V, R: dict, base: dict) -> None:
    v.section("베이스라인(브로커 화면)")
    dv = base["derived"]
    v.eq(sum(l["cost_krw"] for l in base["lots"]), R["cost"], "베이스라인 총매입")
    v.eq(R["cost"], dv["total_cost_krw"], "총매입")
    v.eq(R["equity"], dv["total_market_value_krw"], "총평가")
    v.eq(R["pnl"], dv["total_pnl_krw"], "총손익")
    v.eq(R["cash"], dv["cash_krw"], "현금 합계")
    v.eq(R["nav"], dv["aum_krw"], "총 운용자산")
    for aid, amount in dv["cash_by_account"].items():
        v.eq(amount, next(a["screen_totals"]["cash_krw"] for a in base["accounts"] if a["id"] == aid), f"{aid} 현금")
        eq_v = sum(p["value"] for p in R["pos"] if p["account"] == aid)
        v.eq(eq_v + amount, next(a["net_assets_krw"] for a in base["accounts"] if a["id"] == aid),
             f"{aid} 순자산(주식+현금)")
    for sec in base["lots"]:
        mine = next(p for p in R["pos"] if p["lot_id"] == sec["lot_id"])
        v.eq(mine["value"], sec["market_value_krw"], f"{sec['lot_id']} 평가액 1원 대조")
        v.eq(mine["pnl"], sec["pnl_krw"], f"{sec['lot_id']} 손익 1원 대조")
        v.eq(mine["value"] - mine["cost_krw"], sec["market_value_krw"] - sec["cost_krw"],
             f"{sec['lot_id']} 손익식")
    v.eq(round(R["ret"], 4), dv["total_return_pct"], "총수익률", tol=0.0001)
    v.eq(round(R["con"]["top3_nav"], 2), dv["concentration"]["top3_nav_pct"], "Top3(NAV)", tol=0.01)
    v.eq(round(R["con"]["semis_nav"], 2), dv["concentration"]["semis_chain_nav_pct"],
         "반도체 밸류체인(NAV)", tol=0.01)
    v.ok(abs(R["equity"] + R["cash"] - R["nav"]) == 0, "주식+현금=NAV (1원 오차 없음)")


def check_snapshot(v: V, R: dict, snap: dict) -> None:
    v.section("스냅샷·해시 체인")
    v.eq(snap["nav"]["nav_krw"], R["nav"], "스냅샷 NAV")
    v.eq(snap["nav"]["equity_krw"], R["equity"], "스냅샷 주식")
    v.eq(snap["nav"]["cash_krw"], R["cash"], "스냅샷 현금")
    v.eq(snap["nav"]["cost_krw"], R["cost"], "스냅샷 투입원금")
    v.eq(snap["nav"]["nav_index"], C.NAV_INDEX_BASE, "기산 지수 1,000")
    v.eq(len(snap["positions"]), len(R["pos"]), "스냅샷 포지션 수")
    for p in snap["positions"]:
        mine = next(x for x in R["pos"] if x["lot_id"] == p["lot_id"])
        v.eq(p["value_krw"], mine["value"], f"스냅샷 {p['lot_id']} 평가액")
        v.eq(p["cost_krw"], mine["cost_krw"], f"스냅샷 {p['lot_id']} 매입")
    recalc = C.sha256_bytes(C.canonical_bytes(snap))
    v.eq(recalc, snap["hash"], "스냅샷 해시 재계산")
    v.ok(snap["prev_hash"] is None, "첫 스냅샷 prev_hash 는 null")
    for path, h in snap["ledger_hashes"].items():
        v.eq(C.sha256_file(C.ROOT / path), h, f"원장 해시 {path} (봉인 후 변조 없음)")


def check_derived(v: V, R: dict, d: dict, snap: dict) -> None:
    v.section("파생 데이터")
    t = d["totals"]
    for key, mine in (("nav_krw", R["nav"]), ("equity_krw", R["equity"]),
                      ("cash_krw", R["cash"]), ("cost_krw", R["cost"]),
                      ("pnl_krw", R["pnl"])):
        v.eq(t[key], mine, f"파생 {key}")
    v.eq(round(t["return_pct"], 4), round(R["ret"], 4), "파생 총수익률", tol=0.0001)
    v.eq(round(t["cash_weight_pct"], 2), round(R["con"]["cash_w"], 2), "파생 현금 비중", tol=0.01)
    v.eq(len(d["securities"]), len(R["securities"]), "파생 통합 종목 수")
    for s in d["securities"]:
        mine = R["securities"][s["ticker"]]
        v.eq(s["qty"], mine["qty"], f"{s['ticker']} 수량")
        v.eq(s["value_krw"], mine["value"], f"{s['ticker']} 평가액")
        v.eq(s["cost_krw"], mine["cost"], f"{s['ticker']} 매입")
        v.eq(round(s["weight_nav_pct"], 2), round(mine["w_nav"], 2), f"{s['ticker']} 비중", tol=0.01)
        v.eq(round(s["contribution_pct"], 2), round(mine["contrib"], 2), f"{s['ticker']} 기여도", tol=0.01)
    csum = sum(s["contribution_pct"] for s in d["securities"])
    v.eq(round(csum, 2), round(R["ret"], 2), "기여도 합 = 총수익률", tol=0.01)
    wsum = sum(s["weight_nav_pct"] for s in d["securities"]) + d["concentration"]["cash_weight_pct"]
    v.ok(abs(wsum - 100) < 0.05, f"비중 합 + 현금 = 100 (실제 {wsum:.3f})")
    for a in d["accounts"]:
        v.eq(a["equity_krw"] + a["cash_krw"], a["total_krw"], f"{a['id']} 순자산 합")
    for b in d["buckets"]:
        v.eq(b["value_krw"], R["bucket_val"][b["key"]], f"버킷 {b['key']} 평가")
        v.eq(b["cost_krw"], R["bucket_cost"][b["key"]], f"버킷 {b['key']} 매입")
    # 통화 분해 항등식: 주가효과 + 환율효과 = 실제 지출 대비 손익
    for cur in d["currency_decomposition"]:
        v.eq(cur["price_effect_krw"] + cur["fx_effect_krw"], cur["total_effect_krw"],
             f"{cur['ticker']} 통화 분해 항등식")
        v.eq(cur["cost_krw_broker"] - cur["cost_krw_actual"], cur["fx_effect_krw"],
             f"{cur['ticker']} 환율효과 정의")
    v.eq(d["seal"]["snapshot_object_hash"], snap["hash"], "파생이 참조한 스냅샷 해시")
    v.eq(d["seal"]["snapshot_hash"], C.sha256_file(C.SNAPSHOTS / f"{C.INCEPTION_DATE}.json"),
         "스냅샷 파일 해시")
    # 성과: 기산 1점
    perf = d["performance"]
    v.eq(len(perf["series"]), 1, "성과 시계열 점 수")
    v.eq(perf["series"][0]["nav_index"], C.NAV_INDEX_BASE, "기산 지수")
    v.ok(perf["sample"]["days"] == 1, "표본 일수 1")
    mdd = next(r for r in perf["risk"] if r["key"] == "mdd")
    v.ok(mdd["value"] is None, "표본 1일에서는 MDD를 숫자로 쓰지 않는다")
    # 원칙 점검 (IPS v1.0 — 비중·섹터 상한 없음)
    comp = {c["id"]: c for c in d["compliance"]}
    v.ok(all(c["status"] != "breach" for c in d["compliance"]), "상한 초과(breach) 판정이 없다")
    v.ok(all("limit" not in c for c in d["compliance"]), "점검표에 정량 한도 필드가 없다")
    v.ok(d["ips"]["version"] == "1.0" and d["ips"]["status"] == "confirmed", "IPS v1.0 확정 상태")
    allowed = {"KOSPI", "KOSDAQ", "NASDAQ", "NYSE"}
    tx = C.read_jsonl(C.LEDGER / "transactions.jsonl")
    universe_out = [p for p in R["pos"] if p.get("market") not in allowed]
    v.eq(comp["IPS-2"]["actual"], len(universe_out), "유니버스 밖 자산 수")
    lev = [p for p in R["pos"] if p.get("instrument", "stock") != "stock"] + \
        [t for t in tx if t.get("instrument", "stock") != "stock" or t.get("credit")]
    v.eq(comp["IPS-4"]["actual"], len(lev), "레버리지·신용 기록 수")
    buys = [t for t in tx if t.get("side") == "buy"]
    v.eq(comp["IPS-5"]["actual"], len([t for t in buys if not t.get("thesis_ref")]),
         "사전 thesis 없는 매수")
    v.eq(comp["IPS-5"]["status"], "ok" if buys else "none", "thesis 점검 상태")
    hit = [p for p in R["pos"] if p["ret"] <= -25]
    v.eq(comp["IPS-6"]["actual"], len(hit), "−25% 도달 lot 수")
    memos = C.read_json(C.META / "journal.json")["postmortems"]
    for p in hit:
        v.ok(any(m["ticker"] == p["ticker"] and m["account"] == p["account"] for m in memos),
             f"−25% 도달 {p['lot_id']} 가설 재검토 메모 없음")
    v.ok(comp["IPS-8"]["status"] in ("none", "ok"), "기록 점검 상태가 초과가 아님")
    v.ok(comp["IPS-9"]["actual"] == C.NAV_INDEX_BASE, "기산 지수 1,000")
    v.eq(comp["IPS-1"]["status"], "pending", "벤치마크 초과는 산출 전")
    # 모니터링 — 상한이 아니라 값을 그대로 공시
    mon = {m["key"]: m["value"] for m in d["monitoring"]}
    v.eq(round(mon["top3"], 2), round(R["con"]["top3_nav"], 2), "모니터링 Top3", tol=0.01)
    v.eq(round(mon["semis"], 2), round(R["con"]["semis_nav"], 2), "모니터링 반도체", tol=0.01)
    v.eq(round(mon["cash"], 2), round(R["con"]["cash_w"], 2), "모니터링 현금", tol=0.01)
    # IPS 본문 — 상한 수치가 규칙에 남아 있지 않은지
    ips = d["ips"]
    for r in ips["rules"]:
        v.ok(r["basis"] in ("confirmed", "fact"), f"{r['id']} basis 가 확정/사실")
        v.ok(re.search(r"(35|70|80)\s*%|0~10\s*%", r["text"]) is None,
             f"{r['id']} 에 정량 상한 문구가 남아 있음")
    ip3 = next(r for r in ips["rules"] if r["id"] == "IPS-3")
    v.ok("상한을 두지 않는다" in ip3["text"], "IPS-3 에 상한 없음 명시")
    v.ok(any("레버리지" in r["text"] for r in ips["rules"] if r["id"] == "IPS-4"), "IPS-4 무레버리지")
    v.ok(any("−25%" in r["text"] and "재검토" in r["text"] for r in ips["rules"]), "−25% 가설 재검토 규칙")
    v.eq(d["ips_hash"], C.sha256_file(C.META / "ips.json"), "파생 ips_hash = 현재 파일")
    v.eq(ips["supersedes"]["sha256"], C.sha256_file(C.META / "ips" / "ips-v0.1.json"),
         "v0.1 보관본 해시")


# --------------------------------------------------------------------------- #
# 4. 화면 문자열
# --------------------------------------------------------------------------- #
def check_html(v: V, R: dict, d: dict) -> None:
    v.section("화면(HTML)")
    site = C.SITE
    pages = ["index.html", "holdings/index.html", "journal/index.html", "ips/index.html",
             "about/index.html", "factsheet.html"]
    for p in pages:
        v.ok((site / p).exists(), f"페이지 없음 {p}")
    v.ok((site / "factsheet.pdf").exists(), "팩트시트 PDF 없음 (build/factsheet_pdf.py)")
    idx = (site / "index.html").read_text(encoding="utf-8")
    holdings = (site / "holdings/index.html").read_text(encoding="utf-8")
    fs = (site / "factsheet.html").read_text(encoding="utf-8")

    def has(html_text: str, needle: str, label: str) -> None:
        v.ok(needle in html_text, f"{label}: '{needle}' 문자열이 화면에 없음")

    t = d["totals"]
    has(idx, C.num(t["nav_krw"]), "요약 NAV")
    has(idx, C.num(t["equity_krw"]), "요약 주식")
    has(idx, C.num(t["cash_krw"]), "요약 현금")
    has(idx, C.num(t["cost_krw"]), "요약 투입원금")
    has(idx, C.signed(t["pnl_krw"]), "요약 평가손익")
    has(idx, C.pct(t["cash_weight_pct"], signed=False), "요약 현금 비중")
    has(idx, C.pct(d["concentration"]["top3_nav_pct"], signed=False), "요약 Top3")
    has(idx, C.pct(d["concentration"]["semis_chain_nav_pct"], signed=False), "요약 반도체")
    for s in d["securities"]:
        has(holdings, s["name"], f"종목 표 이름 {s['ticker']}")
        has(holdings, C.pct(s["weight_nav_pct"], signed=False) + "%", f"종목 표 비중 {s['ticker']}")
        has(holdings, C.pct(s["return_pct"]) + "%", f"종목 표 수익률 {s['ticker']}")
        page = site / "holdings" / s["ticker"] / "index.html"
        v.ok(page.exists(), f"종목 페이지 없음 {s['ticker']}")
        if page.exists():
            body = page.read_text(encoding="utf-8")
            has(body, C.pct(s["return_pct"]) + "%", f"종목 페이지 수익률 {s['ticker']}")
            has(body, C.pct(s["weight_nav_pct"], signed=False) + "%", f"종목 페이지 비중 {s['ticker']}")
    for cur in d["currency_decomposition"]:
        has(idx, C.signed(cur["fx_effect_krw"]), f"통화 분해 환율효과 {cur['ticker']}")
        has(idx, C.signed(cur["total_effect_krw"]), f"통화 분해 합계 {cur['ticker']}")
    has(fs, C.num(t["nav_krw"]), "팩트시트 NAV")
    has(fs, C.pct(d["concentration"]["semis_chain_nav_pct"], 1, signed=False), "팩트시트 반도체")

    # 팩트시트 전수 대조 — 지면에 실린 종목·계좌·집계 숫자가 파생 데이터와 1:1인지
    has(fs, C.num(t["equity_krw"]), "팩트시트 주식 평가")
    has(fs, C.num(t["cash_krw"]), "팩트시트 현금")
    has(fs, C.num(t["cost_krw"]), "팩트시트 투입원금")
    has(fs, C.signed(t["pnl_krw"]), "팩트시트 평가손익")
    has(fs, C.pct(t["return_pct"], 2, signed=False) + "%", "팩트시트 보유분 수익률")
    con = d["concentration"]
    has(fs, C.pct(con["top1_nav_pct"], 2, signed=False), "팩트시트 Top1")
    has(fs, C.pct(con["top3_nav_pct"], 2, signed=False), "팩트시트 Top3")
    has(fs, C.pct(con["semis_chain_nav_pct"], 2, signed=False), "팩트시트 반도체 밸류체인")
    has(fs, C.pct(con["cash_weight_pct"], 2, signed=False), "팩트시트 현금 비중")
    for sec in d["securities"]:
        has(fs, sec["name"], f"팩트시트 종목명 {sec['ticker']}")
        has(fs, C.pct(sec["weight_nav_pct"], 2, signed=False) + "%", f"팩트시트 비중 {sec['ticker']}")
        has(fs, C.pct(sec["return_pct"], 2) + "%", f"팩트시트 수익률 {sec['ticker']}")
        has(fs, C.pct(sec["contribution_pct"], 2) + "%p", f"팩트시트 기여도 {sec['ticker']}")
    for a in d["accounts"]:
        if not a["total_krw"]:
            continue
        has(fs, a["label"], f"팩트시트 계좌명 {a['id']}")
        has(fs, C.num(a["total_krw"]), f"팩트시트 계좌 순자산 {a['id']}")
        has(fs, C.pct(a["weight_pct"], 2, signed=False) + "%", f"팩트시트 계좌 비중 {a['id']}")
        if a["return_pct"] is not None:
            has(fs, C.pct(a["return_pct"], 2) + "%", f"팩트시트 계좌 수익률 {a['id']}")
    for b in d["buckets"] + [d["cash_bucket"]]:
        has(fs, C.pct(b["weight_nav_pct"], 2, signed=False), f"팩트시트 섹터 {b['key']}")
    cur = d["currency_decomposition"][0]
    for key, label in (("price_effect_krw", "주가효과"), ("fx_effect_krw", "환율효과"),
                       ("total_effect_krw", "원화손익")):
        has(fs, C.signed(cur[key]), f"팩트시트 통화 분해 {label}")
    has(fs, C.pct(cur["return_krw_pct"], 2) + "%", "팩트시트 원화 수익률")
    # 기여도 합계가 총수익률과 같은지 (지면에 적힌 합계 행)
    fs_contrib_sum = sum(x["contribution_pct"] for x in d["securities"])
    v.eq(round(fs_contrib_sum + d["cash_bucket"]["contribution_pct"], 6),
         round(t["return_pct"], 6), "팩트시트 기여도 합계 = 보유분 수익률", 1e-6)
    # A4 1장 고정
    try:
        import pymupdf as fitz
        pages = fitz.open(site / "factsheet.pdf").page_count
        v.eq(pages, 1, "팩트시트 PDF 페이지 수(1장)")
    except Exception as exc:  # noqa: BLE001
        v.ok(False, f"팩트시트 PDF 열기 실패: {exc}")
    # 내부 링크가 모두 실제 파일로 이어지는지 (배포 전 깨진 링크 방지)
    for page in sorted(site.rglob("*.html")):
        text = page.read_text(encoding="utf-8")
        for href in re.findall(r'href="([^"#]+)"', text):
            if href.startswith(("http://", "https://", "mailto:", "#")):
                continue
            target = (page.parent / href).resolve()
            if href.endswith("/"):
                target = target / "index.html"
            v.ok(target.exists(), f"{page.relative_to(site)} 의 링크 깨짐: {href}")

    # 화면이 스스로를 '검증됨'으로 과장하지 않는지 (아직 비트코인 블록 전)
    v.ok("LIVE AUDITED" not in idx, "금지 문구(LIVE AUDITED) 없음")
    for word in ("기관급", "매수 추천", "수익 인증"):
        v.ok(word not in idx, f"금지어 '{word}' 없음")

    # IPS v1.0 — 상한·초과 경고가 화면에 남아 있지 않은지
    ips_html = (site / "ips/index.html").read_text(encoding="utf-8")
    v.ok("v1.0 확정" in ips_html, "IPS 페이지에 v1.0 확정 표시")
    v.ok("상한 없음" in ips_html, "IPS 페이지에 '상한 없음' 공시")
    v.ok("모니터링" in ips_html, "IPS 페이지에 집중도 모니터링 블록")
    v.ok("한도 미확정" not in ips_html, "IPS 페이지에 '한도 미확정' 없음")
    v.ok("모니터링 지표 · 상한 없음" in holdings, "종목 페이지 Top3·반도체에 '상한 없음'")
    has(fs, f"IPS v{d['ips']['version']} 확정", "팩트시트 IPS 버전 표기")
    for page in site.rglob("*.html"):
        text = page.read_text(encoding="utf-8")
        v.ok("한도 미확정" not in text, f"{page.relative_to(site)} 에 '한도 미확정'")
        v.ok("제안 상한" not in text, f"{page.relative_to(site)} 에 '제안 상한'")
        v.ok("Top3 상한" not in text and "단일 종목 상한" not in text,
             f"{page.relative_to(site)} 에 상한 표기")
    # 현금 범위는 폐지 문구로만 남을 수 있다. 현재 제약으로 쓰는 페이지만 본다.
    for text, name in ((idx, "요약"), (holdings, "종목")):
        v.ok("0–10%" not in text and "0~10%" not in text, f"{name} 페이지에 현금 범위")


# --------------------------------------------------------------------------- #
# 5. 개인정보 노출 검사
# --------------------------------------------------------------------------- #
def check_privacy(v: V) -> None:
    v.section("개인정보")
    # 실제 값이 아니라 형식으로 찾는다. 검사 코드 자체가 개인정보를 담지 않게 하기 위해서다.
    # 부대명·지명은 평문으로 두지 않는다(코드에 적으면 그것이 노출이 된다). 소유자 고유 목록은
    # 로컬 파일 ROOT/.privacy_terms.local.json 에서만 읽고, 이 파일은 공개 대상이 아니다.
    # 파일이 없으면(공개 저장소를 clone한 경우) 아래 범주 패턴만 적용된다. 검사 항목 수는 같다.
    unit = r"비행단|사단|군단|여단|전단"
    place = r"영내|관사|막사|사령부|병영"
    local = C.ROOT / ".privacy_terms.local.json"
    if local.exists():
        overlay = C.read_json(local)
        unit = overlay.get("unit", unit)
        place = overlay.get("place", place)
    patterns = {
        "휴대전화 번호": re.compile(r"01[016789][\-\s.]?\d{3,4}[\-\s.]?\d{4}"),
        "계좌번호 형태(3-4-4-1)": re.compile(r"\d{3}[\-\s]\d{4}[\-\s]\d{4}[\-\s]\d"),
        "부대명": re.compile(unit),
        "주둔지": re.compile(place),
        "이메일": re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"),
    }
    files = sorted(C.SITE.rglob("*.html")) + sorted(C.SITE.glob("*.pdf")) + \
        [C.SITE / "assets/site.js", C.SITE / "assets/site.css"]
    for f in files:
        if not f.exists():
            continue
        if f.suffix == ".pdf":
            # PDF는 압축 스트림을 그대로 훑으면 우연히 번호처럼 보이는 바이트가 나온다.
            try:
                import pymupdf as fitz
                text = "\n".join(page.get_text() for page in fitz.open(f))
            except Exception:  # noqa: BLE001
                text = ""
        else:
            text = f.read_bytes().decode("utf-8", "ignore")
        for label, rx in patterns.items():
            m = rx.search(text)
            v.ok(m is None, f"{f.relative_to(C.ROOT)} 에 {label} 노출: {m.group(0) if m else ''}")
    v.ok(True, "검사 대상 파일 " + str(len(files)) + "개")
    # 공개 HTML에 '미확인' 현금 표기가 남아 있지 않은지
    idx = (C.SITE / "index.html").read_text(encoding="utf-8")
    v.ok("현금 비중 미확인" not in idx, "현금 미확인 문구가 남아 있지 않음")


# --------------------------------------------------------------------------- #
# 6. 봉인 증명
# --------------------------------------------------------------------------- #
def check_seal(v: V, d: dict) -> None:
    v.section("봉인(OTS)")
    import timestamp as T
    man_path = C.AUDIT / "ots" / "manifest.json"
    v.ok(man_path.exists(), "manifest 없음")
    if not man_path.exists():
        return
    man = C.read_json(man_path)
    snapshot = C.SNAPSHOTS / f"{C.INCEPTION_DATE}.json"
    items = man.get("items", [])
    v.ok(len(items) >= 1, "봉인 항목 수")
    for item in items:
        if not item.get("ots"):
            v.ok(False, f"{item.get('name')} 봉인 실패: {item.get('error')}")
            continue
        res = T.verify_file(C.ROOT / item["file"], C.ROOT / item["ots"])
        v.ok(res["digest_match"], f"{item['name']} .ots 다이제스트 일치")
        v.ok(bool(res["attestations"]), f"{item['name']} 어테스테이션 존재")
        v.ok(res["digest"] == item["digest"], f"{item['name']} manifest digest 일치")
    # IPS 초안이 봉인 이후 바뀌지 않았는지 — 버전별로 각각 대조한다
    ips_items = [i for i in items if str(i.get("name", "")).startswith("ips")]
    v.ok(len(ips_items) >= 2, f"IPS 봉인 항목 수 {len(ips_items)} (v0.1·v1.0)")
    current = [i for i in ips_items if i.get("file") == "meta/ips.json"]
    v.eq(len(current), 1, "현재 IPS 파일을 가리키는 봉인 항목")
    if current:
        v.eq(C.sha256_file(C.META / "ips.json"), current[0]["digest"],
             "meta/ips.json = 최신(v1.0) 봉인 다이제스트")
    old = next((i for i in ips_items if i.get("file") == "meta/ips/ips-v0.1.json"), None)
    v.ok(old is not None, "v0.1 보관본 봉인 항목 없음")
    if old:
        v.eq(C.sha256_file(C.META / "ips" / "ips-v0.1.json"), old["digest"],
             "v0.1 보관본 = 봉인 다이제스트")
        v.eq(d["ips"]["supersedes"]["sha256"], old["digest"], "supersedes 해시 = v0.1 봉인 다이제스트")
    v.eq(d["ips_hash"], C.sha256_file(C.META / "ips.json"), "파생 ips_hash = 현재 파일")
    v.eq(d["seal"]["ots_status"], man.get("status"), "파생 봉인 상태")


# --------------------------------------------------------------------------- #
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()

    v = V(args.quiet)
    L = load_ledger(v)
    R = recompute(L)
    snap = C.read_json(C.SNAPSHOTS / f"{C.INCEPTION_DATE}.json")
    derived = C.read_json(C.DERIVED / f"{C.INCEPTION_DATE}.json")
    base = C.read_json(C.ROOT / "data" / "baseline_holdings_2026-11-29.json")

    check_baseline(v, R, base)
    check_snapshot(v, R, snap)
    check_derived(v, R, derived, snap)
    check_html(v, R, derived)
    check_privacy(v)
    check_seal(v, derived)

    if not args.quiet:
        print(f"NAV {C.num(R['nav'])} · 주식 {C.num(R['equity'])} · 현금 {C.num(R['cash'])}")
        print(f"보유분 수익률 {C.pct(R['ret'])}% · Top3 {C.pct(R['con']['top3_nav'], signed=False)}%"
              f" · 반도체 {C.pct(R['con']['semis_nav'], signed=False)}%")
    return v.report()


if __name__ == "__main__":
    sys.exit(main())

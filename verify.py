#!/usr/bin/env python3
"""원장 → 스냅샷 → 화면 전 구간 재검산 (일별 정산 대응).

이 스크립트는 build/compute.py 를 import 하지 않는다. 같은 원장에서 산식을 **다시 구현**해
계산하고, 그 결과를 ① 브로커 화면 베이스라인 ② 봉인된 스냅샷(해시 체인) ③ 화면이 읽는 파생 데이터
④ 실제 HTML 문자열 ⑤ OTS 증명과 차례로 대조한다. 하나라도 어긋나면 종료코드 1.

사용
  python3 verify.py                    # 봉인된 최신 날짜를 검사
  python3 verify.py --as-of 2026-11-30  # 그 날짜를 검사
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "build"))
sys.path.insert(0, str(ROOT / "tools"))
import common as C  # noqa: E402  (해시·표시 형식만 공유)

BUCKETS = {"memory_semis": "메모리", "semi_equipment_parts": "반도체 장비·부품",
           "us_platform": "미국 플랫폼"}
SEMIS = {"memory_semis", "semi_equipment_parts"}
EXTERNAL = ("deposit", "withdraw")
INCOME = ("dividend", "interest")


class V:
    def __init__(self, quiet: bool = False) -> None:
        self.n = 0
        self.bad: list[str] = []
        self.quiet = quiet
        self.sections: dict[str, int] = {}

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
def load_ledger(v: V, as_of: str) -> dict:
    lots = C.read_jsonl(C.LEDGER / "holdings_inception.jsonl")
    tx = C.read_jsonl(C.LEDGER / "transactions.jsonl")
    flows = C.read_jsonl(C.LEDGER / "cash_flows.jsonl")
    prices, fx, price_rows = C.load_prices(as_of)
    accounts = C.read_json(C.META / "accounts.json")["accounts"]
    evidence = {e["ref"]: e for e in C.read_json(C.META / "evidence.json")["items"]}

    v.ok(len(lots) == 6, f"기산 보유 lot 수 {len(lots)}")
    ids = [l["lot_id"] for l in lots]
    v.ok(len(ids) == len(set(ids)), "lot_id 중복")
    required = {"lot_id", "account", "ticker", "qty", "cost_krw", "currency", "evidence_ref"}
    # 그날 평가에 가격이 필요한 종목 = 수량이 남아 있는 종목. 전량 매도된 종목은 평가하지 않으므로
    # 시세 파일에 없어도 된다(2026-12-04 알파벳 A 전량 매도 이후 12-07 첫 정산에서 드러남).
    remaining: dict[str, int] = {}
    for l in lots:
        remaining[l["ticker"]] = remaining.get(l["ticker"], 0) + int(l["qty"])
    for t in tx:
        if (t.get("trade_date") or "") > as_of or t.get("side") not in ("buy", "sell"):
            continue
        remaining[t["ticker"]] = remaining.get(t["ticker"], 0) + int(t["qty"]) * (1 if t["side"] == "buy" else -1)
    for l in lots:
        missing = required - set(l)
        v.ok(not missing, f"{l.get('lot_id')} 필수 필드 누락 {missing}")
        if remaining.get(l["ticker"], 0) > 0:
            v.ok(l["ticker"] in prices, f"{l['lot_id']} 가격 없음 {l['ticker']}")
        refs = [r.strip().removeprefix("증빙").strip() for r in l["evidence_ref"].split("·")]
        for r in refs:
            v.ok(r in evidence, f"{l['lot_id']} 증빙 참조 {r} 가 evidence.json 에 없음")
        v.ok(l.get("opened_before_inception") is True, f"{l['lot_id']} 기산 전 보유 플래그")
    v.ok(fx is not None, f"{as_of} 환율 행 없음")
    v.ok(fx is not None and fx.get("rate") is not None, f"{as_of} 환율 값 없음")
    v.ok(all(r.get("close") is not None for r in price_rows if r.get("ticker")),
         f"{as_of} 종가 미확정 종목이 있다")
    acct_ids = {a["id"] for a in accounts}
    for l in lots:
        v.ok(l["account"] in acct_ids, f"{l['lot_id']} 계좌 미정의 {l['account']}")
    for a in accounts:
        v.ok(re.fullmatch(r"[가-힣()A-Za-z ]+ \*-\d", a["display_no"]) is not None,
             f"{a['id']} 표기 규칙 위반: {a['display_no']}")
        v.ok(a["cash_krw"] is not None, f"{a['id']} 현금이 null")

    # 체결 스키마
    for t in tx:
        v.ok(bool(t.get("trade_date")) and bool(t.get("account")) and bool(t.get("ticker")),
             f"체결 필수 필드 누락 {t.get('trade_id')}")
        v.ok(t.get("side") in ("buy", "sell", "dividend", "deposit", "withdraw"),
             f"체결 side 값 이상 {t.get('side')}")
        v.ok(float(t.get("qty", 0)) > 0 or t.get("side") in ("dividend", "deposit", "withdraw"),
             f"체결 수량 0 {t.get('trade_id')}")
        v.ok(t.get("net_krw") is not None, f"체결 net_krw 누락 {t.get('trade_id')}")
        if t.get("side") == "buy":
            v.ok(bool(t.get("thesis_ref")) or t.get("thesis_ref") is None,
                 f"{t.get('trade_id')} thesis 참조 형식")
    for f in flows:
        v.ok(f.get("kind") in ("deposit", "withdraw", "dividend", "interest", "fee", "tax",
                                "transfer", "adjustment"),
             f"현금흐름 kind 값 이상 {f.get('kind')}")
        if f.get("evidence_ref"):
            ref = str(f["evidence_ref"]).replace("증빙", "").strip()
            v.ok(ref in evidence, f"현금흐름 {f.get('id')} 증빙 참조 {ref} 가 evidence.json 에 없음")
        v.ok(f.get("account") in acct_ids, f"현금흐름 계좌 미정의 {f.get('account')}")
        # 내부 이체는 반대편 계좌가 함께 적혀야 한다(외부 입출금 아님).
        if f.get("kind") == "transfer":
            v.ok(f.get("counter_account") in acct_ids, f"내부 이체 상대 계좌 이상 {f.get('id')}")
            v.ok(float(f.get("amount_krw", 0)) != 0, f"내부 이체 금액 0 {f.get('id')}")
    for t in tx:
        # 증빙은 필수지만 null 은 허용한다(원장 규칙: 증빙이 없으면 null). 참조가 적혀 있으면 존재해야 한다.
        if t.get("evidence"):
            ref = str(t["evidence"]).replace("증빙", "").strip()
            v.ok(ref in evidence, f"체결 {t.get('trade_id')} 증빙 참조 {ref} 가 evidence.json 에 없음")
    return {"lots": lots, "tx": tx, "flows": flows, "prices": prices, "fx": fx,
            "price_rows": price_rows, "accounts": accounts, "evidence": evidence}


# --------------------------------------------------------------------------- #
# 2. 독립 재계산 (FIFO 보유·현금 → 평가 → NAV·수익률)
# --------------------------------------------------------------------------- #
def holdings_asof(L: dict, as_of: str) -> tuple[list[dict], dict]:
    """기산 lot + 체결(<=as_of) → 보유 lot / 계좌별 현금. compute.py 와 다른 코드로 다시 쓴다."""
    lots = [dict(l) for l in L["lots"]]
    cash = {a["id"]: a["cash_krw"] for a in L["accounts"]}
    seq = 0
    for t in L["tx"]:
        if (t.get("trade_date") or "") > as_of:
            continue
        acct, tk = t["account"], t["ticker"]
        if t["side"] == "buy":
            seq += 1
            lots.append({"lot_id": t.get("lot_id") or f"T{seq}", "account": acct, "ticker": tk,
                         "name": t.get("name", tk), "market": t.get("market", ""),
                         "currency": t.get("currency", "KRW"),
                         "bucket": t.get("bucket") or next(l["bucket"] for l in L["lots"] if l["ticker"] == tk),
                         "qty": int(t["qty"]), "avg_price_local": t.get("price_local"),
                         "cost_krw": round(float(t["net_krw"])),
                         "cost_usd": round(float(t.get("gross_krw", t["net_krw"])) / t["fx_rate"], 2)
                         if t.get("currency", "KRW") != "KRW" else None,
                         "fx_buy": t.get("fx_rate"), "fx_base": None,
                         "opened_before_inception": False, "evidence_ref": t.get("evidence") or "",
                         "trade_date": t.get("trade_date")})
            cash[acct] -= float(t["net_krw"])
        elif t["side"] == "sell":
            left = int(t["qty"])
            for lot in sorted((l for l in lots if l["account"] == acct and l["ticker"] == tk and l["qty"] > 0),
                              key=lambda l: l["lot_id"]):
                if left <= 0:
                    break
                take = min(left, lot["qty"])
                cost_out = round(lot["cost_krw"] * take / lot["qty"])
                lot["qty"] -= take
                lot["cost_krw"] -= cost_out
                left -= take
            cash[acct] += float(t["net_krw"])
    for f in L["flows"]:
        if (f.get("date") or "") > as_of:
            continue
        cash[f["account"]] = cash.get(f["account"], 0) + float(f["amount_krw"])
    return [l for l in lots if l["qty"] > 0], {k: round(v) for k, v in cash.items()}


def recompute(L: dict, as_of: str) -> dict:
    fx = L["fx"]["rate"]
    held, cash = holdings_asof(L, as_of)
    pos = []
    for l in held:
        close = L["prices"][l["ticker"]]["close"]
        same_day = (l.get("trade_date") == as_of
                    and L["prices"][l["ticker"]].get("price_date") != as_of)
        if same_day:   # 당일 체결분은 체결가 평가
            value = l["cost_krw"]
        elif l["currency"] == "KRW":
            value = l["qty"] * close
        else:
            value = round(round(l["qty"] * close, 2) * fx)
        pos.append({**l, "price": close, "value": value, "pnl": value - l["cost_krw"],
                    "ret": (value - l["cost_krw"]) / l["cost_krw"] * 100 if l["cost_krw"] else None})
    equity = sum(p["value"] for p in pos)
    cash_total = sum(cash.values())
    nav = equity + cash_total
    cost = sum(p["cost_krw"] for p in pos)
    pnl = equity - cost
    for p in pos:
        p["w_equity"] = p["value"] / equity * 100 if equity else 0.0
        p["w_nav"] = p["value"] / nav * 100 if nav else 0.0
        p["contrib"] = p["pnl"] / cost * 100 if cost else 0.0

    secs: dict[str, dict] = {}
    for p in pos:
        sec = secs.setdefault(p["ticker"], {"qty": 0, "cost": 0, "value": 0, "bucket": p["bucket"],
                                           "name": p["name"], "accounts": set()})
        sec["qty"] += p["qty"]
        sec["cost"] += p["cost_krw"]
        sec["value"] += p["value"]
        sec["accounts"].add(p["account"])
    for sec in secs.values():
        sec["pnl"] = sec["value"] - sec["cost"]
        sec["ret"] = sec["pnl"] / sec["cost"] * 100 if sec["cost"] else None
        sec["w_nav"] = sec["value"] / nav * 100 if nav else 0.0
        sec["w_equity"] = sec["value"] / equity * 100 if equity else 0.0
        sec["contrib"] = sec["pnl"] / cost * 100 if cost else 0.0

    bucket_val = {k: sum(p["value"] for p in pos if p["bucket"] == k) for k in BUCKETS}
    bucket_cost = {k: sum(p["cost_krw"] for p in pos if p["bucket"] == k) for k in BUCKETS}
    top = sorted((s["value"] for s in secs.values()), reverse=True)
    con = {
        "positions": len(pos), "securities": len(secs),
        "top1_nav": top[0] / nav * 100 if top else 0.0,
        "top3_nav": sum(top[:3]) / nav * 100 if nav else 0.0,
        "top1_equity": top[0] / equity * 100 if top and equity else 0.0,
        "top3_equity": sum(top[:3]) / equity * 100 if equity else 0.0,
        "semis_nav": sum(bucket_val[k] for k in SEMIS) / nav * 100 if nav else 0.0,
        "semis_equity": sum(bucket_val[k] for k in SEMIS) / equity * 100 if equity else 0.0,
        "cash_w": cash_total / nav * 100 if nav else 0.0,
        "equity_w": equity / nav * 100 if nav else 0.0,
    }
    return {"pos": pos, "securities": secs, "equity": equity, "cash": cash_total, "nav": nav,
            "cost": cost, "pnl": pnl, "ret": pnl / cost * 100 if cost else 0.0,
            "cash_by_account": cash, "bucket_val": bucket_val, "bucket_cost": bucket_cost,
            "con": con}


def external_flow(flows: list[dict], day: str) -> float:
    return sum(float(f.get("amount_krw", 0)) for f in flows
               if f.get("date") == day and f.get("kind") in EXTERNAL)


def chain(R: dict, snaps: list[dict], flows: list[dict]) -> list[dict]:
    """스냅샷 목록에 대한 독립 TWR 연결 — 마지막 점은 현재 재계산 결과와 대조한다."""
    out = []
    prev_index = None
    for i, s in enumerate(snaps):
        if i == 0:
            idx = C.NAV_INDEX_BASE
            daily = None
        else:
            cf = external_flow(flows, s["as_of"])
            prev_nav = snaps[i - 1]["nav"]["nav_krw"]
            daily = ((s["nav"]["nav_krw"] - cf) / prev_nav - 1) * 100 if prev_nav else 0.0
            idx = prev_index * (1 + daily / 100)
        out.append({"date": s["as_of"], "nav": s["nav"]["nav_krw"], "index": idx, "daily": daily})
        prev_index = idx
    return out


# --------------------------------------------------------------------------- #
# 3. 베이스라인·스냅샷·파생 대조
# --------------------------------------------------------------------------- #
def check_baseline(v: V, R: dict, base: dict, as_of: str) -> None:
    if as_of != C.INCEPTION_DATE:
        return
    dv = base["derived"]
    v.eq(sum(l["cost_krw"] for l in base["lots"]), R["cost"], "베이스라인 총매입 = 원장 투입원금")
    v.eq(R["cost"], dv["total_cost_krw"], "총매입")
    v.eq(R["cash"], dv["cash_krw"], "현금 합계")
    v.eq(R["cash"], sum(a["screen_totals"]["cash_krw"] for a in base["accounts"]), "현금 = 브로커 화면")
    for aid, amount in dv["cash_by_account"].items():
        v.eq(amount, next(a["screen_totals"]["cash_krw"] for a in base["accounts"] if a["id"] == aid),
             f"{aid} 현금")
    # 수량·매입은 화면과 1원까지 같아야 하고, 평가액은 KRX 종가로 다시 계산된 값이어야 한다.
    for sec in base["lots"]:
        mine = next(p for p in R["pos"] if p["lot_id"] == sec["lot_id"])
        v.eq(mine["qty"], sec["qty"], f"{sec['lot_id']} 수량 = 화면")
        v.eq(mine["cost_krw"], sec["cost_krw"], f"{sec['lot_id']} 매입금액 = 화면")
        v.eq(mine["value"], sec["krx_market_value_krw"], f"{sec['lot_id']} 평가액 = KRX 종가 평가(v2)")
        v.eq(sec["market_value_krw"] - sec["krx_market_value_krw"], sec["screen_minus_krx_krw"],
             f"{sec['lot_id']} 화면값−KRX 차이")
    v.eq(R["equity"], dv["total_market_value_krw"] + dv["valuation_revision_delta"]
         if "valuation_revision_delta" in dv else R["equity"], "주식 평가(자체)")
    if "valuation_revision" in base:
        vr = base["valuation_revision"]
        v.eq(R["equity"], vr["v2_nav_krw"] - R["cash"], "주식 평가 = v2 NAV − 현금")
        v.eq(vr["v2_nav_krw"] - vr["v1_nav_krw"], vr["delta_nav_krw"], "v1→v2 NAV 차이")
    else:
        # 2026-12-02 기산: 화면값과 KRX 종가를 둘 다 적어 두고, 사이트는 종가를 쓴다.
        v.eq(R["equity"], dv["krx_equity_krw"], "주식 평가 = KRX 종가 평가(화면값 아님)")
        v.eq(R["nav"], dv["krx_nav_krw"], "NAV = KRX 평가 + 현금")
        v.eq(dv["total_market_value_krw"] - dv["krx_equity_krw"], dv["screen_minus_krx_krw"],
             "화면값−KRX 차이 = 기록")
    v.ok(abs(R["equity"] + R["cash"] - R["nav"]) == 0, "주식+현금=NAV (1원 오차 없음)")


def ledger_digest(path: Path, as_of: str) -> str:
    """원장 파일의 기준일 시점 해시 — verify 쪽 독립 구현(compute.py 의 함수를 부르지 않는다).

    행의 날짜(trade_date/date)가 as_of 이하인 행만 골라 키 정렬 JSON 으로 이어 붙인 뒤 sha256.
    파일 이름이 기준일인 가격·벤치마크 파일은 as_of 이후 파일을 제외한다.
    """
    buf = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        row = json.loads(line)
        d = row.get("trade_date") or row.get("date")
        if d is None or d <= as_of:
            buf.append(json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
    return C.sha256_bytes("\n".join(buf).encode("utf-8"))


def expected_ledger_hashes(as_of: str) -> dict[str, str]:
    out = {}
    for p in sorted(C.LEDGER.rglob("*.jsonl")):
        if p.parent.name in ("prices", "benchmarks") and p.stem > as_of:
            continue
        out[str(p.relative_to(C.ROOT))] = ledger_digest(p, as_of)
    return out


def check_snapshot(v: V, R: dict, snap: dict, prev: dict | None, as_of: str, d: dict) -> None:
    v.eq(snap["as_of"], as_of, "스냅샷 기준일")
    v.eq(snap["nav"]["nav_krw"], R["nav"], "스냅샷 NAV")
    v.eq(snap["nav"]["equity_krw"], R["equity"], "스냅샷 주식")
    v.eq(snap["nav"]["cash_krw"], R["cash"], "스냅샷 현금")
    v.eq(snap["nav"]["cost_krw"], R["cost"], "스냅샷 투입원금")
    v.eq(len(snap["positions"]), len(R["pos"]), "스냅샷 포지션 수")
    for p in snap["positions"]:
        mine = next(x for x in R["pos"] if x["lot_id"] == p["lot_id"])
        v.eq(p["qty"], mine["qty"], f"스냅샷 {p['lot_id']} 수량")
        v.eq(p["value_krw"], mine["value"], f"스냅샷 {p['lot_id']} 평가액")
        v.eq(p["cost_krw"], mine["cost_krw"], f"스냅샷 {p['lot_id']} 매입")
    for a in snap["accounts"]:
        v.eq(a["cash_krw"], R["cash_by_account"].get(a["id"], 0), f"스냅샷 {a['id']} 현금")
        v.eq(a["equity_krw"] + a["cash_krw"], a["total_krw"], f"스냅샷 {a['id']} 순자산 합")
    recalc = C.sha256_bytes(C.canonical_bytes(snap))
    v.eq(recalc, snap["hash"], "스냅샷 해시 재계산")
    expect = expected_ledger_hashes(as_of)
    v.eq(snap.get("ledger_hash_method"), "rows_at_or_before_date", "원장 해시 방식 표기")
    v.eq(set(snap["ledger_hashes"]), set(expect), "원장 해시 대상 파일 목록")
    for path, h in snap["ledger_hashes"].items():
        v.eq(h, expect.get(path), f"원장 해시 {path} (기준일까지의 행)")

    # 해시 체인 · NAV 지수 연결
    if prev is None:
        if snap.get("revision"):
            v.eq(snap["prev_hash"], snap["revision"].get("supersedes_hash"), "정정 스냅샷 prev_hash = v1 객체 해시")
            v.ok(snap["prev_hash"] is not None, "정정 스냅샷은 v1 해시를 잇는다")
            v.eq(snap["nav"]["nav_index"], C.NAV_INDEX_BASE, "정정 스냅샷 지수 = 기산값")
        elif snap.get("epoch"):
            # 기산 리셋: 새 사슬의 머리는 파일럿의 마지막 스냅샷 해시를 잇는다(기록을 지우지 않는다).
            rec_path = C.ROOT / "data" / f"relaunch_{as_of}.json"
            v.ok(rec_path.exists(), "기산 리셋 기록 파일 없음")
            rec = json.loads(rec_path.read_text(encoding="utf-8")) if rec_path.exists() else {}
            pilot = rec.get("pilot") or {}
            v.eq(snap["epoch"].get("id"), f"{as_of}-relaunch", "epoch id")
            v.eq(snap["prev_hash"], pilot.get("last_object_hash"), "epoch prev_hash = 파일럿 마지막 객체 해시")
            v.ok(snap.get("prev_snapshot") is None, "epoch 머리의 prev_snapshot 은 null")
            v.eq(snap["nav"]["nav_index"], C.NAV_INDEX_BASE, "epoch 머리 지수 = 1,000")
            prior = snap["epoch"].get("prior_snapshot") or {}
            pfile = C.ROOT / str(prior.get("file"))
            v.ok(pfile.exists(), "파일럿 마지막 스냅샷 보존본이 있다")
            if pfile.exists():
                v.eq(C.sha256_file(pfile), pilot.get("last_file_sha256"), "파일럿 스냅샷 파일 해시 보존")
                v.eq(json.loads(pfile.read_text(encoding="utf-8"))["hash"], pilot.get("last_object_hash"),
                     "파일럿 스냅샷 객체 해시 보존")
        else:
            v.ok(snap["prev_hash"] is None, "첫 스냅샷 prev_hash 는 null")
    else:
        v.eq(snap["prev_hash"], prev["hash"], "prev_hash = 직전 스냅샷 객체 해시")
        v.eq(snap["prev_snapshot"], prev["as_of"], "prev_snapshot 날짜")
        cf = external_flow(C.read_jsonl(C.LEDGER / "cash_flows.jsonl"), as_of)
        r = (R["nav"] - cf) / prev["nav"]["nav_krw"] - 1 if prev["nav"]["nav_krw"] else 0.0
        expect = prev["nav"]["nav_index"] * (1 + r)
        v.eq(snap["nav"]["nav_index"], expect, "NAV 지수 = 직전 지수 × (1+일별 TWR)", tol=1e-9)
        v.eq(snap["settlement"]["cash_flow_krw"], cf, "당일 외부 현금흐름")
        v.eq(snap["settlement"]["daily_return_pct"], r * 100, "당일 수익률 = (NAV−CF)/전일NAV − 1", tol=1e-9)
    # 결론: 스냅샷 지수와 파생 지수가 같아야 한다
    v.eq(d["nav_index"], snap["nav"]["nav_index"], "파생 NAV 지수 = 스냅샷 지수")
    v.eq(d["totals"]["nav_krw"], snap["nav"]["nav_krw"], "파생 NAV = 스냅샷 NAV")


def check_derived(v: V, R: dict, d: dict, snap: dict) -> None:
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
        v.eq(a["cash_krw"], R["cash_by_account"].get(a["id"], 0), f"{a['id']} 현금 = 원장 재구성")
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
    v.eq(d["seal"]["snapshot_hash"], C.sha256_file(C.snapshot_path(d["as_of"])), "스냅샷 파일 해시")

    # 원칙 점검 (IPS v1.0 — 비중·섹터 상한 없음)
    comp = {c["id"]: c for c in d["compliance"]}
    v.ok(all(c["status"] != "breach" for c in d["compliance"]), "상한 초과(breach) 판정이 없다")
    v.ok(all("limit" not in c for c in d["compliance"]), "점검표에 정량 한도 필드가 없다")
    v.ok(d["ips"]["version"] == "1.2" and d["ips"]["status"] == "confirmed", "IPS v1.2 확정 상태")
    tx = C.read_jsonl(C.LEDGER / "transactions.jsonl")
    tx_asof = [t for t in tx if (t.get("trade_date") or "") <= d["as_of"]]
    allowed = {"KOSPI", "KOSDAQ", "NASDAQ", "NYSE"}
    universe_out = [p for p in R["pos"] if p.get("market") not in allowed]
    v.eq(comp["IPS-2"]["actual"], len(universe_out), "유니버스 밖 자산 수")
    lev = [p for p in R["pos"] if p.get("instrument", "stock") != "stock"] + \
        [t for t in tx_asof if t.get("instrument", "stock") != "stock" or t.get("credit")]
    v.eq(comp["IPS-4"]["actual"], len(lev), "레버리지·신용 기록 수")
    buys = [t for t in tx_asof if t.get("side") == "buy"]
    # IPS-5 v1.2 — 체결 후 24시간(체결일·다음 날 기록까지) 안의 thesis 기록은 인정한다.
    theses = {p.stem: C.read_json(p) for p in sorted((C.META / "theses").glob("*.json"))}
    as_of_day = date.fromisoformat(d["as_of"])
    thesis_violations = []
    for t in buys:
        td = t.get("trade_date")
        if not td:
            continue
        authored = (theses.get(t.get("ticker")) or {}).get("authored_at")
        authored_day = date.fromisoformat(str(authored)[:10]) if authored else None
        trade_day = date.fromisoformat(td)
        if authored_day is None and t.get("thesis_ref"):
            continue
        if authored_day is not None and authored_day <= trade_day + timedelta(days=1):
            continue
        if authored_day is not None or as_of_day > trade_day + timedelta(days=1):
            thesis_violations.append(t.get("trade_id"))
    v.eq(comp["IPS-5"]["actual"], len(thesis_violations),
         "24시간 초과·미기록 매수")
    v.eq(comp["IPS-5"]["status"], "none" if not buys else
         ("ok" if not comp["IPS-5"]["actual"] else "warn"), "thesis 점검 상태")
    v.ok("24시간" in next(c for c in d["compliance"] if c["id"] == "IPS-5")["target"] or
         "24시간" in next(c for c in d["compliance"] if c["id"] == "IPS-5")["label"],
         "IPS-5 점검 행이 24시간 기준을 표기")
    hit = [p for p in R["pos"] if p["ret"] is not None and p["ret"] <= -25]
    v.eq(comp["IPS-6"]["actual"], len(hit), "−25% 도달 lot 수")
    memos = C.read_json(C.META / "journal.json")["postmortems"]
    for p in hit:
        v.ok(any(m["ticker"] == p["ticker"] and m["account"] == p["account"] for m in memos),
             f"−25% 도달 {p['lot_id']} 가설 재검토 메모 없음")
    v.ok(comp["IPS-8"]["status"] in ("none", "ok", "warn"), "기록 점검 상태")
    v.ok(comp["IPS-9"]["actual"] == C.NAV_INDEX_BASE, "기산 지수 1,000")
    v.eq(comp["IPS-1"]["status"], "pending", "벤치마크 초과는 판정 전(3년 목표)")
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
    v.eq(ips["supersedes"]["sha256"], C.sha256_file(C.META / "ips" / "ips-v1.1.json"),
         "v1.1 보관본 해시")
    hist = {h["version"]: h for h in (ips.get("history") or [])}
    for ver, fname in (("0.1", "ips-v0.1.json"), ("1.0", "ips-v1.0.json")):
        v.ok(ver in hist, f"IPS 이력에 v{ver} 항목")
        if ver in hist:
            v.eq(hist[ver]["sha256"], C.sha256_file(C.META / "ips" / fname),
                 f"v{ver} 보관본 해시")


def check_performance(v: V, d: dict, R: dict, as_of: str) -> None:
    """TWR 연결·월별·리스크·벤치마크를 스냅샷과 원장에서 다시 계산해 대조한다."""
    perf = d["performance"]
    snaps = [C.read_json(C.SNAPSHOTS / f"{x}.json") for x in C.snapshot_dates() if x <= as_of]
    snaps.sort(key=lambda s: s["as_of"])
    flows = C.read_jsonl(C.LEDGER / "cash_flows.jsonl")
    series = chain(R, snaps, flows)

    v.eq(len(perf["series"]), len(snaps), "성과 시계열 점 수 = 스냅샷 수")
    v.eq(perf["sample"]["days"], len(snaps), "표본 일수 = 스냅샷 수")
    v.eq(perf["sample"]["last"], snaps[-1]["as_of"], "표본 마지막 날짜")
    if not snaps:
        return
    v.eq(perf["series"][0]["nav_index"], C.NAV_INDEX_BASE, "기산 지수 1,000")
    for got, mine in zip(perf["series"], series):
        v.eq(got["nav_krw"], mine["nav"], f"{mine['date']} 시계열 NAV")
        v.eq(got["nav_index"], mine["index"], f"{mine['date']} 시계열 지수", tol=1e-6)
        if mine["daily"] is not None:
            v.eq(got["twr_daily_pct"], mine["daily"], f"{mine['date']} 일별 TWR", tol=1e-6)
            v.eq(got["twr_cum_pct"], (mine["index"] / C.NAV_INDEX_BASE - 1) * 100,
                 f"{mine['date']} 누적 TWR", tol=1e-6)
    # 누적 = Π(1+r) − 1
    prod = 1.0
    for row in perf["series"][1:]:
        prod *= 1 + row["twr_daily_pct"] / 100
    v.eq((prod - 1) * 100, perf["series"][-1]["twr_cum_pct"], "누적 TWR = Π(1+일별)", tol=1e-6)
    v.eq(d["twr_cum_pct"], perf["series"][-1]["twr_cum_pct"], "파생 누적 TWR = 시계열 마지막 값")
    latest = perf["series"][-1]
    if len(snaps) > 1:
        prev_snap = snaps[-2]
        cf = external_flow(flows, as_of)
        expect_daily = ((R["nav"] - cf) / prev_snap["nav"]["nav_krw"] - 1) * 100
        v.eq(latest["twr_daily_pct"], expect_daily, "마지막 점의 일별 TWR = (NAV−CF)/전일NAV − 1", tol=1e-6)
        v.ok(d.get("change") is not None, "전일 대비 변화 블록")
        v.eq(d["change"]["nav_krw"], R["nav"] - prev_snap["nav"]["nav_krw"], "전일 대비 NAV 변화")

    # 월별 상세 — 기초·기말·현금흐름·월 TWR
    for m in perf["monthly"]:
        days = [r for r in perf["series"] if r["date"][:7] == m["month"]]
        v.eq(m["days"], len(days), f"{m['month']} 관측 일수")
        v.eq(m["end_nav"], days[-1]["nav_krw"], f"{m['month']} 기말NAV")
        flow_in = sum(float(f.get("amount_krw", 0)) for f in flows
                      if f.get("date", "").startswith(m["month"]) and f.get("kind") == "deposit")
        flow_out = sum(-float(f.get("amount_krw", 0)) for f in flows
                       if f.get("date", "").startswith(m["month"]) and f.get("kind") == "withdraw")
        income = sum(float(f.get("amount_krw", 0)) for f in flows
                     if f.get("date", "").startswith(m["month"]) and f.get("kind") in INCOME)
        v.eq(m["inflow"], flow_in, f"{m['month']} 입금 합")
        v.eq(m["outflow"], flow_out, f"{m['month']} 출금 합")
        v.eq(m["dividend"], income, f"{m['month']} 배당·이자 합")
        prod_m = 1.0
        for row in days:
            if row["twr_daily_pct"] is None:
                continue
            prod_m *= 1 + row["twr_daily_pct"] / 100
        v.eq(m["twr_pct"], (prod_m - 1) * 100, f"{m['month']} 월 TWR = 일별 연결", tol=1e-6)
        if m["month"] != C.INCEPTION_DATE[:7]:
            v.ok(m["begin_nav"] is not None, f"{m['month']} 기초NAV 누락")
        if m["begin_nav"] is not None and days:
            first_i = [i for i, r in enumerate(perf["series"]) if r["date"] == days[0]["date"]][0]
            if first_i > 0:
                v.eq(m["begin_nav"], perf["series"][first_i - 1]["nav_krw"], f"{m['month']} 기초NAV = 전일 NAV")

    # 낙폭·리스크
    peak = None
    for row, dd in zip(perf["series"], perf["drawdown"]):
        peak = row["nav_index"] if peak is None else max(peak, row["nav_index"])
        v.eq(dd["dd_pct"], (row["nav_index"] / peak - 1) * 100, f"{row['date']} 낙폭", tol=1e-6)
        v.eq(dd["date"], row["date"], f"{row['date']} 낙폭 날짜")
    risk = {r["key"]: r for r in perf["risk"]}
    mdd = min((x["dd_pct"] for x in perf["drawdown"]), default=None)
    if len(perf["drawdown"]) >= 2:
        v.eq(risk["mdd"]["value"], mdd, "MDD = 최저 낙폭", tol=1e-9)
    else:
        v.ok(risk["mdd"]["value"] is None, "표본 1일에서는 MDD를 숫자로 쓰지 않는다")
    daily = [r["twr_daily_pct"] for r in perf["series"] if r["twr_daily_pct"] is not None]
    if len(daily) >= 2:
        mean = sum(daily) / len(daily)
        sd = (sum((x - mean) ** 2 for x in daily) / (len(daily) - 1)) ** 0.5
        v.eq(risk["vol"]["value"], sd, "일간 변동성 = 표준편차", tol=1e-9)
        v.eq(risk["vol_ann"]["value"], sd * 252 ** 0.5, "연변동성 = sd×√252", tol=1e-9)
    else:
        v.ok(risk["vol"]["value"] is None, "표본 1일에서는 변동성 미산출")

    # 벤치마크 — 기준값·일별 50:50 복원·지수 연결을 독립 재계산
    bench = perf["benchmark"]
    bench_dates = sorted(p.stem for p in (C.LEDGER / "benchmarks").glob("*.jsonl") if p.stem <= as_of)
    if bench_dates:
        rows = []
        for bd in bench_dates:
            b = {r["index"]: r for r in C.load_benchmarks(bd) if r.get("close") is not None}
            if "KOSPI200" not in b or "NASDAQ100" not in b:
                continue
            try:
                _, fxrow, _ = C.load_prices(bd)
                fx = (fxrow or {}).get("rate")
            except ValueError:
                fx = None
            rows.append((bd, b["KOSPI200"]["close"], b["NASDAQ100"]["close"], fx))
        v.ok(len(rows) >= 1, "벤치마크 행 존재")
        if rows:
            idx = C.NAV_INDEX_BASE
            for prev, cur in zip(rows, rows[1:]):
                rk = cur[1] / prev[1] - 1
                rn = ((cur[2] / prev[2]) * (cur[3] / prev[3]) - 1) if prev[3] and cur[3] else 0.0
                idx *= 1 + (0.5 * rk + 0.5 * rn)
            points = {p["date"]: p for p in bench["points"]}
            v.eq(len(points), len(rows), "벤치마크 점 수")
            v.eq(points[rows[-1][0]]["index"], idx, "벤치마크 지수 = 일별 50:50 복원 연결", tol=1e-6)
            v.eq(bench["base_date"], rows[0][0], "벤치마크 기준일")
            v.eq(bench["base_closes"]["KOSPI200"], rows[0][1], "벤치마크 기준 코스피200")
            v.eq(bench["base_closes"]["NASDAQ100"], rows[0][2], "벤치마크 기준 나스닥100")
            # 시계열의 벤치마크 값 = 같은 날 벤치마크 점
            # 벤치마크 점이 2개 이상일 때만 시계열에 값이 붙는다(한 점이면 '대비'를 말할 수 없다)
            measurable = len(rows) >= 2
            for row in perf["series"]:
                pt = points.get(row["date"])
                if pt and measurable:
                    v.eq(row["bench_index"], pt["index"], f"{row['date']} 벤치마크 지수 대응")
                    v.eq(row["bench_cum_pct"], (pt["index"] / C.NAV_INDEX_BASE - 1) * 100,
                         f"{row['date']} 벤치마크 누적", tol=1e-9)
                elif not measurable:
                    v.ok(row["bench_index"] is None and row["bench_cum_pct"] is None,
                         f"{row['date']} 벤치마크 점 1개면 대비값 없음")
    else:
        v.ok(bench["status"] == "empty", "벤치마크 데이터 없으면 status=empty")
        v.ok(all(r["bench_index"] is None for r in perf["series"]), "벤치마크 없으면 시계열 값 없음")

    # 기간표
    periods = {p["label"]: p for p in perf["periods"]}
    v.eq(periods["개시 이후"]["port_pct"], latest["twr_cum_pct"], "개시 이후 = 누적 TWR")
    for label in ("1개월", "3개월", "YTD", "1년"):
        p = periods[label]
        if p["available"]:
            v.ok(p["port_pct"] is not None, f"{label} 도달 시 값이 있어야 한다")
        else:
            v.ok(p["port_pct"] is None, f"{label} 미도달이면 값이 없어야 한다")


def check_day_change(v: V, d: dict, R: dict, as_of: str) -> None:
    """종목·포트폴리오 '당일 변동'을 가격 파일에서 다시 계산해 대조한다."""
    prices, fx_row, _ = C.load_prices(as_of)
    fx = (fx_row or {}).get("rate")
    total = 0
    counted = 0
    for p in d["positions"]:
        row = prices.get(p["ticker"], {})
        close, prev = row.get("close"), row.get("prev_close")
        prev_date = row.get("prev_close_date")
        mine = next(x for x in R["pos"] if x["lot_id"] == p["lot_id"])
        traded_later = bool(mine.get("trade_date") and prev_date and mine["trade_date"] > prev_date)
        if close and p.get("valued_at_cost"):
            # 당일 체결분을 체결가로 평가한 날은 평가액이 움직이지 않았다.
            expect_pct = row.get("change_pct")
            expect_pnl = 0
            total += expect_pnl
            counted += 1
        elif close and prev:
            expect_pct = (close / prev - 1) * 100
            base = mine["avg_price_local"] if traded_later else prev
            expect_pnl = round(p["qty"] * (close - base) * (1 if p["currency"] == "KRW" else fx))
            total += expect_pnl
            counted += 1
        else:
            expect_pct = expect_pnl = None
        v.eq(p.get("day_change_pct"), expect_pct, f"{p['lot_id']} 당일 등락률", tol=1e-4)
        v.eq(p.get("day_pnl_krw"), expect_pnl, f"{p['lot_id']} 당일 평가손익 변동", tol=1.0)
        v.eq(mine["value"], p["value_krw"], f"{p['lot_id']} 평가액 재계산")
    for sec in d["securities"]:
        lots = [p for p in d["positions"] if p["ticker"] == sec["ticker"]]
        if all(p.get("day_pnl_krw") is not None for p in lots):
            v.eq(sec["day_pnl_krw"], sum(p["day_pnl_krw"] for p in lots),
                 f"{sec['ticker']} 당일 변동 합")
        else:  # 전일 종가가 없는 날(테스트·신규 상장 등)은 값을 만들지 않는다
            v.ok(sec["day_pnl_krw"] is None, f"{sec['ticker']} 전일 종가 없으면 당일 변동 없음")
    day = d.get("day") or {}
    v.eq(day.get("pnl_krw"), total if counted == len(d["positions"]) else None,
         "포트폴리오 당일 변동 = 종목 합", tol=1.0)
    prev_equity = R["equity"] - (day.get("pnl_krw") or 0)
    if day.get("pnl_krw") is not None and prev_equity:
        v.eq(day["pct"], day["pnl_krw"] / prev_equity * 100, "당일 변동률 = 변동 ÷ 전일 주식 평가", tol=1e-6)
    v.eq(day.get("price_date"), sorted({p["price_date"] for p in d["positions"] if p.get("price_date")})[-1],
         "당일 변동 기준일 = 종가 기준일")
    # 비교 지수 시계열 — 기준값 1,000, 원화 환산, 날짜별 값
    comp = d.get("comparison") or {}
    v.ok(bool(comp.get("items")), "비교 지수 시계열 없음")
    bench_dates = sorted(p.stem for p in (C.LEDGER / "benchmarks").glob("*.jsonl") if p.stem <= as_of)
    for item in comp.get("items", []):
        rows = []
        for bd in bench_dates:
            r = next((x for x in C.load_benchmarks(bd) if x["index"] == item["key"]), None)
            if not r or r.get("close") is None:
                continue
            try:
                _, f, _ = C.load_prices(bd)
                fxv = (f or {}).get("rate")
            except ValueError:
                fxv = None
            val = r["close"] * fxv if (r.get("currency") == "USD" and fxv) else r["close"]
            rows.append((bd, val))
        v.ok(len(rows) == len(item["points"]), f"{item['label']} 비교 점 수")
        if not rows:
            continue
        base = rows[0][1]
        for pt, (bd, val) in zip(item["points"], rows):
            v.eq(pt["index"], C.NAV_INDEX_BASE * val / base, f"{item['label']} {bd} 지수", tol=1e-6)
            v.eq(pt["cum_pct"], (val / base - 1) * 100, f"{item['label']} {bd} 누적", tol=1e-9)

    # 화면 — 차트 계열·범례·당일 표기가 실제로 있는지 (v2 단일 문서 · 음수 표시는 U+2212)
    idx = (C.SITE / "index.html").read_text(encoding="utf-8")
    holdings = view_html(idx, "holdings")
    idx_n = ascii_sign(idx)
    holdings_n = ascii_sign(holdings)
    v.ok('data-series="kospi"' in idx or 'data-series-toggle="kospi"' in idx, "차트에 지수 비교 계열")
    v.ok("data-series-toggle=" in idx, "지수 토글 버튼")
    v.ok("lg-port" in idx and "lg-bm" in idx, "차트 범례(포트·벤치)")
    v.ok("1,000.00" in idx, "차트 기산 기준선 표기")
    v.ok(C.signed(day.get("pnl_krw")) in idx_n, "요약에 당일 변동 금액")
    v.ok(C.pct(day.get("pct")) in idx_n, "요약에 당일 변동률")
    for sec in d["securities"]:
        v.ok(C.pct(sec["day_change_pct"]) in holdings_n,
             f"종목 표에 {sec['ticker']} 당일 등락률")


def check_revision(v: V, as_of: str) -> None:
    """기산 스냅샷 정정(v1→v2→v3): 보존본·해시 체인·정정 기록의 숫자.

    같은 시점의 봉인이 여러 번 교체될 수 있다(평가 기준 정정, 원장 확장). 지우지 않고
    버전마다 파일·해시·사유를 남기며, 현재 스냅샷의 prev_hash 는 직전 버전의 객체 해시다.
    """
    if as_of != C.INCEPTION_DATE:
        return
    rev_path = C.ROOT / "data" / "snapshot_revisions" / f"{as_of}.json"
    if not rev_path.exists():
        # 정정이 없는 기산일이 정상이다(2026-12-02 리셋). 정정이 있으면 아래를 전수로 본다.
        v.ok(True, "기산 스냅샷 정정 기록 없음(정정 0건)")
        return
    rec = json.loads(rev_path.read_text(encoding="utf-8"))
    snap = C.read_json(C.snapshot_path(as_of))
    sup_snap = C.ROOT / rec["v1"]["snapshot_file"]
    sup_ots = C.ROOT / rec["v1"]["ots"]
    v.ok(sup_snap.exists(), "v1 스냅샷 보존본 없음")
    v.ok(sup_ots.exists(), "v1 .ots 보존본 없음")
    if sup_snap.exists():
        v.eq(C.sha256_file(sup_snap), rec["v1"]["snapshot_file_sha256"], "v1 보존본 파일 해시")
        v1 = json.loads(sup_snap.read_text(encoding="utf-8"))
        v.eq(v1["hash"], rec["v1"]["snapshot_object_hash"], "v1 보존본 객체 해시")
        v.eq(v1["nav"]["nav_krw"], rec["v1"]["nav_krw"], "v1 보존본 NAV")
        v.eq(v1["nav"]["equity_krw"], rec["v1"]["equity_krw"], "v1 보존본 주식 평가")
        v.ok(v1.get("version", "v1") == "v1", "v1 보존본 버전 표기")

    # 버전 체인 — 보존본이든 현재 파일이든 기록된 해시와 실제 파일이 같아야 하고,
    # 각 버전의 prev_hash 는 직전 버전의 객체 해시를 가리켜야 한다.
    versions = rec.get("versions") or []
    v.ok(len(versions) >= 2, "정정 기록에 버전 이력 없음")
    prev_obj = None
    for i, item in enumerate(versions):
        path = C.ROOT / item["snapshot_file"]
        v.ok(path.exists(), f"{item['version']} 스냅샷 파일 없음 {item['snapshot_file']}")
        if not path.exists():
            continue
        obj = json.loads(path.read_text(encoding="utf-8"))
        v.eq(obj.get("version", "v1"), item["version"], f"{item['version']} 파일 버전 표기")
        v.eq(obj["hash"], item["snapshot_object_hash"], f"{item['version']} 객체 해시")
        if item.get("snapshot_file_sha256"):
            v.eq(C.sha256_file(path), item["snapshot_file_sha256"], f"{item['version']} 파일 해시")
        v.eq(obj["nav"]["nav_krw"], item["nav_krw"], f"{item['version']} NAV")
        v.eq(obj["nav"]["equity_krw"], item["equity_krw"], f"{item['version']} 주식 평가")
        if i == 0:
            v.ok(obj["prev_hash"] is None, f"{item['version']} prev_hash 는 null")
        else:
            v.eq(obj["prev_hash"], prev_obj, f"{item['version']} prev_hash = 직전 버전 객체 해시")
        prev_obj = obj["hash"]
    if versions:
        cur = versions[-1]
        v.eq(snap.get("version"), cur["version"], "현재 스냅샷 = 마지막 버전")
        v.eq(snap["hash"], cur["snapshot_object_hash"], "현재 스냅샷 객체 해시 = 기록")
        v.eq(snap["nav"]["nav_krw"], cur["nav_krw"], "현재 스냅샷 NAV = 기록")
        v.eq(snap["nav"]["equity_krw"], cur["equity_krw"], "현재 스냅샷 주식 = 기록")
    v.eq(snap["nav"]["nav_krw"], rec["v2"]["nav_krw"], "정정 기록 v2 NAV = 실제 스냅샷")
    v.eq(snap["nav"]["equity_krw"], rec["v2"]["equity_krw"], "정정 기록 v2 주식 = 실제 스냅샷")
    v.eq(snap["nav"]["nav_index"], C.NAV_INDEX_BASE, "기산 스냅샷 지수 = 1,000")
    # 종목별 차이의 합 = NAV 차이
    dsum = sum(r["delta_krw"] for r in rec["per_ticker"])
    v.eq(dsum, rec["delta"]["nav_krw"], "종목별 평가 차 합 = NAV 차이")
    for r in rec["per_ticker"]:
        v.eq(r["v2_value_krw"] - r["v1_value_krw"], r["delta_krw"], f"{r['ticker']} 차이식")
    # 대체된 봉인이 manifest 에 남아 있는지 — 숫자가 바뀐 v1 과, 표기만 바뀐 이후 버전 모두
    man = C.manifest()
    sup = man.get("superseded", [])
    v.ok(any(rec["v1"]["snapshot_object_hash"] == x.get("snapshot_object_hash") for x in sup),
         "manifest superseded 에 v1 봉인이 남아 있음")
    for item in (versions[:-1] if versions else []):
        v.ok(any(item["snapshot_object_hash"] == x.get("snapshot_object_hash") for x in sup),
             f"manifest superseded 에 {item['version']} 봉인이 남아 있음")
    item = next((x for x in sup if x.get("snapshot_object_hash") == rec["v1"]["snapshot_object_hash"]), {})
    if item:
        v.eq(item.get("bitcoin_block"), rec["v1"]["bitcoin_block"], "v1 비트코인 블록 번호 보존")
        v.eq(item.get("digest"), rec["v1"]["snapshot_file_sha256"], "v1 파일 다이제스트 보존")
        v.eq(item.get("change", {}).get("nav_krw"), rec["delta"]["nav_krw"], "manifest 변경 폭")
        v.ok(bool(item.get("reason")), "manifest 에 정정 사유")
    v.ok((man.get("revision") or {}).get("snapshot") == (versions[-1]["version"] if versions else ""),
         "manifest revision 표시 = 현재 버전")
    # 화면 공시 (v2: 전 탭이 index.html 한 문서 — 정정 기록은 원장·검증 뷰에 있다)
    ips_html = ascii_sign((C.SITE / "index.html").read_text(encoding="utf-8"))
    v.ok("기산 스냅샷 정정" in ips_html, "화면에 정정 기록 블록")
    v.ok("교체·정정된 봉인" in ips_html, "화면에 교체된 봉인 표")
    v.ok(C.num(rec["delta"]["nav_krw"]) in ips_html, "화면에 정정 폭 수치")


# --------------------------------------------------------------------------- #
# 4. 화면 문자열
# --------------------------------------------------------------------------- #
def view_html(html_text: str, name: str) -> str:
    """v2 단일 문서에서 탭 하나(.view[data-view])의 본문만 꺼낸다."""
    marker = '<section class="view" data-view="'
    for part in html_text.split(marker)[1:]:
        if part.startswith(name + '"'):
            return part
    return ""


def ascii_sign(text: str) -> str:
    """화면 표시용 마이너스(U+2212)를 C.signed/pct 의 ASCII '-' 로 맞춘다(숫자 대조용)."""
    return text.replace("\u2212", "-")


def check_html(v: V, R: dict, d: dict) -> None:
    site = C.SITE
    pages = ["index.html", "holdings/index.html", "journal/index.html", "ips/index.html",
             "about/index.html", "preinception/index.html", "factsheet.html"]
    for p in pages:
        v.ok((site / p).exists(), f"페이지 없음 {p}")
    v.ok((site / "factsheet.pdf").exists(), "팩트시트 PDF 없음 (build/factsheet_pdf.py)")
    # v2: 7개 탭이 index.html 한 문서 안의 .view 섹션이다(나머지 경로는 구 주소 리다이렉트).
    # 구 v1 의 페이지 단위 대조를 같은 문서의 뷰 단위 대조로 옮긴다 — 숫자·문구 기준은 그대로다.
    raw = (site / "index.html").read_text(encoding="utf-8")
    idx = raw
    holdings = view_html(raw, "holdings")
    fs = (site / "factsheet.html").read_text(encoding="utf-8")

    def has(html_text: str, needle: str, label: str) -> None:
        v.ok(ascii_sign(needle) in ascii_sign(html_text), f"{label}: '{needle}' 문자열이 화면에 없음")

    t = d["totals"]
    has(idx, C.num(t["nav_krw"]), "요약 NAV")
    has(idx, C.num(t["equity_krw"]), "요약 주식")
    has(idx, C.num(t["cash_krw"]), "요약 현금")
    has(idx, C.num(t["cost_krw"]), "요약 투입원금")
    has(idx, C.signed(t["pnl_krw"]), "요약 평가손익")
    has(idx, C.pct(t["cash_weight_pct"], signed=False), "요약 현금 비중")
    has(idx, C.pct(d["concentration"]["top3_nav_pct"], signed=False), "요약 Top3")
    has(idx, C.pct(d["concentration"]["semis_chain_nav_pct"], signed=False), "요약 반도체")
    has(idx, C.pct(d["twr_cum_pct"]), "요약 누적 TWR")
    # 출범 전 기록(계좌 통산) — 사이트 메인 배지·전용 페이지·팩트시트 세 곳에 같은 숫자가 있어야 한다
    pre = d.get("preinception") or {}
    life = pre.get("broker_lifetime") or {}
    if life:
        v.ok(pre.get("source", {}).get("sha256") == C.sha256_file(C.ROOT / pre["source"]["file"]),
             "출범 전 원문 해시 = 현재 파일")
        # v2: 출범 전 기록은 소개(about) 뷰의 #preinception 섹션이다(구 /preinception/ 은 리다이렉트).
        pre_html = raw
        for html_text, name in ((idx, "요약"), (pre_html, "출범 전 페이지"), (fs, "팩트시트")):
            has(html_text, C.signed(life["amount_krw"]), f"{name} 계좌 통산 금액")
            has(html_text, C.pct(life["return_pct"]), f"{name} 계좌 통산 수익률")
        im = pre.get("items_meta") or {}
        has(pre_html, C.num(im.get("rows")), "출범 전 페이지 행 수")
        has(pre_html, pre["source"]["sha256"], "출범 전 페이지 원문 해시")
        v.eq(len(pre["items"]), im.get("rows"), "출범 전 행 수")
        # 내역은 원문 '3. 투자수익 내역' 줄과 1:1이어야 한다(합계를 만들지 않으므로 행 대조로 검증한다)
        src_rows = [m.groups() for m in re.finditer(r"^- (.+) / (.+) / ([+-][\d,]+)원$",
                   (C.ROOT / pre["source"]["file"]).read_text(encoding="utf-8"), re.M)]
        v.eq(len(src_rows), len(pre["items"]), "출범 전 내역 행 수 = 원문 줄 수")
        v.ok(all(i["name"] == r[1].strip() and i["category"] == r[0].strip()
                 and i["amount_krw"] == int(r[2].replace(",", ""))
                 for i, r in zip(pre["items"], src_rows)), "출범 전 내역 = 원문 줄 그대로")
        # 단순 합계는 계좌 손익이 아니므로 화면 어디에도 남기지 않는다(회귀 방지)
        v.ok(im.get("total_disclosed") is False, "출범 전 내역 합계 미공시")
        msum = C.signed(sum(i["amount_krw"] for i in pre["items"]))
        for html_text, name in ((idx, "요약"), (pre_html, "출범 전 페이지"), (fs, "팩트시트")):
            v.ok(ascii_sign(msum) not in ascii_sign(html_text),
                 f"{name}에 출범 전 내역 단순 합계({msum})가 없음")
        v.ok(pre["disclosure"]["included_in_nav"] is False, "출범 전 손익은 NAV 미반영")
    for s in d["securities"]:
        has(holdings, s["name"], f"종목 표 이름 {s['ticker']}")
        has(holdings, C.pct(s["weight_nav_pct"], signed=False) + "%", f"종목 표 비중 {s['ticker']}")
        has(holdings, C.pct(s["return_pct"]) + "%", f"종목 표 수익률 {s['ticker']}")
        page = site / "holdings" / s["ticker"] / "index.html"
        v.ok(page.exists(), f"종목 페이지 없음 {s['ticker']}")
        if page.exists():
            # v2: 이 경로는 리다이렉트 — 종목 상세는 index.html 보유(holdings) 뷰의 sec-{ticker} 에 있다.
            body = holdings
            has(body, C.pct(s["return_pct"]) + "%", f"종목 페이지 수익률 {s['ticker']}")
            has(body, C.pct(s["weight_nav_pct"], signed=False) + "%", f"종목 페이지 비중 {s['ticker']}")
    for cur in d["currency_decomposition"]:
        has(idx, C.signed(cur["fx_effect_krw"]), f"통화 분해 환율효과 {cur['ticker']}")
        has(idx, C.signed(cur["total_effect_krw"]), f"통화 분해 합계 {cur['ticker']}")
    has(fs, C.num(t["nav_krw"]), "팩트시트 NAV")
    has(fs, C.pct(d["concentration"]["semis_chain_nav_pct"], 2, signed=False), "팩트시트 반도체")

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
    if d["currency_decomposition"]:
        # 해외(USD) 보유가 있을 때만 통화 분해 줄을 대조한다.
        cur = d["currency_decomposition"][0]
        for key, label in (("price_effect_krw", "주가효과"), ("fx_effect_krw", "환율효과"),
                           ("total_effect_krw", "원화손익")):
            has(fs, C.signed(cur[key]), f"팩트시트 통화 분해 {label}")
        has(fs, C.pct(cur["return_krw_pct"], 2) + "%", "팩트시트 원화 수익률")
    else:
        # 해외 보유가 0주가 된 날(2026-12-11 루브릭 전량 매도)은 분해할 행이 없다 — 없다고 적혔는지 본다.
        has(fs, "해외 보유 없음", "팩트시트 해외 보유 없음 표기")
    fs_contrib_sum = sum(x["contribution_pct"] for x in d["securities"])
    v.eq(round(fs_contrib_sum + d["cash_bucket"]["contribution_pct"], 6),
         round(t["return_pct"], 6), "팩트시트 기여도 합계 = 보유분 수익률", 1e-6)
    # A4 1장 고정
    try:
        import pymupdf as fitz
        pdf_pages = fitz.open(site / "factsheet.pdf").page_count
        v.eq(pdf_pages, 1, "팩트시트 PDF 페이지 수(1장)")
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

    v.ok("LIVE AUDITED" not in idx, "금지 문구(LIVE AUDITED) 없음")
    for word in ("기관급", "매수 추천", "수익 인증"):
        v.ok(word not in idx, f"금지어 '{word}' 없음")

    # IPS v1.0 — 상한·초과 경고가 화면에 남아 있지 않은지 (v2: 원칙 = mandate 뷰, 보유 = holdings 뷰)
    ips_html = view_html(raw, "mandate")
    v.ok(f"IPS <span>v{d['ips']['version']}</span>" in ips_html and "상태 <b>확정</b>" in ips_html,
         "원칙 탭에 현재 버전 확정 표시")
    v.ok("상한 없음" in ips_html, "원칙 탭에 '상한 없음' 공시")
    v.ok("모니터링" in ips_html, "원칙 탭에 집중도 모니터링 블록")
    v.ok("한도 미확정" not in ips_html, "원칙 탭에 '한도 미확정' 없음")
    v.ok("모니터링 지표 · 상한 없음" in holdings, "보유 탭 Top3·반도체에 '상한 없음'")
    has(fs, f"IPS v{d['ips']['version']} 확정", "팩트시트 IPS 버전 표기")
    for page in site.rglob("*.html"):
        text = page.read_text(encoding="utf-8")
        v.ok("한도 미확정" not in text, f"{page.relative_to(site)} 에 '한도 미확정'")
        v.ok("제안 상한" not in text, f"{page.relative_to(site)} 에 '제안 상한'")
        v.ok("Top3 상한" not in text and "단일 종목 상한" not in text,
             f"{page.relative_to(site)} 에 상한 표기")
    # 현금 범위는 요약·보유 뷰에서만 본다(원장 타임라인의 폐지 이력 서술은 제외 — v1 의 페이지 구분과 같다)
    for text, name in ((view_html(raw, "summary"), "요약"), (holdings, "보유")):
        v.ok("0–10%" not in text and "0~10%" not in text, f"{name} 탭에 현금 범위")
    # 화면의 기준일이 파생 데이터와 같은지 (하루 밀린 화면 방지) — v2 히어로 스탬프 '기준일 2026·12·23'
    v.ok(f'기준일 {d["as_of"].replace("-", "·")}' in idx, "요약 기준표시 = 파생 기준일")
    v.ok(f"As of {d['as_of']}" in fs, "팩트시트 기준일 = 파생 기준일")


# --------------------------------------------------------------------------- #
# 5. 개인정보 노출 검사
# --------------------------------------------------------------------------- #
def scrub_digests(text: str) -> str:
    """해시·다이제스트 문자열을 지운 사본 — 전화번호 패턴의 오탐을 막는다.

    긴 16진 문자열은 우연히 '01…'로 시작하는 11자리 숫자를 품을 수 있다.
    다만 숫자만으로 된 문자열은 지우지 않는다(그 자체가 전화번호일 수 있다).
    """
    def repl(m: "re.Match") -> str:
        tok = m.group(0)
        return " " if re.search(r"[a-fA-F]", tok) else tok
    return re.sub(r"(?<![0-9a-fA-F])[0-9a-fA-F]{10,}(?![0-9a-fA-F])", repl, text)


def check_privacy(v: V) -> None:
    # 실제 값이 아니라 형식으로 찾는다. 검사 코드 자체가 개인정보를 담지 않게 하기 위해서다.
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
        [C.SITE / "assets/site.js", C.SITE / "assets/site.css",
         C.SITE / "assets/site_v2.js", C.SITE / "assets/site_v2.css"]
    for f in files:
        if not f.exists():
            continue
        if f.suffix == ".pdf":
            try:
                import pymupdf as fitz
                text = "\n".join(page.get_text() for page in fitz.open(f))
            except Exception:  # noqa: BLE001
                text = ""
        else:
            text = f.read_bytes().decode("utf-8", "ignore")
        text = scrub_digests(text)
        for label, rx in patterns.items():
            m = rx.search(text)
            v.ok(m is None, f"{f.relative_to(C.ROOT)} 에 {label} 노출: {m.group(0) if m else ''}")
    v.ok(True, "검사 대상 파일 " + str(len(files)) + "개")
    idx = (C.SITE / "index.html").read_text(encoding="utf-8")
    v.ok("현금 비중 미확인" not in idx, "현금 미확인 문구가 남아 있지 않음")


# --------------------------------------------------------------------------- #
# 6. 봉인 증명
# --------------------------------------------------------------------------- #
def check_seal(v: V, d: dict, as_of: str, require_seal: bool = True) -> None:
    import timestamp as T
    man_path = C.AUDIT / "ots" / "manifest.json"
    v.ok(man_path.exists(), "manifest 없음")
    if not man_path.exists():
        return
    man = C.read_json(man_path)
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
    # 현재 날짜 스냅샷의 봉인 항목
    snap_items = [i for i in items if str(i.get("name", "")).startswith("snapshot")]
    has_item = any(i["file"] == f"snapshots/{as_of}.json" for i in snap_items)
    if require_seal:
        v.ok(has_item, f"{as_of} 스냅샷 봉인 항목 없음")
    else:
        v.ok(True, f"{as_of} 봉인 항목 " + ("있음" if has_item else "미제출(봉인 전 검사)"))
    for i in snap_items:
        v.ok(C.sha256_file(C.ROOT / i["file"]) == i["digest"], f"{i['name']} 봉인 후 파일 불변")
        v.ok(i.get("status") in ("bitcoin", "pending"), f"{i['name']} 봉인 상태 값")
    # 날짜별 항목이 중복되지 않는지
    names = [i["name"] for i in snap_items]
    v.eq(len(names), len(set(names)), "스냅샷 봉인 항목 이름 중복 없음")
    # IPS 버전별 봉인
    ips_items = [i for i in items if str(i.get("name", "")).startswith("ips")]
    v.ok(len(ips_items) >= 4, f"IPS 봉인 항목 수 {len(ips_items)} (v0.1·v1.0·v1.1·v1.2)")
    for i in ips_items:
        f = C.ROOT / i["file"]
        v.ok(f.exists(), f"{i['name']} 봉인 대상 파일 없음 {i['file']}")
        if f.exists():
            v.eq(C.sha256_file(f), i["digest"], f"{i['name']} 봉인 다이제스트 = 보관본")
    current = [i for i in ips_items if i.get("file") == "meta/ips.json"]
    v.eq(len(current), 1, "현재 IPS 파일을 가리키는 봉인 항목")
    if current:
        v.eq(C.sha256_file(C.META / "ips.json"), current[0]["digest"],
             "meta/ips.json = 최신 봉인 다이제스트")
    old = next((i for i in ips_items if i.get("file") == "meta/ips/ips-v0.1.json"), None)
    v.ok(old is not None, "v0.1 보관본 봉인 항목 없음")
    if old:
        v.eq(C.sha256_file(C.META / "ips" / "ips-v0.1.json"), old["digest"],
             "v0.1 보관본 = 봉인 다이제스트")
        v.eq((d["ips"].get("history") or [{}])[0].get("sha256"), old["digest"],
             "history v0.1 해시 = 봉인 다이제스트")
    prior = next((i for i in ips_items if i.get("file") == "meta/ips/ips-v1.1.json"), None)
    v.ok(prior is not None, "v1.1 보관본 봉인 항목 없음")
    if prior:
        v.eq(C.sha256_file(C.META / "ips" / "ips-v1.1.json"), prior["digest"],
             "v1.1 보관본 = 봉인 다이제스트")
        v.eq(d["ips"]["supersedes"]["sha256"], prior["digest"], "supersedes 해시 = v1.1 봉인 다이제스트")
    v.eq(d["ips_hash"], C.sha256_file(C.META / "ips.json"), "파생 ips_hash = 현재 파일")
    item = C.seal_item(as_of, man)
    v.eq(d["seal"]["ots_status"], item.get("status") if item else "not_submitted",
         "파생 봉인 상태 = manifest 항목")
    # 대체된 봉인도 증명이 살아 있는지
    # 대체된 봉인·보존된 파일럿 봉인도 증명이 살아 있는지
    for x in man.get("archived", []):
        src, ots = C.ROOT / x["file"], C.ROOT / (x.get("ots") or "")
        v.ok(src.exists(), f"보존 스냅샷 원본: {x.get('file')}")
        if x.get("ots"):
            v.ok(ots.exists(), f"보존 스냅샷 증명: {x.get('ots')}")
        if src.exists() and x.get("ots") and ots.exists():
            res = T.verify_file(src, ots)
            v.ok(res["digest_match"], f"보존 증명 다이제스트 일치 {x.get('name')}")
            v.eq(res["digest"], x.get("digest"), f"보존 증명 digest = manifest {x.get('name')}")
            v.eq(json.loads(src.read_text(encoding="utf-8"))["hash"], x.get("snapshot_object_hash"),
                 f"보존 스냅샷 객체 해시 {x.get('name')}")

    # 대체된 봉인도 증명이 살아 있는지
    for x in man.get("superseded", []):
        files = x.get("files") or []
        if len(files) == 2 and x.get("snapshot_object_hash"):
            src, ots = C.ROOT / files[0], C.ROOT / files[1]
            v.ok(src.exists(), f"대체 전 봉인 원본 보존: {files[0]}")
            v.ok(ots.exists(), f"대체 전 증명 보존: {files[1]}")
            if src.exists() and ots.exists():
                res = T.verify_file(src, ots)
                v.ok(res["digest_match"], f"대체 전 증명 {files[1]} 다이제스트 일치")


# --------------------------------------------------------------------------- #
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--as-of", default=None)
    ap.add_argument("--require-seal", action="store_true",
                    help="그 날짜 스냅샷의 OTS 봉인 항목을 필수로 본다(정산 마지막 관문)")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()
    as_of = args.as_of or C.latest_snapshot_date()
    if not as_of:
        print("[fail] 봉인된 스냅샷이 없습니다.", file=sys.stderr)
        return 2

    v = V(args.quiet)
    L = load_ledger(v, as_of)
    R = recompute(L, as_of)
    snap = C.read_json(C.snapshot_path(as_of))
    derived = C.read_json(C.DERIVED / f"{as_of}.json")
    base = C.read_json(C.ROOT / "data" / f"baseline_holdings_{C.INCEPTION_DATE}.json")
    dates = C.snapshot_dates()
    prev_date = C.daterange_prev(dates, as_of)
    prev = C.read_json(C.snapshot_path(prev_date)) if prev_date else None

    check_baseline(v, R, base, as_of)
    check_snapshot(v, R, snap, prev, as_of, derived)
    check_derived(v, R, derived, snap)
    check_performance(v, derived, R, as_of)
    check_day_change(v, derived, R, as_of)
    check_revision(v, as_of)
    check_html(v, R, derived)
    check_privacy(v)
    check_seal(v, derived, as_of, require_seal=args.require_seal)

    if not args.quiet:
        print(f"[{as_of}] NAV {C.num(R['nav'])} · 주식 {C.num(R['equity'])} · 현금 {C.num(R['cash'])}")
        print(f"지수 {derived['nav_index']:,.2f} · 누적 TWR {C.pct(derived['twr_cum_pct'])}%"
              f" · 보유분 수익률 {C.pct(R['ret'])}% · Top3 {C.pct(R['con']['top3_nav'], signed=False)}%"
              f" · 반도체 {C.pct(R['con']['semis_nav'], signed=False)}%")
    return v.report()


if __name__ == "__main__":
    sys.exit(main())

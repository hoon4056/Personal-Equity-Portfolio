#!/usr/bin/env python3
"""요약 탭·팩트시트 수치 교차검증 — 스냅샷 원장에서 직접 다시 세어 화면 문자열과 대조.

verify.py 는 파생 데이터(compute.py)와 화면을 대조한다. 이 스크립트는 그 위에 한 겹을 더
얹어 **스냅샷(봉인 대상) → 화면 HTML·PDF** 를 직접 잇는다. 즉 compute.py 가 틀렸다면
여기서 잡힌다.

  · 요약 탭(site/index.html)과 팩트시트(PDF 텍스트)에 스냅샷 숫자가 그대로 있는지
  · 비중·수익률·기여도를 포지션에서 다시 계산해 1원·0.01%p 단위로 맞는지
  · 요약·팩트시트 두 화면의 같은 값이 서로 같은지

사용: python3 tools/qa_crosscheck.py --as-of 2026-12-07
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "build"))
import common as C  # noqa: E402

BUCKET = {"000660": "memory_semis", "005930": "memory_semis",
          "094170": "semi_equipment_parts", "178320": "semi_equipment_parts",
          "NET": "us_platform", "RBRK": "us_platform"}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--as-of", default=None)
    a = ap.parse_args()
    as_of = a.as_of or C.latest_snapshot_date()
    snap = C.read_json(C.snapshot_path(as_of))
    idx = (C.SITE / "index.html").read_text(encoding="utf-8")
    fs_html = (C.SITE / "factsheet.html").read_text(encoding="utf-8")
    try:
        import pymupdf as fitz
        pdf_text = "\n".join(pg.get_text() for pg in fitz.open(C.SITE / "factsheet.pdf"))
    except Exception as exc:  # noqa: BLE001
        print(f"[fail] 팩트시트 PDF 열기 실패: {exc}")
        return 2
    pdf_flat = " ".join(pdf_text.split())
    fails: list[str] = []

    nav = snap["nav"]
    pos = snap["positions"]
    equity = sum(p["value_krw"] for p in pos)
    cost = sum(p["cost_krw"] for p in pos)
    pnl = sum(p["pnl_krw"] for p in pos)
    checks: list[tuple[str, str]] = []

    def add(label: str, value: str, where=("idx", "pdf")) -> None:
        checks.append((f"{label} {value}", value))
        if "idx" in where and value not in idx:
            fails.append(f"요약 HTML 에 '{value}' 없음 ({label})")
        if "pdf" in where and value not in pdf_flat:
            fails.append(f"팩트시트 PDF 에 '{value}' 없음 ({label})")

    # 1) 총계 — 스냅샷과 포지션 합계가 같은지(1원)
    if abs(equity - nav["equity_krw"]) > 0.5:
        fails.append(f"주식 평가 합계 {equity:,.0f} ≠ 스냅샷 {nav['equity_krw']:,.0f}")
    if abs(cost - nav["cost_krw"]) > 0.5:
        fails.append(f"매입원가 합계 {cost:,.0f} ≠ 스냅샷 {nav['cost_krw']:,.0f}")
    if abs(pnl - nav["pnl_krw"]) > 0.5:
        fails.append(f"평가손익 합계 {pnl:,.0f} ≠ 스냅샷 {nav['pnl_krw']:,.0f}")
    add("NAV", C.num(nav["nav_krw"]))
    add("주식 평가", C.num(nav["equity_krw"]))
    add("현금", C.num(nav["cash_krw"]))
    add("매입원가", C.num(nav["cost_krw"]))
    add("평가손익", C.signed(nav["pnl_krw"]))
    add("보유분 수익률", C.pct(nav["return_pct_preinception"], 2, signed=False))
    add("NAV 지수", C.num(nav["nav_index"], 2), where=("idx",))
    add("일별 TWR", C.pct(snap["settlement"]["daily_return_pct"]), where=("idx",))
    add("현금 비중", C.pct(nav["cash_krw"] / nav["nav_krw"] * 100, 2, signed=False))
    add("주식 비중", C.pct(equity / nav["nav_krw"] * 100, 2, signed=False), where=("idx",))

    # 2) 종목 — 포지션에서 다시 센 비중·수익률·기여도
    agg: dict[str, dict] = {}
    for p in pos:
        row = agg.setdefault(p["ticker"], {"value": 0.0, "cost": 0.0, "pnl": 0.0, "qty": 0})
        row["value"] += p["value_krw"]
        row["cost"] += p["cost_krw"]
        row["pnl"] += p["pnl_krw"]
        row["qty"] += p["qty"]
    sec_html = (C.SITE / "holdings/index.html").read_text(encoding="utf-8")
    for t, row in sorted(agg.items(), key=lambda kv: kv[1]["value"], reverse=True):
        w = row["value"] / nav["nav_krw"] * 100
        r = row["pnl"] / row["cost"] * 100 if row["cost"] else 0.0
        c = row["pnl"] / cost * 100 if cost else 0.0
        for label, val in (("비중", C.pct(w, 2, signed=False) + "%"),
                           ("수익률", C.pct(r, 2) + "%"),
                           ("기여도", C.pct(c, 2) + "%p")):
            if val not in idx:
                fails.append(f"요약 HTML 에 {t} {label} '{val}' 없음")
            if val not in sec_html:
                fails.append(f"종목 페이지에 {t} {label} '{val}' 없음")
        if C.pct(w, 2, signed=False) not in pdf_flat:
            fails.append(f"팩트시트 PDF 에 {t} 비중 {C.pct(w, 2, signed=False)} 없음")

    # 3) 집중도 — 통합 종목 기준
    top3 = sum(sorted((r["value"] for r in agg.values()), reverse=True)[:3]) / nav["nav_krw"] * 100
    top1 = max(r["value"] for r in agg.values()) / nav["nav_krw"] * 100
    semis = sum(r["value"] for t, r in agg.items()
                if BUCKET.get(t) in ("memory_semis", "semi_equipment_parts")) / nav["nav_krw"] * 100
    for label, val in (("Top1", top1), ("Top3", top3), ("반도체", semis)):
        s = C.pct(val, 2, signed=False)
        add(f"{label} 집중도", s, where=("idx", "pdf"))

    # 4) 계좌 — 순자산·수익률은 종목 페이지(/holdings 계좌 합산)와 팩트시트, 비중은 요약에도
    for acc in snap["accounts"]:
        if not acc["total_krw"]:
            continue
        for label, val, pages in (
                (f"{acc['label']} 순자산", C.num(acc["total_krw"]), ("holdings", "pdf")),
                (f"{acc['label']} 비중", C.pct(acc["total_krw"] / nav["nav_krw"] * 100, 2, signed=False),
                 ("idx", "pdf")),
                (f"{acc['label']} 수익률",
                 C.pct(acc["return_pct"]) + "%" if acc["return_pct"] is not None else "",
                 ("holdings", "pdf"))):
            if not val:
                continue
            checks.append((f"{label} {val}", val))
            if "idx" in pages and val not in idx:
                fails.append(f"요약 HTML 에 '{val}' 없음 ({label})")
            if "holdings" in pages and val not in sec_html:
                fails.append(f"종목 페이지에 '{val}' 없음 ({label})")
            if "pdf" in pages and val not in pdf_flat:
                fails.append(f"팩트시트 PDF 에 '{val}' 없음 ({label})")

    # 5) USD 노출·회전율 — 요약 전용
    usd = sum(p["value_krw"] for p in pos if p["currency"] == "USD")
    add("USD 평가액", C.num(usd), where=("idx",))
    add("USD 비중", C.pct(usd / nav["nav_krw"] * 100, 2, signed=False) + "%", where=("idx",))

    # 6) 성과·BM — 파생/스냅샷 계보를 요약 화면 값과 맞춘다(지수·TWR 은 스냅샷 nav_index 기준)
    der = C.read_json(C.DERIVED / f"{as_of}.json")
    last = der["performance"]["series"][-1]
    add("벤치마크 지수", C.num(last["bench_index"], 2), where=("idx",))
    add("벤치마크 누적", C.pct(last["bench_cum_pct"]) + "%", where=("idx", "pdf"))
    add("초과", C.pct(last["twr_cum_pct"] - last["bench_cum_pct"]) + "%p", where=("idx", "pdf"))
    peak = max(p["nav_index"] for p in der["performance"]["series"])
    add("고점 대비", C.pct((nav["nav_index"] / peak - 1) * 100) + "%", where=("idx",))

    # 7) 요약 ↔ 팩트시트 같은 값인지(두 화면의 NAV·TWR·Top3·반도체)
    for label, val in (("NAV", C.num(nav["nav_krw"])), ("누적 TWR", C.pct(last["twr_cum_pct"]) + "%"),
                       ("Top3", C.pct(top3, 2, signed=False) + "%"),
                       ("반도체", C.pct(semis, 2, signed=False) + "%")):
        in_idx = val in idx
        in_pdf = val in pdf_flat
        if in_idx != in_pdf:
            fails.append(f"요약·팩트시트 불일치: {label} '{val}' idx={in_idx} pdf={in_pdf}")

    print(f"[{as_of}] 스냅샷 → 요약·팩트시트 교차검증 · 항목 {len(checks)}개")
    for f in fails:
        print("  FAIL", f)
    print(f"실패 {len(fails)}건")
    return 0 if not fails else 1


if __name__ == "__main__":
    sys.exit(main())

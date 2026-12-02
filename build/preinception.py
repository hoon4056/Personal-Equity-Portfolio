#!/usr/bin/env python3
"""출범 전 기록(Pre-Inception Record) — 운용자가 준 매매 손익 내역을 구조화한다.

입력
  data/broker_trading_history_20251202_20261201.md  (2026-12-02 사용자 전달 원문, 손대지 않음)
  그 문서의 '3. 투자수익 내역' 항목 줄:  `- 구분 / 종목 / +1,234원`
  증권사 앱 '내 투자수익' 화면 캡처(통산 손익)는 meta/evidence.json 의 C-2 에 해시만 등록한다.

출력
  meta/preinception.json — 사이트·팩트시트가 읽는 유일한 사본. 숫자는 여기서만 만든다.

원칙
  * 원문 줄은 지우거나 합치지 않는다. 같은 종목이 두 번 나와도 그대로 둔다(원문에 구간 표기가 없다).
  * 합계를 만들지 않는다. 항목에는 매매 손익 외에 예수금·외화 잔액 증감이 섞여 있어 단순 합이
    계좌 손익이 아니다. 출범 전 계좌 손익은 증권사 화면값(broker_lifetime, 시간평잔) 하나로 공시한다.
    (2026-12-02 운용자 지적: 내역을 단순 합산한 숫자가 -500만 원 손실로 오해됨 → 표기 제거)

사용
  python3 build/preinception.py            # meta/preinception.json 갱신 + 요약 출력
  python3 build/preinception.py --check    # 파일을 쓰지 않고 현재 사본과 대조
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

SOURCE = C.ROOT / "data" / "broker_trading_history_20251202_20261201.md"
OUT = C.META / "preinception.json"
ROW = re.compile(r"^- (.+) / (.+) / ([+-][\d,]+)원$")

BROKER_LIFETIME = {
    "amount_krw": -509_993,
    "return_pct": -5.22,
    "basis": "시간평잔 기준 — 증권사 앱 '내 투자수익' 화면",
    "as_of": "2026-12-02",
    "evidence_ref": "C-2",
    "screen_note": "화면 상단 기간 표기는 상태바에 일부 가려짐 · 수익금액 그래프 축은 2011년부터 시작",
}


def parse_rows(text: str) -> list[dict]:
    rows: list[dict] = []
    in_pnl = False
    for line in text.splitlines():
        if line.startswith("## "):
            in_pnl = line.startswith("## 3.")
            continue
        if not in_pnl:
            continue
        m = ROW.match(line.strip())
        if not m:
            continue
        rows.append({"i": len(rows) + 1, "category": m.group(1).strip(),
                     "name": m.group(2).strip(), "amount_krw": int(m.group(3).replace(",", ""))})
    return rows


def parse_header(text: str) -> dict:
    """'## 1. 자산 현황' 의 세 줄과 '## 2. 현재 잔고' 를 읽는다(화면 표기 그대로)."""
    out: dict = {"balance": {}, "holdings": []}
    section = None
    for line in text.splitlines():
        if line.startswith("## "):
            section = line[3:3 + 8]
            continue
        if section is None or not line.startswith("- "):
            continue
        if "총 순자산" in line:
            out["balance"]["total_net_assets_krw"] = int(re.search(r"([\d,]+)원", line).group(1).replace(",", ""))
        elif "보유상품 총 평가금액" in line:
            out["balance"]["holdings_value_krw"] = int(re.search(r"([\d,]+)원", line).group(1).replace(",", ""))
        elif "원화예수금" in line:
            out["balance"]["cash_krw"] = int(re.search(r"([\d,]+)원", line).group(1).replace(",", ""))
            m = re.search(r"종합 ([\d,]+)원 \+ ISA ([\d,]+)원", line)
            if m:
                out["balance"]["cash_main_krw"] = int(m.group(1).replace(",", ""))
                out["balance"]["cash_isa_krw"] = int(m.group(2).replace(",", ""))
        elif line.count(" / ") >= 4:
            parts = [p.strip() for p in line[2:].split(" / ")]
            out["holdings"].append({"account": parts[0], "kind": parts[1], "name": parts[2],
                                    "qty": int(re.sub(r"[^0-9]", "", parts[3])),
                                    "cost_krw": int(re.search(r"([\d,]+)", parts[4]).group(1).replace(",", "")),
                                    "value_krw": int(re.search(r"([\d,]+)", parts[5]).group(1).replace(",", ""))})
    return out


def build() -> dict:
    text = SOURCE.read_text(encoding="utf-8")
    rows = parse_rows(text)
    header = parse_header(text)

    lifetime = BROKER_LIFETIME
    return {
        "_doc": "출범 전(2026-12-02 기산 이전) 계좌의 매매 손익 내역. 원문은 사용자가 2026-12-02 18:51 KST에 "
                "직접 전달한 M-STOCK 조회 내역이며, 이 파일은 그 항목 줄을 그대로 옮긴 사본이다. "
                "항목 단순 합은 계좌 손익이 아니어서 합계를 계산하지 않는다(items_meta.note). "
                "사이트·팩트시트의 출범 전 숫자는 이 파일에서만 나온다.",
        "inception_date": C.INCEPTION_DATE,
        "period": {"start": "2025-12-02", "end": "2026-12-01"},
        "source": {"file": str(SOURCE.relative_to(C.ROOT)), "sha256": C.sha256_file(SOURCE),
                   "bytes": SOURCE.stat().st_size, "delivered_at": "2026-12-02 18:51 KST",
                   "from": "사용자 직접 전달 (증권사 앱 조회 내역)"},
        "broker_lifetime": lifetime,
        "balance_screen": {**header["balance"], "holdings": header["holdings"],
                           "as_of": "2026-12-02 18:51 KST", "evidence_ref": "C-1"},
        "items": rows,
        "items_meta": {
            "rows": len(rows),
            "total_disclosed": False,
            "note": ("항목에는 매매 손익 외에 예수금·외화 잔액의 증감이 섞여 있어 단순 합은 계좌 손익이 아니다. "
                     "그래서 합계를 계산해 공시하지 않는다. 출범 전 계좌 손익은 증권사 '내 투자수익' 화면값"
                     "(broker_lifetime, 시간평잔) 하나로만 공시한다."),
        },
        "disclosure": {
            "included_in_nav": False,
            "note": ("출범 전 손익은 기산 NAV(2026-12-02, 1,000.00)에 반영하지 않는다. 기산 전에 발생한 "
                     "손익을 기산 이후 성과(TWR)에 섞으면 펀드 성과의 분모가 달라지기 때문이다. "
                     "기산 이후 성과와 출범 전 계좌 통산 기록을 나란히 공시한다."),
        },
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args()
    fresh = build()
    if args.check:
        cur = C.read_json(OUT) if OUT.exists() else None
        same = cur == fresh
        print(f"[check] meta/preinception.json {'일치' if same else '불일치'}")
        return 0 if same else 1
    C.write_json(OUT, fresh)
    m = fresh["items_meta"]
    print(f"[write] {OUT.relative_to(C.ROOT)} · 항목 {m['rows']}건 · 합계 미공시")
    print(f"        출범 전 계좌 손익(단일 값) {C.signed(fresh['broker_lifetime']['amount_krw'])}원 "
          f"({C.pct(fresh['broker_lifetime']['return_pct'])}%, 시간평잔)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""기산 스냅샷 재봉인(v1 → v2) — 정정 사실과 사유를 남기고 새로 봉인한다.

원칙
  * **덮어쓰지 않는다.** 지금 봉인된 v1(스냅샷 파일과 .ots)을 `snapshots/superseded/`·
    `audit/ots/superseded/`로 옮겨 보존하고, 그 파일 해시·비트코인 블록 번호를 manifest 의
    `superseded` 항목에 기록한다. v2 스냅샷의 `prev_hash` 는 v1 의 객체 해시다(해시 체인).
  * **사유·수치 차이를 데이터로 남긴다.** `data/snapshot_revisions/{기산일}.json` 에
    종목별 v1/v2 종가·평가액·차이, 총계, 사유, 결정 근거를 적는다.
  * 같은 시점의 정정이므로 NAV 지수는 기산값(1,000) 그대로다. 일별 수익률을 만들지 않는다.

사용
  python3 build/reseal.py --date 2026-11-29           # v1 보존 + 정정 기록 + manifest 갱신
  python3 build/reseal.py --date 2026-11-29 --dry-run # 미리보기(파일 변경 없음)
  (이후) python3 build/compute.py --as-of 2026-11-29 --seal --revision v2
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402


def v1_valuations(baseline: dict) -> dict:
    """브로커 화면값 기준 v1 평가액(lot 단위)."""
    out = {}
    for lot in baseline["lots"]:
        if lot.get("last_price_usd") is not None:
            value = round(lot["qty"] * lot["last_price_usd"] * lot["fx_base"])
            close = lot["last_price_usd"]
        else:
            value = lot["qty"] * lot["last_price"]
            close = lot["last_price"]
        out[lot["lot_id"]] = {"ticker": lot["ticker"], "name": lot["name"], "qty": lot["qty"],
                              "close": close, "value_krw": value, "cost_krw": lot["cost_krw"]}
    return out


def v2_valuations(prices: dict, lots: list[dict], fx: float) -> dict:
    out = {}
    for lot in lots:
        row = prices[lot["ticker"]]
        if lot["currency"] == "KRW":
            value = lot["qty"] * row["close"]
            close = row["close"]
        else:
            value = round(round(lot["qty"] * row["close"], 2) * fx)
            close = row["close"]
        out[lot["lot_id"]] = {"ticker": lot["ticker"], "name": lot["name"], "qty": lot["qty"],
                              "close": close, "value_krw": value, "cost_krw": lot["cost_krw"],
                              "source": row.get("source"), "crosscheck": row.get("crosscheck"),
                              "sources": row.get("sources"), "close_screen": row.get("close_screen")}
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=C.INCEPTION_DATE)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    date = args.date

    snap_path = C.snapshot_path(date)
    if not snap_path.exists():
        print(f"[fail] 스냅샷이 없습니다: {snap_path}", file=sys.stderr)
        return 2
    v1 = C.read_json(snap_path)
    if v1.get("version") == "v2":
        print("[skip] 이미 v2 로 재봉인된 스냅샷입니다.")
        return 0

    man = C.manifest()
    item = C.seal_item(date, man) or {}
    v1_ots = C.ROOT / item["ots"] if item.get("ots") else None
    v1_file_sha = C.sha256_file(snap_path)

    baseline = C.read_json(C.ROOT / "data" / f"baseline_holdings_{date}.json")
    prices, fx_row, _ = C.load_prices(date)
    lots = C.read_jsonl(C.LEDGER / "holdings_inception.jsonl")
    val1 = v1_valuations(baseline)
    val2 = v2_valuations(prices, lots, fx_row["rate"])

    per_ticker = []
    for lot_id, a in val1.items():
        b = val2[lot_id]
        per_ticker.append({
            "lot_id": lot_id, "ticker": a["ticker"], "name": a["name"], "qty": a["qty"],
            "v1_close": a["close"], "v2_close": b["close"],
            "v1_value_krw": a["value_krw"], "v2_value_krw": b["value_krw"],
            "delta_krw": b["value_krw"] - a["value_krw"],
            "delta_pct": (b["value_krw"] / a["value_krw"] - 1) * 100 if a["value_krw"] else 0.0,
            "v2_source": b.get("source"), "v2_crosscheck": b.get("crosscheck"),
            "v2_sources": b.get("sources"),
        })
    eq1, eq2 = sum(v["value_krw"] for v in val1.values()), sum(v["value_krw"] for v in val2.values())
    nav1, nav2 = v1["nav"]["nav_krw"], v1["nav"]["nav_krw"] - v1["nav"]["equity_krw"] + eq2
    delta = nav2 - nav1

    record = {
        "as_of": date,
        "title": "기산 스냅샷 v1 → v2 재봉인 (가격 기준: 브로커 화면값 → KRX 정규장 확정 종가)",
        "recorded_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "decided_by": "이동훈 · 2026-11-30 기산 스냅샷 가격 기준 선택 카드에서 "
                      "'KRX 정규장 종가로 기산 스냅샷(v2) 재봉인 + 일별 KRX 통일(추천)' 선택",
        "reason": (
            "기산 스냅샷 v1 은 증권사 앱 MY자산 화면값으로 평가됐고, 국내 4종목 중 3종목이 공개 소스의 "
            "KRX 정규장 확정 종가와 달랐다. 화면값에는 대체거래소(NXT) 시간외 체결가가 섞여 있어 재현·검증이 "
            "되지 않는다. 일별 정산을 KRX 종가 단일 기준으로 통일하면 첫날 수익률에 화면값→KRX 사이의 인위적 "
            "점프가 섞이므로, 같은 시점의 평가를 KRX 확정 종가로 다시 봉인하고 이후 일별 정산도 같은 기준을 쓴다."
        ),
        "v1": {
            "snapshot_file": f"snapshots/superseded/{date}-v1.json",
            "snapshot_object_hash": v1["hash"],
            "snapshot_file_sha256": v1_file_sha,
            "ots": f"audit/ots/superseded/{date}-v1.ots",
            "bitcoin_block": item.get("bitcoin_block"),
            "submitted_at": item.get("submitted_at"),
            "price_basis": v1["valuation"].get("basis"),
            "price_date": v1["valuation"].get("price_date"),
            "equity_krw": v1["nav"]["equity_krw"], "nav_krw": nav1,
            "valuations": val1,
        },
        "v2": {
            "snapshot_file": f"snapshots/{date}.json",
            "price_basis": "KRX 정규장 확정 종가 (국내 4종목) · 정규장 종가 (해외) · 브로커 기준환율 (환율)",
            "price_date": sorted({r.get("price_date") for r in C.read_jsonl(C.prices_path(date)) if r.get("price_date")})[-1],
            "equity_krw": eq2, "nav_krw": nav2,
            "valuations": val2,
            "snapshot_fields": {
                "version": "v2",
                "basis": "KRX 정규장 확정 종가 (국내 4종목) · 정규장 종가 (해외) · 브로커 기준환율 (환율)",
                "market_note": "2026-11-29은 일요일 휴장 — 직전 거래일(11-27) KRX 정규장 확정 종가로 평가.",
                "supersedes": f"snapshots/superseded/{date}-v1.json",
                "supersedes_hash": v1["hash"],
                "reason": "KRX 정규장 확정 종가로 평가 기준을 통일 (NXT 시간외 혼입 해소). 자세한 항목별 차이는 data/snapshot_revisions/2026-11-29.json.",
            },
        },
        "delta": {"equity_krw": eq2 - eq1, "nav_krw": delta,
                  "nav_pct": delta / nav1 * 100, "nav_index_effect": delta / nav1 * C.NAV_INDEX_BASE},
        "per_ticker": per_ticker,
        "unchanged": ["수량", "매입금액(투입원금)", "예수금", "해외 종목 평가액(정규장 종가 일치)", "환율"],
        "notes": [
            "환율은 기산 화면의 기준환율 1,342.70원을 그대로 쓴다(계좌 화면 숫자와 1원까지 대사). 11-30부터 서울외환시장 매매기준율로 통일한다.",
            "11-27 시장환율 1,343.53원으로 환산하면 해외 평가액이 +982원 달라진다(민감도). 기산 확정치에는 반영하지 않는다.",
            "v1 스냅샷과 그 .ots(블록 #%s)는 삭제하지 않고 보존한다. v2의 prev_hash 는 v1의 객체 해시다." % item.get("bitcoin_block"),
        ],
    }

    if args.dry_run:
        print(json.dumps({k: record[k] for k in ("as_of", "title", "delta")}, ensure_ascii=False, indent=2))
        print("\n항목별 차이")
        for r in per_ticker:
            print(f"  {r['name']:<8} {r['qty']:>4}주  {r['v1_close']:>12,.2f} → {r['v2_close']:>12,.2f}  "
                  f"{r['delta_krw']:>+9,}원  ({r['delta_pct']:+.2f}%)")
        print(f"  합계 NAV {nav1:,} → {nav2:,} ({delta:+,}원)")
        return 0

    # 1) v1 보존
    sup_snap = C.SNAPSHOTS / "superseded" / f"{date}-v1.json"
    sup_snap.parent.mkdir(parents=True, exist_ok=True)
    sup_ots_dir = C.AUDIT / "ots" / "superseded"
    sup_ots_dir.mkdir(parents=True, exist_ok=True)
    if not sup_snap.exists():
        shutil.copy2(snap_path, sup_snap)
    sup_ots = sup_ots_dir / f"{date}-v1.ots"
    if v1_ots and v1_ots.exists() and not sup_ots.exists():
        shutil.copy2(v1_ots, sup_ots)

    # 2) 정정 기록
    rev_path = C.ROOT / "data" / "snapshot_revisions" / f"{date}.json"
    C.write_json(rev_path, record)

    # 3) manifest — v1 항목을 superseded 로 옮기고 사유·차이를 기록
    superseded = [s for s in man.get("superseded", [])
                  if not (s.get("files") and any(str(date) in f and "snapshot" in f for f in s.get("files", [])))]
    if item:
        superseded.append({
            "name": f"snapshot {date} v1",
            "digest": item.get("digest"),
            "snapshot_object_hash": v1["hash"],
            "bitcoin_block": item.get("bitcoin_block"),
            "submitted_at": item.get("submitted_at"),
            "attestations": item.get("attestations", []),
            "files": [f"snapshots/superseded/{date}-v1.json", f"audit/ots/superseded/{date}-v1.ots"],
            "superseded_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "reason": record["reason"],
            "numbers_changed": True,
            "change": {"equity_krw": record["delta"]["equity_krw"], "nav_krw": record["delta"]["nav_krw"],
                       "nav_pct": record["delta"]["nav_pct"]},
            "record": f"data/snapshot_revisions/{date}.json",
        })
    man["superseded"] = superseded
    man["items"] = [i for i in man.get("items", []) if i.get("name") != "snapshot"]
    man["revision"] = {"snapshot": "v2", "as_of": date, "superseded_items": len(superseded),
                       "record": f"data/snapshot_revisions/{date}.json",
                       "note": "v1 봉인은 지우지 않고 superseded 에 보존. v2 는 prev_hash 로 v1 객체 해시를 잇는다."}
    # 다음 seal.py 실행에서 v1 .ots 를 최신 증명으로 착각하지 않도록 기존 경로를 비운다
    stale_ots = C.AUDIT / "ots" / f"{date}.json.ots"
    if stale_ots.exists():
        stale_ots.unlink()
    C.write_json(C.AUDIT / "ots" / "manifest.json", man)

    # v2 가 같은 경로에 새로 쓰이도록 v1 파일은 보존본만 남기고 옮긴다(보존본이 없으면 멈춘다).
    if sup_snap.exists() and snap_path.read_bytes() == sup_snap.read_bytes():
        snap_path.unlink()

    print(f"[keep] v1 → {sup_snap.relative_to(C.ROOT)} · {sup_ots.relative_to(C.ROOT)}")
    print(f"[record] {rev_path.relative_to(C.ROOT)}")
    print(f"[manifest] superseded {len(superseded)}건 · revision v2")
    print(f"[delta] NAV {nav1:,} → {nav2:,} ({delta:+,}원, {record['delta']['nav_pct']:+.4f}%)")
    print("다음: python3 build/compute.py --as-of %s --seal --revision v2" % date)
    return 0


if __name__ == "__main__":
    sys.exit(main())

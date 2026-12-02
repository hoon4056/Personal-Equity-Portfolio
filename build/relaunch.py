#!/usr/bin/env python3
"""공식 기산일 리셋(relaunch): 2026-11-29 파일럿 → 2026-12-02 공식 1일.

운용자 지시(2026-12-02): "싹 반영해서 그냥 오늘부터 1일 하면 안되나" — 11/29~12/02 사흘치 파일럿을
출범 전 기록으로 넘기고, 12-02 종가를 새 기산(NAV 1,000.00)으로 다시 잡는다.

하는 일
  1. 파일럿 산출물(스냅샷 4일 · OTS 증명 · 그때의 원장 사본)을 `snapshots/pilot-20261129/` 에 **그대로 보존**한다.
     비트코인 블록으로 확정된 증명은 옮겨도 효력이 그대로다(증명은 파일 내용의 다이제스트다).
  2. 새 원장을 쓴다: 12-02 잔고 6개 lot 을 기산 보유로, 기산 이후 체결·현금흐름 0건.
     숫자는 `meta/preinception.json`(사용자가 준 12-02 자료)에서만 가져온다 — 손으로 적지 않는다.
  3. 가격·벤치마크 파일을 12-02 하루만 남기고 나머지는 보존 폴더로 옮긴다(기산 이전 시세는 성과 계산에 쓰지 않는다).
  4. 봉인 manifest 를 새로 쓴다: 파일럿 항목은 `archived` 로, 새 12-02 스냅샷이 새 사슬의 머리다.
  5. `data/relaunch_2026-12-02.json` 에 결정 기록(이전 기산·파일럿 해시 체인·보존 파일 해시·사유)을 남긴다.
     새 스냅샷의 `epoch` 블록이 이 기록을 가리키고, `verify.py` 가 사슬 연결을 확인한다.

사용
  python3 build/relaunch.py --dry-run    # 무엇을 옮기고 쓰는지 출력만
  python3 build/relaunch.py              # 실행 (이미 실행됐으면 중단)
  (이후) python3 build/compute.py --as-of 2026-12-02 --seal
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

PILOT_DIR = C.SNAPSHOTS / "pilot-20261129"
RECORD = C.ROOT / "data" / f"relaunch_{C.INCEPTION_DATE}.json"
PILOT_DATES = ("2026-11-29", "2026-11-30", "2026-12-01", "2026-12-02")

# 이름 → 원장 식별자. 숫자는 preinception.json 에서 오고, 이 표는 이름만 옮긴다.
SEC = {
    "SK하이닉스": {"ticker": "000660", "market": "KOSPI", "bucket": "memory_semis", "currency": "KRW"},
    "삼성전자": {"ticker": "005930", "market": "KOSPI", "bucket": "memory_semis", "currency": "KRW"},
    "동운아나텍": {"ticker": "094170", "market": "KOSDAQ", "bucket": "semi_equipment_parts", "currency": "KRW"},
    "서진시스템": {"ticker": "178320", "market": "KOSDAQ", "bucket": "semi_equipment_parts", "currency": "KRW"},
    "알파벳 A": {"ticker": "GOOGL", "market": "NASDAQ", "bucket": "us_platform", "currency": "USD"},
}
ACCOUNT = {"종합": "ACCT_MAIN", "ISA": "ACCT_ISA"}

# 알파벳 A 8주 원가의 외화 부분 — 기산 잔고 화면에는 원화매입금액만 있다.
# 두 체결의 달러 원가를 증빙에서 그대로 더한다(소급 계산 없음).
GOOGL_USD_LEGS = [
    {"qty": 5, "avg_usd": 287.296, "usd": 1436.48, "evidence_ref": "A-6",
     "desc": "기산 전 5주 — 종합 해외주식 평가 캡처(2026-11-29)"},
    {"qty": 3, "avg_usd": 279.14, "usd": 837.42, "evidence_ref": "B-1",
     "desc": "2026-11-30 프리마켓 3주 — 해외주식매매일지 상세"},
]


def load_pilot() -> dict:
    out = {"dates": [], "snapshots": [], "chain_ok": False}
    snaps = []
    for d in PILOT_DATES:
        p = C.snapshot_path(d)
        if not p.exists():
            raise SystemExit(f"[fail] 파일럿 스냅샷이 없습니다: {p.relative_to(C.ROOT)}")
        s = C.read_json(p)
        snaps.append({"as_of": d, "version": s.get("version", "v1"), "object_hash": s["hash"],
                      "file_sha256": C.sha256_file(p), "nav_krw": s["nav"]["nav_krw"],
                      "nav_index": s["nav"]["nav_index"],
                      "file": f"snapshots/pilot-20261129/snapshots/{d}.json"})
    for prev, cur in zip(snaps, snaps[1:]):
        if cur["object_hash"] and C.read_json(C.snapshot_path(cur["as_of"])).get("prev_hash") != prev["object_hash"]:
            raise SystemExit(f"[fail] 파일럿 해시 체인이 끊겼습니다: {cur['as_of']}")
    out["snapshots"] = snaps
    out["dates"] = [s["as_of"] for s in snaps]
    out["chain_ok"] = True
    return out


def archive(pilot: dict, dry: bool) -> list[dict]:
    """파일럿 스냅샷·증명·원장 사본을 보존 폴더로 옮기고 해시를 남긴다."""
    moved: list[dict] = []
    plan: list[tuple[Path, Path]] = []
    for d in PILOT_DATES:
        plan.append((C.snapshot_path(d), PILOT_DIR / "snapshots" / f"{d}.json"))
        ots = C.AUDIT / "ots" / f"{d}.json.ots"
        if ots.exists():
            plan.append((ots, PILOT_DIR / "ots" / f"{d}.json.ots"))
    for rel in ("holdings_inception.jsonl", "transactions.jsonl", "cash_flows.jsonl"):
        plan.append((C.LEDGER / rel, PILOT_DIR / "ledger" / rel))
    for sub in ("prices", "benchmarks"):
        for p in sorted((C.LEDGER / sub).glob("*.jsonl")):
            plan.append((p, PILOT_DIR / "ledger" / sub / p.name))
    man = C.AUDIT / "ots" / "manifest.json"
    if man.exists():
        plan.append((man, PILOT_DIR / "manifest.json"))

    for src, dst in plan:
        if not src.exists():
            continue
        digest = C.sha256_file(src)
        moved.append({"from": str(src.relative_to(C.ROOT)), "to": str(dst.relative_to(C.ROOT)),
                      "sha256": digest, "bytes": src.stat().st_size})
        if dry:
            continue
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dst)
        if str(src.relative_to(C.ROOT)) != "audit/ots/manifest.json":
            src.unlink()  # 스냅샷·증명·원장 파일은 보존 폴더로 이동(복사본은 남기지 않는다)
    return moved


def write_ledger(pre: dict, dry: bool) -> list[dict]:
    holdings = pre["balance_screen"]["holdings"]
    lots = []
    for i, h in enumerate(holdings, 1):
        meta = SEC[h["name"]]
        lot = {
            "lot_id": f"L{i}",
            "account": ACCOUNT[h["account"]],
            "ticker": meta["ticker"],
            "name": h["name"],
            "market": meta["market"],
            "currency": meta["currency"],
            "bucket": meta["bucket"],
            "qty": h["qty"],
            "avg_price_local": round(h["cost_krw"] / h["qty"], 6) if meta["currency"] == "KRW" else None,
            "cost_krw": h["cost_krw"],
            "cost_basis": "broker_balance_20261202",
            "opened_before_inception": True,
            "evidence_ref": "증빙 C-1",
            "note": "2026-12-02 기산 보유분 — 같은 날 사용자가 전달한 잔고 화면 값(수량·매입금액). 체결 일시는 원장에 없다(소급하지 않음).",
        }
        if meta["currency"] == "USD":
            usd = round(sum(x["usd"] for x in GOOGL_USD_LEGS), 2)
            lot.update({
                "avg_price_local": round(usd / h["qty"], 4),
                "cost_usd": usd,
                "fx_buy": round(h["cost_krw"] / usd, 2),
                "cost_krw_actual": h["cost_krw"],
                "cost_basis": "broker_balance_20261202_usd_legs",
                "note": ("2026-12-02 기산 보유분 8주. 원화매입금액은 잔고 화면 값(3,012,235원)이고, 달러 원가는 "
                         "기산 전 5주(A-6)와 11-30 3주(B-1)의 체결 단가를 더해 2,273.90달러로 둔다. "
                         "fx_buy 는 원화매입금액÷달러원가로 역산한 표시 환율(1,324.70원) — 개별 매입환율은 "
                         "기산 잔고 화면에 없다. 환율효과는 기산 이후 변동분만 계산한다."),
            })
        lots.append(lot)

    if not dry:
        (C.LEDGER / "holdings_inception.jsonl").write_text(
            "".join(json.dumps(l, ensure_ascii=False) + "\n" for l in lots), encoding="utf-8")
        (C.LEDGER / "transactions.jsonl").write_text("", encoding="utf-8")
        (C.LEDGER / "cash_flows.jsonl").write_text("", encoding="utf-8")
        # 기산 이후 시세만 남긴다(기산 이전 시세는 파일럿 폴더에 보존).
        for sub in ("prices", "benchmarks"):
            for p in sorted((C.LEDGER / sub).glob("*.jsonl")):
                if p.stem != C.INCEPTION_DATE:
                    p.unlink()
    return lots


def write_accounts(pre: dict, dry: bool) -> dict:
    b = pre["balance_screen"]
    path = C.META / "accounts.json"
    doc = C.read_json(path)
    cash = {"ACCT_MAIN": b["cash_main_krw"], "ACCT_CMA": 0,
            "ACCT_ISA": b["cash_isa_krw"], "ACCT_GOLD": 0}
    for a in doc["accounts"]:
        a["cash_krw"] = cash[a["id"]]
        if a["id"] == "ACCT_CMA":
            a["note"] = "2026-11-30 예수금 전액을 종합 계좌로 옮겨 0원 (CMA *-1)"
            a.pop("interest_krw", None)
    doc["as_of"] = C.INCEPTION_DATE
    doc["captured_at"] = "2026-12-02T18:51:00+09:00"
    doc["_doc"] = ("계좌 정의. 계좌번호는 전체를 저장하지 않는다 — 화면 표기용 '*-N' 라벨만 쓴다. "
                   "현금은 2026-12-02 사용자 전달 자산 현황(종합 124,370 + ISA 96,413 = 220,783)에서 확인했다(증빙 C-1).")
    doc["captured_note"] = "2026-12-02 18:51 KST 사용자 전달 자료 시점. 이 시점의 숫자를 기산값으로 쓴다."
    if not dry:
        C.write_json(path, doc)
    return doc


def write_manifest(pilot: dict, dry: bool) -> dict:
    man_path = C.AUDIT / "ots" / "manifest.json"
    man = C.read_json(man_path)
    by_date = {s["as_of"]: s for s in pilot["snapshots"]}
    snap_items = [i for i in man.get("items", []) if str(i.get("name", "")).startswith("snapshot")]
    ips_items = [i for i in man.get("items", []) if not str(i.get("name", "")).startswith("snapshot")]
    archived = list(man.get("archived", []))
    for item in snap_items:
        d = Path(item["file"]).stem
        ots = Path("snapshots/pilot-20261129/ots") / f"{d}.json.ots"
        archived.append({
            "name": item.get("name"), "file": f"snapshots/pilot-20261129/snapshots/{d}.json",
            "ots": str(ots) if (C.ROOT / ots).exists() else None,
            "digest": item.get("digest"), "bitcoin_block": item.get("bitcoin_block"),
            "status": item.get("status"), "submitted_at": item.get("submitted_at"),
            "attestations": item.get("attestations", []),
            "snapshot_object_hash": (by_date.get(d) or {}).get("object_hash"),
            "reason": "2026-12-02 공식 기산 리셋 — 11-29~12-02 파일럿 기록. 봉인 증명은 그대로 유효하다.",
        })
    fresh = {
        "as_of": C.INCEPTION_DATE,
        "network": man.get("network"),
        "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "relaunch": {
            "date": C.INCEPTION_DATE,
            "prior_inception": "2026-11-29",
            "prior_last_object_hash": pilot["snapshots"][-1]["object_hash"],
            "archive": "snapshots/pilot-20261129/",
            "reason": ("운용자 지시로 공식 기산일을 2026-12-02 로 새로 잡았다. 11-29~12-02 파일럿 사흘 기록은 "
                       "지우지 않고 보존 폴더로 옮겼고, 출범 전 계좌 통산 손익은 별도 공시한다."),
        },
        "ledger_change_note": ("2026-12-02 공식 기산 — 파일럿 원장(11-30 알파벳 A 3주 매수·CMA 내부 이체·12-02 정산 차액)은 "
                              "snapshots/pilot-20261129/ledger/ 에 보존하고, 12-02 잔고 6개 lot 을 기산 보유로 새 원장을 썼다. "
                              "기산 이후 체결 0건 · 외부 현금흐름 0건."),
        "items": ips_items,
        "archived": archived,
        "superseded": man.get("superseded", []),
    }
    if not dry:
        C.write_json(man_path, fresh)
    return fresh


def write_archive_readme(pilot: dict, moved: list[dict], lots: list[dict], dry: bool) -> None:
    rows = "\n".join(
        f"| {s['as_of']} | {s['version']} | {int(round(s['nav_krw'])):,} | {s['nav_index']:,.2f} | `{s['object_hash'][:16]}…` |"
        for s in pilot["snapshots"])
    files = "\n".join(f"- `{m['from']}` → `{m['to']}` · `{m['sha256'][:16]}…`" for m in moved)
    lot_rows = "\n".join(
        f"| {l['lot_id']} | {l['account']} | {l['name']} | {l['qty']} | {l['cost_krw']:,} |" for l in lots)
    text = f"""# 파일럿 기록 보존 (2026-11-29 ~ 2026-12-02)

2026-12-02 운용자 지시로 **공식 기산일을 2026-12-02 로 다시 잡았다**. 이 폴더는 그 전 사흘 동안의
파일럿 기록을 지우지 않고 그대로 옮겨 둔 것이다. 지우지 않는 이유는 하나다 — 기록을 다시 쓰는 일이
있더라도 무엇이 있었는지는 남아야 한다.

## 왜 다시 잡았나

11-29 기산은 일요일 휴장이라 직전 거래일(11-27) 종가로 평가했고, 이틀 뒤 11-30 프리마켓 알파벳 A 3주
매수가 뒤늦게 신고되면서 그 체결이 IPS-5(매수 전 thesis)·IPS-8(24시간 내 기록) 점검에 `확인 필요`로
남았다. 출범 전 계좌 통산 손익(-509,993원)까지 공시하기로 한 시점에서, 기산을 12-02 종가로 옮기면
기산 이후 체결 0건·경고 0건의 상태로 시작할 수 있다.

## 파일럿 스냅샷 (해시 체인)

| 기준일 | 버전 | NAV | NAV 지수 | 객체 해시 |
|---|---|---|---|---|
{rows}

2026-11-29·11-30·12-01 스냅샷은 비트코인 블록 #978,433 으로 확정됐고, 12-02 파일럿은 캘린더 접수 상태였다.
증명(.ots)은 파일 내용의 다이제스트를 봉인하므로, 파일을 이 폴더로 옮겨도 효력이 그대로다.

## 옮긴 파일 (sha256)

{files}

파일럿 스냅샷의 `ledger_hashes` 는 당시 원장 파일 전체의 해시다. 그때의 원장 사본이
`ledger/` 아래에 있으므로, 파일럿 스냅샷을 검증하려면 이 폴더의 원장 사본을 쓰면 된다.

## 새 기산 보유 (2026-12-02 종가, NAV 지수 1,000.00)

| lot | 계좌 | 종목 | 수량 | 매입금액 |
|---|---|---|---|---|
{lot_rows}

매입금액은 사용자가 2026-12-02 에 전달한 잔고 화면 값(증빙 C-1)이고, 평가는 12-02 KRX 정규장 확정
종가(해외는 12-01 미국 정규장 종가)다. 화면 평가액(21,251,946원)과 KRX 종가 평가액(21,551,188원)은
299,242원 차이가 나며, 사이트는 KRX 종가를 쓴다(파일럿 11-29 과 같은 규칙).
"""
    if dry:
        print(text)
        return
    PILOT_DIR.mkdir(parents=True, exist_ok=True)
    (PILOT_DIR / "README.md").write_text(text, encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    dry = a.dry_run

    if RECORD.exists() and not dry:
        raise SystemExit(f"[skip] 이미 리셋 기록이 있습니다: {RECORD.relative_to(C.ROOT)}")
    pre = C.read_json(C.META / "preinception.json")

    pilot = load_pilot()
    print(f"[pilot] 스냅샷 {len(pilot['snapshots'])}건 · 마지막 객체 해시 {pilot['snapshots'][-1]['object_hash'][:16]}…")
    moved = archive(pilot, dry)
    print(f"[archive] {len(moved)}개 파일 → snapshots/pilot-20261129/")
    lots = write_ledger(pre, dry)
    print(f"[ledger] 기산 보유 {len(lots)} lot · 체결 0건 · 현금흐름 0건")
    accounts = write_accounts(pre, dry)
    print("[accounts] 현금 " + " · ".join(f"{x['label']} {x['cash_krw']:,}" for x in accounts["accounts"]))
    man = write_manifest(pilot, dry)
    print(f"[manifest] items {len(man['items'])} · archived {len(man['archived'])}")
    write_archive_readme(pilot, moved, lots, dry)

    record = {
        "_doc": "공식 기산일 리셋 결정 기록. 새 12-02 스냅샷의 epoch 블록이 이 파일을 가리킨다.",
        "relaunch_date": C.INCEPTION_DATE,
        "prior_inception": "2026-11-29",
        "reason": ("운용자 지시(2026-12-02): 11/29~12/02 파일럿을 출범 전 기록으로 넘기고 오늘(12-02) 종가를 "
                   "새 기산(NAV 1,000.00)으로 삼는다. 기산 이후 체결 0건 상태로 시작해 IPS-5·IPS-8 확인 필요 "
                   "경고를 남기지 않는다."),
        "pilot": {
            "archive": "snapshots/pilot-20261129/",
            "dates": pilot["dates"],
            "snapshots": pilot["snapshots"],
            "last_object_hash": pilot["snapshots"][-1]["object_hash"],
            "last_file_sha256": pilot["snapshots"][-1]["file_sha256"],
            "bitcoin_blocks": {"2026-11-29": 978433, "2026-11-30": 978433, "2026-12-01": 978433},
        },
        "archived_files": moved,
        "inception_holdings": lots,
        "accounts": [{k: x[k] for k in ("id", "label", "display_no", "cash_krw")} for x in accounts["accounts"]],
        "inception_nav": {
            "equity_krw": sum(l["cost_krw"] for l in lots),
            "cash_krw": sum(x["cash_krw"] for x in accounts["accounts"]),
        },
        "screen_vs_krx": {
            "screen_holdings_value_krw": pre["balance_screen"]["holdings_value_krw"],
            "note": "화면 평가액(18:51 캡처)과 KRX 정규장 확정 종가 평가액의 차이는 사이트가 종가를 쓰기 때문에 생긴다.",
        },
        "googl_usd_legs": GOOGL_USD_LEGS,
        "disclosure": ("출범 전 손익은 기산 NAV에 반영하지 않는다. 기산 이후 성과(TWR)는 2026-12-02 = 1,000.00 에서 시작한다."),
    }
    if not dry:
        C.write_json(RECORD, record)
        print(f"[record] {RECORD.relative_to(C.ROOT)}")
    else:
        print("[dry-run] 파일을 쓰지 않았습니다.")
    return 0


if __name__ == "__main__":
    sys.exit(main())

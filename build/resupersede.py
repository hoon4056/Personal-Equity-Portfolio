#!/usr/bin/env python3
"""스냅샷 재봉인(resupersede) — 이미 봉인된 날짜의 스냅샷을 새 원장·새 계산으로 다시 봉인한다.

원칙 (reseal.py 의 기산 정정과 같은 규칙)
  * **덮어쓰지 않는다.** 지금 봉인된 스냅샷 파일과 `.ots` 증명을 `snapshots/superseded/`·
    `audit/ots/superseded/` 로 옮겨 보존하고, 파일 해시·객체 해시·비트코인 블록을
    `data/snapshot_revisions/{날짜}.json` 과 manifest 의 `superseded` 에 남긴다.
  * **해시 체인은 그대로 잇는다.** 새 스냅샷의 prev_hash 는 직전 날짜 스냅샷의 객체 해시이며,
    같은 날짜의 이전 버전 해시도 `versions` 이력에 남긴다(기산일은 prev_hash 가 이전 버전 해시).
  * 숫자가 바뀌면 `change` 에 차이를 적는다. 숫자가 그대로면 `numbers_changed: false`.

순서
  1) python3 build/resupersede.py --date 2026-11-30 --reason "..."
  2) python3 build/compute.py --as-of 2026-11-30 --seal --revision v2
  3) python3 build/resupersede.py --date 2026-11-30 --finalize

사용
  python3 build/resupersede.py --date 2026-11-30 --reason "..." [--dry-run]
  python3 build/resupersede.py --date 2026-11-30 --finalize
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


def bump(version: str) -> str:
    """v1 → v2, v2 → v3, v2a → v3 (접미사는 버린다)."""
    digits = "".join(ch for ch in version.lstrip("v") if ch.isdigit())
    return f"v{int(digits or 1) + 1}"


def rec_path(date: str) -> Path:
    return C.ROOT / "data" / "snapshot_revisions" / f"{date}.json"


def trade_count(snap: dict | None) -> int | None:
    return (snap or {}).get("settlement", {}).get("trade_count")


def load_rec(date: str) -> dict:
    p = rec_path(date)
    return C.read_json(p) if p.exists() else {}


def versions_of(rec: dict, date: str) -> list[dict]:
    """기록에 남은 버전 이력. 없으면 보존본에서 만든다(기산 v1·v2)."""
    if rec.get("versions"):
        return rec["versions"]
    out: list[dict] = []
    if date == C.INCEPTION_DATE and rec.get("v1") and rec.get("v2"):
        out.append({"version": "v1", "snapshot_file": rec["v1"]["snapshot_file"],
                    "snapshot_object_hash": rec["v1"]["snapshot_object_hash"],
                    "snapshot_file_sha256": rec["v1"]["snapshot_file_sha256"],
                    "ots": rec["v1"]["ots"], "bitcoin_block": rec["v1"].get("bitcoin_block"),
                    "submitted_at": rec["v1"].get("submitted_at"),
                    "nav_krw": rec["v1"]["nav_krw"], "equity_krw": rec["v1"]["equity_krw"],
                    "numbers_changed": True,
                    "reason": "v1 은 증권사 앱 화면값(NXT 시간외 혼입)으로 평가 — KRX 정규장 확정 종가로 정정."})
        v2_file = C.ROOT / rec["v2"].get("snapshot_file", "")
        if v2_file.exists() and v2_file.parent == C.SNAPSHOTS / "superseded":
            out.append({"version": "v2", "snapshot_file": rec["v2"]["snapshot_file"],
                        "snapshot_object_hash": None, "snapshot_file_sha256": C.sha256_file(v2_file),
                        "ots": rec["v2"].get("ots"), "bitcoin_block": rec["v2"].get("bitcoin_block"),
                        "nav_krw": rec["v2"]["nav_krw"], "equity_krw": rec["v2"]["equity_krw"],
                        "numbers_changed": True, "reason": "KRX 정규장 확정 종가로 재평가."})
    return out


def archive(date: str, reason: str, dry: bool) -> int:
    snap_path = C.snapshot_path(date)
    if not snap_path.exists():
        print(f"[fail] 스냅샷이 없습니다: {snap_path.relative_to(C.ROOT)}", file=sys.stderr)
        return 2
    cur = C.read_json(snap_path)
    old_version = cur.get("version", "v1")
    new_version = bump(old_version)
    man = C.manifest()
    item = C.seal_item(date, man) or {}
    ots_path = C.ROOT / item["ots"] if item.get("ots") else C.AUDIT / "ots" / f"{date}.json.ots"
    sup_snap = C.SNAPSHOTS / "superseded" / f"{date}-{old_version}.json"
    sup_ots = C.AUDIT / "ots" / "superseded" / f"{date}-{old_version}.ots"
    rec = load_rec(date)
    versions = [v for v in versions_of(rec, date) if v["version"] != old_version]

    entry = {
        "version": old_version,
        "snapshot_file": str(sup_snap.relative_to(C.ROOT)),
        "snapshot_object_hash": cur["hash"],
        "snapshot_file_sha256": C.sha256_file(snap_path),
        "ots": str(sup_ots.relative_to(C.ROOT)),
        "bitcoin_block": item.get("bitcoin_block"),
        "submitted_at": item.get("submitted_at"),
        "nav_krw": cur["nav"]["nav_krw"],
        "equity_krw": cur["nav"]["equity_krw"],
        "cash_krw": cur["nav"]["cash_krw"],
        "numbers_changed": None,  # finalize 에서 새 스냅샷과 비교해 채운다
        "reason": reason,
    }
    print(f"[archive] {date} {old_version} → {sup_snap.relative_to(C.ROOT)} ({cur['hash'][:12]}…)")
    if dry:
        return 0

    sup_snap.parent.mkdir(parents=True, exist_ok=True)
    sup_ots.parent.mkdir(parents=True, exist_ok=True)
    if not sup_snap.exists():
        shutil.copy2(snap_path, sup_snap)
    if ots_path.exists() and not sup_ots.exists():
        shutil.copy2(ots_path, sup_ots)

    # manifest: 현재 항목을 빼고 superseded 로 옮긴다(사유·해시 보존).
    man["items"] = [i for i in man.get("items", [])
                    if not (i.get("name") == f"snapshot:{date}"
                            or (i.get("file") == f"snapshots/{date}.json"))]
    man["superseded"] = [s for s in man.get("superseded", [])
                         if s.get("snapshot_object_hash") != cur["hash"]]
    man["superseded"].append({
        "name": f"snapshot {date} {old_version}",
        "digest": entry["snapshot_file_sha256"],
        "snapshot_object_hash": cur["hash"],
        "bitcoin_block": entry["bitcoin_block"],
        "submitted_at": entry["submitted_at"],
        "attestations": item.get("attestations", []),
        "files": [entry["snapshot_file"], entry["ots"]],
        "superseded_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "reason": reason,
        "numbers_changed": None,
        "record": f"data/snapshot_revisions/{date}.json",
    })
    C.write_json(C.AUDIT / "ots" / "manifest.json", man)

    # 기록: 버전 이력 + 현재 필드(compute 가 --revision 으로 읽는다)
    rec["as_of"] = date
    rec.setdefault("title", f"{date} 스냅샷 재봉인")
    rec["recorded_at"] = datetime.now().astimezone().isoformat(timespec="seconds")
    rec["reason"] = reason
    rec["versions"] = versions + [entry]
    rec["current"] = {
        "version": new_version,
        "snapshot_file": f"snapshots/{date}.json",
        "supersedes": entry["snapshot_file"],
        "supersedes_hash": cur["hash"],
        "prev_hash": cur["hash"],
        "reason": reason,
        "numbers_changed": None,
        "snapshot_fields": {
            "version": new_version,
            "resupersede": True,
            "supersedes": entry["snapshot_file"],
            "supersedes_hash": cur["hash"],
            "reason": reason,
        },
    }
    if date == C.INCEPTION_DATE:
        # 기산 스냅샷: prev_hash 는 같은 시점의 이전 버전을 잇는다(지수는 1,000 그대로).
        rec["current"]["snapshot_fields"].pop("resupersede")
        rec["current"]["snapshot_fields"]["market_note"] = (
            f"2026-11-29 휴장 — 직전 거래일(11-27) KRX 정규장 확정 종가로 평가. {reason}")
        rec["current"]["snapshot_fields"]["basis"] = (
            "KRX 정규장 확정 종가 (국내 4종목) · 정규장 종가 (해외) · 브로커 기준환율 (환율)")
        if rec.get("v2"):
            rec["v2"]["snapshot_file"] = entry["snapshot_file"]
            rec["v2"]["snapshot_file_sha256"] = entry["snapshot_file_sha256"]
            rec["v2"]["ots"] = entry["ots"]
            rec["v2"]["bitcoin_block"] = entry["bitcoin_block"]
            rec["v2"]["submitted_at"] = entry["submitted_at"]
    C.write_json(rec_path(date), rec)

    # 다음 seal.py 가 옛 증명을 새 증명으로 착각하지 않게 현재 경로를 비운다.
    if ots_path.exists():
        ots_path.unlink()
    snap_path.unlink()  # 보존본이 있으므로 원본 자리만 비운다
    print(f"[record] {rec_path(date).relative_to(C.ROOT)} · 새 버전 {new_version}")
    print(f"다음: python3 build/compute.py --as-of {date} --seal --revision {new_version}")
    return 0


def finalize(date: str, note: str = "") -> int:
    rec = load_rec(date)
    if not rec.get("current") or not rec.get("versions"):
        print("[fail] reinstate 기록이 없습니다 — archive 단계를 먼저 실행하세요.", file=sys.stderr)
        return 2
    snap_path = C.snapshot_path(date)
    if not snap_path.exists():
        print(f"[fail] 새 스냅샷이 없습니다: {snap_path.relative_to(C.ROOT)}", file=sys.stderr)
        return 2
    cur = C.read_json(snap_path)
    man = C.manifest()
    item = C.seal_item(date, man) or {}
    # 직전 버전(현재 버전이 아닌 마지막 이력)과 비교한다 — 재실행해도 같은 결과가 나오게.
    cur_version = rec["current"]["version"]
    prev = next(v for v in reversed(rec["versions"]) if v["version"] != cur_version)
    prev_snap_path = C.ROOT / prev["snapshot_file"]
    prev_snap = C.read_json(prev_snap_path) if prev_snap_path.exists() else None
    delta = cur["nav"]["nav_krw"] - prev["nav_krw"]
    pct = (delta / prev["nav_krw"] * 100) if prev["nav_krw"] else 0.0
    change = {"nav_krw": delta, "nav_pct": pct,
              "equity_krw": cur["nav"]["equity_krw"] - prev["equity_krw"],
              "cash_krw": cur["nav"]["cash_krw"] - prev.get("cash_krw", 0)}
    # NAV 가 그대로여도 현금↔주식 구성·포지션·체결 수가 바뀌면 숫자는 바뀐 것이다.
    changed = bool(delta or change["equity_krw"] or change["cash_krw"])
    changed = changed or trade_count(cur) != trade_count(prev_snap)
    if prev_snap is not None:
        changed = changed or [(x["lot_id"], x["qty"], x["value_krw"]) for x in prev_snap["positions"]] != \
            [(x["lot_id"], x["qty"], x["value_krw"]) for x in cur["positions"]]

    cur_block = rec["current"]
    cur_block.update({
        "snapshot_object_hash": cur["hash"],
        "snapshot_file_sha256": C.sha256_file(snap_path),
        "nav_krw": cur["nav"]["nav_krw"],
        "equity_krw": cur["nav"]["equity_krw"],
        "cash_krw": cur["nav"]["cash_krw"],
        "numbers_changed": changed,
        "change": change,
        "ots": item.get("ots"),
        "digest": item.get("digest"),
        "bitcoin_block": item.get("bitcoin_block"),
        "submitted_at": item.get("submitted_at"),
    })
    rec["versions"] = [v for v in rec["versions"] if v["version"] != cur_version] + [{
        "version": cur_version,
        "snapshot_file": f"snapshots/{date}.json",
        "snapshot_object_hash": cur["hash"],
        "snapshot_file_sha256": C.sha256_file(snap_path),
        "ots": item.get("ots"),
        "bitcoin_block": item.get("bitcoin_block"),
        "submitted_at": item.get("submitted_at"),
        "nav_krw": cur["nav"]["nav_krw"],
        "equity_krw": cur["nav"]["equity_krw"],
        "cash_krw": cur["nav"]["cash_krw"],
        "numbers_changed": changed,
        "change": change,
        "reason": rec.get("reason"),
    }]

    # manifest superseded 항목의 숫자 변화·사유 보강
    for s in man.get("superseded", []):
        if s.get("snapshot_object_hash") == prev["snapshot_object_hash"]:
            s["numbers_changed"] = changed
            s["change"] = change
    man["revision"] = {"snapshot": cur_block["version"], "as_of": date,
                       "versions": [v["version"] for v in rec["versions"]],
                       "record": f"data/snapshot_revisions/{date}.json",
                       "note": "이전 버전 스냅샷·증명은 superseded 에 보존. prev_hash 로 이전 해시를 잇는다."}
    if note:
        # 원장 변경 사유는 그때그때 다르다 — 넘겨받은 문장만 적고, 없으면 기존 값을 그대로 둔다.
        man["ledger_change_note"] = note
    C.write_json(C.AUDIT / "ots" / "manifest.json", man)
    C.write_json(rec_path(date), rec)
    print(f"[finalize] {date} {cur_block['version']} · NAV {C.num(cur['nav']['nav_krw'])} "
          f"(이전 {C.num(prev['nav_krw'])}, {C.signed(delta)}원 / {C.pct(pct)}%)"
          f" · 숫자 변경 {'있음' if changed else '없음'}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--reason", default="")
    ap.add_argument("--finalize", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--note", default="", help="manifest 의 ledger_change_note 에 적을 원장 변경 사유")
    a = ap.parse_args()
    if a.finalize:
        return finalize(a.date, note=a.note)
    if not a.reason:
        print("[fail] --reason 이 필요합니다.", file=sys.stderr)
        return 2
    return archive(a.date, a.reason, a.dry_run)


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""봉인(seal): 일별 스냅샷과 IPS를 OpenTimestamps 캘린더에 제출하고 증명 파일을 남긴다.

봉인 대상
  * snapshots/{날짜}.json — 원장에서 계산된 그 날의 스냅샷(NAV·포지션·원장 해시·prev_hash)
  * meta/ips.json         — 규칙(사전 박제). 고칠 때마다 새 버전 파일로 봉인한다

규칙
  * 항목 이름은 `snapshot:{날짜}` / `ips-v{버전}` 이다. 날짜별로 하나씩 쌓이고, 지난 항목은 지우지 않는다.
  * 이미 같은 다이제스트로 봉인된 항목은 다시 제출하지 않는다 — 제출 시각은 증거이므로 덮어쓰지 않는다.
  * 정정으로 대체된 봉인은 manifest 의 `superseded` 에 남는다(파일은 audit/ots/superseded/). 여기서 건드리지 않는다.
  * 화면(HTML)은 봉인하지 않는다. 화면은 언제든 다시 그릴 수 있고, 증거는 원장뿐이다.

사용
  python3 build/seal.py                     # 아직 봉인 안 된 최신 스냅샷 + IPS 제출
  python3 build/seal.py --date 2026-11-30    # 그 날짜 스냅샷까지 제출
  python3 build/seal.py --upgrade           # pending → 비트코인 블록 attestation 승격 시도
"""
from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import common as C  # noqa: E402
import timestamp as T  # noqa: E402

MANIFEST = C.AUDIT / "ots" / "manifest.json"


def targets(date: str | None) -> list[tuple[str, Path, Path]]:
    """(이름, 원본, .ots 경로). date 는 봉인할 스냅샷 날짜(기본: 최신)."""
    out: list[tuple[str, Path, Path]] = []
    snap_date = date or C.latest_snapshot_date()
    if snap_date and C.snapshot_path(snap_date).exists():
        out.append((f"snapshot:{snap_date}", C.snapshot_path(snap_date),
                    C.AUDIT / "ots" / f"{snap_date}.json.ots"))
    ips = C.META / "ips.json"
    if ips.exists():
        version = C.read_json(ips).get("version", "0")
        out.append((f"ips-v{version}", ips, C.AUDIT / "ots" / f"ips-v{version}.json.ots"))
    return out


def load_manifest() -> dict:
    if MANIFEST.exists():
        return C.read_json(MANIFEST)
    return {"as_of": C.INCEPTION_DATE, "network": "OpenTimestamps (public calendars)",
            "items": [], "superseded": [],
            "ledger_change_note": "원장 변경 0건 — 기산 스냅샷이 첫 봉인이다."}


def summarize_attestations(atts: list[dict]) -> dict:
    bitcoin = [a for a in atts if a.get("kind") == "block" and a.get("chain") == "bitcoin"]
    pending = [a for a in atts if a.get("kind") == "pending"]
    return {
        "status": "bitcoin" if bitcoin else ("pending" if pending else "unknown"),
        "bitcoin_block": bitcoin[0]["block_height"] if bitcoin else None,
        "calendars": sorted({p["calendar"] for p in pending}),
        "attestations": atts,
    }


def stamp(date: str | None = None) -> int:
    man = load_manifest()
    existing = {i.get("name"): i for i in man.get("items", [])}
    items: list[dict] = []
    rc = 0
    for name, src, ots in targets(date):
        if not src.exists():
            print(f"[skip] {src} 없음")
            continue
        digest = C.sha256_file(src)
        # 같은 이름·같은 해시로 이미 봉인된 항목은 그대로 둔다(제출 시각을 덮어쓰지 않는다).
        if name in existing and existing[name].get("digest") == digest and existing[name].get("ots"):
            items.append(existing[name])
            print(f"[keep] {name}: 이미 봉인됨 ({existing[name].get('status')})")
            continue
        if name in existing and existing[name].get("ots") and (C.ROOT / existing[name]["ots"]).exists():
            # 파일이 바뀌었는데 같은 이름이 이미 있다 — 조용히 덮어쓰지 않고 옛 증명을 보존한다.
            old = existing[name]
            sup = C.AUDIT / "ots" / "superseded" / f"{Path(old['file']).stem}.{old['digest'][:12]}.ots"
            sup.parent.mkdir(parents=True, exist_ok=True)
            if not sup.exists():
                (C.ROOT / old["ots"]).replace(sup)
            man.setdefault("superseded", []).append({
                "name": old.get("name"), "digest": old.get("digest"),
                "bitcoin_block": old.get("bitcoin_block"), "submitted_at": old.get("submitted_at"),
                "attestations": old.get("attestations", []),
                "files": [old.get("file"), str(sup.relative_to(C.ROOT))],
                "superseded_at": datetime.now().astimezone().isoformat(timespec="seconds"),
                "reason": "같은 이름의 봉인 대상 파일이 바뀌어 이전 증명을 보존했다.",
                "numbers_changed": True,
            })
            print(f"[moved] {name}: 이전 증명 → {sup.relative_to(C.ROOT)}")
        try:
            info = T.stamp_file(src, ots)
        except Exception as exc:  # noqa: BLE001 — 네트워크 실패는 봉인 실패로 남긴다
            print(f"[fail] {name}: {type(exc).__name__}: {exc}")
            failed = {"name": name, "file": str(src.relative_to(C.ROOT)),
                      "ots": None, "digest": digest, "status": "failed",
                      "error": f"{type(exc).__name__}: {exc}",
                      "submitted_at": datetime.now().astimezone().isoformat(timespec="seconds")}
            items.append(failed)
            rc = 2
            continue
        s = summarize_attestations(info["attestations"])
        items.append({
            "name": name,
            "file": str(src.relative_to(C.ROOT)),
            "ots": str(ots.relative_to(C.ROOT)),
            "digest": digest,
            "status": s["status"],
            "bitcoin_block": s["bitcoin_block"],
            "calendars": s["calendars"],
            "attestations": s["attestations"],
            "submitted_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        })
        print(f"[stamp] {name}: {s['status']} · calendars {len(s['calendars'])} · {ots.relative_to(C.ROOT)}")

    # 지난 실행에서 있던 항목(지난 날짜 스냅샷·이전 IPS 버전)은 지우지 않고 뒤에 붙인다.
    for name, item in existing.items():
        if name not in {i.get("name") for i in items}:
            items.append(item)
    man["items"] = items

    snap_items = [i for i in items if str(i.get("name", "")).startswith("snapshot")]
    latest = max(snap_items, key=lambda i: i["file"]) if snap_items else {}
    dates = sorted(i["file"][len("snapshots/"):-len(".json")] for i in snap_items)
    man.update({
        "as_of": dates[-1] if dates else C.INCEPTION_DATE,
        "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "snapshot": latest.get("file"),
        "ots": latest.get("ots"),
        "status": latest.get("status", "failed"),
        "digest": latest.get("digest"),
        "bitcoin_block": latest.get("bitcoin_block"),
        "submitted_at": latest.get("submitted_at"),
        "calendars": latest.get("calendars", []),
        "attestations": latest.get("attestations", []),
        "snapshots": dates,
        "ledger_change_note": man.get("ledger_change_note",
                                      "원장 변경 0건 — 기산 스냅샷이 첫 봉인이다."),
    })
    C.write_json(MANIFEST, man)
    return rc


def upgrade() -> int:
    man = load_manifest()
    rc = 0
    for item in man.get("items", []):
        if not item.get("ots"):
            continue
        ots = C.ROOT / item["ots"]
        try:
            res = T.upgrade_file(ots)
        except Exception as exc:  # noqa: BLE001
            print(f"[upgrade] {item['name']}: {type(exc).__name__}: {exc}")
            rc = 2
            continue
        s = summarize_attestations(res["attestations"])
        item.update({"status": s["status"], "bitcoin_block": s["bitcoin_block"],
                     "attestations": s["attestations"]})
        print(f"[upgrade] {item['name']}: {s['status']} (+{res['upgraded_attestations']})")
    if man.get("items"):
        snap_items = [i for i in man["items"] if str(i.get("name", "")).startswith("snapshot")]
        snap = max(snap_items, key=lambda i: i["file"]) if snap_items else {}
        man.update({"status": snap.get("status"), "bitcoin_block": snap.get("bitcoin_block"),
                    "attestations": snap.get("attestations", []),
                    "updated_at": datetime.now().astimezone().isoformat(timespec="seconds")})
    C.write_json(MANIFEST, man)
    return rc


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=None, help="봉인할 스냅샷 날짜(기본: 최신)")
    ap.add_argument("--upgrade", action="store_true")
    args = ap.parse_args()
    return upgrade() if args.upgrade else stamp(args.date)


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""봉인(seal): 스냅샷과 IPS를 OpenTimestamps 캘린더에 제출하고 증명 파일을 남긴다.

봉인 대상
  * snapshots/{기산일}.json — 원장에서 계산된 일별 스냅샷(NAV·포지션·원장 해시)
  * meta/ips.json          — 규칙(사전 박제). 고칠 때마다 새 버전 파일로 봉인한다

IPS는 버전마다 따로 증명한다(`audit/ots/ips-v{version}.json.ots`). 이미 같은 다이제스트로
봉인된 항목은 다시 제출하지 않고 그대로 둔다 — 제출 시각은 증거이므로 덮어쓰지 않는다.
이전 버전의 JSON은 `meta/ips/ips-v{version}.json`으로 보관하고 manifest 항목도 지우지 않는다.
화면(HTML)은 봉인하지 않는다. 화면은 언제든 다시 그릴 수 있고, 증거는 원장뿐이다.

사용
  python3 build/seal.py            # 바뀐 대상만 제출 + manifest 갱신
  python3 build/seal.py --upgrade  # pending → 비트코인 블록 attestation 승격 시도
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import common as C  # noqa: E402
import timestamp as T  # noqa: E402

MANIFEST = C.AUDIT / "ots" / "manifest.json"


def targets() -> list[tuple[str, Path, Path]]:
    """(이름, 원본, .ots 경로)"""
    snap = C.SNAPSHOTS / f"{C.INCEPTION_DATE}.json"
    ips = C.META / "ips.json"
    version = C.read_json(ips).get("version", "0") if ips.exists() else "0"
    return [
        ("snapshot", snap, C.AUDIT / "ots" / f"{C.INCEPTION_DATE}.json.ots"),
        (f"ips-v{version}", ips, C.AUDIT / "ots" / f"ips-v{version}.json.ots"),
    ]


def load_manifest() -> dict:
    if MANIFEST.exists():
        return C.read_json(MANIFEST)
    return {"as_of": C.INCEPTION_DATE, "network": "OpenTimestamps (public calendars)",
            "items": [], "ledger_change_note": "원장 변경 0건 — 기산 스냅샷이 첫 봉인이다."}


def summarize_attestations(atts: list[dict]) -> dict:
    bitcoin = [a for a in atts if a.get("kind") == "block" and a.get("chain") == "bitcoin"]
    pending = [a for a in atts if a.get("kind") == "pending"]
    return {
        "status": "bitcoin" if bitcoin else ("pending" if pending else "unknown"),
        "bitcoin_block": bitcoin[0]["block_height"] if bitcoin else None,
        "calendars": sorted({p["calendar"] for p in pending}),
        "attestations": atts,
    }


def stamp() -> int:
    man = load_manifest()
    existing = {i.get("name"): i for i in man.get("items", [])}
    items: list[dict] = []
    rc = 0
    for name, src, ots in targets():
        if not src.exists():
            print(f"[skip] {src} 없음")
            continue
        digest = C.sha256_file(src)
        # 같은 이름·같은 해시로 이미 봉인된 항목은 그대로 둔다(제출 시각을 덮어쓰지 않는다).
        if name in existing and existing[name].get("digest") == digest and existing[name].get("ots"):
            items.append(existing[name])
            print(f"[keep] {name}: 이미 봉인됨 ({existing[name].get('status')})")
            continue
        try:
            info = T.stamp_file(src, ots)
        except Exception as exc:  # noqa: BLE001 — 네트워크 실패는 봉인 실패로 남긴다
            print(f"[fail] {name}: {type(exc).__name__}: {exc}")
            failed = {"name": name, "file": str(src.relative_to(C.ROOT)),
                      "ots": None, "digest": digest, "status": "failed",
                      "error": f"{type(exc).__name__}: {exc}",
                      "submitted_at": datetime.now().astimezone().isoformat(timespec="seconds")}
            items.append(failed)
            if name in existing:
                items[-1] = {**existing[name], "status": existing[name].get("status"),
                             "error": failed["error"]}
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

    # 지난 실행에서 있던 항목(예: 이전 IPS 버전)은 지우지 않고 뒤에 붙인다.
    for name, item in existing.items():
        if name not in {i.get("name") for i in items}:
            items.append(item)
    man["items"] = items

    snap_item = next((i for i in man["items"] if i["name"] == "snapshot"), {})
    man.update({
        "as_of": C.INCEPTION_DATE,
        "updated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "snapshot": snap_item.get("file"),
        "ots": snap_item.get("ots"),
        "status": snap_item.get("status", "failed"),
        "digest": snap_item.get("digest"),
        "bitcoin_block": snap_item.get("bitcoin_block"),
        "submitted_at": snap_item.get("submitted_at"),
        "calendars": snap_item.get("calendars", []),
        "attestations": snap_item.get("attestations", []),
        "ledger_change_note": man.get("ledger_change_note", "원장 변경 0건 — 기산 스냅샷이 첫 봉인이다."),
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
        snap = next((i for i in man["items"] if i["name"] == "snapshot"), {})
        man.update({"status": snap.get("status"), "bitcoin_block": snap.get("bitcoin_block"),
                    "attestations": snap.get("attestations", []),
                    "updated_at": datetime.now().astimezone().isoformat(timespec="seconds")})
    C.write_json(MANIFEST, man)
    return rc


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--upgrade", action="store_true")
    args = ap.parse_args()
    return upgrade() if args.upgrade else stamp()


if __name__ == "__main__":
    sys.exit(main())

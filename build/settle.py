#!/usr/bin/env python3
"""일별 정산 원스톱 — 원장 갱신 → 산출 → 검증 → 스냅샷 해시 체인 → OTS 제출.

순서
  1. `tools/prices.py --date {D}`   종가·환율·벤치마크 수집·교차검증 (괴리 1% 초과·미확정이면 정산 보류)
  2. `build/compute.py --as-of {D} --seal`  보유·예수금 재구성 → TWR·NAV → 스냅샷(prev_hash)
  3. `build/render.py --as-of {D}` · `build/fonts.py` · `build/factsheet_pdf.py`
  4. `verify.py --as-of {D}`        원장→화면 재검산 (실패하면 봉인하지 않고 멈춘다)
  5. `build/seal.py --date {D}`     OpenTimestamps 제출 (--no-ots 로 생략)
  6. (선택) `publish.py`            공개 저장소 반영 (--publish)

휴장·주말 안전 처리
  * 종가가 아직 없으면(장중) 종료코드 3 — 아무것도 쓰지 않는다.
  * 직전 스냅샷과 가격 기준일이 같으면(휴장) 새 스냅샷을 만들지 않고 건너뛴다(종료코드 3).
  * 시세가 1% 넘게 어긋나 확정이 안 되면 종료코드 1 — 그날 정산은 보류하고 원장에 쓰지 않는다.

사용
  python3 build/settle.py --date 2026-11-30
  python3 build/settle.py --date 2026-11-30 --no-ots --publish -m "settle: 2026-11-30"
  python3 build/settle.py --date 2026-11-30 --prices-file some.jsonl   # 리허설(수집 생략)
  종료코드: 0 정산 완료 / 1 보류(시세) / 2 오류 / 3 휴장·장중 skip
"""
from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

LOG_DIR = C.AUDIT / "settle"


def run(*args: str) -> int:
    print(f"\n$ {' '.join(args)}", flush=True)
    return subprocess.call([sys.executable, *args], cwd=C.ROOT)


def log(date_str: str, record: dict) -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    path = LOG_DIR / f"{date_str}.json"
    record = {"date": date_str, "at": datetime.now().astimezone().isoformat(timespec="seconds"),
              **record}
    C.write_json(path, record)


def settle(target: str, *, skip_prices: bool = False, ots: bool = True,
           publish: bool = False, message: str = "") -> int:
    print(f"[settle] 기준일 {target}")

    # 0) 이미 정산된 날
    if C.snapshot_path(target).exists():
        print(f"[skip] {target} 스냅샷이 이미 봉인되어 있습니다 — 덮어쓰지 않습니다.")
        return 0

    prev_date = C.latest_snapshot_date()
    prev = C.read_json(C.snapshot_path(prev_date)) if prev_date else None

    # 1) 시세 수집 — 괴리로 보류되면 1회만 60초 뒤 다시 받아 본다(종가 전파 지연 대비)
    if not skip_prices:
        rc = run("tools/prices.py", "--date", target)
        if rc == 1:
            print("[retry] 시세가 확정되지 않았습니다 — 60초 뒤 한 번만 다시 받습니다.")
            time.sleep(60)
            rc = run("tools/prices.py", "--date", target)
        if rc == 3:
            print("[skip] 장 마감 전이거나 종가가 없습니다 — 오늘 정산을 건너뜁니다.")
            log(target, {"result": "skip", "reason": "no_close"})
            return 3
        if rc == 2:
            print("[hold] 시세 수집 실패 — 정산하지 않습니다.")
            log(target, {"result": "hold", "reason": "collect_failed"})
            return 1

    if not C.prices_path(target).exists():
        print(f"[hold] 가격 파일이 없습니다: {C.prices_path(target).relative_to(C.ROOT)}")
        log(target, {"result": "hold", "reason": "no_price_file"})
        return 1
    rows = C.read_jsonl(C.prices_path(target))
    missing = [r.get("ticker") or r.get("fx_pair") for r in rows
               if (r.get("ticker") or r.get("fx_pair")) and r.get("close") is None and r.get("rate") is None]
    if missing:
        print(f"[hold] 확정되지 않은 시세: {', '.join(missing)} — 정산 보류(원장에 쓰지 않음)")
        log(target, {"result": "hold", "reason": "unconfirmed", "items": missing})
        return 1
    price_dates = sorted({r.get("price_date") for r in rows if r.get("price_date")})
    price_date = price_dates[-1] if price_dates else None

    # 휴장: 가격 기준일이 직전 스냅샷과 같으면 새 평가일이 아니다
    if prev and price_date and prev.get("valuation", {}).get("price_date") == price_date:
        print(f"[skip] {target} 가격 기준일이 직전 스냅샷({prev_date})과 같습니다"
              f"(휴장 {price_date}) — 새 스냅샷을 만들지 않습니다.")
        log(target, {"result": "skip", "reason": "holiday", "price_date": price_date})
        return 3

    # 2) 계산·봉인
    if run("build/compute.py", "--as-of", target, "--seal"):
        print("[fail] compute 실패")
        log(target, {"result": "fail", "stage": "compute"})
        return 2

    # 3) 화면·문서
    for step in (["build/render.py", "--as-of", target], ["build/fonts.py"], ["build/factsheet_pdf.py"]):
        if run(*step):
            print(f"[fail] {step[0]} 실패")
            log(target, {"result": "fail", "stage": step[0]})
            return 2

    # 4) 검증 — 실패하면 봉인하지 않는다
    if run("verify.py", "--as-of", target):
        print("[fail] verify 실패 — 봉인하지 않았습니다. 원인을 고친 뒤 다시 실행하세요.")
        log(target, {"result": "fail", "stage": "verify"})
        return 2

    # 5) OTS
    seal_state = "skipped"
    if ots:
        rc = run("build/seal.py", "--date", target)
        seal_state = "submitted" if rc == 0 else "failed"
        if rc != 0:
            print("[warn] OTS 제출 실패 — 스냅샷은 남고 증명만 다시 시도하면 됩니다.")

    # 봉인 뒤 마지막 관문 — 봉인 상태를 화면에 반영하고, 증명 파일이 스냅샷과 맞는지 다시 본다
    if ots and seal_state == "submitted":
        for step in (["build/compute.py", "--as-of", target],
                     ["build/render.py", "--as-of", target],
                     ["build/fonts.py"],
                     ["build/factsheet_pdf.py"]):
            if run(*step):
                print(f"[fail] 봉인 후 {step[0]} 실패")
                log(target, {"result": "fail", "stage": "post_seal"})
                return 2
        if run("verify.py", "--as-of", target, "--require-seal"):
            print("[fail] 봉인 후 검증 실패 — 스냅샷·증명을 확인하세요.")
            log(target, {"result": "fail", "stage": "verify_sealed"})
            return 2

    snap = C.read_json(C.snapshot_path(target))
    derived = C.read_json(C.DERIVED / f"{target}.json")

    # 6) 배포
    published = False
    if publish:
        msg = message or (f"settle({target}): NAV {C.num(derived['totals']['nav_krw'])} · "
                          f"누적 TWR {C.pct(derived['twr_cum_pct'])}% · 스냅샷 "
                          f"{C.short_hash(snap['hash'], 10)}")
        if run("publish.py", "-m", msg):
            print("[warn] 배포 실패 — 로컬 기록은 완료됐습니다.")
        else:
            published = True

    record = {
        "result": "settled",
        "price_date": price_date,
        "nav_krw": derived["totals"]["nav_krw"],
        "nav_index": derived["nav_index"],
        "twr_cum_pct": derived["twr_cum_pct"],
        "twr_daily_pct": derived["twr_daily_pct"],
        "cash_flow_krw": (snap.get("settlement") or {}).get("cash_flow_krw"),
        "snapshot_hash": snap["hash"],
        "prev_hash": snap.get("prev_hash"),
        "ots": seal_state,
        "published": published,
    }
    log(target, record)
    print(f"\n[settled] {target} · NAV {C.num(record['nav_krw'])} · 지수 {record['nav_index']:,.2f}"
          f" · 누적 {C.pct(record['twr_cum_pct'])}% · 일별 {C.pct(record['twr_daily_pct']) if record['twr_daily_pct'] is not None else '—'}%"
          f"\n  스냅샷 {C.short_hash(snap['hash'], 12)} ← 이전 {C.short_hash(snap.get('prev_hash'), 12)}"
          f" · OTS {seal_state} · 배포 {'완료' if published else '안 함'}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", default=date.today().isoformat(), help="정산 기준일 YYYY-MM-DD (기본: 오늘)")
    ap.add_argument("--skip-prices", action="store_true", help="시세 수집을 건너뛴다(이미 받은 날)")
    ap.add_argument("--no-ots", action="store_true", help="OTS 제출을 건너뛴다")
    ap.add_argument("--publish", action="store_true", help="검증 통과 후 공개 저장소에 배포")
    ap.add_argument("-m", "--message", default="")
    a = ap.parse_args()
    if a.date < C.INCEPTION_DATE:
        print(f"[fail] 기준일이 기산일({C.INCEPTION_DATE})보다 앞섭니다: {a.date}", file=sys.stderr)
        return 2
    if a.date == C.INCEPTION_DATE:
        print(f"[info] {a.date}은 기산일입니다. 정정은 build/reseal.py + compute --revision 로 합니다.")
    return settle(a.date, skip_prices=a.skip_prices, ots=not a.no_ots,
                  publish=a.publish, message=a.message)


# ─────────────────────────────────────────────────────────────
# career-archive(비공개 기록소) 수치 동기화 훅 — 2026-12-13
# 정산이 끝나면 기록소의 CASE.md AUTO 블록·MILESTONES 1줄·portfolio.html 을 갱신한다.
# 이 훅이 실패해도 정산 결과에는 영향을 주지 않는다(예외를 삼킨다).
def _career_archive_sync() -> None:
    try:
        import pathlib as _pl
        import subprocess as _sp
        for _up in list(_pl.Path(__file__).resolve().parents)[:5]:
            _script = _up / "career-archive" / "scripts" / "sync_metrics.py"
            if _script.exists():
                _sp.run([sys.executable, str(_script), "--commit"],
                        cwd=str(_script.parents[1]), capture_output=True,
                        timeout=150, check=False)
                return
    except Exception:
        pass


if __name__ == "__main__":
    _rc = main()
    if "--dry-run" not in sys.argv:
        _career_archive_sync()
    sys.exit(_rc)

#!/usr/bin/env python3
"""전체 빌드 + 검사.

  compute --seal → render → fonts → factsheet.pdf → verify → (선택) screens

사용
  python3 build/build.py                  # 최신 기준일로 계산·화면·검사
  python3 build/build.py --as-of 2026-12-01
  python3 build/build.py --seal            # 스냅샷이 없을 때 새로 봉인한다
  python3 build/build.py --shots           # + 데스크톱/모바일 스크린샷

일별 정산은 `build/settle.py --date YYYY-MM-DD` 를 쓴다(시세 수집·봉인·배포까지 한 번에).
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402


def run(*args: str) -> int:
    print(f"\n$ {' '.join(args)}")
    return subprocess.call([sys.executable, *args], cwd=ROOT)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--shots", action="store_true")
    ap.add_argument("--as-of", default=None, help="기준일(기본: 봉인된 최신 스냅샷)")
    ap.add_argument("--seal", action="store_true", help="스냅샷이 없을 때 새로 봉인한다")
    args = ap.parse_args()

    active = args.as_of or C.latest_snapshot_date() or C.INCEPTION_DATE
    steps = [["build/compute.py", "--as-of", active] + (["--seal"] if args.seal else []),
             ["build/render.py", "--as-of", active], ["build/fonts.py"], ["build/factsheet_pdf.py"]]
    for step in steps:
        if run(*step):
            return 1
    rc = run("verify.py", "--as-of", active)
    if rc:
        return rc
    if args.shots:
        return run("tools/screens.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())

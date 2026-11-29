#!/usr/bin/env python3
"""전체 빌드 + 검사.

  compute --seal → render → fonts → factsheet.pdf → verify → (선택) screens

사용
  python3 build/build.py              # 계산·스냅샷·화면·검사
  python3 build/build.py --shots      # + 데스크톱/모바일 스크린샷, 팩트시트 PDF
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(*args: str) -> int:
    print(f"\n$ {' '.join(args)}")
    return subprocess.call([sys.executable, *args], cwd=ROOT)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--shots", action="store_true")
    ap.add_argument("--seal", action="store_true", help="스냅샷이 없을 때 새로 봉인한다")
    args = ap.parse_args()

    steps = [["build/compute.py"] + (["--seal"] if args.seal else []),
             ["build/render.py"], ["build/fonts.py"], ["build/factsheet_pdf.py"]]
    for step in steps:
        if run(*step):
            return 1
    rc = run("verify.py")
    if rc:
        return rc
    if args.shots:
        return run("tools/screens.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())

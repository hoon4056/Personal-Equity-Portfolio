#!/usr/bin/env python3
"""파생 데이터 → 정적 사이트 (딥 다크 v2 · OBSIDIAN 패밀리).

화면은 계산하지 않는다. build/derived/{기준일}.json 의 숫자를 문자열로 옮기기만 한다.
그래서 화면에 보이는 숫자와 원장에서 재계산한 숫자가 어긋날 수 없다(verify.py가 확인).

  2026-12-24: 사이트를 딥 다크 v2 단일 문서(해시 라우팅 7탭)로 전환.
  렌더 본체는 build/render_v2.py 에 있고, 이 파일은 정산 파이프라인이 부르는 입구다.
  구 v1 렌더러(멀티 페이지)는 build/render_v1_backup.py 에 그대로 보존했다(롤백용).

사용: python3 build/render.py [--as-of YYYY-MM-DD]
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import render_v2  # noqa: E402


def build(active: str | None = None) -> None:
    render_v2.build(active)


if __name__ == "__main__":
    import argparse
    _ap = argparse.ArgumentParser()
    _ap.add_argument("--as-of", default=None)
    _a = _ap.parse_args()
    build(_a.as_of)

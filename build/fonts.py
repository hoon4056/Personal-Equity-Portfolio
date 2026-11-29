#!/usr/bin/env python3
"""웹폰트 서브셋 생성 — Pretendard Variable → site/assets/fonts/pretendard.woff2

화면에 실제로 쓰인 글자만 남긴다. 원본은 build/assets/fonts/PretendardVariable.woff2(2.0MB)이고,
서브셋은 보통 60~120KB다. 새 문구가 생겨 없는 글자가 나오면 브라우저는 다음 폰트로 넘어가므로,
render 뒤에 항상 이 단계를 돌린다(build/build.py).

사용: python3 build/fonts.py
"""
from __future__ import annotations

import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "build" / "assets" / "fonts" / "PretendardVariable.woff2"
OUT_DIR = ROOT / "site" / "assets" / "fonts"
OUT = OUT_DIR / "pretendard.woff2"

# 화면에 아직 없어도 앞으로 쓸 글자(기호·통화·화살표·원문자)는 미리 넣는다.
ALWAYS = (
    "".join(chr(c) for c in range(0x20, 0x7F))
    + "₩·—–−…‰%°×÷±≈≤≥→←↑↓※「」『』“”‘’《》〈〉〇"
    + "①②③④⑤⑥⑦⑧⑨⑩"
    + "ㄱㄲㄳㄴㄵㄶㄷㄸㄹㄺㄻㄼㄽㄾㄿㅀㅁㅂㅃㅄㅅㅆㅇㅈㅉㅊㅋㅌㅍㅎ"
    + "ㅏㅐㅑㅒㅓㅔㅕㅖㅗㅘㅙㅚㅛㅜㅝㅞㅟㅠㅡㅢㅣ"
    + "「」·、。"
)


def collect() -> str:
    chars = set(ALWAYS)
    for p in sorted((ROOT / "site").rglob("*.html")):
        chars |= set(p.read_text(encoding="utf-8"))
    return "".join(sorted(chars))


def main() -> int:
    if not SRC.exists():
        print(f"{SRC} 없음 — 원본 폰트를 먼저 두세요")
        return 1
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    text = collect()
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as fh:
        fh.write(text)
        text_path = fh.name
    cmd = [
        "pyftsubset", str(SRC), f"--output-file={OUT}", "--flavor=woff2",
        f"--text-file={text_path}",
        "--layout-features=kern,liga,clig,calt,ccmp,mark,mkmk,tnum,case,locl,rlig",
        "--name-IDs=1,2,3,4,5,6,16,17", "--drop-tables+=DSIG",
    ]
    rc = subprocess.call(cmd)
    Path(text_path).unlink(missing_ok=True)
    if rc:
        return rc
    print(f"pretendard.woff2 · 글자 {len(text):,}자 · {OUT.stat().st_size:,}B")
    return 0


if __name__ == "__main__":
    sys.exit(main())

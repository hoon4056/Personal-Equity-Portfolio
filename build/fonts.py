#!/usr/bin/env python3
"""웹폰트 서브셋 생성 — Pretendard 단일 서체(가변 45~920).

화면에 실제로 쓰인 글자만 남긴다. 원본은 build/assets/fonts/PretendardVariable.woff2(2.0MB, OFL).
가변 축(weight 45~920)은 pyftsubset 이 그대로 보존하므로, 400·500·600·700 이 모두 한 파일에서 나온다.
새 문구가 생겨 없는 글자가 나오면 브라우저는 다음 폰트로 넘어가므로, render 뒤에 항상 이 단계를 돌린다.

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
# render.py 는 site/ 를 통째로 지우고 다시 그린다(그 뒤에 이 단계가 도는 순서).
# 그래서 마지막 서브셋을 build 쪽에 복사해 두고, render 가 지운 자리에 되돌려 놓는다.
CACHE = ROOT / "build" / "assets" / "fonts" / "pretendard.generated.woff2"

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


def subset(src: Path, out: Path, text_path: str, features: str) -> int:
    return subprocess.call([
        "pyftsubset", str(src), f"--output-file={out}", "--flavor=woff2",
        f"--text-file={text_path}", f"--layout-features={features}",
        "--name-IDs=1,2,3,4,5,6,16,17", "--drop-tables+=DSIG",
    ])


def main() -> int:
    if not SRC.exists():
        print(f"{SRC} 없음 — 원본 폰트를 먼저 두세요")
        return 1
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    text = collect()
    with tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False, encoding="utf-8") as fh:
        fh.write(text)
        text_path = fh.name
    rc = subset(SRC, OUT, text_path,
                "kern,liga,clig,calt,ccmp,mark,mkmk,tnum,case,locl,rlig")
    Path(text_path).unlink(missing_ok=True)
    if rc:
        return rc
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    CACHE.write_bytes(OUT.read_bytes())
    print(f"pretendard.woff2 · 글자 {len(text):,}자 · {OUT.stat().st_size:,}B")

    # 세리프(Noto Serif KR)는 2026-11-29 지시로 전면 제거 — 남은 산출물이 있으면 지운다.
    for stale in (OUT_DIR / "notoserifkr.woff2",
                  ROOT / "build" / "assets" / "fonts" / "notoserifkr.woff2"):
        if stale.exists():
            stale.unlink()
            print(f"{stale.relative_to(ROOT)} 삭제(세리프 미사용)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

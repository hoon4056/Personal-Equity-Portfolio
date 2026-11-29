#!/usr/bin/env python3
"""headless-shell 실행에 필요한 시스템 라이브러리(.so)를 Debian 패키지에서 받아
워크스페이스 안에 풀어 놓는다(루트 권한 없이 스크린샷 검증 환경 만들기).

.deb = ar 아카이브 → data.tar.xz → tarfile 로 풀고, *.so* 만 모은다.
"""
from __future__ import annotations

import io
import lzma
import re
import sys
import tarfile
import urllib.request
from pathlib import Path

MIRROR = "https://deb.debian.org/debian"
SUITE = "trixie"
CACHE = Path(__file__).resolve().parents[2] / ".cache" / "chromedeps"
DEBS = CACHE / "debs"
LIB = CACHE / "lib"

PKGS = [
    "libnspr4", "libnss3", "libasound2t64", "libatk1.0-0t64",
    "libatk-bridge2.0-0t64", "libatspi2.0-0t64", "libdbus-1-3",
    "libxcomposite1", "libxdamage1", "libxfixes3", "libxrandr2",
    "libxkbcommon0",
]


def fetch(url: str, dst: Path) -> bytes:
    if dst.exists():
        return dst.read_bytes()
    dst.parent.mkdir(parents=True, exist_ok=True)
    with urllib.request.urlopen(url, timeout=120) as r:
        data = r.read()
    dst.write_bytes(data)
    return data


def load_index() -> dict[str, str]:
    url = f"{MIRROR}/dists/{SUITE}/main/binary-amd64/Packages.xz"
    raw = fetch(url, DEBS / "Packages.xz")
    text = lzma.decompress(raw).decode("utf-8", "replace")
    idx: dict[str, str] = {}
    for block in text.split("\n\n"):
        m = re.search(r"^Package: (.+)$", block, re.M)
        f = re.search(r"^Filename: (.+)$", block, re.M)
        if m and f:
            idx.setdefault(m.group(1).strip(), f.group(1).strip())
    return idx


def ar_members(data: bytes) -> dict[str, bytes]:
    assert data[:8] == b"!<arch>\n", "ar 아카이브가 아니다"
    off, out = 8, {}
    while off + 60 <= len(data):
        hdr = data[off:off + 60]
        name = hdr[:16].decode("utf-8", "replace").strip()
        size = int(hdr[48:58].decode().strip())
        body = data[off + 60:off + 60 + size]
        out[name.rstrip("/")] = body
        off += 60 + size + (size % 2)
    return out


def extract_deb(deb: bytes, patterns: list[str]) -> dict[str, bytes]:
    members = ar_members(deb)
    data_name = next(n for n in members if n.startswith("data.tar"))
    blob = members[data_name]
    if data_name.endswith(".xz"):
        blob = lzma.decompress(blob)
    elif data_name.endswith(".zst"):
        raise SystemExit("zst 압축 .deb 는 이 스크립트가 풀지 못한다")
    out = {}
    with tarfile.open(fileobj=io.BytesIO(blob)) as tf:
        for m in tf.getmembers():
            if not m.isfile():
                continue
            base = m.name.rsplit("/", 1)[-1]
            if any(re.fullmatch(p, base) for p in patterns):
                out[base] = tf.extractfile(m).read()
    return out


def main() -> int:
    LIB.mkdir(parents=True, exist_ok=True)
    idx = load_index()
    print(f"index: {len(idx)} packages ({SUITE})")
    missing = [p for p in PKGS if p not in idx]
    if missing:
        print("index에 없는 패키지:", missing, file=sys.stderr)
        return 1
    got = 0
    for pkg in PKGS:
        path = idx[pkg]
        deb = fetch(f"{MIRROR}/{path}", DEBS / path.rsplit("/", 1)[-1])
        files = extract_deb(deb, [r"lib.*\.so(\.[0-9.]+)*"])
        for name, body in files.items():
            (LIB / name).write_bytes(body)
            got += 1
        print(f"{pkg}: {len(files)} libs")
    print(f"총 {got}개 라이브러리 → {LIB}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""빌드 공통: 파일 입출력, 표준 JSON 직렬화, 해시, 표시 형식.

숫자를 화면에 쓰는 형식과 스냅샷 해시 규칙을 한 곳에 모은다.
계산(compute.py)과 재검산(verify.py)이 이 모듈만 공유하고, 산식은 각자 구현한다.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]
LEDGER = ROOT / "ledger"
META = ROOT / "meta"
SNAPSHOTS = ROOT / "snapshots"
AUDIT = ROOT / "audit"
DERIVED = ROOT / "build" / "derived"
SITE = ROOT / "site"

INCEPTION_DATE = "2026-11-29"
NAV_INDEX_BASE = 1000.0


# --------------------------------------------------------------------------- #
# 읽기
# --------------------------------------------------------------------------- #
def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def read_jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    rows = []
    for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError as exc:  # 원장 한 줄이 깨지면 바로 멈춘다
            raise ValueError(f"{path}:{i} JSONL 파싱 실패 — {exc}") from exc
    return rows


# --------------------------------------------------------------------------- #
# 쓰기·해시
# --------------------------------------------------------------------------- #
def canonical_bytes(obj: Any, drop: Iterable[str] = ("hash",)) -> bytes:
    """해시 대상 바이트. 키 정렬·공백 없음·UTF-8 그대로(한글 이스케이프 없음)."""
    body = {k: v for k, v in obj.items() if k not in set(drop)}
    return json.dumps(body, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":")).encode("utf-8")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def seal_object(obj: dict) -> dict:
    """`hash` 필드를 채워 돌려준다(원본은 건드리지 않는다)."""
    out = dict(obj)
    out["hash"] = sha256_bytes(canonical_bytes(out))
    return out


def write_json(path: Path, obj: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------- #
# 표시 형식 (사이트 전체가 같은 함수를 쓴다)
# --------------------------------------------------------------------------- #
def num(value: float | int | None, digits: int = 0) -> str:
    """천 단위 쉼표. None 은 '—'."""
    if value is None:
        return "—"
    if digits == 0:
        return f"{round(value):,}"
    return f"{value:,.{digits}f}"


def kwr(value: float | int | None) -> str:
    return num(value, 0)


def pct(value: float | None, digits: int = 2, signed: bool = True) -> str:
    """퍼센트 값(이미 ×100 된 수). 부호는 ASCII + / -."""
    if value is None:
        return "—"
    sign = "+" if (signed and value > 0) else ""
    if value == 0:
        return f"0.{'0' * digits}"
    if value < 0:
        sign = "-"
    return f"{sign}{abs(value):,.{digits}f}"


def signed(value: float | int | None, digits: int = 0) -> str:
    if value is None:
        return "—"
    sign = "+" if value > 0 else ("-" if value < 0 else "")
    return f"{sign}{abs(value):,.{digits}f}"


def short_hash(hexstr: str | None, n: int = 10) -> str:
    if not hexstr:
        return "—"
    return f"{hexstr[:n]}…{hexstr[-4:]}"


def r2(value: float | None) -> float | None:
    return None if value is None else round(value, 2)


def r4(value: float | None) -> float | None:
    return None if value is None else round(value, 4)

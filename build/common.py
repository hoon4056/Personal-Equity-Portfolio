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

INCEPTION_DATE = "2026-12-02"
NAV_INDEX_BASE = 1000.0
# 2026-12-02 공식 기산 이전의 파일럿 기산일. 그 기록은 snapshots/pilot-20261129/ 에 보존돼 있다.
PRIOR_INCEPTION_DATE = "2026-11-29"
PILOT_DIR = SNAPSHOTS / "pilot-20261129"

# 외부 현금흐름(수익률에서 빼는 것)과 수익(수익률에 넣는 것)의 구분.
# 배당·이자는 '받은 돈'이지만 운용 성과이므로 NAV에 남겨 수익률에 포함한다.
EXTERNAL_FLOW_KINDS = ("deposit", "withdraw")
INCOME_FLOW_KINDS = ("dividend", "interest")


def daterange_prev(dates: list[str], target: str) -> str | None:
    """target 보다 앞선 가장 가까운 날짜(스냅샷·가격일 목록에서)."""
    earlier = [d for d in dates if d < target]
    return max(earlier) if earlier else None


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


# --------------------------------------------------------------------------- #
# 날짜별 파일·스냅샷 (일별 정산)
# --------------------------------------------------------------------------- #
def snapshot_dates() -> list[str]:
    """봉인된 스냅샷의 기준일 목록(오름차순). superseded/ 는 제외한다."""
    return sorted(p.stem for p in SNAPSHOTS.glob("*.json"))


def latest_snapshot_date() -> str | None:
    dates = snapshot_dates()
    return dates[-1] if dates else None


def snapshot_path(date: str) -> Path:
    return SNAPSHOTS / f"{date}.json"


def prices_path(date: str) -> Path:
    return LEDGER / "prices" / f"{date}.jsonl"


def benchmarks_path(date: str) -> Path:
    return LEDGER / "benchmarks" / f"{date}.jsonl"


def load_prices(date: str) -> tuple[dict[str, dict], dict | None, list[dict]]:
    """(티커→행, 환율행, 전체 행). 해당 날짜 가격 파일이 없으면 ValueError."""
    path = prices_path(date)
    if not path.exists():
        raise ValueError(f"가격 파일이 없습니다: {path.relative_to(ROOT)}")
    rows = read_jsonl(path)
    prices = {r["ticker"]: r for r in rows if r.get("ticker")}
    fx = next((r for r in rows if r.get("fx_pair") == "USDKRW"), None)
    return prices, fx, rows


def load_benchmarks(date: str) -> list[dict]:
    return read_jsonl(benchmarks_path(date))


def manifest() -> dict:
    path = AUDIT / "ots" / "manifest.json"
    return read_json(path) if path.exists() else {"items": [], "superseded": []}


def seal_item(date: str, man: dict | None = None) -> dict | None:
    """manifest 에서 그 날짜 스냅샷의 봉인 항목."""
    man = man or manifest()
    for name in (f"snapshot:{date}", "snapshot"):
        item = next((i for i in man.get("items", [])
                     if i.get("name") == name and i.get("file", "").endswith(f"{date}.json")), None)
        if item:
            return item
    return next((i for i in man.get("items", [])
                 if i.get("file") == f"snapshots/{date}.json"), None)

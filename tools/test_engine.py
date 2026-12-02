#!/usr/bin/env python3
"""일별 정산 엔진 단위 테스트 — 가상 날짜로 TWR·환율·벤치마크·해시 체인을 검증한다.

원칙
  * **실제 원장은 건드리지 않는다.** 저장소를 임시 디렉터리에 복사해 그 안에서만 정산한다.
  * 손으로 계산한 기대값과 1원·1e-6 단위로 대조한다. 엔진이 스스로 만든 값을 다시 읽는 것은 검증이 아니다.
  * 시세 수집은 네트워크에 의존하므로 가상 가격 파일을 쓴다(수집 경로는 settle 실행으로 따로 확인).

검증 항목
  1) 현금흐름 없는 날: r = NAV_t/NAV_{t-1} − 1, 지수 = 직전 지수 × (1+r)
  2) 입금이 있는 날: r = (NAV_t − CF)/NAV_{t-1} − 1 — 입금이 수익률로 새지 않는지
  3) 매수(현금→주식) 날: NAV 는 수수료만큼만 줄고 수익률에 매매가 섞이지 않는지
  4) 매도(주식→현금) 날: 수량·현금이 원장대로 재구성되는지(FIFO)
  5) 해시 체인: prev_hash = 직전 스냅샷 객체 해시
  6) 휴장(가격 기준일 동일) skip, 중복 정산 거부
  7) verify.py 전수 통과

사용: python3 tools/test_engine.py
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class T:
    def __init__(self) -> None:
        self.n = 0
        self.bad: list[str] = []

    def ok(self, cond: bool, msg: str) -> None:
        self.n += 1
        if not cond:
            self.bad.append(msg)

    def eq(self, a, b, msg: str, tol: float = 0.0) -> None:
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            self.ok(abs(a - b) <= tol + 1e-9, f"{msg}: {a} != {b} (허용 {tol})")
        else:
            self.ok(a == b, f"{msg}: {a} != {b}")

    def report(self) -> int:
        print(f"\n검사 {self.n}건 · 실패 {len(self.bad)}건")
        for b in self.bad:
            print("  FAIL", b)
        return 0 if not self.bad else 1


def cp(src: Path, dst: Path) -> None:
    shutil.copytree(src, dst,
                    ignore=shutil.ignore_patterns("site", "__pycache__", "*.pyc", ".git",
                                                  "downloads"))


def run(repo: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, *args], cwd=str(repo), text=True,
                          capture_output=True)


PREV: dict[str, float] = {}   # 종목별 직전 종가(테스트에서 날짜 순서대로 갱신)
PREVDATE: dict[str, str] = {}  # 그 종가의 기준일
LAST_DATE: list[str] = [""]


def price_row(date: str, price_date: str, ticker: str, name: str, market: str,
              close: float, currency: str = "KRW", source: str = "test") -> dict:
    prev = PREV.get(ticker)
    return {"date": date, "price_date": price_date, "ticker": ticker, "name": name,
            "market": market, "currency": currency, "close": close, "source": source,
            "crosscheck": "confirmed", "sources": {"test": close}, "spread_pct": 0.0,
            "prev_close": prev, "prev_close_date": (PREVDATE["__date__"] if prev else None),
            "change_pct": ((close / prev - 1) * 100) if prev else None,
            "note": "단위 테스트용 가상 종가 — 실제 원장에 기록하지 않는다.",
            "verified_at": "2026-12-01T00:00:00+09:00"}


def write_prices(repo: Path, date: str, price_date: str, closes: dict[str, float],
                 fx: float, idx: tuple[float, float]) -> None:
    PREVDATE["__date__"] = LAST_DATE[0] or None   # 이번 행의 직전 종가가 어느 날 것인지
    rows = [
        price_row(date, price_date, "000660", "SK하이닉스", "KOSPI", closes["000660"]),
        price_row(date, price_date, "005930", "삼성전자", "KOSPI", closes["005930"]),
        price_row(date, price_date, "094170", "동운아나텍", "KOSDAQ", closes["094170"]),
        price_row(date, price_date, "178320", "서진시스템", "KOSDAQ", closes["178320"]),
        price_row(date, price_date, "GOOGL", "알파벳 A", "NASDAQ", closes["GOOGL"], "USD"),
        {"date": date, "price_date": price_date, "fx_pair": "USDKRW", "rate": fx,
         "source": "test", "crosscheck": "confirmed", "sources": {"test": fx},
         "spread_pct": 0.0, "note": "단위 테스트용 가상 환율.", "verified_at": "2026-12-01T00:00:00+09:00"},
    ]
    for k, v in closes.items():
        PREV[k] = v
    LAST_DATE[0] = price_date
    path = repo / "ledger" / "prices" / f"{date}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    bench = [
        {"date": date, "price_date": price_date, "index": "KOSPI200", "name": "코스피200",
         "currency": "KRW", "close": idx[0], "source": "test", "crosscheck": "confirmed",
         "sources": {"test": idx[0]}, "spread_pct": 0.0, "note": "단위 테스트용.", "verified_at": "x"},
        {"date": date, "price_date": price_date, "index": "NASDAQ100", "name": "나스닥100",
         "currency": "USD", "close": idx[1], "source": "test", "crosscheck": "confirmed",
         "sources": {"test": idx[1]}, "spread_pct": 0.0, "note": "단위 테스트용.", "verified_at": "x"},
    ]
    bpath = repo / "ledger" / "benchmarks" / f"{date}.jsonl"
    bpath.parent.mkdir(parents=True, exist_ok=True)
    bpath.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in bench), encoding="utf-8")


def append_jsonl(path: Path, row: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row, ensure_ascii=False) + "\n")


def main() -> int:
    t = T()
    tmp = Path(tempfile.mkdtemp(prefix="rp-engine-"))
    repo = tmp / "repo"
    cp(ROOT, repo)
    # 복사본에서만 정산한다 — site 는 다시 만들기 때문에 지워도 된다
    try:
        # 이 저장소는 정산할수록 스냅샷이 쌓인다. 테스트는 기산 스냅샷 하나에서 시작해야 아래 손 계산이
        # 성립하므로, 복사본에서 기산 이후 산출물(스냅샷·OTS·정산 로그·파생)을 먼저 지운다.
        # 원본 저장소의 원장·기록은 건드리지 않는다.
        inception = "2026-11-29"
        for p in sorted((repo / "snapshots").glob("*.json")):
            if p.stem != inception:
                p.unlink()
        for p in sorted((repo / "audit" / "ots").glob("*.ots")):
            if not (p.name.startswith(inception) or p.name.startswith("ips")):
                p.unlink()
        man_path = repo / "audit" / "ots" / "manifest.json"
        if man_path.exists():
            man = json.loads(man_path.read_text(encoding="utf-8"))
            man["items"] = [i for i in man.get("items", [])
                            if i["name"].startswith("ips") or inception in i.get("file", "")]
            man["as_of"] = inception
            man_path.write_text(json.dumps(man, ensure_ascii=False, indent=1), encoding="utf-8")
        for p in sorted((repo / "audit" / "settle").glob("*.json")) if (repo / "audit" / "settle").exists() else []:
            p.unlink()
        for p in sorted((repo / "build" / "derived").glob("*.json")):
            if p.stem != inception:
                p.unlink()
        # 실제 원장의 체결·현금흐름은 이 테스트의 손 계산(기산 포트폴리오만)과 섞이지 않도록 비운다.
        (repo / "ledger" / "transactions.jsonl").write_text("", encoding="utf-8")
        (repo / "ledger" / "cash_flows.jsonl").write_text("", encoding="utf-8")
        snaps = sorted(p.stem for p in (repo / "snapshots").glob("*.json"))
        t.eq(len(snaps), 1, "복사본 기산 스냅샷 1건")
        snap0 = json.loads((repo / "snapshots" / "2026-11-29.json").read_text(encoding="utf-8"))
        for row in (json.loads(l) for l in (repo / "ledger/prices/2026-11-29.jsonl")
                    .read_text(encoding="utf-8").splitlines() if l.strip()):
            if row.get("ticker"):
                PREV[row["ticker"]] = row["close"]
        nav0 = snap0["nav"]["nav_krw"]

        # ── 1일차 (11-30): 현금흐름 없음 ─────────────────────────────────
        c1 = {"000660": 1_120_000, "005930": 180_500, "094170": 21_000, "178320": 34_200,
              "GOOGL": 278.40}
        fx1 = 1_345.20
        write_prices(repo, "2026-11-30", "2026-11-30", c1, fx1, (762.30, 26_980.10))
        r = run(repo, "build/settle.py", "--date", "2026-11-30", "--skip-prices", "--no-ots")
        t.ok(r.returncode == 0, f"11-30 정산 종료코드 0 (실제 {r.returncode}) {r.stdout[-400:]}{r.stderr[-400:]}")
        s1 = json.loads((repo / "snapshots" / "2026-11-30.json").read_text(encoding="utf-8"))
        # 손 계산
        eq1 = (3 * 1_120_000 + 16 * 180_500 + 203 * 21_000 + 137 * 34_200
               + round(round(5 * 278.40, 2) * fx1) + 2 * 1_120_000)
        nav1 = eq1 + 1_338_999
        t.eq(s1["nav"]["equity_krw"], eq1, "11-30 주식 평가(손 계산)")
        t.eq(s1["nav"]["nav_krw"], nav1, "11-30 NAV(손 계산)")
        r1 = (nav1 / nav0 - 1) * 100
        t.eq(s1["settlement"]["daily_return_pct"], r1, "11-30 일별 TWR = NAV1/NAV0 − 1", tol=1e-9)
        t.eq(s1["nav"]["nav_index"], 1000.0 * (1 + r1 / 100), "11-30 지수 = 1000×(1+r)", tol=1e-9)
        t.eq(s1["prev_hash"], snap0["hash"], "11-30 prev_hash = 기산 스냅샷 해시")
        t.eq(s1["settlement"]["cash_flow_krw"], 0, "11-30 외부 현금흐름 0")

        # ── 2일차 (12-01): 입금 50만 + 매수 1건 + 해외 종가 상승 ─────────
        c2 = {"000660": 1_130_000, "005930": 182_000, "094170": 20_700, "178320": 34_900,
              "GOOGL": 281.10}
        fx2 = 1_350.40
        write_prices(repo, "2026-12-01", "2026-12-01", c2, fx2, (769.80, 27_120.50))
        append_jsonl(repo / "ledger" / "cash_flows.jsonl", {
            "id": "cf_test_1", "date": "2026-12-01", "account": "ACCT_MAIN", "kind": "deposit",
            "amount_krw": 500_000, "note": "단위 테스트용 입금", "evidence_ref": None})
        append_jsonl(repo / "ledger" / "transactions.jsonl", {
            "trade_id": "tx_test_1", "trade_date": "2026-12-01", "recorded_at": "2026-12-01T20:00:00+09:00",
            "account": "ACCT_MAIN", "ticker": "178320", "name": "서진시스템", "market": "KOSDAQ",
            "side": "buy", "qty": 2, "price_local": 34_900, "currency": "KRW",
            "gross_krw": 69_800, "fee_krw": 0, "tax_krw": 0, "net_krw": 69_800,
            "bucket": "semi_equipment_parts", "thesis_ref": "th_test", "evidence": None,
            "note": "단위 테스트용 매수"})
        r = run(repo, "build/settle.py", "--date", "2026-12-01", "--skip-prices", "--no-ots")
        t.ok(r.returncode == 0, f"12-01 정산 종료코드 0 (실제 {r.returncode}) {r.stdout[-400:]}{r.stderr[-400:]}")
        s2 = json.loads((repo / "snapshots" / "2026-12-01.json").read_text(encoding="utf-8"))
        cash1 = s1["nav"]["cash_krw"]
        eq2 = (3 * 1_130_000 + 16 * 182_000 + 203 * 20_700 + 139 * 34_900
               + round(round(5 * 281.10, 2) * fx2) + 2 * 1_130_000)
        t.eq(s2["nav"]["equity_krw"], eq2, "12-01 주식 평가(손 계산, 매수 2주 포함)")
        nav2 = eq2 + cash1 + 500_000 - 69_800
        t.eq(s2["nav"]["cash_krw"], cash1 + 500_000 - 69_800, "12-01 현금 = 전일 + 입금 − 매수대금")
        t.eq(s2["nav"]["nav_krw"], nav2, "12-01 NAV(손 계산)")
        r2 = (nav2 - 500_000) / nav1 - 1
        t.eq(s2["settlement"]["daily_return_pct"], r2 * 100, "12-01 일별 TWR = (NAV−CF)/전일NAV − 1", tol=1e-9)
        t.eq(s2["nav"]["nav_index"], 1000.0 * (1 + r1 / 100) * (1 + r2), "12-01 지수 = 연결", tol=1e-8)
        t.eq(s2["prev_hash"], s1["hash"], "12-01 prev_hash = 11-30 스냅샷 해시")
        d2 = json.loads((repo / "build" / "derived" / "2026-12-01.json").read_text(encoding="utf-8"))
        t.eq(d2["twr_cum_pct"], ((1 + r1 / 100) * (1 + r2) - 1) * 100, "파생 누적 TWR = Π(1+r) − 1", tol=1e-6)
        # 당일 변동: 12-01 종가 vs 11-30 종가(테스트 가상값) — 수량·수익률 손 계산.
        # 당일(12-01) 매수한 2주는 매수가(34,900)가 기준이므로 당일 변동에 0을 더한다.
        day_exp = (3 * (c2["000660"] - c1["000660"]) + 16 * (c2["005930"] - c1["005930"])
                   + 203 * (c2["094170"] - c1["094170"]) + 137 * (c2["178320"] - c1["178320"])
                   + 2 * (c2["000660"] - c1["000660"])
                   + round(5 * (c2["GOOGL"] - c1["GOOGL"]) * fx2))
        t.eq(d2["day"]["pnl_krw"], day_exp, "12-01 당일 변동(손 계산)", tol=2)
        t.eq(d2["day"]["prev_price_date"], "2026-11-30", "당일 변동 기준일")
        t.eq(len(d2["performance"]["series"]), 3, "시계열 3점")
        t.ok(d2["change"] is not None, "전일 대비 블록 존재")
        # 벤치마크: KOSPI200 +3.98%·NDX +0.52%·환율 +0.39% → BM_A 일별 50:50 복원
        rk = 769.80 / 762.30 - 1
        rn = (27_120.50 / 26_980.10) * (1_350.40 / 1_345.20) - 1
        bm2 = 1000.0 * (1 + 0.5 * (762.30 / 758.51 - 1) + 0.5 * ((26_980.10 / 26_726.39) * (1_345.20 / 1342.70) - 1))
        bm2 *= 1 + (0.5 * rk + 0.5 * rn)
        t.eq(d2["performance"]["benchmark"]["points"][-1]["index"], bm2, "벤치마크 지수(손 계산)", tol=1e-6)
        pos_178320 = next(p for p in s2["positions"] if p["ticker"] == "178320" and p["account"] == "ACCT_MAIN")
        t.eq(pos_178320["qty"], 137, "12-01 서진시스템 lot1 수량 137(기산분)")
        t.ok(any(p["lot_id"].startswith("T") for p in s2["positions"]), "매수분 새 lot 생성")

        # ── 3일차 (12-02): 매도 1건 (FIFO) ───────────────────────────────
        c3 = dict(c2)
        write_prices(repo, "2026-12-02", "2026-12-02", c3, fx2, (769.80, 27_120.50))
        append_jsonl(repo / "ledger" / "transactions.jsonl", {
            "trade_id": "tx_test_2", "trade_date": "2026-12-02", "recorded_at": "2026-12-02T20:00:00+09:00",
            "account": "ACCT_MAIN", "ticker": "178320", "name": "서진시스템", "market": "KOSDAQ",
            "side": "sell", "qty": 3, "price_local": 34_900, "currency": "KRW",
            "gross_krw": 104_700, "fee_krw": 0, "tax_krw": 0, "net_krw": 104_700,
            "bucket": "semi_equipment_parts", "evidence": None, "note": "단위 테스트용 매도(FIFO)"})
        r = run(repo, "build/settle.py", "--date", "2026-12-02", "--skip-prices", "--no-ots")
        t.ok(r.returncode == 0, f"12-02 정산 종료코드 0 ({r.stderr[-300:]})")
        s3 = json.loads((repo / "snapshots" / "2026-12-02.json").read_text(encoding="utf-8"))
        lots = [p for p in s3["positions"] if p["ticker"] == "178320"]
        t.eq(sum(p["qty"] for p in lots), 136, "12-02 서진시스템 총 136주(139−3)")
        t.ok(all(p["qty"] > 0 for p in lots), "0주 lot 이 남지 않음")
        t.eq(s3["nav"]["nav_krw"], s2["nav"]["nav_krw"], "12-02 종가 동일 → NAV 불변(매매는 NAV 중립)")
        d3 = json.loads((repo / "build" / "derived" / "2026-12-02.json").read_text(encoding="utf-8"))
        t.eq(d3["twr_cum_pct"], d2["twr_cum_pct"], "12-02 누적 TWR 불변", tol=1e-9)

        # ── 4) 휴장 skip · 중복 거부 ────────────────────────────────────
        r = run(repo, "build/settle.py", "--date", "2026-12-02", "--skip-prices", "--no-ots")
        t.ok(r.returncode == 0 and "이미 봉인" in r.stdout, "같은 날짜 재정산은 덮어쓰지 않음")
        write_prices(repo, "2026-12-05", "2026-12-02", c3, fx2, (769.80, 27_120.50))
        r = run(repo, "build/settle.py", "--date", "2026-12-05", "--skip-prices", "--no-ots")
        t.ok(r.returncode == 3, f"휴장(가격 기준일 동일)이면 skip 3 (실제 {r.returncode})")
        t.ok(not (repo / "snapshots" / "2026-12-05.json").exists(), "휴장일 스냅샷을 만들지 않음")

        # ── 5) 미확정 시세 차단 ─────────────────────────────────────────
        bad = [dict(price_row("2026-12-08", "2026-12-08", "000660", "SK하이닉스", "KOSPI", 0)),
               {"date": "2026-12-08", "price_date": "2026-12-08", "ticker": "005930", "close": None,
                "crosscheck": "blocked"},
               {"date": "2026-12-08", "price_date": "2026-12-08", "fx_pair": "USDKRW", "rate": 1350.0}]
        (repo / "ledger" / "prices").mkdir(parents=True, exist_ok=True)
        (repo / "ledger" / "prices" / "2026-12-08.jsonl").write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in bad), encoding="utf-8")
        r = run(repo, "build/settle.py", "--date", "2026-12-08", "--skip-prices", "--no-ots")
        t.ok(r.returncode == 1, f"미확정 시세면 보류 1 (실제 {r.returncode})")
        t.ok(not (repo / "snapshots" / "2026-12-08.json").exists(), "차단 시 스냅샷 미생성")

        # ── 6) 시계열 검증 스크립트 ─────────────────────────────────────
        r = run(repo, "verify.py", "--as-of", "2026-12-02")
        t.ok(r.returncode == 0, f"verify 12-02 통과 ({r.stdout.strip().splitlines()[-1] if r.stdout else ''})")
        out = r.stdout.strip().splitlines()
        if out:
            print("  · " + out[-1])
        r = run(repo, "tools/verify_baseline.py")
        t.ok(r.returncode == 0, "verify_baseline 통과")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return t.report()


if __name__ == "__main__":
    sys.exit(main())

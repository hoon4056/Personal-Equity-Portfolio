#!/usr/bin/env python3
"""일별 종가·환율·벤치마크 수집 (다중 소스 교차검증).

배경
  기산(2026-11-29) 가격은 증권사 앱 화면 캡처에서 옮겨 적었다. 화면값은 대체거래소(NXT)
  시간외 체결가가 섞일 수 있어, 공개 소스의 KRX 정규장 종가와 3종목이 어긋났다
  (11-27 기준 SK하이닉스 1,111,000 vs 1,110,000 · 삼성전자 179,400 vs 179,100 ·
  동운아나텍 20,800 vs 20,850 · 서진시스템 33,450 vs 33,600). 일별 정산은 화면 캡처가
  아니라 공개 소스에서 기계적으로 받아야 재현·검증이 된다.

원칙 (모의펀드 tools/price_sources.py에서 확립한 규칙을 이 저장소용으로 복사)
  1. 종가는 최소 2개 독립 소스에서 받아 교차검증한다.
  2. KRX 정규장 공표 종가 계열(다음금융·Yahoo Finance)이 일치하면 그 값을 확정치로 채택한다.
  3. 네이버 일별시세는 NXT 시간외 포함 계열로 보고, 괴리가 있으면 숨기지 않고 기록한다.
  3-b. 정규장 계열 두 소스가 어긋나면(한 소스가 종가 반영을 늦게 하는 경우) 전체 소스 다수결로 확정하고
       상태를 `confirmed_majority` 로 남긴다. 셋이 모두 어긋나면 보류한다.
  4. 소스 간 괴리가 허용치(기본 0.3%)를 넘으면 그날 정산을 보류(차단)한다. 정규장 종가 계열끼리는 0.05% 안에서
     일치해야 '확정'이고, 그보다 벌어지면 액면분할·배당락 같은 데이터 사고로 본다.
  5. 소스가 1개뿐이면 상태를 'single_source'로 남긴다(정산은 하되 화면에 교차검증 대기).

출력 (compute.py가 읽는 형식과 같은 행 스키마)
  ledger/prices/{date}.jsonl       종목 4 + GOOGL + USDKRW
  ledger/benchmarks/{date}.jsonl   KOSPI200 · NASDAQ100 (기준 지수, 봉인 대상 아님)

사용
  python3 tools/prices.py --date 2026-11-30            # 수집·교차검증·기록
  python3 tools/prices.py --date 2026-11-30 --dry-run   # 기록 없이 확인
  python3 tools/prices.py --date 2026-11-27 --price-date 2026-11-27 --dry-run   # 리허설
  종료코드: 0 확정 / 1 차단·미확보 / 2 수집 실패 / 3 장 마감 전(종가 미발표)
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PRICES = ROOT / "ledger" / "prices"
BENCH = ROOT / "ledger" / "benchmarks"

KST = dt.timezone(dt.timedelta(hours=9))
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")

REGULAR_SOURCES = ("daum", "yahoo")   # KRX 정규장 종가 계열
REFERENCE_SOURCES = ("naver",)        # NXT 시간외 포함 계열
AGREE_PCT = 0.05                      # 소스 일치 판정(0.05%)
MAX_SPREAD_PCT = 0.3                  # 이보다 벌어지면 정산 보류 (2소스가 같은 KRX 피드면 0에 수렴해야 한다)

# 원장 정의 — compute.py/verify.py 가 읽는 종목과 같아야 한다.
KRX = [
    {"ticker": "000660", "name": "SK하이닉스", "market": "KOSPI", "yahoo": "000660.KS"},
    {"ticker": "005930", "name": "삼성전자", "market": "KOSPI", "yahoo": "005930.KS"},
    {"ticker": "094170", "name": "동운아나텍", "market": "KOSDAQ", "yahoo": "094170.KQ"},
    {"ticker": "178320", "name": "서진시스템", "market": "KOSDAQ", "yahoo": "178320.KQ"},
]
US = [{"ticker": "NET", "name": "클라우드플레이어", "market": "NYSE", "yahoo": "NET", "naver": "NET"}]
# 위 두 목록은 원장을 읽지 못할 때 쓰는 기본값이다. 실제 수집 목록은 아래 held_items() 로 원장에서 만든다
# (2026-12-04 알파벳 A 전량 매도·클라우드플레이어 매수 뒤, 종목이 바뀌면 시세 목록도 따라가야 한다).


def _ledger_rows() -> tuple[list[dict], list[dict]]:
    def _load(name: str) -> list[dict]:
        path = ROOT / "ledger" / name
        if not path.exists():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    return _load("holdings_inception.jsonl"), _load("transactions.jsonl")


def held_items(date_str: str) -> list[dict]:
    """원장 기준 그 날짜에 수량이 남아 있는 종목 — 시세를 받아야 하는 목록."""
    lots, tx = _ledger_rows()
    held: dict[str, dict] = {}

    def slot(row: dict) -> dict:
        cur = held.setdefault(row["ticker"], {"ticker": row["ticker"], "name": row.get("name") or row["ticker"],
                                              "market": row.get("market") or "", "currency": row.get("currency") or "KRW",
                                              "qty": 0})
        if row.get("name"):
            cur["name"] = row["name"]
        if row.get("market"):
            cur["market"] = row["market"]
        return cur

    for row in lots:
        slot(row)["qty"] += int(row.get("qty", 0))
    for t in sorted(tx, key=lambda x: (x.get("trade_date") or "", x.get("trade_id") or "")):
        if (t.get("trade_date") or "") > date_str:
            continue
        side = t.get("side")
        slot(t)["qty"] += int(t.get("qty", 0)) * (1 if side == "buy" else -1 if side == "sell" else 0)
    return [v for v in held.values() if v["qty"] > 0]


def krx_items(date_str: str) -> list[dict]:
    items = []
    for h in held_items(date_str):
        if h["currency"] != "KRW":
            continue
        market = h["market"] if h["market"] in ("KOSPI", "KOSDAQ") else "KOSPI"
        items.append({"ticker": h["ticker"], "name": h["name"], "market": market,
                      "yahoo": f"{h['ticker']}.{'KS' if market == 'KOSPI' else 'KQ'}"})
    return items or KRX


def us_items(date_str: str) -> list[dict]:
    items = []
    for h in held_items(date_str):
        if h["currency"] != "USD":
            continue
        market = h["market"] if h["market"] in ("NASDAQ", "NYSE") else "NASDAQ"
        items.append({"ticker": h["ticker"], "name": h["name"], "market": market, "yahoo": h["ticker"],
                      "naver": f"{h['ticker']}.O" if market == "NASDAQ" else h["ticker"]})
    return items or US
INDICES = [
    {"index": "KOSPI200", "name": "코스피200", "currency": "KRW",
     "naver": "KPI200", "yahoo": "^KS200", "role": "BM_A 구성(50%)"},
    {"index": "NASDAQ100", "name": "나스닥100", "currency": "USD",
     "naver": ".NDX", "yahoo": "^NDX", "role": "BM_A 구성(50%, 원화 환산)"},
    {"index": "KOSPI", "name": "코스피", "currency": "KRW",
     "naver": "KOSPI", "yahoo": "^KS11", "role": "비교"},
    {"index": "KOSDAQ", "name": "코스닥", "currency": "KRW",
     "naver": "KOSDAQ", "yahoo": "^KQ11", "role": "비교"},
    {"index": "SP500", "name": "S&P500", "currency": "USD",
     "naver": ".INX", "yahoo": "^GSPC", "role": "비교"},
]


# --------------------------------------------------------------------------- #
# HTTP
# --------------------------------------------------------------------------- #
def _get(url: str, referer: str | None = None, timeout: int = 25, retries: int = 2) -> str:
    headers = {"User-Agent": UA, "Accept": "application/json, text/plain, */*"}
    if referer:
        headers["Referer"] = referer
    last: Exception | None = None
    for attempt in range(max(retries, 3)):
        try:
            req = urllib.request.Request(url, headers=headers)
            return urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8", "replace")
        except Exception as exc:  # noqa: BLE001 — 일시 오류·레이트리밋은 조금씩 늘려 재시도
            last = exc
            if attempt + 1 < max(retries, 3):
                time.sleep(1.5 * (attempt + 1))
    raise last  # type: ignore[misc]


def _fmt(v: float | None, digits: int = 0) -> str:
    return "" if v is None else f"{v:,.{digits}f}"


def _kst_date(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts, KST).date().isoformat()


# --------------------------------------------------------------------------- #
# 소스별 일별 계열 {YYYY-MM-DD: close}
# --------------------------------------------------------------------------- #
def naver_daily(symbol: str, start: dt.date, end: dt.date) -> dict[str, float]:
    url = ("https://api.finance.naver.com/siseJson.naver?"
           f"symbol={urllib.parse.quote(symbol)}&requestType=1"
           f"&startTime={start:%Y%m%d}&endTime={end:%Y%m%d}&timeframe=day")
    raw = _get(url, referer="https://finance.naver.com/")
    out: dict[str, float] = {}
    for day, close in re.findall(r'\["(\d{8})",\s*[\d.]+,\s*[\d.]+,\s*[\d.]+,\s*([\d.]+)', raw):
        out[f"{day[:4]}-{day[4:6]}-{day[6:]}"] = float(close)
    return out


def daum_daily(code: str, pages: int = 2) -> dict[str, float]:
    sym = code if code.startswith("A") else f"A{code}"
    out: dict[str, float] = {}
    for page in range(1, pages + 1):
        url = (f"https://finance.daum.net/api/quote/{sym}/days?"
               f"symbol={sym}&page={page}&perPage=60&pagination=true")
        data = json.loads(_get(url, referer=f"https://finance.daum.net/quotes/{sym}"))
        rows = data.get("data") or []
        if not rows:
            break
        for row in rows:
            out[row["date"][:10]] = float(row["tradePrice"])
    return out


def yahoo_daily(ticker: str, rng: str = "3mo") -> dict[str, float]:
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/"
           f"{urllib.parse.quote(ticker)}?range={rng}&interval=1d")
    data = json.loads(_get(url))
    res = data["chart"]["result"][0]
    out: dict[str, float] = {}
    for ts, close in zip(res["timestamp"], res["indicators"]["quote"][0]["close"]):
        if close is None:
            continue
        out[_kst_date(ts)] = round(float(close), 4)
    # 지수(^KS200 등)는 일별 계열이 비어 있고 최근값만 오는 경우가 있다
    if not out and res["meta"].get("regularMarketPrice"):
        out[_kst_date(res["meta"]["regularMarketTime"])] = round(
            float(res["meta"]["regularMarketPrice"]), 4)
    return out


def naver_latest(symbol: str) -> dict[str, float]:
    """네이버 현재가 API(해외·지수). 최근 체결일 종가만 돌려준다."""
    url = f"https://api.stock.naver.com/{'index' if symbol.startswith('.') else 'stock'}/{symbol}/basic"
    if symbol == "FX_USDKRW":
        url = "https://api.stock.naver.com/marketindex/exchange/FX_USDKRW"
    data = json.loads(_get(url, referer="https://m.stock.naver.com/"))
    close = data.get("closePrice") or data.get("closePriceRaw")
    if close is None:
        raise ValueError(f"네이버 응답에 종가가 없습니다: {list(data)[:6]}")
    day = (data.get("localTradedAt") or data.get("tradedAt") or "")[:10]
    if not day:
        raise ValueError("네이버 응답에 체결일이 없습니다")
    return {day: float(str(close).replace(",", ""))}


def ecb_fx(start: dt.date, end: dt.date) -> dict[str, float]:
    """ECB 기준환율(프랑크푸르트 16:00 CET 고시). 시장 환율·은행 고시와 시각이 다르다."""
    url = (f"https://api.frankfurter.app/{start:%Y-%m-%d}..{end:%Y-%m-%d}"
           "?from=USD&to=KRW")
    data = json.loads(_get(url))
    return {day: float(v["KRW"]) for day, v in (data.get("rates") or {}).items()}


def naver_fx() -> dict[str, float]:
    data = json.loads(_get("https://api.stock.naver.com/marketindex/exchange/FX_USDKRW",
                           referer="https://m.stock.naver.com/"))
    info = data.get("exchangeInfo", {})
    close = info.get("closePrice") or data.get("closePrice")
    day = (info.get("localTradedAt") or info.get("tradedAt") or data.get("localTradedAt") or "")[:10]
    if close is None or not day:
        raise ValueError(f"네이버 환율 응답 해석 실패: {list(data)[:6]}")
    return {day: float(str(close).replace(",", ""))}


def yahoo_fx() -> dict[str, float]:
    return yahoo_daily("KRW=X")


def prev_close(series_list: list[dict[str, float]], price_date: str) -> tuple[str | None, float | None]:
    """확정 종가일 바로 앞 거래일의 종가 — 종목 '당일 변동'의 기준값."""
    days = sorted({d for s in series_list for d in s if d < price_date})
    if not days:
        return None, None
    day = days[-1]
    for s in series_list:
        if day in s:
            return day, s[day]
    return None, None


# --------------------------------------------------------------------------- #
# 교차검증
# --------------------------------------------------------------------------- #
def crosscheck(price_date: str, quotes: dict[str, dict[str, float]],
               agree_pct: float = AGREE_PCT, max_spread_pct: float = MAX_SPREAD_PCT,
               regular: tuple[str, ...] = REGULAR_SOURCES,
               reference: tuple[str, ...] = REFERENCE_SOURCES) -> dict:
    """종가 확정 규칙.

    1) 정규장 종가 계열 2개 이상이 0.05% 안에서 일치 → 그 값을 확정치로 채택.
    2) 정규장 계열끼리 어긋나면(한 소스가 종가 반영을 늦게 하는 경우) **전체 소스 다수결**로 확정하고
       `confirmed_majority` 로 남긴다. 채택한 값들 사이의 괴리가 허용치를 넘으면 채택하지 않는다.
    3) 정규장 계열이 1개뿐이면 그 값을 쓰고 `single_source` 로 남긴다(참고 소스는 차이만 기록).
    4) 어느 경우에도 채택치가 없으면 `blocked` — 그날 정산은 보류한다.
    """
    got = {src: q[price_date] for src, q in quotes.items() if price_date in q}
    warnings: list[str] = []
    if not got:
        return {"close": None, "source": None, "status": "blocked", "sources": {},
                "spread_pct": None,
                "warnings": [f"{price_date} 종가를 어느 소스에서도 받지 못했습니다."]}

    def agree(a: float, b: float) -> bool:
        return abs(a - b) <= max(abs(b) * agree_pct / 100, 1.0)

    closes = sorted(got.values())
    spread = (closes[-1] - closes[0]) / closes[0] * 100 if closes[0] else None
    reg = {k: v for k, v in got.items() if k in regular}
    ref = {k: v for k, v in got.items() if k in reference}

    def spread_of(vals: list[float]) -> float:
        return (max(vals) - min(vals)) / min(vals) * 100 if min(vals) else 0.0

    # 1) 정규장 계열 2개 이상 일치
    if len(reg) >= 2:
        reg_items = list(reg.items())
        base = None
        for i in range(len(reg_items)):
            for j in range(i + 1, len(reg_items)):
                if agree(reg_items[i][1], reg_items[j][1]):
                    base = (reg_items[i][0], reg_items[i][1])
                    break
            if base:
                break
        if base:
            label, value = base
            if len(reg) == len(REGULAR_SOURCES) and label == REGULAR_SOURCES[0]:
                label = "krx"
            for src, val in got.items():
                if src != base[0] and not agree(val, value):
                    warnings.append(f"{src} {_fmt(val, 2)} vs {base[0]} {_fmt(value, 2)} "
                                    f"({val - value:+,.2f}, {(val / value - 1) * 100:+.2f}%) — "
                                    f"{base[0].upper() if label == 'krx' else base[0]} 종가 채택.")
            return {"close": value, "source": label,
                    "status": "krx_priority" if warnings else "confirmed",
                    "sources": got, "spread_pct": round(spread or 0, 4), "warnings": warnings}

    # 2) 전체 소스 다수결 (2개 이상이 서로 일치) — 정규장 계열이 2개 이상일 때만 시도한다.
    #    정규장 계열이 1개뿐이면(환율·지수) 그것을 확정치로 쓰고 상태를 single_source 로 남긴다.
    clusters: list[tuple[float, list[str], list[float]]] = []
    for src, val in got.items():
        for c in clusters:
            if agree(c[0], val):
                c[1].append(src)
                c[2].append(val)
                break
        else:
            clusters.append((val, [src], [val]))
    best = max(clusters, key=lambda c: len(c[1]))
    if len(reg) >= 2 and len(best[1]) >= 2:
        value, srcs, vals = best
        inner = spread_of(vals)
        if inner > max_spread_pct:
            warnings.append(f"다수결 후보 {srcs} 의 괴리 {inner:.2f}% > 허용 {max_spread_pct}% — 채택하지 않는다.")
            return {"close": None, "source": None, "status": "blocked", "sources": got,
                    "spread_pct": round(spread or 0, 4), "warnings": warnings}
        # 다수결 값이 정규장 계열만으로 이뤄졌는지 표시
        all_reg = all(s in regular for s in srcs)
        outliers = [f"{k} {_fmt(v, 2)}" for k, v in got.items() if k not in srcs]
        warnings.append(
            f"소스 불일치 — 다수결 채택: {'·'.join(srcs)} {_fmt(value, 2)}"
            + (f" (불일치: {', '.join(outliers)})" if outliers else "")
            + " · 종가 반영 지연으로 본다.")
        # 제외된 소스가 없으면(=우리가 받은 소스가 전부 일치) 곧 교차검증 완료다.
        status = ("confirmed" if not outliers
                  else ("krx_priority" if all_reg and srcs == list(REGULAR_SOURCES) else "confirmed_majority"))
        label = "krx" if all_reg and srcs == list(REGULAR_SOURCES) else (
            "+".join(srcs) if len(srcs) > 1 else srcs[0])
        if not outliers:
            warnings = []
        return {"close": value, "source": label, "status": status,
                "sources": got, "spread_pct": round(spread or 0, 4), "warnings": warnings}

    # 3) 정규장 계열 1개 → 그 값, 교차검증 미완료
    if len(reg) == 1:
        src, close = next(iter(reg.items()))
        for rsrc, rval in ref.items():
            if not agree(rval, close):
                warnings.append(f"{rsrc} {_fmt(rval, 2)}는 {src} {_fmt(close, 2)}와 "
                                f"{(rval / close - 1) * 100:+.2f}% 차이 — 고시 시각·산정 방식이 달라 참고로만 남긴다.")
        warnings.append(f"확정 소스는 {src} 1개 — 교차검증 미완료.")
        return {"close": close, "source": src, "status": "single_source", "sources": got,
                "spread_pct": round(spread or 0, 4), "warnings": warnings}

    # 4) 채택 가능한 값 없음
    warnings.append("확정 가능한 소스 조합이 없습니다 — 정산 보류.")
    return {"close": None, "source": None, "status": "blocked", "sources": got,
            "spread_pct": round(spread or 0, 4), "warnings": warnings}


# --------------------------------------------------------------------------- #
# 수집
# --------------------------------------------------------------------------- #
def latest_date_with_data(series_list: list[dict[str, float]], not_after: str) -> str | None:
    days = set()
    for s in series_list:
        days |= {d for d in s if d <= not_after}
    return max(days) if days else None


def collect_krx(item: dict, start: dt.date, end: dt.date) -> dict:
    quotes, errors = {}, {}
    for src, fn in (("daum", lambda: daum_daily(item["ticker"])),
                    ("yahoo", lambda: yahoo_daily(item["yahoo"])),
                    ("naver", lambda: naver_daily(item["ticker"], start, end))):
        try:
            quotes[src] = fn()
        except Exception as exc:  # noqa: BLE001 — 소스 장애는 치명적이지 않다
            errors[src] = f"{type(exc).__name__}: {exc}"
    return {"quotes": quotes, "errors": {k: v for k, v in errors.items() if k not in quotes}}


def collect_us(item: dict, start: dt.date, end: dt.date) -> dict:
    quotes, errors = {}, {}
    for src, fn in (("yahoo", lambda: yahoo_daily(item["yahoo"])),
                    ("naver", lambda: naver_latest(item["naver"]))):
        try:
            quotes[src] = fn()
        except Exception as exc:  # noqa: BLE001
            errors[src] = f"{type(exc).__name__}: {exc}"
    return {"quotes": quotes, "errors": {k: v for k, v in errors.items() if k not in quotes}}


def collect_fx(start: dt.date, end: dt.date) -> dict:
    quotes, errors = {}, {}
    for src, fn in (("yahoo", yahoo_fx), ("ecb", lambda: ecb_fx(start, end)),
                    ("naver", naver_fx)):
        try:
            quotes[src] = fn()
        except Exception as exc:  # noqa: BLE001
            errors[src] = f"{type(exc).__name__}: {exc}"
    return {"quotes": quotes, "errors": {k: v for k, v in errors.items() if k not in quotes}}


def collect_index(item: dict, start: dt.date, end: dt.date) -> dict:
    quotes, errors = {}, {}
    try:
        hist = naver_daily(item["naver"], start, end)   # 지수 일별 계열(없으면 최근값 API로 대체)
        if hist:
            quotes["naver"] = hist
        else:
            quotes["naver"] = naver_latest(item["naver"])
    except Exception as exc:  # noqa: BLE001
        try:
            quotes["naver"] = naver_latest(item["naver"])
        except Exception as exc2:  # noqa: BLE001
            errors["naver"] = f"{type(exc).__name__}: {exc} / {type(exc2).__name__}: {exc2}"
    try:
        quotes["yahoo"] = yahoo_daily(item["yahoo"])
    except Exception as exc:  # noqa: BLE001
        errors["yahoo"] = f"{type(exc).__name__}: {exc}"
    return {"quotes": quotes, "errors": {k: v for k, v in errors.items() if k not in quotes}}


# --------------------------------------------------------------------------- #
# main
# --------------------------------------------------------------------------- #
def main() -> int:
    ap = argparse.ArgumentParser(description="일별 종가·환율·벤치마크 수집·교차검증")
    ap.add_argument("--date", required=True, help="정산 기준일 YYYY-MM-DD")
    ap.add_argument("--price-date", default=None,
                    help="종가 기준일 강제 지정(리허설용). 기본은 --date 이하 최근 체결일")
    ap.add_argument("--dry-run", action="store_true", help="기록하지 않고 결과만 출력")
    args = ap.parse_args()

    target = args.date
    tdate = dt.date.fromisoformat(target)
    start = tdate - dt.timedelta(days=20)
    stamp = dt.datetime.now(KST).isoformat(timespec="seconds")
    rc = 0

    price_rows: list[dict] = []
    bench_rows: list[dict] = []
    problems: list[str] = []

    # ── 국내 보유 종목 (원장 기준) ──────────────────────────────
    krx, us = krx_items(target), us_items(target)
    krx_data = {item["ticker"]: collect_krx(item, start, tdate) for item in krx}
    if args.price_date:
        price_date = args.price_date
    elif krx_data:
        price_date = latest_date_with_data([d["quotes"].get("daum", {}) for d in krx_data.values()],
                                           target) or ""
    else:
        price_date = target   # 국내 보유 0 — 해외 종가로 날짜를 정한다
    if not price_date:
        print("[fail] 국내 종가 계열을 하나도 받지 못했습니다.", file=sys.stderr)
        return 2
    if price_date < target and not args.price_date:
        print(f"[guard] {target} 종가는 아직 없습니다(최근 체결일 {price_date}). "
              f"장 마감 뒤 다시 실행하세요.", file=sys.stderr)
        return 3

    print(f"[prices] 정산일 {target} · 종가 기준일 {price_date}")
    for item in krx:
        data = krx_data[item["ticker"]]
        res = crosscheck(price_date, data["quotes"])
        err = {**data["errors"]}
        note = " · ".join(res["warnings"]) or "정규장 계열 일치"
        prev_day, prev_val = prev_close([data["quotes"].get("daum", {}),
                                         data["quotes"].get("yahoo", {})], price_date)
        price_rows.append({
            "date": target, "price_date": price_date, "ticker": item["ticker"],
            "name": item["name"], "market": item["market"], "currency": "KRW",
            "close": res["close"], "source": res["source"], "crosscheck": res["status"],
            "prev_close": prev_val, "prev_close_date": prev_day,
            "change_pct": ((res["close"] / prev_val - 1) * 100) if (res["close"] and prev_val) else None,
            "sources": res["sources"], "spread_pct": res["spread_pct"],
            "fetch_errors": err or None, "note": note, "verified_at": stamp,
        })
        state = res["status"]
        shown = '—' if res['close'] is None else format(res['close'], ',.0f')
        print(f"  {item['ticker']} {item['name']:<8} {shown:>12} "
              f"[{state}] {res['sources']}")
        if res["close"] is None:
            problems.append(f"{item['name']}: {state} — {' '.join(res['warnings'])}")
            rc = max(rc, 1)
        elif state == "single_source":
            rc = max(rc, 1)

    # ── 해외 보유 종목 (원장 기준) ────────────────────────────────
    for item in us:
        data = collect_us(item, start, tdate)
        if args.price_date:
            pdate = args.price_date
        else:
            pdate = latest_date_with_data(list(data["quotes"].values()), target) or price_date
        res = crosscheck(pdate, data["quotes"], regular=("yahoo", "naver"), reference=())
        note = " · ".join(res["warnings"]) or "정규장 종가 일치(프리·애프터 제외)"
        prev_day, prev_val = prev_close(list(data["quotes"].values()), pdate)
        price_rows.append({
            "date": target, "price_date": pdate, "ticker": item["ticker"],
            "name": item["name"], "market": item["market"], "currency": "USD",
            "close": res["close"], "source": res["source"], "crosscheck": res["status"],
            "prev_close": prev_val, "prev_close_date": prev_day,
            "change_pct": ((res["close"] / prev_val - 1) * 100) if (res["close"] and prev_val) else None,
            "sources": res["sources"], "spread_pct": res["spread_pct"],
            "fetch_errors": data["errors"] or None, "note": note, "verified_at": stamp,
        })
        shown = '—' if res['close'] is None else format(res['close'], ',.2f')
        print(f"  {item['ticker']:<8} {item['name']:<8} {shown:>12} "
              f"[{res['status']}] {res['sources']}")
        if res["close"] is None:
            problems.append(f"{item['name']}: {res['status']}")
            rc = max(rc, 1)

    # ── 환율 ───────────────────────────────────────────────────
    fx = collect_fx(start, tdate)
    if args.price_date:
        fx_date = args.price_date
    else:
        fx_date = latest_date_with_data([fx["quotes"].get("yahoo", {})], target) or price_date
    # 원화 환산 기준은 서울외환 매매기준율 계열(네이버 하나은행 고시). 같은 날짜 고시가 있으면 그것을,
    # 없으면 Yahoo 시장 환율을 쓴다. ECB는 시각이 달라 참고로만 남긴다.
    fx_res = crosscheck(fx_date, fx["quotes"], agree_pct=1.0,
                        regular=("yahoo",), reference=("ecb",))
    naver_fx_value = (fx["quotes"].get("naver") or {}).get(fx_date)
    if naver_fx_value is not None:
        fx_res = {**fx_res, "close": naver_fx_value, "source": "naver 고시(하나은행)"}
    price_rows.append({
        "date": target, "price_date": fx_date, "fx_pair": "USDKRW",
        "rate": fx_res["close"], "source": fx_res["source"],
        "crosscheck": fx_res["status"], "sources": fx_res["sources"],
        "source_dates": {src: max(q) for src, q in fx["quotes"].items() if q},
        "spread_pct": fx_res["spread_pct"], "fetch_errors": fx["errors"] or None,
        "note": " · ".join(fx_res["warnings"])
                or "매매기준율(네이버 하나은행 고시)·Yahoo 시장 환율 일치",
        "verified_at": stamp,
    })
    print(f"  USDKRW   {'' if fx_res['close'] is None else format(fx_res['close'], ',.2f'):>12} "
          f"[{fx_res['status']}] {fx_res['sources']}")
    if fx_res["close"] is None:
        problems.append("USDKRW 확정 실패")
        rc = max(rc, 1)

    # ── 벤치마크 ───────────────────────────────────────────────
    for item in INDICES:
        data = collect_index(item, start, tdate)
        if args.price_date:
            idx_date = args.price_date
        else:
            idx_date = latest_date_with_data(list(data["quotes"].values()), target) or price_date
        # 지수는 KRX·거래소 공표값(네이버)을 확정치로 두고 Yahoo 는 대조용으로 남긴다.
        # 장중에 두 소스가 몇 초 차이로 어긋나도 '정산 보류'로 번지지 않게 하기 위해서다.
        res = crosscheck(idx_date, data["quotes"], agree_pct=0.1,
                         regular=("naver",), reference=("yahoo",))
        i_prev_day, i_prev = prev_close(list(data["quotes"].values()), idx_date)
        bench_rows.append({
            "date": target, "price_date": idx_date, "index": item["index"],
            "name": item["name"], "currency": item["currency"], "role": item.get("role"),
            "close": res["close"], "source": res["source"], "crosscheck": res["status"],
            "prev_close": i_prev, "prev_close_date": i_prev_day,
            "change_pct": ((res["close"] / i_prev - 1) * 100) if (res["close"] and i_prev) else None,
            "sources": res["sources"], "spread_pct": res["spread_pct"],
            "fetch_errors": data["errors"] or None,
            "note": " · ".join(res["warnings"]) or "지수 종가 일치", "verified_at": stamp,
        })
        print(f"  {item['index']:<9} {'' if res['close'] is None else format(res['close'], ',.2f'):>12} "
              f"[{res['status']}] {res['sources']}")
        if res["close"] is None:
            # 참고 지수는 없어도 정산을 막지 않는다(판정에 쓰지 않기 때문).
            if item.get("role") == "비교":
                print(f"  (참고) {item['index']} 미확보 — 정산에는 영향 없음")
            else:
                problems.append(f"{item['index']} 확정 실패")
                rc = max(rc, 1)

    if problems:
        print("\n[주의] 확정하지 못한 항목:")
        for p in problems:
            print("  -", p)

    if args.dry_run:
        print("\n[dry-run] 기록하지 않았습니다. (--dry-run 제거 시 ledger/prices·ledger/benchmarks에 기록)")
        return rc

    def write_jsonl(path: Path, rows: list[dict]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows),
                        encoding="utf-8")
        try:
            shown = path.relative_to(ROOT)
        except ValueError:
            shown = path
        print(f"[write] {shown} · {len(rows)}행")

    write_jsonl(PRICES / f"{target}.jsonl", price_rows)
    write_jsonl(BENCH / f"{target}.jsonl", bench_rows)
    return rc


if __name__ == "__main__":
    sys.exit(main())

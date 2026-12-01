# 이동훈 · 개인 계좌 운용 기록 (Donghoon Lee — Personal Equity Record)

실제 계좌(종합 · CMA · ISA)의 운용 기록을 공개하는 정적 사이트입니다.
화면의 모든 숫자는 원장(`ledger/`)에서 스크립트로 다시 계산되고, 원장과 일별 스냅샷은
OpenTimestamps로 시점이 기록됩니다. 계산 전 과정은 `verify.py` 한 번으로 재현됩니다.

- 기산일 **2026-11-29** · NAV **1,000.00**
- 라이브 **https://hoon4056.github.io/Personal-Equity-Portfolio/** · 저장소 **hoon4056/Personal-Equity-Portfolio** (`main` = 원장·검증, `gh-pages` = 사이트)
- 가격 기준 **2026-11-27 종가** (11-29은 일요일 휴장)
- 통화 **KRW** · 기준 **순보수(Net of Fees)**
- 기산 시점 총 운용자산 **20,436,293원** (주식 19,097,294 · 현금·CMA 1,338,999) — v2, KRX 정규장 확정 종가 기준
- 투자 권유가 아닙니다. GIPS를 준수한다고 주장하지 않습니다.

> 이 저장소는 모의펀드 기록(`equity-research-portfolio`)과 **코드·데이터·커밋 이력을 공유하지 않습니다.**
> 같은 이름의 도구 모듈(`tools/timestamp.py`)은 복사해 왔고 import로 연결하지 않았습니다.

## 검증 (한 번에)

```bash
python3 build/settle.py --date 2026-11-30        # 시세 수집 → 정산 → 검증 → 해시 체인 → OTS → (--publish)
python3 verify.py --as-of 2026-11-30 --require-seal   # 원장 → 스냅샷 → 파생 → 화면 → OTS (738건)
python3 tools/verify_baseline.py                 # 증권사 화면 캡처와 1원 대조 + v1/v2 차이 (126건)
python3 tools/test_engine.py                     # 가상 날짜로 TWR·벤치마크·당일변동 단위 테스트 (35건)
python3 tools/timestamp.py verify snapshots/2026-11-29.json --ots audit/ots/2026-11-29.json.ots
```

일별 정산은 손으로 숫자를 넣지 않는다. `tools/prices.py`가 그날 종가·환율·지수를 2개 이상 소스로
교차검증해 `ledger/prices/{날짜}.jsonl`에 남기고, `compute.py`가 보유·예수금을 원장에서 재구성해
TWR·NAV·기여도·당일 변동을 만든다. 확정되지 않은 시세(괴리 0.3% 초과·미확정)면 그날 정산을 보류하고,
휴장일이면 새 스냅샷을 만들지 않는다. 정규장 종가 계열 두 소스가 어긋나면(한 소스가 종가 반영을 늦게 하는 경우)
전체 소스 다수결로 확정하고 상태를 `confirmed_majority` 로 남긴다 — 채택값끼리 0.3% 넘게 벌어지면 채택하지 않는다.

## 기산 스냅샷 정정 (v1 → v2)

기산 스냅샷은 두 번 봉인됐다. v1은 증권사 앱 화면값(대체거래소 NXT 시간외 체결가 포함)으로 평가했고,
v2는 같은 시점을 **KRX 정규장 확정 종가**로 다시 평가했다(NAV 20,415,393 → 20,436,293, +20,900원 / +0.10%).
v1 파일과 그 OTS 증명(비트코인 블록 #978059)은 지우지 않고 `snapshots/superseded/`·`audit/ots/superseded/`에
보존했으며, v2의 `prev_hash`가 v1 객체 해시를 잇는다. 종목별 차이는 `data/snapshot_revisions/2026-11-29.json`과
사이트 `/ips`의 '기산 스냅샷 정정' 블록에 있다.

`verify.py`는 화면(HTML)까지 대조하므로 `site/`가 필요하다. `main`에는 `site/`를 넣지 않으므로,
clone한 직후에는 `python3 build/build.py`로 한 번 빌드하거나(Chromium 필요), 숫자만 대조하려면
`python3 build/compute.py --seal`로 원장 → 스냅샷 해시를 확인한다(이 경로는 원장·규칙만 있으면 된다).

개인정보 검사는 실제 값을 코드에 적지 않는다. 휴대전화·계좌번호 형식은 패턴으로 찾고,
부대명·지명 목록은 로컬 전용 파일 `.privacy_terms.local.json`에서만 읽는다(공개 저장소에는 없다).
파일이 없으면 범주 패턴만 적용되며 검사 건수는 같다.

## 구조

```
ledger/            체결·기산 보유·가격·환율 (append-only)
  holdings_inception.jsonl   기산 전 보유 6개 lot (체결일 미기록 — 소급하지 않음)
  transactions.jsonl         기산 이후 체결 (현재 0행)
  cash_flows.jsonl           입출금·배당·이자 (현재 0행)
  prices/{날짜}.jsonl        종가 4종 + GOOGL + USD/KRW (+ 직전 거래일 종가 = 당일 변동 기준)
  benchmarks/{날짜}.jsonl    KOSPI200 · NASDAQ100 · KOSPI · KOSDAQ · S&P500
meta/              규칙(IPS v1.0)·벤치마크·계좌·thesis·회고·공시 문구·증빙 해시
  ips.json                   현재 투자 원칙 v1.0 (비중·섹터 상한 없음)
  ips/ips-v0.1.json          v0.1 초안 보관본 (해시 그대로, OTS 증명 유지)
snapshots/         일별 스냅샷 (해시 체인, prev_hash로 연결)
audit/ots/         OpenTimestamps 증명(.ots) + manifest (버전별 IPS 포함)
audit/reviews/     제미나이 3회 크로스체크 회차 기록 (내부 검토문 — 공개 저장소에 넣지 않음)
data/              증권사 화면 캡처를 옮긴 베이스라인 (1원 대조용)
build/
  common.py        파일 IO·표준 JSON·sha256·표시 형식
  compute.py       원장 → 스냅샷 → 파생 데이터 (숫자를 만드는 유일한 곳)
  render.py        파생 데이터 → 정적 HTML
  factsheet_html.py 팩트시트 A4 1장 HTML (공시체 레이아웃 — render.py가 호출)
  factsheet_pdf.py site/factsheet.html → A4 1장 PDF (Chromium, 인쇄 미디어 고정)
  fonts.py         Pretendard 서브셋 생성(화면 글자만) → site/assets/fonts/
  seal.py          스냅샷·IPS를 OTS 캘린더에 제출
  settle.py        일별 정산 원스톱(시세 → 계산 → 검증 → 봉인 → 배포)
  reseal.py        기산 스냅샷 정정(v1 보존 + 사유 기록 + 새 봉인)
  build.py         위 단계를 순서대로 실행
  assets/          site.css · site.js · factsheet.css · fonts/PretendardVariable.woff2(원본)
site/              빌드 산출물 (main에는 커밋하지 않고 gh-pages 브랜치 루트로 배포)
verify.py          전 구간 재검산
tools/             timestamp.py(OTS) · verify_baseline.py · screens.py(렌더링 검수)
shots/             데스크톱 1280 · 모바일 390 스크린샷
```

## 빌드

```bash
python3 build/build.py            # compute → render → fonts → factsheet.pdf → verify
python3 build/seal.py             # OTS 제출 (네트워크, 새 스냅샷이 생겼을 때)
python3 build/seal.py --upgrade   # 며칠 뒤 비트코인 블록 attestation 승격
python3 tools/screens.py          # 데스크톱 1280·모바일 390 스크린샷
```

스크린샷 검수는 `python3 tools/screens.py` (Chromium 필요). 팩트시트 PDF는 `site/factsheet.pdf`.

서체는 Pretendard(OFL) 한 벌이다. 원본 `build/assets/fonts/PretendardVariable.woff2`(2.0MB)를 두고,
`build/fonts.py`가 화면에 실제로 쓰인 글자만 남긴 서브셋(약 105KB)을 `site/assets/fonts/`에 만든다.
새 문구로 글자가 늘어나도 서브셋은 빌드마다 다시 만들어진다.

## 화면 설계 (2026-11-29 전면 리디자인)

운용자 피드백("진짜 PE나 증권사 사이트 포트폴리오처럼")에 따라 **내용·숫자·IA는 그대로 두고 디자인만**
글로벌 PE/자산운용사 문법으로 다시 지었다. 레퍼런스는 Pershing Square(잉크 히어로·KPI 밴드),
Blackstone(대형 제목·헤어라인), KKR(오픈 지표 그리드), Oakmark(티커 배지·메타 스트립)의 실측 화면이다.

- **팔레트**: warm alabaster 지면 `#F7F6F1` · 딥 포레스트 잉크 `#0E211B` · 브라스 `#8A6A30`
  (다크: `#070A09` / `#111815` / `#C3A263`). 채도 높은 색은 손익과 브라스에만 쓴다.
- **서체**: Pretendard 한 서체로 통일(가변 45~920). 제목 SemiBold·Bold 에 조인 자간(-0.025~-0.035em),
  수치(43px NAV·KPI·표)는 `tabular-nums`. 영문 소제목·티커만 모노로 둔다. `build/fonts.py`가 화면 글자만 서브셋한다
  (원본 `PretendardVariable.woff2` 2.0MB, OFL).
- **구조**: 좌측 사이드바를 없애고 2단 상단 헤더(유틸리티 스트립 34px + 기관 내비 66px)로 바꿨다.
  히어로는 잉크 풀블리드 + Pretendard Bold 제목 + 헤어라인 메타 스트립 + 4열 KPI 밴드, 그 아래 웜 스톤 밴드에
  원금 대사(투입원금 + 평가손익 + 현금 = NAV)를 한 줄로 둔다.
- **본문 리듬**: 섹션은 `288px(제목·설명) : 1fr(데이터) + 56px gap` 비대칭 편집 그리드, 상단 1px 실선.
  카드 대신 상단 헤어라인 + SemiBold 소제목을 쓰고, 표는 세로 테두리 없이 헤더 하단 실선 하나만 둔다.
- **모바일 390px**: 54px 헤더 + 히어로 + KPI 2×2 + 하단 5탭 바(활성 탭 브라스 2px 상단선).
  표는 가로 스크롤 + 첫 열 고정, 종목 목록은 카드형 리스트로 대체한다.
- **NAV 지수 노출(2026-12-01)**: 제목 아래에 `NAV 지수`(36px, 기산 1,000.00 대비)를 두어 현재 지수를 첫 화면에서
  바로 읽게 하고, `Cumulative TWR` 카드와 차트 머리글에도 같은 값을 한 번씩 더 둔다. 지수 = 1,000 × (1 + 누적 TWR).
- **누적 수익률 차트(2026-12-01)**: 축 눈금·날짜·끝점 값은 HTML 텍스트(px 고정)로 얹고, 선만 0~100 정규화
  SVG(`preserveAspectRatio="none"` + `vector-effect="non-scaling-stroke"`)로 그린다. viewBox 축소로 390px에서
  눈금이 4~5px로 뭉개지던 문제를 없앴다. Y축은 1·2·2.5·5·10 눈금(예: 1,000·1,020·1,040·1,060·1,080),
  기산 1,000.00은 브라스 점선, 면적은 기준선까지만 칠한다. 터치·호버 시 날짜별 NAV 지수·수익률·NAV 금액 툴팁.
- 토글(라이트/다크, 한국식/글로벌 손익 색)은 그대로 두고 새 팔레트에 맞춰 다시 칠했다.

## 팩트시트 (`/factsheet.pdf`)

A4 1장. 국내외 운용사 팩트시트(iShares·BlackRock·미래에셋)의 문법을 따른다.

- 위에서부터 `투자 목적 → 운용 방침 → 수익률 → 월별 → 보유 종목 → 운용 기록 → 비용·세제`(좌),
  `핵심 지표 → 섹터 배분 → 통화 노출 → 계좌 → 리스크 → 검증`(우), 하단에 산출 기준 7항·유의사항.
- 문장은 공시체(명사형·단정)다. `∼한다`·`∼합니다` 같은 설명투를 쓰지 않는다.
- 모든 숫자는 파생 데이터에서 문자열로만 옮긴다. 팩트시트에 손으로 적은 숫자는 0개이며
  `verify.py`가 종목·계좌·섹터·통화 분해까지 1:1로 대조하고 PDF 1장 여부까지 검사한다.
- 화면(모바일 390px)에서는 고정 폭을 한 단으로 풀어 읽고, 인쇄는 A4 1장 그대로다.

### 제미나이 3회 크로스체크 (정기·수시 빌드 규칙)

팩트시트나 공시 문구를 바꾸는 빌드에서는 아래를 **반드시** 거친다. 사용자 지시(2026-11-29):
"절대 오류는 없어야 하고, 그러므로 제미나이랑 항상 3회에 걸쳐서 크로스체크해."

1. **1회차 — 초안 비평**: 팩트시트 이미지 + 수치·계산식·공시 문구 전문을 제미나이에 올려
   치명/중간/경미로 나눈 지적을 받고 즉시 수정한다.
2. **2회차 — 교차검증**: 수정본 + 웹 페이지 수치(NAV·비중·기여도·환율 분해·IPS 문구)를 함께 올려
   단위·분모·반올림 불일치 0건을 확인하고, 1회차 지적의 반영 여부를 항목별로 판정받는다.
3. **3회차 — 최종 판정**: 최종본으로 숫자·문구·디자인·공시를 통과/미통과로 판정받는다.
   미통과 항목은 고친 뒤 다시 3회차를 돌린다.

회차 기록은 `audit/reviews/`에 남긴다(세션 링크·지적·반영·판정).

## 숫자의 규칙

- 수익률: 일별 연결 TWR, 순보수. 12개월 미만은 연율화하지 않는다.
- 비중: 총 운용자산(현금 포함) 대비. 기여도: 투입원금 대비. 두 값의 분모가 다르다.
- 집중도는 **통합 종목** 기준(같은 종목이 두 계좌에 있어도 한 종목).
- 해외 종목은 주가효과와 환율효과를 분리한다(알파벳 A: 주가 −82,818 · 환율 +5,861 · 합계 −76,957원).
- IPS v1.0(2026-11-29 운용자 확정): **비중·섹터 상한 없음**. Top1·Top3·반도체·현금 비중은 상한이 아니라
  리스크 모니터링 지표로 매일 공시한다. 무레버리지(현물 100%), 신규 매수 전 thesis 사전 기록,
  −25% 도달 시 강제 손절 대신 가설 재검토 메모.
- v0.1 초안의 정량 한도(단일 35%·Top3 70%·반도체 80%·현금 0~10%)는 폐지했고, 초안은 해시 그대로 보관한다.

## 공개 범위

- 공개: 이름, 종목·수량·평단·평가액·수익률·비중·기여도, 투자 논리(작성분), 회고, 규칙.
- 비공개: 휴대폰 번호, 전체 계좌번호(끝자리만 `종합 *-0` 형식), 증권사 명세서 원본(sha256만 공개),
  부대·주둔지·보직. 증빙 스크린샷도 원본 비공개(sha256만, `meta/evidence.json`).

## 아직 남은 일

1. 종목별 투자 논리 3축 작성 — 기산 전 보유분이라 소급 작성하지 않음(개시 이후 매수부터 사전 박제).
2. 첫 거래일(2026-11-30) 종가부터 벤치마크 시계열 수집(`ledger/prices/`, 벤치마크 종가 소스).
3. 월말 잔고증명서 sha256 공개(월말+1일).
4. OTS 비트코인 블록 승격 확인(`python3 build/seal.py --upgrade`).

## 배포

- 공개 저장소·GitHub Pages 연결 완료(2026-11-29). 모의펀드 저장소(`equity-research-portfolio`)와
  코드·데이터·커밋 이력을 공유하지 않는다.
- `main`에는 원장·규칙·검증 코드만 올린다. `site/`는 `gh-pages` 브랜치 루트로만 배포하고(`.nojekyll` 포함),
  `audit/reviews/`·내부 초안·로컬 개인정보 목록은 올리지 않는다(`.gitignore`).

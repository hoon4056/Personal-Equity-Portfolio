# 외부 벤치마킹 리서치 — 실전 투자 포트폴리오 공개 사이트

조사일: 2026-11-29 (KST) · 조사자: 피클 (백그라운드 작업)
목적: "스펙으로 바로 쓰기 좋은 체계적 포트폴리오"의 필수 구성요소를 기관·개인 사례에서 도출해 `architecture.md` 설계에 반영.

> 이 문서는 설계 근거 기록이다. 사이트에 그대로 옮길 글이 아니며, 인용한 수치는 각 출처의 표기 기준(기준일·통화·순/총)을 그대로 따랐다.

---

## 0. 한 장 요약

기관·개인 사례를 가로질러 반복해서 등장하는 것은 **"무엇을 들고 있는가"보다 "어떤 규칙으로, 어떤 기준일의, 어떤 계산으로, 누가 검증할 수 있게" 보여주는가**였다.

| 반복되는 요소 | 기관 사례 | 개인 사례 | 우리 설계 반영 |
|---|---|---|---|
| 기준일(as of) + 통화 + 총/순 기준 명시 | 전부 | 전부 | 표지·모든 표 상단 고정 |
| 기간별 수익률 표(1M/3M/YTD/1Y/3Y/5Y/개시 이후) | 전부 | Arnav, Michal | `/performance` 기간표 |
| 벤치마크 병기 + 벤치마크 설명 | 전부 | 전부 | 복합 벤치마크 + 설명문 |
| 보유 종목 가중치 표(상위 10종목 %) | 전부 | Arnav, AEA | `/holdings` 표 |
| 섹터 배분(펀드 vs 지수 vs 차이) | BG, Oakmark | AEA(버킷) | `/attribution` |
| 현금을 하나의 '포지션'으로 표시 | BG(1.42%), Oakmark(5.7%) | Arnav(Cash 5.7%) | 현금 미확인 항목을 명시적으로 노출 |
| 매니저·운용역 소개와 재임 기간 | BG, Oakmark | 전부 | `/about` |
| 비용·회전율·종목 수 같은 '운용 성격' 지표 | BG(active share 89%, turnover 26%, 37 stocks), Oakmark(P/E 11.6x, turnover 63%, 56 holdings) | AEA(bucket, IPS caps) | 운용 지표 블록 |
| 사전에 쓴 규칙(IPS)·준수 원장 | GIPS 정신 | AEA IPS + Compliance Ledger | `/ips` + 자동 준수 점검 |
| 틀린 것의 기록 | Oakmark 분기 코멘터리(기여·차감 섹터) | AEA "What I Got Wrong" | `/journal` 회고 |
| 긴 공시·면책 문구 | 전부(수백 단어) | 전부 | `/method` + 푸터 |

---

## 1. 기관 팩트시트 해부

### 1-1. Baillie Gifford (Worldwide Long Term Global Growth Fund B, 2026-10 기준)

실제 PDF에서 확인한 구성 순서:

1. **Fund objective / Investment proposition** — "무엇을, 어떤 기간 관점으로, 무엇을 이기려는가" 3~4문장.
2. **Fund facts 표** — 운용역 3인, 설정일(2016-08-10), 펀드 규모($3,562.3m), 지수(MSCI ACWI), Active share 89%, 연간 회전율 26%, 종목 수 37(가이드 30~60), 구조(Irish UCITS), 기준통화(USD), 결산월.
3. **Performance overview** — 기간표(1M/3M/YTD/1Y/3Y/5Y/10Y/개시 이후) + **연도별 discrete 성과 막대**(최근 5년, 지수 병기).
4. **Top ten holdings** — 종목·% of total assets, "Top ten은 월말, 전체 목록은 분기말"이라는 주기 공시.
5. **Sector / Geography** — 펀드 %, 지수 %, 차이(%p) 3열.
6. **각주** — "Source: Baillie Gifford & Co, MSCI. As at 31 October 2026. US dollars. Net of fees." / "Past performance does not predict future returns."

> 시사점: 기관 팩트시트의 절반은 **숫자가 아니라 숫자의 조건**(기준일·통화·순보수·산출 주기)이다. 우리 사이트가 "AI가 만든 티"를 벗는 지점도 여기다.

### 1-2. Oakmark Fund (2026-09-30 기준 팩트시트)

1. **Description** + Morningstar category.
2. **Fund facts** — 종목 수 56, 총순자산 $23.4B, 가중평균 시총 $251.6B, P/E 11.6x, P/B 1.9x, Active share 88.3, Turnover 63%, ROE 17.6% → **밸류에이션·품질 지표를 펀드 수준에서 제시**.
3. **Average annualized total returns** — 클래스별(QTD/YTD/1/3/5/10년/개시 이후) + **S&P 500과 Russell 1000 Value 두 벤치마크** + 보수율.
4. **Top 10 holdings** — 합계 27.0%, **Cash 5.7%를 목록 첫 줄에 포함**.
5. **Portfolio managers** — 이름·CFA·입사연도.
6. **Sector allocation**.
7. 하단 1,500단어급 공시 — 과거성과 면책, 세후 수익률, 연계 성과(linked performance) 설명, 보수 기준일.

### 1-3. Pershing Square (분기 주주서한·연간 투자설명회)

- **8~12개 핵심 종목**에 집중하며, "high-quality, durable growth companies"라는 문장으로 철학을 먼저 고정.
- 분기 서한의 핵심 표: 종목별 **YTD/Q3 주가성과 + NTM P/E + 추정 3~5년 EPS CAGR**, 신규 진입 종목 각주, 가중평균 행, 지수 행 비교.
- 특수 상황(Howard Hughes, Fannie/Freddie)은 **별도 섹션으로 분리**하고 "N.M.(not meaningful)"로 정직하게 표기.
- "집중 전략은 본질적으로 변동성이 크다"고 스스로 먼저 밝힌 뒤 "margin of safety" 원칙을 제시.

> 시사점: 종목 카드에 **추정 배수와 성장률 가정을 표로** 넣으면 "왜 이 가격에 샀는가"가 한 줄로 증명된다. 5~6종목 계좌에는 이 방식이 Brinson 분해보다 훨씬 강하다.

---

## 2. GIPS 2020 — 무엇을 차용하고, 무엇을 표방하지 않을 것인가

GIPS(Global Investment Performance Standards, CFA Institute) 2020 판에서 확인한 요건:

- 최초 준수 주장 시 **최소 5년**(운용사 존속 기간이 5년 미만이면 설정 이후) 성과를 제시해야 하고, 이후 매년 1년씩 추가해 **최소 10년**까지 쌓아야 한다(4.A.1.a, 1.A.3).
- 각 연도 수익률, 벤치마크 수익률, 기말 복합 자산, 내부 분산도, **월간 수익률 기준 3년 연율화 표준편차**를 제시(4.A.1).
- **총보수(gross)/순보수(net) 여부, 통화, 벤치마크 설명, 복합(composite) 설명, 수수료 일정**을 공시(4.C.3~4.C.11).
- 준수 문구는 정해진 문장만 사용하며, 검증(verification)을 받지 않았다면 **"has not been independently verified"**를 반드시 넣어야 한다(4.C.1.c).

**결론: 개인 계좌는 GIPS를 표방할 수 없다.** 복합(composite)·운용사 정의·제3자 검증이 없고, 5년 미만이기 때문이다. 표방하면 오히려 신뢰를 잃는다.

대신 **GIPS의 정신만 차용**한다:
1. 시간가중수익률(TWR)로 현금흐름 효과를 제거하고,
2. 기준일·통화·순/총 기준·벤치마크 설명을 항상 붙이고,
3. 기간별 표를 **빠짐없이(체리피킹 없이)** 제시하며,
4. "우리는 GIPS를 준수한다고 주장하지 않는다"는 문장을 방법론 페이지에 고정한다.

---

## 3. 리서치 커뮤니티의 '피치' 구조 — 종목 카드의 표준

**Value Investors Club (VIC)**: 가입 심사는 오직 1,000~2,000단어 분량의 투자 아이디어 문서로만 하고(회원 250명 상한, 합격률 약 6%), 배경·과거 수익률은 심사 요소가 아니다. 통과한 글들의 공통 구조는 다음과 같다.

1. 사업 개요(무엇으로 돈을 버는가)
2. **차별적 인식(variant perception)** — 시장이 무엇을 오해했고 왜 아직 가격에 반영되지 않았는가
3. **촉매(Catalysts)** — 번호를 붙여 구체적으로
4. **리스크와 완화책** — "thesis를 진짜로 위협하는 곰의 논리"를 스스로 세우고 반박
5. 밸류에이션(가정과 근거를 수치로)

SumZero·Seeking Alpha의 공개 피치도 같은 5단 구조를 쓴다.

> 시사점: 종목 페이지는 "왜 샀나"가 아니라 **"내가 틀렸다면 어떤 증거가 먼저 나타나는가"**까지 써야 한다. 이것이 개인 사이트와 '주식 추천 블로그'를 가르는 선이다.

---

## 4. 개인 트랙레코드 사이트 사례 (실제 페이지 확인)

### 4-1. AEA Capital Research (aeacapitalresearch.com) — 학생, 2022년 $500 시작

- 표지: **"Discipline, with receipts."** + 기준일(2026-11-24 종가) + 핵심 4수치(총수익, 종목 수, 규칙 준수, 코어:투기 비율).
- 별도 페이지: **IPS(Investment Policy Statement)**, Performance(**TWR, 입금 제거**), Holdings(**수량·평단 공개**), **Compliance Ledger(IPS 상한을 실제 포트폴리오와 대조, 위반까지 표시)**, Coverage Book(**종목별 one-pager: bull/base/bear/valuation/risks**), **What I Got Wrong(월간 회고)**, Tear Sheet, Catalyst Calendar, Decision Memo.
- 문장 톤: "4년은 실력을 증명할 시간이 아니다. 다만 쓸 만한 실수 더미를 모으기엔 충분했다." → 짧은 트랙레코드의 약점을 **먼저 인정**해 신뢰를 얻는다.
- 데이터 한계도 명시: "공개 종가 vs 공개 매입단가 비교이며, 현금흐름 조정 계좌수익률이 아니다."

### 4-2. Arnav Khurana (arnavkhurana.com) — 투자은행 재직, QQQ 벤치마크

- 첫 화면 4수치: **TWR +40.2% / Alpha vs QQQ +27.3pp / Sharpe 0.707 / IR 0.589**, 바로 아래 "mark-to-market, time-weighted returns on a personal account. 과거 성과는 미래를 보장하지 않음. 투자 조언 아님."
- **Mandate & Strategy**: 롱온리, FIFO 30일 최소 보유, QQQ 대비 연간 초과, 단일종목·섹터 제약 없음, 레버리지 사용 방식까지 문서화 → IPS 역할.
- **Returns**: 기간 블록마다 지표표(연변동성·MDD·Sharpe·Sortino·IR·벤치 대비 월 승률), NAV vs QQQ 차트, **낙폭 차트**, 월별 TWR 막대, **월별 상세표(현금·포지션·총NAV·순현금흐름·포트·QQQ·초과)**.
- **Current Holdings 표**: 티커·설명·수량·평단·비중·유형, Cash 5.7% 포함, 비고에 "NVDL 50주 축소(@82.21)"처럼 **매매 행동을 표 하단에 기록**.

### 4-3. 그 외

- **Michal Hlavačka**: eToro 공개 트랙레코드 인용(+977%, 연 42.2%), 월별 누적수익 표 vs S&P 500, "출처: BullAware, eToro data, as of 13 Nov 2026"처럼 **데이터 출처를 숫자 옆에** 붙인다.
- **Luke Schindler**: 포지션을 "Active / Watchlist / Exited / Losses"로 분류한 **케이스 스터디 카드**(매입단가·진입일 노출).
- **Anuj Anand**: 표지에 **음수 수익률(-2.8% YTD)을 그대로** 노출. 이게 오히려 신뢰를 만든다.

---

## 5. 한국 금융 UI 벤치마크 — 토스

- **토스 프로덕트 산스**: 숫자를 UI의 1급 요소로 보고 만들었다. 자릿수 비교가 필요한 큰 수·실시간 변동 수치는 **고정폭(tabular) 숫자**, 단독으로 크게 쓰는 금액은 가변폭. 퍼센트·쉼표·플러스마이너스·화살표 같은 기호를 "아이콘처럼" 재설계.
- **토스증권 UX 분석(PlusX, 2021)**: 사용자의 3대 불만이 ① 수익률만 보이고 **총자산 금액을 알 수 없다** ② 포트폴리오 현황을 **한눈에** 파악하기 어렵다 ③ 관심종목이 많아지면 한 번에 못 본다. 개선안의 핵심이 **금액 노출 토글(첫 진입은 수익률만, 토글로 금액 공개)**, **섹터 그룹핑**, 보유/관심 탭 분리였다.
- **토스 UX 법칙 정리**: 힉의 법칙(선택지 과다 → 인지 부하), 밀러의 법칙(7±2 청킹), 피츠의 법칙(터치 영역 8dp 이상 간격), 심미적 사용성 효과.

> 시사점: ① 첫 화면은 **총액과 수익률을 동시에**, ② **금액 공개 토글**은 한국 금융앱의 표준 관행이므로 우리 "공개 범위" 스위치와 잘 맞는다, ③ 섹터 그룹핑은 5~6종목에도 유효(메모리/장비·부품/플랫폼).

---

## 6. 도출된 필수 구성요소 체크리스트 (20)

| # | 요소 | 근거 | 채택 |
|---|---|---|---|
| 1 | 기준일·통화·총/순보수 기준을 표지와 모든 표에 | BG, Oakmark, GIPS 4.C.9 | ✅ |
| 2 | 기간별 수익률 표(1M~개시 이후) + 연도별 discrete | BG, Oakmark | ✅ |
| 3 | 벤치마크 병기 + 벤치마크 설명 | GIPS 4.C.5 | ✅ |
| 4 | TWR(현금흐름 제거) + 순입금·총투입원금 명시 | AEA, Arnav, GIPS | ✅ |
| 5 | 보유 종목 표(수량·평단·비중·수익률) | 전부 | ✅ |
| 6 | 현금을 포지션으로 표시 | BG, Oakmark, Arnav | ✅ (미확인 시 '미확인') |
| 7 | 섹터/버킷 배분 + 벤치마크 대비 차이 | BG, Oakmark | ✅ |
| 8 | 종목별 thesis·촉매·리스크·밸류에이션 one-pager | VIC, AEA, Pershing | ✅ |
| 9 | 사전 규칙(IPS) + 개정 이력 | AEA, GIPS 정신 | ✅ |
| 10 | 규칙 준수 원장(위반 포함) | AEA | ✅ |
| 11 | "내가 틀린 것" 회고 | AEA | ✅ |
| 12 | 회전율·평균 보유기간·종목 수 등 운용 성격 지표 | BG, Oakmark | ✅ |
| 13 | 리스크 지표(MDD·변동성·Sharpe·Sortino·IR·Beta)와 **표본 부족 라벨** | Arnav | ✅ |
| 14 | 월별 상세표(현금흐름 컬럼 포함) | Arnav | ✅ |
| 15 | 운용역 소개·운용 제약(환경) | BG, Oakmark, Arnav | ✅ |
| 16 | 데이터 출처·산출식 공개 페이지 | Michal, AEA, GIPS 4.C.16 | ✅ |
| 17 | 암호학적 시점 증명(OTS) + 지연 공시 | 자체 구축(모의펀드) | ✅ |
| 18 | 음수·실패를 숨기지 않는 표기 | Anuj, AEA | ✅ |
| 19 | 금액 공개 토글(수익률만 보기) | 토스증권 UX | ✅ |
| 20 | 긴 면책·방법론 문구(투자권유 아님, 과거성과 한계) | 전부 | ✅ |

---

## 7. 출처

- GIPS 2020 Standards for Firms (PDF): https://www.gipsstandards.org/wp-content/uploads/2021/03/2020_gips_standards_firms.pdf
- GIPS Standards Handbook for Firms (1.A.3, 4.A.1 해설): https://stage.gipsstandards.org/standards/gips-standards-for-firms/gips-standards-handbook-for-firms/
- Baillie Gifford Worldwide Long Term Global Growth Fund B 팩트시트(2026-10): https://media.bailliegifford.com/mws/i2qdhbwj/20261106141220-baillie-gifford-worldwide-long-term-global-growth-fund-b-class-factsheet-1026.pdf
- Baillie Gifford Global Alpha Equities Fund(보유·섹터 표): https://www.bailliegifford.com/en/usa/institutional-investor/funds/baillie-gifford-global-alpha-equities-fund/
- Oakmark Fund 팩트시트(2026-09-30): https://oakmark.com/wp-content/uploads/sites/3/documents/MXFundFactSheet.pdf
- Oakmark Fund 페이지(보유 목록·Cash 5.7%): https://oakmark.com/our-funds/oakmark-fund/
- Pershing Square 2026 Q3 주주서한: https://www.pershingsquareinc.com/wp-content/uploads/2026/11/Q3-26-PS-Inc-Letter-to-Shareholders.pdf
- Pershing Square 2024 연차보고서(8~12 core holdings 정책): https://assets.pershingsquareholdings.com/2025/03/14150847/Pershing-Square-Holdings-Ltd.-2024-Annual-Report.pdf
- Value Investors Club FAQ: https://www.valueinvestorsclub.com/help/faq
- VIC 심사 기준 논의(1,000~2,000 words, 250명 상한, 약 6%): https://www.ivey.uwo.ca/media/3775532/do_fund_managers_identify_and_share_profitable_ideas.pdf · https://www.wallstreetoasis.com/forum/hedge-fund/value-investors-club-application-pitch-feedback
- AEA Capital Research: https://aeacapitalresearch.com/ (IPS: /ips.html, 성과: /performance.html, 준수 원장: /compliance.html, 회고: /what-i-got-wrong.html)
- Arnav Khurana: https://arnavkhurana.com/
- Michal Hlavačka: https://michalhlavacka.com/
- Luke Schindler: https://www.lukeschindler.com/
- Anuj Anand: https://anujanandinvestor.com/
- 토스 프로덕트 산스 제작기: https://toss.im/tossfeed/article/beginning-of-tps
- 토스증권 UX 분석(PlusX): https://www.tech42.co.kr/ux%e3%83%bbui-%eb%b6%84%ec%84%9d%ed%95%98%ea%b3%a0-%ea%b0%9c%ec%84%a0%ed%95%98%ea%b8%b0_06-%ed%86%a0%ec%8a%a4%ec%a6%9d%ea%b6%8c/
- 토스 UX 법칙 10: https://mokkozi.com/hsj/bbs/board.php?bo_table=UIUX&wr_id=9
- 제미나이 교차 비평 세션(2026-11-29, Hydrogen): https://gemini.google.com/app/21af513fb8cba815

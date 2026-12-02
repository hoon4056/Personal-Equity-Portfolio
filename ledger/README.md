# 원장(ledger) 형식

이 폴더는 **원장**입니다. 화면의 모든 숫자는 여기서 나오고, 여기가 유일한 증거입니다.
`snapshots/`의 스냅샷이 이 파일들의 해시를 함께 봉인하므로, 한 줄이라도 바뀌면
`verify.py`가 실패합니다.

## 기준일 시점 해시 (2026-12-02 도입)

스냅샷의 `ledger_hashes` 는 **그 기준일까지의 행만** 골라 정규화(키 정렬·공백 없음)한 뒤 잇는 sha256입니다
(`ledger_hash_method: rows_at_or_before_date`). 파일 전체를 해시하면 원장이 자랄 때마다 과거 스냅샷의
해시가 어긋나 과거 봉인을 다시 검증할 수 없기 때문입니다. 날짜별 파일(가격·벤치마크)은 파일 이름이
기준일이므로 `as_of` 이후 파일은 대상에서 빠집니다. 11-29~12-02 파일럿 스냅샷은 도입 전 방식(파일 전체
해시)이며, 그때의 원장 사본이 `snapshots/pilot-20261129/ledger/` 에 있습니다.

## 규칙

1. **append-only.** 기존 행을 고치지 않습니다. 정정은 `correction_of` 필드를 가진 새 행을 추가합니다.
2. **증빙 필수.** 체결 행에는 `evidence`(증빙 번호, 예: `B-1`)를 붙입니다. 원본은 공개하지 않고
   `meta/evidence.json`에 sha256만 남깁니다. 증빙이 없으면 `null`로 두고 화면에 `증빙 미첨부`로 표시합니다.
   증빙 번호를 적었다면 `meta/evidence.json`에 그 항목이 있어야 하며 `verify.py`가 확인합니다.
3. **단가보다 매입금액이 권위 값.** 평단은 원 단위 반올림 표시값입니다.
4. **현금은 선택 항목이 아니다.** 예수금이 비면 TWR이 왜곡되므로 기산·일별 스냅샷에 반드시 넣습니다.

## 파일

### `holdings_inception.jsonl` — 기산 보유 (2026-12-02)

체결 시점을 모르는 보유분을 lot 단위로 옮긴 파일입니다. 체결일을 추정해 쓰지 않습니다.
2026-12-02 공식 기산 리셋으로 6개 lot(SK하이닉스 3주·삼성전자 16주·동운아나텍 203주·서진시스템 137주·
알파벳 A 8주·ISA SK하이닉스 2주)을 다시 적었고, 매입금액은 사용자가 같은 날 전달한 잔고 화면 값(증빙 C-1)입니다.
현금은 종합 124,370 + ISA 96,413 = 220,783원입니다.

```json
{"lot_id":"L1","account":"ACCT_MAIN","ticker":"000660","name":"SK하이닉스","market":"KOSPI",
 "currency":"KRW","bucket":"memory_semis","qty":3,"avg_price_local":927333,"cost_krw":2782000,
 "cost_basis":"broker_screen","opened_before_inception":true,"evidence_ref":"증빙 A-4","note":"..."}
```

- 해외 종목은 `avg_price_local`(USD), `cost_usd`, `fx_buy`(매입환율), `cost_krw`(브로커 표기),
  `cost_krw_actual`(실제 지출)을 함께 둡니다. 두 값의 차이가 환차손익입니다.
- 2026-12-02 기산 이후로는 **원화매입금액(브로커 잔고 표기)이 원가**이고 `cost_krw_actual` 과 같습니다.
  알파벳 A 8주의 달러 원가는 기산 전 5주(A-6)와 11-30 3주(B-1)의 체결 단가를 더한 2,273.90달러이고,
  `fx_buy` 1,324.70원은 원화매입금액을 달러원가로 나눈 역산값입니다. 기산 이후 환율효과만 계산합니다.
- `bucket`: `memory_semis` · `semi_equipment_parts` · `us_platform`

### `transactions.jsonl` — 체결

```json
{"trade_id":"tx_20261201_001","trade_date":"2026-12-01","ts_kst":"2026-12-01T12:10:00+09:00",
 "account":"ACCT_MAIN","ticker":"005930","name":"삼성전자","market":"KOSPI","bucket":"memory_semis",
 "side":"buy","qty":2,"price_local":180000,"currency":"KRW","fx_rate":null,
 "gross_krw":360000,"fee_krw":54,"tax_krw":0,"net_krw":360054,"lot_id":"T1",
 "thesis_ref":"th_005930_v1","recorded_at":"2026-12-01T20:05:00+09:00",
 "evidence":"B-1","note":"…"}
```

- `side`는 소문자 `buy` · `sell`. `net_krw`가 현금에서 빠지는(또는 들어오는) 권위 값이다.
- `recorded_at`은 원장에 적은 시각이다. 체결일과의 차이가 24시간을 넘으면 IPS-8 점검이 `확인 필요`로 표시한다.
- `thesis_ref`가 없는 매수는 IPS-5 점검에 그대로 드러난다 — 사후에 소급 작성하지 않는다.
- 해외 체결은 `fx_rate`(매입환율)을 적는다. 브로커가 환율을 표기하지 않으면 원화금액÷외화금액으로 역산하고 `note`에 적는다.

### `cash_flows.jsonl` — 입출금·배당·이자·내부 이체

```json
{"id":"cf_20261201_001","date":"2026-12-01","account":"ACCT_MAIN","kind":"deposit",
 "amount_krw":500000,"note":"…","evidence_ref":"B-2"}
```

`kind`: `deposit` · `withdraw` · `dividend` · `interest` · `fee` · `tax` · `transfer` · `adjustment`

- `deposit`·`withdraw`만 **외부 현금흐름(CF)** 이며 TWR에서 뺀다. 배당·이자는 수익으로 본다.
- **계좌 간 내부 이체**는 `transfer` 두 줄로 적는다. 한 줄은 보내는 계좌에 음수, 다른 한 줄은 받는 계좌에 양수이고,
  두 줄을 `transfer_id`·`counter_account`로 짝짓는다. 외부 입출금이 아니므로 TWR에서 빠지며(CF 0),
  11-30 CMA→종합 이체가 그 예다(1,000,955원 두 줄).
- `adjustment`는 **원인을 특정하지 못한 계좌 내 증감**(정산 차액·미분류 조정)이다.
  (아래 첫 사례는 11-29 파일럿 시기의 기록으로, 그 원장은 `snapshots/pilot-20261129/ledger/` 에 보존돼 있다.) 외부 입출금이 아니므로
  CF에서 빼지 않고 수익(또는 비용)으로 NAV에 남긴다. 원인을 확인하면 `correction_of` 필드를 가진 행으로
  재분류한다. 첫 사례: 2026-12-02 종합 계좌 +4,847원(`cf_20261202_001`) — 브로커 화면 출금가능금액
  124,370원과 원장 계산 119,523원의 차이, 증빙 B-2.

### `prices/YYYY-MM-DD.jsonl` — 종가·환율

```json
{"date":"2026-11-29","price_date":"2026-11-27","ticker":"000660","close":1111000,
 "source":"broker_screen_KRX","crosscheck":"pending"}
```

`crosscheck`는 `pending` · `confirmed` · `diverged`. 두 소스가 일치할 때만 `confirmed`로 올립니다.
환율은 `{"fx_pair":"USDKRW","rate":1342.70,...}` 행으로 넣습니다.

### `statements/` — 증권사 명세서

원본 PDF는 **비공개**입니다. `statements/index.jsonl`에 `date`, `account`, `sha256`, `bytes`만 남깁니다.
"요청 시 대조 가능"이 그 뜻입니다.

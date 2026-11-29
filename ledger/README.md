# 원장(ledger) 형식

이 폴더는 **원장**입니다. 화면의 모든 숫자는 여기서 나오고, 여기가 유일한 증거입니다.
`snapshots/`의 스냅샷이 이 파일들의 sha256을 함께 봉인하므로, 한 줄이라도 바뀌면
`verify.py`가 실패합니다.

## 규칙

1. **append-only.** 기존 행을 고치지 않습니다. 정정은 `correction_of` 필드를 가진 새 행을 추가합니다.
2. **증빙 필수.** 체결 행에는 `evidence_ref`(증빙 번호)를 붙입니다. 원본은 공개하지 않고
   `meta/evidence.json`에 sha256만 남깁니다. 증빙이 없으면 `null`로 두고 화면에 `증빙 미첨부`로 표시합니다.
3. **단가보다 매입금액이 권위 값.** 평단은 원 단위 반올림 표시값입니다.
4. **현금은 선택 항목이 아니다.** 예수금이 비면 TWR이 왜곡되므로 기산·일별 스냅샷에 반드시 넣습니다.

## 파일

### `holdings_inception.jsonl` — 기산 전 보유

체결 시점을 모르는 보유분을 lot 단위로 옮긴 파일입니다. 체결일을 추정해 쓰지 않습니다.

```json
{"lot_id":"L1","account":"ACCT_MAIN","ticker":"000660","name":"SK하이닉스","market":"KOSPI",
 "currency":"KRW","bucket":"memory_semis","qty":3,"avg_price_local":927333,"cost_krw":2782000,
 "cost_basis":"broker_screen","opened_before_inception":true,"evidence_ref":"증빙 A-4","note":"..."}
```

- 해외 종목은 `avg_price_local`(USD), `cost_usd`, `fx_buy`(매입환율), `cost_krw`(브로커 표기),
  `cost_krw_actual`(실제 지출)을 함께 둡니다. 두 값의 차이가 환차손익입니다.
- `bucket`: `memory_semis` · `semi_equipment_parts` · `us_platform`

### `transactions.jsonl` — 체결

```json
{"id":"tx_20261201_001","ts_kst":"2026-12-01T12:10:00+09:00","trade_date":"2026-12-01",
 "account":"ACCT_MAIN","ticker":"005930","side":"BUY","qty":2,"price_local":180000,
 "currency":"KRW","fx_rate":null,"gross_krw":360000,"fee_krw":54,"tax_krw":0,"net_krw":360054,
 "thesis_ref":"th_005930_v1","note":"…","evidence_ref":"증빙 B-1",
 "prev_hash":"…","hash":"…"}
```

### `cash_flows.jsonl` — 입출금·배당·이자

```json
{"id":"cf_20261201_001","date":"2026-12-01","account":"ACCT_MAIN","kind":"DEPOSIT",
 "amount_krw":500000,"note":"…","evidence_ref":"증빙 B-2"}
```

`kind`: `DEPOSIT` · `WITHDRAWAL` · `DIVIDEND` · `INTEREST` · `FEE` · `TAX`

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

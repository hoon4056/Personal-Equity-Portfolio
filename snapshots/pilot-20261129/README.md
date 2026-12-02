# 파일럿 기록 보존 (2026-11-29 ~ 2026-12-02)

2026-12-02 운용자 지시로 **공식 기산일을 2026-12-02 로 다시 잡았다**. 이 폴더는 그 전 사흘 동안의
파일럿 기록을 지우지 않고 그대로 옮겨 둔 것이다. 지우지 않는 이유는 하나다 — 기록을 다시 쓰는 일이
있더라도 무엇이 있었는지는 남아야 한다.

## 왜 다시 잡았나

11-29 기산은 일요일 휴장이라 직전 거래일(11-27) 종가로 평가했고, 이틀 뒤 11-30 프리마켓 알파벳 A 3주
매수가 뒤늦게 신고되면서 그 체결이 IPS-5(매수 전 thesis)·IPS-8(24시간 내 기록) 점검에 `확인 필요`로
남았다. 출범 전 계좌 통산 손익(-509,993원)까지 공시하기로 한 시점에서, 기산을 12-02 종가로 옮기면
기산 이후 체결 0건·경고 0건의 상태로 시작할 수 있다.

## 파일럿 스냅샷 (해시 체인)

| 기준일 | 버전 | NAV | NAV 지수 | 객체 해시 |
|---|---|---|---|---|
| 2026-11-29 | v3 | 20,436,293 | 1,000.00 | `7366aff8470b4ff4…` |
| 2026-11-30 | v2 | 21,506,821 | 1,052.38 | `e1a5d61e26a9e7bc…` |
| 2026-12-01 | v2 | 21,699,654 | 1,061.82 | `3360e7fe94e8b249…` |
| 2026-12-02 | v1 | 21,771,970 | 1,065.36 | `5e5f5afa60637d9b…` |

2026-11-29·11-30·12-01 스냅샷은 비트코인 블록 #978,433 으로 확정됐고, 12-02 파일럿은 캘린더 접수 상태였다.
증명(.ots)은 파일 내용의 다이제스트를 봉인하므로, 파일을 이 폴더로 옮겨도 효력이 그대로다.

## 옮긴 파일 (sha256)

- `snapshots/2026-11-29.json` → `snapshots/pilot-20261129/snapshots/2026-11-29.json` · `f6d0f36d4c5dd292…`
- `audit/ots/2026-11-29.json.ots` → `snapshots/pilot-20261129/ots/2026-11-29.json.ots` · `e5e363c8894b369a…`
- `snapshots/2026-11-30.json` → `snapshots/pilot-20261129/snapshots/2026-11-30.json` · `f090797ceffebac6…`
- `audit/ots/2026-11-30.json.ots` → `snapshots/pilot-20261129/ots/2026-11-30.json.ots` · `5eddbc3b9f5671c2…`
- `snapshots/2026-12-01.json` → `snapshots/pilot-20261129/snapshots/2026-12-01.json` · `c5eb57ada2a8734c…`
- `audit/ots/2026-12-01.json.ots` → `snapshots/pilot-20261129/ots/2026-12-01.json.ots` · `24e713daf98b235a…`
- `snapshots/2026-12-02.json` → `snapshots/pilot-20261129/snapshots/2026-12-02.json` · `944f7bc03b4b0adf…`
- `audit/ots/2026-12-02.json.ots` → `snapshots/pilot-20261129/ots/2026-12-02.json.ots` · `ea54fa7631504970…`
- `ledger/holdings_inception.jsonl` → `snapshots/pilot-20261129/ledger/holdings_inception.jsonl` · `42d4754e2460ee46…`
- `ledger/transactions.jsonl` → `snapshots/pilot-20261129/ledger/transactions.jsonl` · `673d70d3f53b853c…`
- `ledger/cash_flows.jsonl` → `snapshots/pilot-20261129/ledger/cash_flows.jsonl` · `55a0215218acef5e…`
- `ledger/prices/2026-11-29.jsonl` → `snapshots/pilot-20261129/ledger/prices/2026-11-29.jsonl` · `e4ae4d3e0020ad85…`
- `ledger/prices/2026-11-30.jsonl` → `snapshots/pilot-20261129/ledger/prices/2026-11-30.jsonl` · `c743f158f652b358…`
- `ledger/prices/2026-12-01.jsonl` → `snapshots/pilot-20261129/ledger/prices/2026-12-01.jsonl` · `8c3932e08393a290…`
- `ledger/prices/2026-12-02.jsonl` → `snapshots/pilot-20261129/ledger/prices/2026-12-02.jsonl` · `83f0685a0e9de96d…`
- `ledger/benchmarks/2026-11-29.jsonl` → `snapshots/pilot-20261129/ledger/benchmarks/2026-11-29.jsonl` · `5ee19b323e8522e2…`
- `ledger/benchmarks/2026-11-30.jsonl` → `snapshots/pilot-20261129/ledger/benchmarks/2026-11-30.jsonl` · `64c9f92f8b46413d…`
- `ledger/benchmarks/2026-12-01.jsonl` → `snapshots/pilot-20261129/ledger/benchmarks/2026-12-01.jsonl` · `1b933906d5d7ca76…`
- `ledger/benchmarks/2026-12-02.jsonl` → `snapshots/pilot-20261129/ledger/benchmarks/2026-12-02.jsonl` · `40c94a88f40cb28d…`
- `audit/ots/manifest.json` → `snapshots/pilot-20261129/manifest.json` · `fcb9de0bca7a8d5c…`

파일럿 스냅샷의 `ledger_hashes` 는 당시 원장 파일 전체의 해시다. 그때의 원장 사본이
`ledger/` 아래에 있으므로, 파일럿 스냅샷을 검증하려면 이 폴더의 원장 사본을 쓰면 된다.

## 새 기산 보유 (2026-12-02 종가, NAV 지수 1,000.00)

| lot | 계좌 | 종목 | 수량 | 매입금액 |
|---|---|---|---|---|
| L1 | ACCT_MAIN | SK하이닉스 | 3 | 2,782,000 |
| L2 | ACCT_MAIN | 삼성전자 | 16 | 2,630,900 |
| L3 | ACCT_MAIN | 동운아나텍 | 203 | 4,790,650 |
| L4 | ACCT_MAIN | 서진시스템 | 137 | 3,333,100 |
| L5 | ACCT_MAIN | 알파벳 A | 8 | 3,012,235 |
| L6 | ACCT_ISA | SK하이닉스 | 2 | 3,000,000 |

매입금액은 사용자가 2026-12-02 에 전달한 잔고 화면 값(증빙 C-1)이고, 평가는 12-02 KRX 정규장 확정
종가(해외는 12-01 미국 정규장 종가)다. 화면 평가액(21,251,946원)과 KRX 종가 평가액(21,551,188원)은
299,242원 차이가 나며, 사이트는 KRX 종가를 쓴다(파일럿 11-29 과 같은 규칙).

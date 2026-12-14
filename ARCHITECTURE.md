# ARCHITECTURE

## 1. 시스템 개요

`channel-weekly-review` 는 세 단계 파이프라인으로 동작한다.

```text
[수집 계층: scripts/ingest.py + collectors/]
  - inbox/<channel>/ CSV 및 XLSX 드롭 (표준 라이브러리)
  - 선택 API 어댑터 (GA4/GSC, YouTube, Instagram, 읽기 전용)
  - guard() 부분 실패 격리 + PII 마스킹
        │
        ▼ (week_start, channel 멱등 upsert)
[저장 계층: data/]
  - data/weekly_metrics.csv   (주간 3층 지표 + 발행 수)
  - data/posts.csv            (발행 글 목록, 튄 주 사건 후보 원천)
  - data/status.json          (채널별 수집 성공/건너뜀/오류 상태)
        │
        ▼ (결정적 판정 + 튄 주 탐지)
[판정 및 렌더 계층: scripts/review.py + templates/weekly.html]
  - classify(): 상승/하강/유지/미확인/건수 순수 함수 판정
  - find_spikes(): 12주 중앙값 + MAD 수정 z-score >= 3.5 이상치 탐지
  - (선택) AI 판단 JSON (data/judgment.json, 환각 차단 및 폴백)
  - 12주 2패널 인라인 SVG 차트 + 단일 HTML 리포트 출력
```

## 2. 3층 지표와 채널 설정 (`config/channels.json`)

모든 채널은 선언형 JSON 설정을 따른다.

- `lead` (선행 지표 1개): 채널의 상승/하강/유지/미확인 칩을 결정하는 유일한 기준 지표.
- `diag` (진단 지표 1개): 선행 지표 변동의 규모 배경을 보여 주는 지표(조회수, 노출수, 세션).
- `result` (결과 지표, 선택): 문의, 정산액, 광고 수익 등 빈도가 작거나 지연이 큰 최종 성과(`kind: "tally"`, 방향 없이 건수 표시).

## 3. 결정적 판정 규칙 (`scripts/review.py`)

`classify(cfg, metric)` 은 아래 순서로 판정한다.

1. 현재 값이 `None` 이면 `unk`(미확인).
2. `partial=True` 이면 `unk`(미확인).
3. `kind == "tally"` 이면 `count`(건수, 방향 판정 없음).
4. 전주 값이 `None` 이면 `unk`(미확인).
5. `as_of < window_end` 이면 옛 값으로 간주해 `unk`(미확인).
6. 두 비교 창의 길이가 ±1일 이상 다르거나 간격이 ±1일 이상 벌어지면 `unk`(미확인).
7. `kind == "rate"` 이면서 전주 값이 0이면 0 나눗셈 왜곡을 막기 위해 `unk`(미확인).
8. `abs(value - prev) >= min_change` 이면 `up` 또는 `down`, 미만이면 `flat`(유지).

## 4. 이상치(튄 주) 탐지와 환각 차단

- `find_spikes(series, min_change)` 는 유효 표본 6주 이상일 때 12주 중앙값(`median`)과 중앙절대편차(`MAD`)를 구한다.
- 수정 z-score `0.6745 * abs(v - med) / MAD >= 3.5` 이고 `abs(v - med) >= min_change` 이면 튄 주로 기록한다. `MAD == 0` 이면 `abs(v - med) >= 2 * min_change` 를 적용한다.
- 탐지된 튄 주는 `posts.csv` 의 같은 주 발행 글과 매칭되어 `candidates` ID(`{channel}-{week_start}-{index}`)를 부여받는다.
- `judgment.json` 의 `events` 항목은 `cause` 배열의 모든 ID가 실제 `candidates` 에 존재할 때만 HTML 본문에 채택된다.

## 5. 시각화 원칙

- 위 패널(선행 지표, 선 + 연한 영역)과 아래 패널(진단 지표, 막대)을 독립 스케일로 분리한다. 이중축을 사용하지 않는다.
- 결측값(`None`)은 0으로 연결하지 않고 SVG path 세그먼트를 분리해 끊긴 구간으로 그린다.
- 리포트 스타일은 밝은 라이트 에디토리얼 톤(배경 `#F2F4F6`, 카드 `#FFFFFF`, 코발트 블루 `#2B4AC6`, Pretendard)으로 통일한다.

## 6. 보안 및 장애 격리

- `guard()` 래퍼가 채널별 수집 어댑터를 격리해 한 채널의 네트워크 오류나 파일 손상이 전체 수집을 중단시키지 않게 한다.
- `mask_pii()` 가 이메일, 전화번호, 카드번호, API 토큰 패턴을 로그와 리포트 출력 전에 마스킹한다.
- 선택 API 수집기는 환경변수가 비어 있으면 예외 없이 `skipped` 를 반환하며 비밀값을 절대 출력하지 않는다.

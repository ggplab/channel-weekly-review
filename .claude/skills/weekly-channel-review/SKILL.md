---
name: weekly-channel-review
description: 8개 채널(웹페이지, 유튜브, 네이버 블로그, 브런치, 네이버 프리미엄콘텐츠, 인스타그램, 링크드인, 티스토리)의 주간 데이터를 수집하고, 코드로 상승/하강/유지/미확인을 판정한 뒤 AI 종합 검토 JSON을 작성해 단일 HTML 주간 회고 리포트를 생성합니다. "주간 회고 돌려줘", "채널 성과 정리해줘", "이번 주 리포트 만들어줘" 같은 요청에 사용합니다.
---

# weekly-channel-review: 매주 10분 멀티채널 주간 회고

크리에이터와 1인 사업자가 8개 채널의 주간 성과를 한 화면에서 점검하고 이번 주에 집중할 행동 한 가지를 정하는 절차입니다.

## 핵심 원칙

1. **숫자와 방향은 코드가 정한다.** 상승, 하강, 유지, 미확인 판정은 `scripts/review.py` 의 `classify()` 가 결정합니다. AI는 판정 방향을 바꾸거나 숫자를 새로 계산하지 않습니다.
2. **튄 주 해설은 근거 후보 안에서만 쓴다.** `review_input.json` 의 `candidates` 에 있는 ID만 `cause` 로 인용합니다. 후보가 없으면 억지로 설명하지 않고 "원인 미확인"으로 둡니다.
3. **부분 실패해도 멈추지 않는다.** 한 채널의 파일이나 API 키가 없어도 나머지 채널의 리포트를 끝까지 생성합니다.
4. **비밀값과 개인정보는 출력하지 않는다.** `.env` 값, 이메일, 전화번호는 리포트와 JSON에 적지 않습니다.

## 실행 절차

### 1단계: 수기 채널 입력 확인 (선택)
사용자가 브런치, 인스타그램, 네이버 프리미엄콘텐츠 통계 캡처나 텍스트를 주었으면 `prompts/screenshot-to-csv.md` 규칙에 따라 `inbox/<channel>/manual.csv` 로 저장합니다.
링크드인 Creator Analytics `.xlsx` 파일이 `inbox/linkedin/` 에 들어 있는지 확인합니다.

### 2단계: 수집 및 멱등 적재
```bash
python3 scripts/ingest.py
```
- `inbox/<channel>/` 의 CSV와 XLSX 파일, `.env` 에 키가 있는 선택 API 채널을 수집해 `data/weekly_metrics.csv` 에 `(week_start, channel)` 키로 중복 없이 적재합니다.
- 수집 결과와 건너뜀/오류 내역은 `data/status.json` 에 자동 저장됩니다.

### 3단계: 결정적 판정 및 AI 입력 JSON 준비
```bash
python3 scripts/review.py --prepare-json data/review_input.json
```
- `data/review_input.json` 을 읽어 8개 채널의 선행 지표 판정(`up`, `down`, `flat`, `unk`), 튄 주(`spikes`), 사건 후보(`candidates`)를 확인합니다.

### 4단계: AI 판단 JSON 작성 (`data/judgment.json`)
`prompts/judgment-prompt.md` 의 규칙과 JSON 스키마를 정확히 따라 `data/judgment.json` 을 작성합니다.
- `headline`: 지난주를 한 문장으로 요약한 판단
- `review`: `good`, `bad`, `unknown`, `one` 4줄
- `events`: `candidates` ID 근거가 확실한 튄 주만 작성

### 5단계: 단일 HTML 리포트 생성 및 열기
```bash
python3 scripts/review.py
```
- `reports/YYYY-MM-DD.html` 이 생성됩니다.
- macOS에서는 `open reports/YYYY-MM-DD.html` 로 바로 열어 사용자에게 보여 줍니다.

### 6단계: 채팅 요약 보고
채팅에는 아래 세 가지만 짧게 전합니다.
1. 생성된 리포트 HTML 파일 경로
2. 채널 상태 요약 (상승 N, 유지 N, 하강 N, 미확인 N)
3. 종합 검토 4줄 (잘된 것, 나빠진 것, 아직 모르는 것, 이번 주 한 가지)

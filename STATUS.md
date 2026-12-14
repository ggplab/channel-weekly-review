# STATUS

최종 갱신: 2026-12-14

## 현재 상태: 초기 공개 오픈소스 v1.0 구현 완료

### 구현 완료 항목
- 8개 채널 선언형 설정 (`config/channels.json`)
- 공통 유틸리티 (`scripts/common.py`): PII 마스킹, `guard()` 부분 실패 격리, `(week_start, channel)` 멱등 CSV upsert
- 표준 라이브러리 전용 LinkedIn Creator Analytics `.xlsx` 파서 (`collectors/linkedin_xlsx.py`)
- `inbox/<channel>/` CSV/XLSX 자동 감지 및 일별->주간 자동 집계 (`collectors/csv_drop.py`)
- 선택 읽기 전용 API 어댑터 (`collectors/ga4_gsc.py`, `collectors/youtube_api.py`, `collectors/instagram_api.py`)
- 수집 오케스트레이터 (`scripts/ingest.py`) 및 `data/status.json` 기록
- 결정적 판정(`classify`), 튄 주 탐지(`find_spikes`), 12주 2패널 SVG 차트, 단일 HTML 리포트 생성기 (`scripts/review.py`, `templates/weekly.html`)
- Claude Code 바로 쓰기 키트 (`.claude/skills/weekly-channel-review/SKILL.md`, `prompts/judgment-prompt.md`, `prompts/screenshot-to-csv.md`)
- 100% 합성 8채널 x 12주 데모 데이터 및 `--demo` E2E 실행 (`examples/`)
- 자동 검증 테스트 (`tests/test_review.py`)

### 향후 확장 후보
- 네이버 블로그 크리에이터 어드바이저 일별 엑셀 세부 시트 프리셋 추가
- 주간 회고 결과를 슬랙 또는 디스코드 웹훅으로 요약 발송하는 선택 알림 어댑터
- 영문 리포트 템플릿 선택 옵션 (`--lang en`)

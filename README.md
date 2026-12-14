# channel-weekly-review

크리에이터와 1인 사업자가 **8개 채널(웹페이지, 유튜브, 네이버 블로그, 브런치, 네이버 프리미엄콘텐츠, 인스타그램, 링크드인, 티스토리)**의 주간 성과를 수집하고, 코드로 상승/하강을 판정하고, 12주 2패널 그래프와 AI 종합 검토가 담긴 단일 HTML 리포트를 한 번에 만드는 공개 오픈소스 스타터 키트입니다.

빌드앤라이트(BuildnWrite)가 실제 운영 중인 주간 회고 파이프라인의 설계 원칙을 그대로 옮겨, 외부 패키지 설치나 복잡한 서버 없이 Python 3 표준 라이브러리만으로 5분 안에 바로 돌려 볼 수 있게 구성했습니다.

## 5분 만에 데모 돌려 보기

외부 패키지를 설치하지 않아도 Python 3만 있으면 합성 데이터(8개 채널 x 12주)로 완성된 주간 리포트를 바로 생성할 수 있습니다.

```bash
git clone https://github.com/ggplab/channel-weekly-review.git
cd channel-weekly-review
python3 scripts/review.py --demo
```

실행이 끝나면 `examples/sample_report.html` 파일이 생성됩니다. 브라우저에서 바로 열어 확인하세요.

```bash
# macOS
open examples/sample_report.html

# Linux
xdg-open examples/sample_report.html
```

데모 리포트에서 바로 확인할 수 있는 요소는 다음과 같습니다.
- 맨 위 핵심 요약 대시보드 (상승/유지/하강/미확인 개수, 이번 주 발행 약속 달성률, 12주 발행 약속 잔디, 8개 채널 빠른 스냅샷)
- 종합 검토 4줄 (잘된 것, 나빠진 것, 아직 모르는 것, 이번 주 한 가지)
- 8개 채널별 12주 인라인 SVG 2패널 차트 (위=선행 지표 선, 아래=진단 지표 막대, 결측 구간 끊김 표시, 튄 주 강조)
- 접힌 부록 (전체 수치표, 수집 상태, 판정 규칙)

## 8개 채널 수집 방식 표

모든 채널을 한 번에 API로 연동할 필요는 없습니다. 채널별 현실에 맞춰 **API**, **파일 드롭(CSV/XLSX)**, **캡처/복붙** 세 가지 방식을 섞어 쓰며, 모든 데이터는 `data/weekly_metrics.csv` 한 파일로 모입니다.

| 채널 | 채널 ID | 기본 방식 | 권장 수집 방법 | 선행 지표 (Lead) | 진단 지표 (Diag) | 결과 지표 (Result) |
|---|---|---|---|---|---|---|
| 웹페이지 | `website` | API / 드롭 | GA4 및 Search Console API 또는 `inbox/website/` CSV | 검색 클릭 | 전체 세션 | 문의 및 신청 |
| 유튜브 | `youtube` | API / 드롭 | YouTube Data/Analytics API 또는 Studio CSV | 조회 1천 회당 구독 순증 | 주간 조회수 | 설명란 링크 클릭 |
| 네이버 블로그 | `naver_blog` | 파일 드롭 | 크리에이터 어드바이저 CSV/XLSX를 `inbox/naver_blog/` 에 드롭 | 검색 유입 조회수 | 전체 조회수 | 이웃 순증 |
| 브런치 | `brunch` | 캡처/복붙 | 공식 API 및 내보내기 부재, 통계 화면 캡처를 Claude Code로 CSV 정리 | 조회 1천 회당 구독자 순증 | 주간 조회수 | 제안 및 문의 |
| 네이버 프리미엄콘텐츠 | `naver_premium` | 파일 드롭 | 스튜디오 통계 CSV 드롭 또는 주간 간편 입력 | 유료 구독 순증 | 콘텐츠 조회수 | 주간 정산 예정액 |
| 인스타그램 | `instagram` | API / 드롭 | Meta Graph API 또는 인사이트 CSV/간편 입력 | 도달 1천 회당 팔로우 순증 | 주간 도달 계정 수 | 프로필 링크 클릭 |
| 링크드인 | `linkedin` | 파일 드롭 | Creator Analytics 7일 `.xlsx` 를 `inbox/linkedin/` 에 드롭 (표준 라이브러리 파싱) | 노출 1천 회당 팔로워 순증 | 주간 노출수 | 주간 참여 수 |
| 티스토리 | `tistory` | 파일 드롭 | GA4 연동 또는 티스토리 통계 CSV를 `inbox/tistory/` 에 드롭 | 검색 유입 방문수 | 전체 방문수 | 주간 광고 수익 |

채널 활성화 여부(`enabled`), 최소 변화폭(`min_change`), 주간 발행 목표(`weekly_goal`), 지표 이름과 서식은 모두 `config/channels.json` 에서 코드 수정 없이 바꿀 수 있습니다.

## Claude Code로 매주 10분 회고 돌리기

이 저장소에는 비개발자도 Claude Code에서 바로 불러 쓸 수 있는 스킬(`.claude/skills/weekly-channel-review/SKILL.md`)과 프롬프트(`prompts/`)가 함께 들어 있습니다.

### 초기 1회 준비

```bash
cp templates/weekly_metrics_template.csv data/weekly_metrics.csv
cp templates/posts_template.csv data/posts.csv
```

선택적으로 API 수집기(GA4/GSC, YouTube, Instagram)를 쓰고 싶을 때만 `.env.example` 을 `.env` 로 복사해 읽기 전용 키를 채웁니다. GA4/GSC API만 선택 패키지(`pip install google-auth requests`)가 필요하며, 나머지 수집기와 리포트 생성은 모두 표준 라이브러리로 동작합니다.

### 매주 월요일 아침 10분 루틴

1. **파일 드롭 (2분):** 링크드인 Creator Analytics 7일 `.xlsx` 나 네이버 블로그, 티스토리 CSV를 `inbox/<채널ID>/` 폴더에 넣습니다.
2. **캡처 정리 (3분):** 브런치, 인스타그램 등 파일 내보내기가 불편한 채널은 통계 화면을 캡처해 Claude Code에 붙여 넣고 `prompts/screenshot-to-csv.md` 로 CSV 행을 만듭니다.
3. **수집과 적재 (10초):** `python3 scripts/ingest.py` 를 실행합니다. 같은 `(week_start, channel)` 키는 중복 없이 갱신(멱등 upsert)되며, 채널 하나가 실패해도 `data/status.json` 에 오류만 기록하고 나머지 채널은 끝까지 수집합니다.
4. **AI 판단과 HTML 리포트 생성 (3분):** Claude Code에서 "주간 회고 돌려줘"라고 말하면 `weekly-channel-review` 스킬이 아래 순서를 자동으로 처리합니다.
   - `python3 scripts/review.py --prepare-json data/review_input.json`
   - `prompts/judgment-prompt.md` 규칙으로 `data/judgment.json` 작성
   - `python3 scripts/review.py` 실행 후 `reports/YYYY-MM-DD.html` 열기

AI 판단 JSON(`data/judgment.json`)을 만들지 않거나 JSON 형식이 깨져도 `scripts/review.py` 는 멈추지 않고 숫자, 판정 칩, 12주 차트가 모두 들어 있는 HTML 리포트를 정상 생성합니다.

## 3층 지표와 코드/AI 분리 원칙

이 스타터 키트는 "숫자를 예쁘게 보여 주는 대시보드"가 아니라 **매주 행동을 하나 결정하기 위한 도구**입니다.

### 1. 채널마다 3층 지표 (선행, 진단, 결과)
- **선행 지표 (Lead, 채널당 1개):** 채널이 건강하게 자라고 있는지 판단하는 유일한 기준 지표입니다. 채널의 상승/유지/하강 칩은 오직 선행 지표 하나로만 정합니다.
- **진단 지표 (Diag, 채널당 1개):** 선행 지표가 왜 움직였는지 규모(조회수, 노출수, 세션)로 함께 읽는 보조 지표입니다.
- **결과 지표 (Result, 선택):** 문의, 정산액, 광고 수익처럼 건수가 작아 주간 변동폭이 큰 최종 성과는 방향 화살표 없이 건수(`count`)로만 기록합니다.

### 2. 이중축 금지, 결측은 끊김으로 표시
선행 지표(위 패널, 선 그래프)와 진단 지표(아래 패널, 막대 그래프)를 서로 다른 세로 축을 가진 **2패널 SVG 차트**로 분리합니다. 한 축에 두 지표를 겹쳐 눈속임이 생기는 이중축을 쓰지 않으며, 수집되지 않은 주(`None`)는 0으로 떨어뜨리지 않고 선을 끊어 빈 구간으로 보여 줍니다.

### 3. 계산과 판정은 코드, 요약과 해석은 AI
- **코드 (`scripts/review.py`):** 전주 대비 상승/하강/유지/미확인 판정(`classify`), 최소 변화폭(`min_change`) 미만 노이즈 차단, 창 길이 불일치 및 옛 값 차단, 12주 중앙값+MAD 기반 수정 z-score 3.5 이상 이상치 탐지(`find_spikes`)를 결정적으로 수행합니다.
- **AI (`prompts/judgment-prompt.md`):** 코드가 확정한 숫자와 방향을 바꾸지 않고, 종합 검토 4줄과 튄 주 해설만 문장으로 정리합니다. 튄 주 해설은 실제 `data/posts.csv` 에서 매칭된 `candidates` ID 근거가 있을 때만 렌더러가 본문에 싣고, 근거 없는 추측은 버리고 "원인 미확인"으로 표시합니다.

## 폴더 구조

```text
channel-weekly-review/
├── config/
│   └── channels.json                 # 8개 채널 선언형 설정 (지표, 최소 변화폭, 목표)
├── scripts/
│   ├── common.py                     # 날짜/주 계산, PII 마스킹, guard() 격리, 멱등 upsert
│   ├── ingest.py                     # 8개 채널 수집 오케스트레이터 및 status.json 기록
│   └── review.py                     # classify, find_spikes, 2패널 SVG 차트, HTML 리포트 생성
├── collectors/
│   ├── csv_drop.py                   # inbox/<channel>/ CSV/XLSX 자동 감지 및 주간 집계
│   ├── linkedin_xlsx.py              # 표준 라이브러리(zipfile+ET) 기반 LinkedIn .xlsx 파서
│   ├── ga4_gsc.py                    # 선택 API: GA4 + Search Console (읽기 전용)
│   ├── youtube_api.py                # 선택 API: YouTube Data/Analytics (읽기 전용)
│   └── instagram_api.py              # 선택 API: Meta Instagram Graph API (읽기 전용)
├── templates/
│   ├── weekly.html                   # 라이트 에디토리얼 단일 HTML 리포트 템플릿
│   ├── weekly_metrics_template.csv   # 복사해 쓰는 주간 지표 빈 서식
│   └── posts_template.csv            # 복사해 쓰는 발행 글 빈 서식
├── prompts/
│   ├── judgment-prompt.md            # 환각 차단 AI 판단 프롬프트
│   └── screenshot-to-csv.md          # 통계 화면 캡처/복붙 -> CSV 변환 프롬프트
├── .claude/skills/weekly-channel-review/
│   └── SKILL.md                      # Claude Code 바로 쓰기 주간회고 스킬
├── examples/                         # 100% 합성 데모 데이터와 생성된 샘플 HTML 리포트
├── tests/
│   └── test_review.py                # unittest 자동 검증 테스트
├── data/                             # 사용자 실제 데이터 저장소 (.gitignore 적용)
├── inbox/                            # 채널별 CSV/XLSX 드롭 폴더 (.gitignore 적용)
└── reports/                          # 생성된 주간 HTML 리포트 (.gitignore 적용)
```

## 테스트 실행

```bash
python3 -m unittest discover -s tests -v
```

테스트는 판정 경계값(`classify`), 이상치 탐지(`find_spikes`), CSV/XLSX 멱등 적재, `guard()` 고장 주입(한 채널 예외 발생 시 나머지 정상 완료), `--demo` E2E 리포트 생성, AI 판단 JSON 폴백을 모두 검증합니다.

## 보안 원칙

- **기본 읽기 전용:** 모든 API 수집 어댑터는 읽기 전용 권한만 요청하며 외부 플랫폼에 글을 쓰거나 설정을 바꾸지 않습니다.
- **개인 데이터 커밋 차단:** `.env`, 서비스 계정 JSON, `data/weekly_metrics.csv`, `data/posts.csv`, `reports/*.html`, `inbox/*` 는 `.gitignore` 에 기본 등록되어 있습니다.
- **민감정보 마스킹:** `scripts/common.py` 의 `mask_pii()` 가 로그, 오류 메시지, 리포트 문자열에서 이메일, 전화번호, 카드번호, API 토큰 패턴을 자동 마스킹합니다.
- **비밀값 출력 금지:** 환경변수 미설정 시 변수 이름과 설정 안내만 출력하고 실제 키 값은 절대 출력하지 않습니다.

## 라이선스

MIT License. Copyright (c) 2026 BuildnWrite.

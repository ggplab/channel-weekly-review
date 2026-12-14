# 통계 화면 스크린샷 / 텍스트 복붙 -> CSV 변환 프롬프트

브런치, 인스타그램, 네이버 프리미엄콘텐츠처럼 공식 API나 CSV 내보내기 기능이 없거나 번거로운 채널의 통계 화면 캡처(또는 복붙 텍스트)를 `data/weekly_metrics.csv` 표준 행으로 바꿀 때 사용합니다.

## 사용 방법

1. 채널의 주간 통계 화면(월요일~일요일 기준)을 스크린샷으로 찍거나 텍스트를 복사합니다.
2. Claude Code에 이미지나 텍스트를 붙여 넣고 아래 지시문과 함께 요청합니다.
3. 생성된 CSV 행을 확인한 뒤 `data/weekly_metrics.csv` 에 추가하거나 `inbox/<channel>/manual.csv` 로 저장하고 `python3 scripts/ingest.py` 를 실행합니다.

## 복붙용 지시문

```text
첨부한 통계 화면(또는 텍스트)에서 아래 채널의 주간 지표를 읽어 표준 CSV 행으로 정리해 주세요.

- 대상 채널 ID: <brunch | instagram | naver_premium | naver_blog | tistory | youtube | website | linkedin>
- 대상 주간(월~일): <YYYY-MM-DD> ~ <YYYY-MM-DD>

규칙:
1. 화면에 보이지 않는 숫자는 절대 추측하지 말고 빈 칸으로 비워 두세요.
2. 선행 지표(lead_value)가 비율인 경우(예: 조회 1천 회당 구독자 순증 = 구독자 순증 / 조회수 * 1000) 계산 과정을 먼저 한 줄로 보여 주고 소수 둘째 자리까지 적으세요. 분모가 0이거나 보이지 않으면 빈 칸으로 둡니다.
3. 천 단위 쉼표, 원, 명, 회 같은 단위는 빼고 순수 숫자만 적으세요.
4. 개인 이메일이나 계정 연락처 같은 민감정보는 note 에 적지 마세요.
5. 출력은 아래 CSV 헤더와 1행만 코드 블록으로 주세요.

week_start,week_end,channel,lead_value,diag_value,result_value,posts_count,as_of,source,note
```

## 채널별 3층 지표 매핑표

| 채널 ID | lead_value (선행 지표) | diag_value (진단 지표) | result_value (결과 지표) |
|---|---|---|---|
| `website` | 검색 클릭 | 전체 세션 | 문의 및 신청 건수 |
| `youtube` | 조회 1천 회당 구독 순증 | 주간 조회수 | 설명란 링크 클릭 |
| `naver_blog` | 검색 유입 조회수 | 전체 조회수 | 이웃 순증 |
| `brunch` | 조회 1천 회당 구독자 순증 | 주간 조회수 | 제안 및 문의 건수 |
| `naver_premium` | 유료 구독 순증 | 콘텐츠 조회수 | 주간 정산 예정액(원) |
| `instagram` | 도달 1천 회당 팔로우 순증 | 주간 도달 계정 수 | 프로필 링크 클릭 |
| `linkedin` | 노출 1천 회당 팔로워 순증 | 주간 노출수 | 주간 참여 수 |
| `tistory` | 검색 유입 방문수 | 전체 방문수 | 주간 광고 수익(원) |

# 주간 채널 성과 AI 판단 프롬프트 (환각 차단)

이 프롬프트는 `scripts/review.py --prepare-json data/review_input.json` 이 만든 사실 요약 JSON을 읽어 `data/judgment.json` 을 작성할 때 사용합니다.

## 절대 규칙 (환각 차단)

1. **직접 숫자를 계산하지 마세요.** 합계, 증감률, 평균을 새로 계산하거나 추측하지 말고 `review_input.json` 에 있는 숫자만 인용합니다.
2. **방향 판정을 바꾸지 마세요.** 상승(`up`), 하강(`down`), 유지(`flat`), 미확인(`unk`)은 이미 코드(`review.classify`)가 확정한 결과입니다. 유지 판정을 "소폭 상승"으로 바꾸지 마세요.
3. **없는 값은 미확인으로 두세요.** 수집되지 않았거나 값이 비어 있는 채널은 추측하지 말고 `review.unknown` 에 미확인 사유 그대로 적습니다.
4. **튄 주 해설(`events`)은 `candidates` ID 근거만 인용하세요.** 각 채널의 `candidates[week]` 안에 들어 있는 `id` 만 `cause` 배열에 넣을 수 있습니다. 후보에 없는 원인을 지어내면 렌더러가 해당 문장을 버리고 "원인 미확인"으로 표시합니다. 후보가 비어 있는 튄 주는 `events` 에 넣지 마세요.
5. **개인정보를 적지 마세요.** 이메일 주소, 전화번호, 실명 연락처는 어떤 항목에도 포함하지 않습니다.
6. **문체 규칙:** 한국어 온전한 문장으로 씁니다. em dash, en dash, 가운데점을 쓰지 않고 쉼표, 쌍점, 괄호로 구분합니다.

## 출력 JSON 스키마

아래 JSON 객체 하나만 출력합니다. 앞뒤에 설명이나 코드 펜스를 붙이지 않습니다.

```json
{
  "headline": "지난주를 한 문장으로 요약한 핵심 판단 (숫자 나열이 아니라 결론)",
  "review": {
    "good": "상승(up) 판정 채널과 핵심 선행 지표 수치",
    "bad": "하강(down) 판정 채널과 같은 주 발행 편수 변화 등 확인된 사실",
    "unknown": "미확인(unk) 채널과 수집 누락 또는 지연 사유",
    "one": "이번 주에 사용자가 바로 실행할 수 있는 가장 중요한 행동 한 가지"
  },
  "events": [
    {
      "channel": "채널 id (예: website, youtube, naver_blog, brunch, naver_premium, instagram, linkedin, tistory)",
      "week": "튄 주 시작일 YYYY-MM-DD",
      "cause": ["candidates 에 존재하는 id 문자열"],
      "text": "후보에 적힌 사실만 옮긴 1~2문장 (출처: posts.csv)"
    }
  ]
}
```

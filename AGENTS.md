# channel-weekly-review

> 유형: 상시 (공개 오픈소스 프로젝트)
> 공개 저장소: `https://github.com/ggplab/channel-weekly-review` (MIT License, BuildnWrite)

## 프로젝트 목적

크리에이터와 1인 사업자가 8개 채널(웹페이지, 유튜브, 네이버 블로그, 브런치, 네이버 프리미엄콘텐츠, 인스타그램, 링크드인, 티스토리)의 주간 성과를 Python 3 표준 라이브러리만으로 수집, 판정, 시각화, AI 해석할 수 있는 공개 오픈소스 스타터 키트를 유지보수한다.

## 핵심 규칙

1. **제로 의존성 기본 실행 유지:** `python3 scripts/review.py --demo`, `scripts/ingest.py`, `collectors/csv_drop.py`, `collectors/linkedin_xlsx.py` 는 외부 패키지 없이 Python 3 표준 라이브러리만으로 동작해야 한다.
2. **코드와 AI의 역할 분리:** 상승/하강/유지/미확인 판정(`classify`)과 이상치 탐지(`find_spikes`)는 코드에서만 결정한다. AI 판단 JSON이 없거나 깨져도 숫자 리포트가 정상 생성되어야 한다.
3. **공개 저장소 보안 원칙:** 실제 개인 데이터, 실제 이메일, 실제 계정 ID, 토큰, 내부 서버 경로나 호스트 이름은 절대 커밋하지 않는다. `examples/` 는 100% 합성 데이터만 유지한다.
4. **이중축 금지 및 결측 정직 표시:** 차트는 위 패널(선행)과 아래 패널(진단) 2패널 SVG를 유지하며 결측값은 0으로 잇지 않는다.
5. **문서 문체:** 대외 문서와 프롬프트, 리포트 텍스트에 em dash, en dash, 가운데점을 쓰지 않는다.

## 완료 판정 명령

변경 뒤 아래 명령을 모두 통과시켜야 한다.

```bash
python3 -m unittest discover -s tests -v
python3 scripts/review.py --demo
```

## 참조 문서

- `ARCHITECTURE.md`: 데이터 스키마, 3층 지표, 판정 규칙, 모듈 구조
- `STATUS.md`: 현재 구현 상태와 향후 개선 항목
- `README.md`: 사용자 온보딩 및 주간 실행 가이드

#!/usr/bin/env python3
"""선택 API 수집기: YouTube Data API v3 및 YouTube Analytics API, 읽기 전용.

표준 라이브러리(urllib.request)만 사용한다.
필수 환경변수(.env):
- YOUTUBE_CHANNEL_ID: 대상 유튜브 채널 ID
- YOUTUBE_OAUTH_ACCESS_TOKEN (주간 조회수 및 구독 순증 Analytics 수집용)
  또는 YOUTUBE_API_KEY (주간 공개 영상 수 및 공개 통계 수집용)

환경변수가 비어 있으면 안전하게 건너뛰고(skipped) inbox/youtube/ CSV 드롭 데이터를 사용한다.
"""
from __future__ import annotations

import datetime as dt
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.common import mask_pii  # noqa: E402


def _http_get_json(url: str, headers: dict[str, str] | None = None) -> dict[str, Any]:
    last_exc: Exception | None = None
    for _ in range(2):
        try:
            req = urllib.request.Request(url, headers=headers or {}, method="GET")
            with urllib.request.urlopen(req, timeout=20) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
    raise RuntimeError(mask_pii(f"YouTube API 호출 실패: {last_exc}"))


def collect(env: dict[str, str], week_start: dt.date, week_end: dt.date) -> dict[str, Any]:
    """YouTube 주간 조회수, 조회 1천 회당 구독 순증, 발행 영상 수를 수집한다."""
    channel_id = env.get("YOUTUBE_CHANNEL_ID", "").strip()
    oauth_token = env.get("YOUTUBE_OAUTH_ACCESS_TOKEN", "").strip()
    api_key = env.get("YOUTUBE_API_KEY", "").strip()

    if not channel_id or (not oauth_token and not api_key):
        return {
            "status": "skipped",
            "rows": [],
            "reason": "환경변수 미설정(YOUTUBE_CHANNEL_ID 및 YOUTUBE_OAUTH_ACCESS_TOKEN 또는 YOUTUBE_API_KEY)",
            "setup_hint": ".env 에 YouTube 읽기 전용 키를 입력하거나 YouTube Studio CSV를 inbox/youtube/ 에 넣으세요.",
        }

    headers: dict[str, str] = {}
    auth_params: dict[str, str] = {}
    if oauth_token:
        headers["Authorization"] = f"Bearer {oauth_token}"
    else:
        auth_params["key"] = api_key

    # 1) 해당 주 공개 영상 수 조회 (Data API v3)
    pub_after = f"{week_start.isoformat()}T00:00:00Z"
    pub_before = f"{week_end.isoformat()}T23:59:59Z"
    search_q = urllib.parse.urlencode(
        {
            "part": "id",
            "channelId": channel_id,
            "type": "video",
            "publishedAfter": pub_after,
            "publishedBefore": pub_before,
            "maxResults": "50",
            **auth_params,
        }
    )
    search_data = _http_get_json(f"https://www.googleapis.com/youtube/v3/search?{search_q}", headers=headers)
    posts_count = len(search_data.get("items", []))

    views: float | None = None
    lead_val: float | None = None
    note = "YouTube Data API v3 공개 영상 수 수집"

    # 2) OAuth 토큰이 있으면 YouTube Analytics API로 주간 조회수와 구독 순증 조회
    if oauth_token:
        ana_q = urllib.parse.urlencode(
            {
                "ids": f"channel=={channel_id}",
                "startDate": week_start.isoformat(),
                "endDate": week_end.isoformat(),
                "metrics": "views,subscribersGained,subscribersLost",
            }
        )
        ana_data = _http_get_json(f"https://youtubeanalytics.googleapis.com/v2/reports?{ana_q}", headers=headers)
        rows = ana_data.get("rows", [])
        if rows:
            v_num, gained, lost = float(rows[0][0]), float(rows[0][1]), float(rows[0][2])
            net_subs = gained - lost
            views = v_num
            lead_val = round(net_subs / v_num * 1000.0, 2) if v_num > 0 else None
            note = f"YouTube Analytics API 수집(구독 순증 {int(net_subs):+d})"

    row = {
        "week_start": week_start.isoformat(),
        "week_end": week_end.isoformat(),
        "channel": "youtube",
        "lead_value": lead_val,
        "diag_value": views,
        "result_value": None,
        "posts_count": posts_count,
        "as_of": dt.date.today().isoformat(),
        "source": "youtube_api",
        "note": note,
    }
    return {
        "status": "ok",
        "rows": [row],
        "reason": "유튜브 API 수집 완료",
    }

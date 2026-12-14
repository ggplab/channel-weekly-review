#!/usr/bin/env python3
"""선택 API 수집기: Meta Instagram Graph API, 읽기 전용.

표준 라이브러리(urllib.request)만 사용한다.
필수 환경변수(.env):
- INSTAGRAM_ACCESS_TOKEN: 장기 읽기 전용 액세스 토큰 (instagram_manage_insights 권한)
- INSTAGRAM_USER_ID: 인스타그램 프로페셔널(비즈니스 또는 크리에이터) 계정 ID

환경변수가 비어 있으면 안전하게 건너뛰고(skipped) inbox/instagram/ CSV 드롭 데이터를 사용한다.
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

GRAPH_VERSION = "v21.0"


def _http_get_json(url: str) -> dict[str, Any]:
    last_exc: Exception | None = None
    for _ in range(2):
        try:
            req = urllib.request.Request(url, method="GET")
            with urllib.request.urlopen(req, timeout=20) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
    raise RuntimeError(mask_pii(f"Instagram Graph API 호출 실패: {last_exc}"))


def _sum_insight_values(data: dict[str, Any]) -> dict[str, float]:
    out: dict[str, float] = {}
    for item in data.get("data", []):
        name = item.get("name", "")
        total = 0.0
        has_val = False
        for entry in item.get("values", []):
            v = entry.get("value")
            if isinstance(v, (int, float)):
                total += float(v)
                has_val = True
        if has_val:
            out[name] = total
    return out


def collect(env: dict[str, str], week_start: dt.date, week_end: dt.date) -> dict[str, Any]:
    """인스타그램 주간 도달, 팔로우 순증 효율, 프로필 링크 클릭, 게시 수를 수집한다."""
    token = env.get("INSTAGRAM_ACCESS_TOKEN", "").strip()
    user_id = env.get("INSTAGRAM_USER_ID", "").strip()

    if not token or not user_id:
        return {
            "status": "skipped",
            "rows": [],
            "reason": "환경변수 미설정(INSTAGRAM_ACCESS_TOKEN, INSTAGRAM_USER_ID)",
            "setup_hint": ".env 에 Meta Graph API 읽기 전용 토큰을 넣거나 인사이트 CSV를 inbox/instagram/ 에 드롭하세요.",
        }

    since_ts = int(dt.datetime.combine(week_start, dt.time.min, dt.timezone.utc).timestamp())
    until_ts = int(dt.datetime.combine(week_end + dt.timedelta(days=1), dt.time.min, dt.timezone.utc).timestamp())

    ins_q = urllib.parse.urlencode(
        {
            "metric": "reach,follower_count,website_clicks",
            "period": "day",
            "since": str(since_ts),
            "until": str(until_ts),
            "access_token": token,
        }
    )
    ins_data = _http_get_json(f"https://graph.facebook.com/{GRAPH_VERSION}/{user_id}/insights?{ins_q}")
    sums = _sum_insight_values(ins_data)

    reach = sums.get("reach")
    follower_net = sums.get("follower_count")
    link_clicks = sums.get("website_clicks")
    lead_val = round(follower_net / reach * 1000.0, 2) if (follower_net is not None and reach and reach > 0) else None

    # 해당 주 게시물 수 조회
    med_q = urllib.parse.urlencode({"fields": "id,timestamp", "limit": "50", "access_token": token})
    med_data = _http_get_json(f"https://graph.facebook.com/{GRAPH_VERSION}/{user_id}/media?{med_q}")
    posts_count = 0
    for item in med_data.get("data", []):
        ts = (item.get("timestamp") or "")[:10]
        if week_start.isoformat() <= ts <= week_end.isoformat():
            posts_count += 1

    row = {
        "week_start": week_start.isoformat(),
        "week_end": week_end.isoformat(),
        "channel": "instagram",
        "lead_value": lead_val,
        "diag_value": reach,
        "result_value": link_clicks,
        "posts_count": posts_count,
        "as_of": dt.date.today().isoformat(),
        "source": "instagram_api",
        "note": "Meta Graph API 읽기 전용 수집",
    }
    return {
        "status": "ok",
        "rows": [row],
        "reason": "인스타그램 API 수집 완료",
    }

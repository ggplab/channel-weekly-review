#!/usr/bin/env python3
"""선택 API 수집기: Google Analytics 4 (GA4) + Google Search Console (GSC), 읽기 전용.

필수 환경변수(.env):
- GOOGLE_SERVICE_ACCOUNT_JSON: 서비스 계정 JSON 키 파일 경로
- GA4_PROPERTY_ID: GA4 속성 ID (예: properties/123456789 또는 123456789)
- GSC_SITE_URL: Search Console 속성 주소 (예: https://example.com/)
선택 환경변수:
- GA4_HOSTNAME: 특정 호스트명만 필터링할 때 사용

키가 설정되지 않았거나 선택 패키지(google-auth, requests)가 없으면 안전하게 건너뛴다(skipped).
"""
from __future__ import annotations

import datetime as dt
import sys
import urllib.parse
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.common import mask_pii  # noqa: E402

SCOPES = [
    "https://www.googleapis.com/auth/webmasters.readonly",
    "https://www.googleapis.com/auth/analytics.readonly",
]


def _normalize_property(prop_id: str) -> str:
    p = prop_id.strip()
    return p if p.startswith("properties/") else f"properties/{p}"


def _request_with_retry(session: Any, method: str, url: str, payload: dict[str, Any]) -> dict[str, Any]:
    last_exc: Exception | None = None
    for _ in range(2):
        try:
            resp = session.request(method, url, json=payload, timeout=20)
            resp.raise_for_status()
            return resp.json()
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
    raise RuntimeError(mask_pii(f"Google API 호출 실패: {last_exc}"))


def collect(
    env: dict[str, str],
    week_start: dt.date,
    week_end: dt.date,
    channel_id: str = "website",
) -> dict[str, Any]:
    """웹페이지(또는 GA4 연동 티스토리)의 주간 검색 클릭과 전체 세션을 수집한다."""
    key_path_str = env.get("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    prop_key = "TISTORY_GA4_PROPERTY_ID" if channel_id == "tistory" else "GA4_PROPERTY_ID"
    host_key = "TISTORY_GA4_HOSTNAME" if channel_id == "tistory" else "GA4_HOSTNAME"
    prop_id = env.get(prop_key, "").strip()
    site_url = env.get("GSC_SITE_URL", "").strip() if channel_id == "website" else ""
    hostname = env.get(host_key, "").strip()

    missing = []
    if not key_path_str:
        missing.append("GOOGLE_SERVICE_ACCOUNT_JSON")
    if not prop_id:
        missing.append(prop_key)
    if channel_id == "website" and not site_url:
        missing.append("GSC_SITE_URL")

    if missing:
        return {
            "status": "skipped",
            "rows": [],
            "reason": f"환경변수 미설정({', '.join(missing)})",
            "setup_hint": ".env 에 서비스 계정 경로와 GA4/GSC 속성 ID를 설정하거나 inbox/ CSV 드롭을 사용하세요.",
        }

    key_path = Path(key_path_str).expanduser()
    if not key_path.exists():
        return {
            "status": "skipped",
            "rows": [],
            "reason": "서비스 계정 키 파일을 찾을 수 없습니다",
            "setup_hint": "GOOGLE_SERVICE_ACCOUNT_JSON 경로가 올바른지 확인하세요.",
        }

    try:
        import requests  # type: ignore[import-not-found]
        from google.auth.transport.requests import Request  # type: ignore[import-not-found]
        from google.oauth2 import service_account  # type: ignore[import-not-found]
    except ImportError:
        return {
            "status": "skipped",
            "rows": [],
            "reason": "선택 패키지(google-auth, requests) 미설치",
            "setup_hint": "pip install google-auth requests 설치 후 다시 실행하거나 CSV 드롭을 사용하세요.",
        }

    creds = service_account.Credentials.from_service_account_file(str(key_path), scopes=SCOPES)
    creds.refresh(Request())
    session = requests.Session()
    session.headers["Authorization"] = f"Bearer {creds.token}"

    # GA4 전체 세션 및 검색 유입 세션 조회
    ga_prop = _normalize_property(prop_id)
    ga_body: dict[str, Any] = {
        "dateRanges": [{"startDate": week_start.isoformat(), "endDate": week_end.isoformat()}],
        "dimensions": [{"name": "sessionDefaultChannelGroup"}],
        "metrics": [{"name": "sessions"}],
        "limit": 100,
    }
    if hostname:
        ga_body["dimensionFilter"] = {
            "filter": {"fieldName": "hostName", "stringFilter": {"value": hostname}}
        }
    ga_url = f"https://analyticsdata.googleapis.com/v1beta/{ga_prop}:runReport"
    ga_data = _request_with_retry(session, "POST", ga_url, ga_body)

    total_sessions = 0
    organic_sessions = 0
    for r in ga_data.get("rows", []):
        grp = r["dimensionValues"][0]["value"]
        val = int(float(r["metricValues"][0]["value"]))
        total_sessions += val
        if grp == "Organic Search":
            organic_sessions += val

    lead_val: float = float(organic_sessions)
    note = "GA4 API 수집"

    # 웹사이트는 GSC 검색 클릭(집계 지연 2일 보정 7일 창)을 선행 지표로 사용
    if channel_id == "website" and site_url:
        gsc_end = week_end - dt.timedelta(days=2)
        gsc_start = gsc_end - dt.timedelta(days=6)
        encoded_site = urllib.parse.quote(site_url, safe="")
        gsc_url = f"https://www.googleapis.com/webmasters/v3/sites/{encoded_site}/searchAnalytics/query"
        gsc_body = {
            "startDate": gsc_start.isoformat(),
            "endDate": gsc_end.isoformat(),
            "rowLimit": 10,
        }
        gsc_data = _request_with_retry(session, "POST", gsc_url, gsc_body)
        rows = gsc_data.get("rows", [])
        lead_val = float(int(rows[0]["clicks"])) if rows else 0.0
        note = f"GSC 창 {gsc_start.isoformat()}~{gsc_end.isoformat()}, GA4 월~일"

    row = {
        "week_start": week_start.isoformat(),
        "week_end": week_end.isoformat(),
        "channel": channel_id,
        "lead_value": lead_val,
        "diag_value": total_sessions,
        "result_value": None,
        "posts_count": None,
        "as_of": dt.date.today().isoformat(),
        "source": "ga4_gsc_api",
        "note": note,
    }
    return {
        "status": "ok",
        "rows": [row],
        "reason": f"{channel_id} GA4/GSC 수집 완료",
    }

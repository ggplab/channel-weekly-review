#!/usr/bin/env python3
"""공통 유틸리티: 경로, 날짜/주 계산, PII 마스킹, 부분 실패 격리(guard), CSV 멱등 upsert."""
from __future__ import annotations

import csv
import datetime as dt
import json
import os
import re
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = ROOT / "config" / "channels.json"
DEFAULT_DATA_CSV = ROOT / "data" / "weekly_metrics.csv"
DEFAULT_POSTS_CSV = ROOT / "data" / "posts.csv"
DEFAULT_STATUS_JSON = ROOT / "data" / "status.json"
DEFAULT_INBOX_DIR = ROOT / "inbox"

WEEKLY_FIELDS = [
    "week_start",
    "week_end",
    "channel",
    "lead_value",
    "diag_value",
    "result_value",
    "posts_count",
    "as_of",
    "source",
    "note",
]

POST_FIELDS = [
    "published_date",
    "channel",
    "post_id",
    "title",
    "url",
    "views",
    "engagement",
    "note",
]

# PII 및 토큰 마스킹 패턴 (공개 저장소 안전 패턴)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_PHONE_RE = re.compile(r"\b(?:01[016789]|02|0[3-6][1-5])[-.\s]?\d{3,4}[-.\s]?\d{4}\b")
_CARD_RE = re.compile(r"\b(?:\d{4}[-\s]?){3}\d{4}\b")
_BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9._\-~+/]+=*", re.I)
_SECRET_TOKEN_RE = re.compile(
    r"\b(?:[s][k]-[A-Za-z0-9_\-]{12,}|[g][h][o]_[A-Za-z0-9]{12,}|[A][I]za[0-9A-Za-z_\-]{16,}|EAAG[A-Za-z0-9]{16,})\b"
)
_KDATE_RE = re.compile(r"(\d{4})[.\-/]\s*(\d{1,2})[.\-/]\s*(\d{1,2})\.?")


def mask_pii(text: Any) -> str:
    """이메일, 전화번호, 카드번호, API 토큰 등 민감 문자열을 마스킹한다."""
    if text is None:
        return ""
    s = str(text)
    s = _EMAIL_RE.sub("[EMAIL_REDACTED]", s)
    s = _PHONE_RE.sub("[PHONE_REDACTED]", s)
    s = _CARD_RE.sub("[CARD_REDACTED]", s)
    s = _BEARER_RE.sub(r"\1[TOKEN_REDACTED]", s)
    s = _SECRET_TOKEN_RE.sub("[SECRET_REDACTED]", s)
    return s


def guard(name: str, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> dict[str, Any]:
    """부분 실패 격리 래퍼. 한 채널 수집이 예외를 내도 전체 실행을 멈추지 않는다."""
    try:
        res = fn(*args, **kwargs)
        if isinstance(res, dict):
            out = dict(res)
            out.setdefault("ok", True)
            out.setdefault("status", "ok")
            out.setdefault("name", name)
            return out
        return {"ok": True, "status": "ok", "name": name, "result": res}
    except Exception as exc:  # noqa: BLE001
        err = mask_pii(f"{type(exc).__name__}: {exc}")
        return {
            "ok": False,
            "status": "error",
            "name": name,
            "rows": [],
            "error": err,
        }


def load_env(env_path: Path | None = None) -> dict[str, str]:
    """표준 라이브러리만으로 .env 파일을 읽는다. 현재 프로세스 환경변수가 우선한다."""
    env: dict[str, str] = {}
    path = env_path or (ROOT / ".env")
    if path.exists():
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key:
                env[key] = val
    for k, v in os.environ.items():
        if v != "":
            env[k] = v
    return env


def load_channels_config(path: Path | None = None) -> dict[str, Any]:
    cfg_path = path or CONFIG_PATH
    return json.loads(cfg_path.read_text(encoding="utf-8"))


def parse_date(val: Any) -> dt.date | None:
    """ISO, 한국어 점 표기(2026. 8. 11.), 슬래시 표기, Excel 일련번호 날짜를 파싱한다."""
    if val is None or val == "":
        return None
    if isinstance(val, dt.datetime):
        return val.date()
    if isinstance(val, dt.date):
        return val
    s = str(val).strip()
    if not s:
        return None
    # Excel 1900 기준 날짜 일련번호 (예: 45000 ~ 60000)
    if re.fullmatch(r"\d{5}(?:\.\d+)?", s):
        serial = int(float(s))
        if 30000 <= serial <= 70000:
            return dt.date(1899, 12, 30) + dt.timedelta(days=serial)
    m = _KDATE_RE.search(s)
    if m:
        y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
        try:
            return dt.date(y, mo, d)
        except ValueError:
            return None
    # MM/DD/YYYY (미국식)
    m_us = re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)
    if m_us:
        mo, d, y = int(m_us.group(1)), int(m_us.group(2)), int(m_us.group(3))
        try:
            return dt.date(y, mo, d)
        except ValueError:
            return None
    return None


def to_float(val: Any) -> float | None:
    if val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip()
    if not s or s.upper() in ("NA", "N/A", "NULL", "NONE", "-"):
        return None
    s = s.replace(",", "").replace("%", "").replace("원", "").replace("명", "").replace("회", "").strip()
    try:
        return float(s)
    except ValueError:
        return None


def fmt_csv_num(val: Any) -> str:
    num = to_float(val)
    if num is None:
        return ""
    if float(num).is_integer():
        return str(int(num))
    return f"{num:.4f}".rstrip("0").rstrip(".")


def week_bounds(day: dt.date) -> tuple[dt.date, dt.date]:
    """해당 날짜가 속한 주(월요일~일요일)의 시작일과 종료일을 반환한다."""
    start = day - dt.timedelta(days=day.weekday())
    return start, start + dt.timedelta(days=6)


def latest_completed_sunday(ref: dt.date | None = None) -> dt.date:
    """기준일 이하 가장 최근 일요일을 반환한다."""
    today = ref or dt.date.today()
    offset = (today.weekday() + 1) % 7
    return today - dt.timedelta(days=offset)


def recent_weeks(end_date: dt.date, n: int = 12) -> list[tuple[dt.date, dt.date]]:
    """종료일(일요일 기준) 포함 최근 n주의 (월요일, 일요일) 목록을 오래된 순으로 반환한다."""
    return [
        (end_date - dt.timedelta(days=6 + 7 * k), end_date - dt.timedelta(days=7 * k))
        for k in range(n - 1, -1, -1)
    ]


def read_weekly_metrics(csv_path: Path) -> list[dict[str, str]]:
    if not csv_path.exists():
        return []
    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        rows = []
        for raw in reader:
            if not raw:
                continue
            ws = (raw.get("week_start") or "").strip()
            ch = (raw.get("channel") or "").strip()
            if not ws or not ch:
                continue
            row = {k: (raw.get(k) or "").strip() for k in WEEKLY_FIELDS}
            rows.append(row)
        return rows


def read_posts(csv_path: Path) -> list[dict[str, str]]:
    if not csv_path.exists():
        return []
    with csv_path.open("r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        rows = []
        for raw in reader:
            if not raw:
                continue
            pd = (raw.get("published_date") or "").strip()
            ch = (raw.get("channel") or "").strip()
            if not pd or not ch:
                continue
            rows.append({k: (raw.get(k) or "").strip() for k in POST_FIELDS})
        return rows


def normalize_weekly_row(raw: dict[str, Any]) -> dict[str, str]:
    ws_d = parse_date(raw.get("week_start"))
    we_d = parse_date(raw.get("week_end"))
    if ws_d and not we_d:
        we_d = ws_d + dt.timedelta(days=6)
    elif we_d and not ws_d:
        ws_d = we_d - dt.timedelta(days=6)
    if not ws_d:
        raise ValueError(f"유효하지 않은 week_start: {raw.get('week_start')}")
    ch = str(raw.get("channel") or "").strip()
    if not ch:
        raise ValueError("channel 값이 비어 있습니다")
    return {
        "week_start": ws_d.isoformat(),
        "week_end": we_d.isoformat() if we_d else (ws_d + dt.timedelta(days=6)).isoformat(),
        "channel": ch,
        "lead_value": fmt_csv_num(raw.get("lead_value")),
        "diag_value": fmt_csv_num(raw.get("diag_value")),
        "result_value": fmt_csv_num(raw.get("result_value")),
        "posts_count": fmt_csv_num(raw.get("posts_count")),
        "as_of": str(raw.get("as_of") or dt.date.today().isoformat()).strip(),
        "source": mask_pii(str(raw.get("source") or "manual").strip()),
        "note": mask_pii(str(raw.get("note") or "").strip()),
    }


def upsert_weekly_metrics(csv_path: Path, new_rows: list[dict[str, Any]]) -> dict[str, int]:
    """(week_start, channel) 복합키 기준으로 data/weekly_metrics.csv 에 멱등 upsert한다."""
    existing = read_weekly_metrics(csv_path)
    index: dict[tuple[str, str], dict[str, str]] = {
        (r["week_start"], r["channel"]): dict(r) for r in existing
    }
    inserted = 0
    updated = 0
    for item in new_rows:
        norm = normalize_weekly_row(item)
        key = (norm["week_start"], norm["channel"])
        if key not in index:
            index[key] = norm
            inserted += 1
        else:
            prev = index[key]
            merged = dict(prev)
            for field in WEEKLY_FIELDS:
                if field in ("week_start", "channel"):
                    continue
                if norm[field] != "":
                    merged[field] = norm[field]
            if merged != prev:
                index[key] = merged
                updated += 1
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    ordered = sorted(index.values(), key=lambda r: (r["week_start"], r["channel"]))
    with csv_path.open("w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=WEEKLY_FIELDS)
        writer.writeheader()
        writer.writerows(ordered)
    return {"inserted": inserted, "updated": updated, "total": len(ordered)}

#!/usr/bin/env python3
"""inbox/<channel>/ 의 CSV 및 XLSX 드롭 파일을 감지해 표준 주간 지표 행으로 변환한다."""
from __future__ import annotations

import csv
import datetime as dt
import shutil
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from collectors.linkedin_xlsx import parse_linkedin_xlsx, read_xlsx_sheets  # noqa: E402
from scripts.common import (  # noqa: E402
    DEFAULT_DATA_CSV,
    DEFAULT_INBOX_DIR,
    parse_date,
    to_float,
    upsert_weekly_metrics,
    week_bounds,
)

# 플랫폼별 내보내기 헤더 별칭 매핑
_HEADER_ALIASES: dict[str, tuple[str, ...]] = {
    "week_start": ("week_start", "주 시작", "주시작", "시작일", "start_date"),
    "week_end": ("week_end", "주 종료", "주종료", "종료일", "end_date"),
    "date": ("date", "날짜", "일자", "기준일", "day"),
    "channel": ("channel", "채널"),
    "lead_value": (
        "lead_value",
        "lead",
        "선행지표",
        "검색클릭",
        "검색 클릭",
        "검색유입",
        "검색 유입",
        "유료구독순증",
        "유료 구독 순증",
        "구독순증률",
        "팔로우순증률",
        "clicks",
    ),
    "diag_value": (
        "diag_value",
        "diag",
        "진단지표",
        "조회수",
        "전체조회수",
        "방문수",
        "전체방문수",
        "세션",
        "노출수",
        "도달",
        "views",
        "sessions",
        "impressions",
        "reach",
    ),
    "result_value": (
        "result_value",
        "result",
        "결과지표",
        "문의",
        "신청",
        "이웃순증",
        "수익",
        "정산액",
        "광고수익",
        "참여",
        "링크클릭",
        "engagements",
        "revenue",
    ),
    "posts_count": ("posts_count", "posts", "발행수", "발행 수", "게시수", "글수"),
    "as_of": ("as_of", "수집일", "기준시각", "collected_at"),
    "note": ("note", "비고", "메모"),
}


def _read_csv_rows(path: Path) -> list[dict[str, str]]:
    """UTF-8-SIG, UTF-8, CP949 순서로 한국어/영문 CSV를 읽는다."""
    raw_bytes = path.read_bytes()
    text = None
    for enc in ("utf-8-sig", "utf-8", "cp949", "euc-kr"):
        try:
            text = raw_bytes.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        raise ValueError(f"지원하지 않는 문자 인코딩입니다: {path.name}")
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if not lines:
        return []
    reader = csv.DictReader(lines)
    return [dict(r) for r in reader]


def _read_generic_xlsx_rows(path: Path) -> list[dict[str, str]]:
    sheets = read_xlsx_sheets(path)
    for rows in sheets.values():
        non_empty = [r for r in rows if any(cell.strip() for cell in r)]
        if len(non_empty) < 2:
            continue
        headers = [h.strip() for h in non_empty[0]]
        out: list[dict[str, str]] = []
        for vals in non_empty[1:]:
            row_dict = {
                headers[i]: (vals[i].strip() if i < len(vals) else "")
                for i in range(len(headers))
                if headers[i]
            }
            if any(row_dict.values()):
                out.append(row_dict)
        return out
    return []


def _pick(row: dict[str, str], field: str) -> str:
    lower_map = {k.strip().lower(): (v or "").strip() for k, v in row.items() if k}
    for alias in _HEADER_ALIASES.get(field, (field,)):
        val = lower_map.get(alias.lower())
        if val not in (None, ""):
            return val
    return ""


def _parse_tabular_rows(
    raw_rows: list[dict[str, str]], default_channel: str, source_name: str
) -> list[dict[str, Any]]:
    """표준 주간 행은 그대로 정규화하고, 일별 행(date 열)은 월~일 주 단위로 합산한다."""
    weekly_out: list[dict[str, Any]] = []
    daily_buckets: dict[tuple[str, str, str], dict[str, Any]] = {}
    today_iso = dt.date.today().isoformat()

    for raw in raw_rows:
        ch = _pick(raw, "channel") or default_channel
        ws = parse_date(_pick(raw, "week_start"))
        we = parse_date(_pick(raw, "week_end"))
        lead = to_float(_pick(raw, "lead_value"))
        diag = to_float(_pick(raw, "diag_value"))
        res = to_float(_pick(raw, "result_value"))
        posts = to_float(_pick(raw, "posts_count"))
        as_of = _pick(raw, "as_of")
        note = _pick(raw, "note")

        if ws or we:
            if ws and not we:
                we = ws + dt.timedelta(days=6)
            elif we and not ws:
                ws = we - dt.timedelta(days=6)
            weekly_out.append(
                {
                    "week_start": ws.isoformat(),
                    "week_end": we.isoformat(),
                    "channel": ch,
                    "lead_value": lead,
                    "diag_value": diag,
                    "result_value": res,
                    "posts_count": posts,
                    "as_of": as_of or max(we.isoformat(), today_iso),
                    "source": source_name,
                    "note": note,
                }
            )
            continue

        day = parse_date(_pick(raw, "date"))
        if not day:
            continue
        b_ws, b_we = week_bounds(day)
        key = (b_ws.isoformat(), b_we.isoformat(), ch)
        bucket = daily_buckets.setdefault(
            key,
            {
                "week_start": b_ws.isoformat(),
                "week_end": b_we.isoformat(),
                "channel": ch,
                "lead_sum": 0.0,
                "lead_has": False,
                "diag_sum": 0.0,
                "diag_has": False,
                "res_sum": 0.0,
                "res_has": False,
                "posts_sum": 0.0,
                "posts_has": False,
                "max_day": day,
            },
        )
        if day > bucket["max_day"]:
            bucket["max_day"] = day
        if lead is not None:
            bucket["lead_sum"] += lead
            bucket["lead_has"] = True
        if diag is not None:
            bucket["diag_sum"] += diag
            bucket["diag_has"] = True
        if res is not None:
            bucket["res_sum"] += res
            bucket["res_has"] = True
        if posts is not None:
            bucket["posts_sum"] += posts
            bucket["posts_has"] = True

    for b in daily_buckets.values():
        weekly_out.append(
            {
                "week_start": b["week_start"],
                "week_end": b["week_end"],
                "channel": b["channel"],
                "lead_value": round(b["lead_sum"], 4) if b["lead_has"] else None,
                "diag_value": round(b["diag_sum"], 4) if b["diag_has"] else None,
                "result_value": round(b["res_sum"], 4) if b["res_has"] else None,
                "posts_count": int(b["posts_sum"]) if b["posts_has"] else None,
                "as_of": b["max_day"].isoformat(),
                "source": source_name,
                "note": "일별 파일 자동 주간 집계",
            }
        )
    return weekly_out


def collect_channel_inbox(
    channel_id: str,
    inbox_dir: Path = DEFAULT_INBOX_DIR,
    archive: bool = False,
) -> dict[str, Any]:
    """특정 채널의 inbox/<channel>/ 폴더에서 CSV/XLSX 파일을 읽어 표준 행을 반환한다."""
    ch_dir = inbox_dir / channel_id
    files: list[Path] = []
    if ch_dir.exists() and ch_dir.is_dir():
        files.extend(
            sorted(
                p
                for p in ch_dir.iterdir()
                if p.is_file() and p.suffix.lower() in (".csv", ".xlsx") and not p.name.startswith("~$")
            )
        )
    # 루트 inbox/ 에 <channel>_*.csv 또는 <channel>_*.xlsx 로 둔 경우도 함께 인식
    if inbox_dir.exists():
        for ext in ("*.csv", "*.xlsx"):
            for p in sorted(inbox_dir.glob(f"{channel_id}_{ext}")):
                if p.is_file() and not p.name.startswith("~$"):
                    files.append(p)

    if not files:
        return {
            "status": "skipped",
            "rows": [],
            "files": [],
            "reason": f"inbox/{channel_id}/ 에 새 파일 없음",
        }

    collected_rows: list[dict[str, Any]] = []
    processed_files: list[str] = []
    for fpath in files:
        ext = fpath.suffix.lower()
        if ext == ".xlsx" and channel_id == "linkedin":
            parsed = parse_linkedin_xlsx(fpath)
            collected_rows.append(parsed["weekly_row"])
        elif ext == ".xlsx":
            raw_rows = _read_generic_xlsx_rows(fpath)
            collected_rows.extend(_parse_tabular_rows(raw_rows, channel_id, f"xlsx_drop:{fpath.name}"))
        else:
            raw_rows = _read_csv_rows(fpath)
            collected_rows.extend(_parse_tabular_rows(raw_rows, channel_id, f"csv_drop:{fpath.name}"))
        processed_files.append(fpath.name)
        if archive:
            arch_dir = inbox_dir / "_processed" / channel_id
            arch_dir.mkdir(parents=True, exist_ok=True)
            shutil.move(str(fpath), str(arch_dir / fpath.name))

    return {
        "status": "ok",
        "rows": collected_rows,
        "files": processed_files,
        "reason": f"{len(processed_files)}개 파일에서 {len(collected_rows)}행 추출",
    }


def ingest_inbox_all(
    channel_ids: list[str],
    inbox_dir: Path = DEFAULT_INBOX_DIR,
    data_csv: Path = DEFAULT_DATA_CSV,
    archive: bool = False,
) -> dict[str, Any]:
    """모든 채널의 inbox 파일을 읽어 data/weekly_metrics.csv 에 멱등 upsert한다."""
    all_rows: list[dict[str, Any]] = []
    per_channel: dict[str, Any] = {}
    for cid in channel_ids:
        res = collect_channel_inbox(cid, inbox_dir=inbox_dir, archive=archive)
        per_channel[cid] = {
            "status": res["status"],
            "files": res.get("files", []),
            "rows": len(res.get("rows", [])),
            "reason": res.get("reason", ""),
        }
        all_rows.extend(res.get("rows", []))
    upsert_summary = (
        upsert_weekly_metrics(data_csv, all_rows)
        if all_rows
        else {"inserted": 0, "updated": 0, "total": 0}
    )
    return {"channels": per_channel, "upsert": upsert_summary}

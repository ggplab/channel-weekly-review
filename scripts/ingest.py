#!/usr/bin/env python3
"""8개 채널 주간 데이터 수집 오케스트레이터.

1) inbox/<channel>/ 의 CSV/XLSX 드롭 파일을 감지해 적재한다.
2) .env 에 읽기 전용 API 키가 설정된 채널(website, youtube, instagram, tistory)은 API 수집기를 실행한다.
3) 모든 어댑터는 guard() 로 부분 실패를 격리한다. 한 채널이 실패해도 나머지를 끝까지 수집하고
   결과를 data/status.json 에 기록한다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from collectors import csv_drop, ga4_gsc, instagram_api, youtube_api  # noqa: E402
from scripts.common import (  # noqa: E402
    CONFIG_PATH,
    DEFAULT_DATA_CSV,
    DEFAULT_INBOX_DIR,
    DEFAULT_STATUS_JSON,
    guard,
    latest_completed_sunday,
    load_channels_config,
    load_env,
    mask_pii,
    parse_date,
    upsert_weekly_metrics,
    week_bounds,
)


def default_api_adapters(env: dict[str, str], week_start: dt.date, week_end: dt.date) -> dict[str, Callable[[], dict[str, Any]]]:
    return {
        "website": lambda: ga4_gsc.collect(env, week_start, week_end, channel_id="website"),
        "youtube": lambda: youtube_api.collect(env, week_start, week_end),
        "instagram": lambda: instagram_api.collect(env, week_start, week_end),
        "tistory": lambda: ga4_gsc.collect(env, week_start, week_end, channel_id="tistory"),
    }


def run_ingest(
    *,
    config_path: Path = CONFIG_PATH,
    data_csv: Path = DEFAULT_DATA_CSV,
    inbox_dir: Path = DEFAULT_INBOX_DIR,
    status_json: Path = DEFAULT_STATUS_JSON,
    env_path: Path | None = None,
    week_end: dt.date | None = None,
    archive: bool = False,
    api_adapters: dict[str, Callable[[], dict[str, Any]]] | None = None,
) -> dict[str, Any]:
    """모든 활성 채널에 대해 inbox 드롭과 선택 API 수집을 수행하고 data/weekly_metrics.csv 에 upsert한다."""
    cfg = load_channels_config(config_path)
    env = load_env(env_path)
    target_end = week_end or latest_completed_sunday()
    target_start, target_end = week_bounds(target_end)

    adapters = api_adapters if api_adapters is not None else default_api_adapters(env, target_start, target_end)

    all_rows: list[dict[str, Any]] = []
    channels_status: dict[str, dict[str, Any]] = {}

    for ch in cfg.get("channels", []):
        cid = ch["id"]
        if not ch.get("enabled", True):
            channels_status[cid] = {
                "name": ch["name"],
                "mode": ch.get("collection_mode", "manual"),
                "status": "disabled",
                "rows_collected": 0,
                "steps": [],
            }
            continue

        steps: list[dict[str, Any]] = []
        ch_rows: list[dict[str, Any]] = []

        # 1) inbox CSV/XLSX 드롭 수집 (모든 채널 지원)
        drop_res = guard(
            f"{cid}:csv_drop",
            csv_drop.collect_channel_inbox,
            cid,
            inbox_dir=inbox_dir,
            archive=archive,
        )
        steps.append(
            {
                "adapter": "csv_drop",
                "status": drop_res.get("status", "error"),
                "rows": len(drop_res.get("rows", [])),
                "files": drop_res.get("files", []),
                "reason": mask_pii(drop_res.get("reason") or drop_res.get("error") or ""),
            }
        )
        ch_rows.extend(drop_res.get("rows", []))

        # 2) 선택 API 수집 어댑터 (환경변수가 설정된 경우 동작)
        if cid in adapters:
            api_res = guard(f"{cid}:api", adapters[cid])
            steps.append(
                {
                    "adapter": f"{cid}_api",
                    "status": api_res.get("status", "error"),
                    "rows": len(api_res.get("rows", [])),
                    "reason": mask_pii(api_res.get("reason") or api_res.get("error") or ""),
                    "setup_hint": mask_pii(api_res.get("setup_hint") or ""),
                }
            )
            ch_rows.extend(api_res.get("rows", []))

        # 채널 종합 상태 판정
        step_statuses = [s["status"] for s in steps]
        if "error" in step_statuses and ch_rows:
            overall = "partial_error"
        elif "error" in step_statuses:
            overall = "error"
        elif ch_rows:
            overall = "ok"
        else:
            overall = "skipped"

        channels_status[cid] = {
            "name": ch["name"],
            "mode": ch.get("collection_mode", "manual"),
            "status": overall,
            "rows_collected": len(ch_rows),
            "steps": steps,
        }
        all_rows.extend(ch_rows)

    upsert_res = (
        upsert_weekly_metrics(data_csv, all_rows)
        if all_rows
        else {"inserted": 0, "updated": 0, "total": len(data_csv.read_text(encoding="utf-8").splitlines()) - 1 if data_csv.exists() else 0}
    )

    summary = {
        "ran_at": dt.datetime.now().isoformat(timespec="seconds"),
        "target_week": {"start": target_start.isoformat(), "end": target_end.isoformat()},
        "data_csv": str(data_csv),
        "upsert": upsert_res,
        "channels": channels_status,
    }
    status_json.parent.mkdir(parents=True, exist_ok=True)
    status_json.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    return summary


def main() -> int:
    ap = argparse.ArgumentParser(description="8개 채널 주간 성과 데이터 수집 및 멱등 적재")
    ap.add_argument("--config", type=Path, default=CONFIG_PATH)
    ap.add_argument("--data", type=Path, default=DEFAULT_DATA_CSV)
    ap.add_argument("--inbox", type=Path, default=DEFAULT_INBOX_DIR)
    ap.add_argument("--status", type=Path, default=DEFAULT_STATUS_JSON)
    ap.add_argument("--env", type=Path, default=None)
    ap.add_argument("--end", help="대상 주 종료일 YYYY-MM-DD (기본: 가장 최근 일요일)")
    ap.add_argument("--archive", action="store_true", help="처리된 inbox 파일을 inbox/_processed/ 로 이동")
    args = ap.parse_args()

    end_d = parse_date(args.end) if args.end else None
    summary = run_ingest(
        config_path=args.config,
        data_csv=args.data,
        inbox_dir=args.inbox,
        status_json=args.status,
        env_path=args.env,
        week_end=end_d,
        archive=args.archive,
    )
    up = summary["upsert"]
    print(
        f"수집 완료 ({summary['target_week']['start']}~{summary['target_week']['end']}): "
        f"신규 {up['inserted']}행, 갱신 {up['updated']}행, 전체 {up['total']}행"
    )
    for cid, info in summary["channels"].items():
        print(f"  - {info['name']} ({cid}): {info['status']} ({info['rows_collected']}행)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

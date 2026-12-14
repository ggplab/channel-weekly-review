#!/usr/bin/env python3
"""channel-weekly-review 종합 자동 검증 테스트 (Python 3 표준 라이브러리 unittest)."""
from __future__ import annotations

import datetime as dt
import json
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from collectors.linkedin_xlsx import parse_linkedin_xlsx  # noqa: E402
from scripts.common import (  # noqa: E402
    CONFIG_PATH,
    guard,
    load_channels_config,
    mask_pii,
    read_weekly_metrics,
)
from scripts.ingest import run_ingest  # noqa: E402
from scripts.review import (  # noqa: E402
    build_review_model,
    chart_svg,
    classify,
    find_spikes,
    load_judgment_safe,
    render_html,
)


def _create_sample_linkedin_xlsx(dest: Path) -> None:
    """표준 라이브러리 zipfile 만으로 최소 유효 LinkedIn Creator Analytics .xlsx 파일을 생성한다."""
    shared_strings = [
        "전반적인 성과",
        "2026. 12. 7.~2026. 12. 13.",
        "노출수",
        "회원 도달",
        "날짜",
        "참여수",
        "2026. 12. 7.",
        "2026. 12. 8.",
        "2026. 12. 13.",
        "2026. 12. 13.의 총 팔로워",
        "새 팔로워",
        "게시물 URL",
        "게시 날짜",
        "https://www.linkedin.com/feed/update/urn:li:share:9000000000000000001/",
    ]
    ss_idx = {s: i for i, s in enumerate(shared_strings)}

    def s_cell(ref: str, text: str) -> str:
        return f'<c r="{ref}" t="s"><v>{ss_idx[text]}</v></c>'

    def n_cell(ref: str, num: int | float) -> str:
        return f'<c r="{ref}"><v>{num}</v></c>'

    wb_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        "<sheets>"
        '<sheet name="검색" sheetId="1" r:id="rId1"/>'
        '<sheet name="참여" sheetId="2" r:id="rId2"/>'
        '<sheet name="팔로워" sheetId="3" r:id="rId3"/>'
        '<sheet name="인기 게시물" sheetId="4" r:id="rId4"/>'
        "</sheets></workbook>"
    )
    rels_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet2.xml"/>'
        '<Relationship Id="rId3" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet3.xml"/>'
        '<Relationship Id="rId4" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet4.xml"/>'
        "</Relationships>"
    )
    ss_xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        + "".join(f"<si><t>{s}</t></si>" for s in shared_strings)
        + "</sst>"
    )
    sheet1 = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
        f'<row r="1">{s_cell("A1", "전반적인 성과")}{s_cell("B1", "2026. 12. 7.~2026. 12. 13.")}</row>'
        f'<row r="2">{s_cell("A2", "노출수")}{n_cell("B2", 5000)}</row>'
        f'<row r="3">{s_cell("A3", "회원 도달")}{n_cell("B3", 2800)}</row>'
        "</sheetData></worksheet>"
    )
    sheet2 = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
        f'<row r="1">{s_cell("A1", "날짜")}{s_cell("B1", "노출수")}{s_cell("C1", "참여수")}</row>'
        f'<row r="2">{s_cell("A2", "2026. 12. 7.")}{n_cell("B2", 2000)}{n_cell("C2", 60)}</row>'
        f'<row r="3">{s_cell("A3", "2026. 12. 8.")}{n_cell("B3", 3000)}{n_cell("C3", 90)}</row>'
        "</sheetData></worksheet>"
    )
    sheet3 = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
        f'<row r="1">{s_cell("A1", "2026. 12. 13.의 총 팔로워")}{n_cell("B1", 1250)}</row>'
        f'<row r="2">{s_cell("A2", "날짜")}{s_cell("B2", "새 팔로워")}</row>'
        f'<row r="3">{s_cell("A3", "2026. 12. 7.")}{n_cell("B3", 8)}</row>'
        f'<row r="4">{s_cell("A4", "2026. 12. 13.")}{n_cell("B4", 7)}</row>'
        "</sheetData></worksheet>"
    )
    sheet4 = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData>'
        f'<row r="1">{s_cell("A1", "게시물 URL")}{s_cell("B1", "게시 날짜")}{s_cell("C1", "참여수")}</row>'
        f'<row r="2">{s_cell("A2", "https://www.linkedin.com/feed/update/urn:li:share:9000000000000000001/")}{s_cell("B2", "2026. 12. 8.")}{n_cell("C2", 90)}</row>'
        "</sheetData></worksheet>"
    )

    dest.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(dest, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("xl/workbook.xml", wb_xml)
        zf.writestr("xl/_rels/workbook.xml.rels", rels_xml)
        zf.writestr("xl/sharedStrings.xml", ss_xml)
        zf.writestr("xl/worksheets/sheet1.xml", sheet1)
        zf.writestr("xl/worksheets/sheet2.xml", sheet2)
        zf.writestr("xl/worksheets/sheet3.xml", sheet3)
        zf.writestr("xl/worksheets/sheet4.xml", sheet4)


class TestClassify(unittest.TestCase):
    def setUp(self) -> None:
        self.w = ["2026-12-07", "2026-12-13"]
        self.pw = ["2026-11-30", "2026-12-06"]

    def test_up_down_flat_and_min_change_boundary(self) -> None:
        cfg = {"kind": "count", "min_change": 15}
        st, _ = classify(cfg, {"value": 115, "prev": 100, "window": self.w, "prev_window": self.pw, "as_of": "2026-12-14"})
        self.assertEqual(st, "up")
        st, _ = classify(cfg, {"value": 85, "prev": 100, "window": self.w, "prev_window": self.pw, "as_of": "2026-12-14"})
        self.assertEqual(st, "down")
        st, _ = classify(cfg, {"value": 114, "prev": 100, "window": self.w, "prev_window": self.pw, "as_of": "2026-12-14"})
        self.assertEqual(st, "flat")

    def test_zero_prev_rate_is_unknown(self) -> None:
        cfg = {"kind": "rate", "min_change": 0.5}
        st, why = classify(cfg, {"value": 2.5, "prev": 0, "window": self.w, "prev_window": self.pw, "as_of": "2026-12-14"})
        self.assertEqual(st, "unk")
        self.assertIn("0", why)

    def test_window_mismatch_and_stale_as_of_are_unknown(self) -> None:
        cfg = {"kind": "count", "min_change": 5}
        # 창 길이 불일치 (3일 vs 7일)
        st, _ = classify(cfg, {"value": 50, "prev": 20, "window": ["2026-12-11", "2026-12-13"], "prev_window": self.pw, "as_of": "2026-12-14"})
        self.assertEqual(st, "unk")
        # 창 간격 불일치 (중간 1주 빠짐)
        st, _ = classify(cfg, {"value": 50, "prev": 20, "window": self.w, "prev_window": ["2026-11-23", "2026-11-29"], "as_of": "2026-12-14"})
        self.assertEqual(st, "unk")
        # 수집 시각이 창 끝보다 이름 (옛 값)
        st, why = classify(cfg, {"value": 50, "prev": 20, "window": self.w, "prev_window": self.pw, "as_of": "2026-12-10"})
        self.assertEqual(st, "unk")
        self.assertIn("옛 값", why)

    def test_tally_and_missing_value(self) -> None:
        st, _ = classify({"kind": "tally", "min_change": 1}, {"value": 3, "prev": 1})
        self.assertEqual(st, "count")
        st, _ = classify({"kind": "count", "min_change": 5}, {"value": None, "prev": 10})
        self.assertEqual(st, "unk")


class TestFindSpikes(unittest.TestCase):
    def test_detects_high_spike_with_mad(self) -> None:
        series = [100, 105, 98, 102, 104, 99, 101, 280, 103, 97, 100, 102]
        spikes = find_spikes(series, min_change=20)
        self.assertEqual(len(spikes), 1)
        self.assertEqual(spikes[0]["index"], 7)
        self.assertEqual(spikes[0]["dir"], "up")
        self.assertGreaterEqual(spikes[0]["z"], 3.5)

    def test_normal_series_has_no_spike_and_mad_zero_rule(self) -> None:
        normal = [100, 102, 99, 101, 103, 98, 100, 102, 101, 99, 100, 101]
        self.assertEqual(find_spikes(normal, min_change=15), [])

        flat_with_spike = [50, 50, 50, 50, 50, 50, 50, 95, 50, 50]
        spikes = find_spikes(flat_with_spike, min_change=20)
        self.assertEqual(len(spikes), 1)
        self.assertIsNone(spikes[0]["z"])
        self.assertEqual(spikes[0]["index"], 7)

    def test_short_series_returns_empty(self) -> None:
        self.assertEqual(find_spikes([10, 10, 10, 10, 500], min_change=5), [])


class TestIngestAndFaultInjection(unittest.TestCase):
    def test_csv_and_linkedin_xlsx_idempotent_upsert(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            inbox = tmp / "inbox"
            data_csv = tmp / "data" / "weekly_metrics.csv"
            status_json = tmp / "data" / "status.json"

            # 1) LinkedIn .xlsx 생성
            li_xlsx = inbox / "linkedin" / "AggregateAnalytics_demo_2026-12-07_2026-12-13.xlsx"
            _create_sample_linkedin_xlsx(li_xlsx)
            parsed = parse_linkedin_xlsx(li_xlsx)
            self.assertEqual(parsed["impressions"], 5000.0)
            self.assertEqual(parsed["engagements"], 150.0)
            self.assertEqual(parsed["new_followers"], 15.0)
            self.assertEqual(parsed["weekly_row"]["lead_value"], 3.0)

            # 2) 네이버 블로그 일별 CSV 드롭 (한국어 헤더)
            nb_dir = inbox / "naver_blog"
            nb_dir.mkdir(parents=True, exist_ok=True)
            (nb_dir / "daily.csv").write_text(
                "날짜,검색유입,조회수,이웃순증,발행수\n"
                "2026-12-07,400,700,5,1\n"
                "2026-12-10,500,850,7,1\n",
                encoding="utf-8",
            )

            # 3) 브런치 표준 주간 CSV 드롭
            br_dir = inbox / "brunch"
            br_dir.mkdir(parents=True, exist_ok=True)
            (br_dir / "manual.csv").write_text(
                "week_start,week_end,channel,lead_value,diag_value,result_value,posts_count,as_of,source,note\n"
                "2026-12-07,2026-12-13,brunch,2.5,1600,1,1,2026-12-14,manual,캡처 정리\n",
                encoding="utf-8",
            )

            # 1차 실행
            res1 = run_ingest(
                config_path=CONFIG_PATH,
                data_csv=data_csv,
                inbox_dir=inbox,
                status_json=status_json,
                week_end=dt.date(2026, 12, 13),
                api_adapters={},
            )
            self.assertEqual(res1["upsert"]["inserted"], 3)
            self.assertEqual(res1["upsert"]["total"], 3)

            # 2차 재실행 (멱등성: 행 수 유지, inserted=0)
            res2 = run_ingest(
                config_path=CONFIG_PATH,
                data_csv=data_csv,
                inbox_dir=inbox,
                status_json=status_json,
                week_end=dt.date(2026, 12, 13),
                api_adapters={},
            )
            self.assertEqual(res2["upsert"]["inserted"], 0)
            self.assertEqual(res2["upsert"]["updated"], 0)
            self.assertEqual(res2["upsert"]["total"], 3)

            rows = {(r["week_start"], r["channel"]): r for r in read_weekly_metrics(data_csv)}
            self.assertEqual(rows[("2026-12-07", "linkedin")]["lead_value"], "3")
            self.assertEqual(rows[("2026-12-07", "linkedin")]["diag_value"], "5000")
            self.assertEqual(rows[("2026-12-07", "naver_blog")]["lead_value"], "900")
            self.assertEqual(rows[("2026-12-07", "naver_blog")]["diag_value"], "1550")
            self.assertEqual(rows[("2026-12-07", "brunch")]["lead_value"], "2.5")

    def test_guard_fault_injection_isolates_failure_and_masks_pii(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            inbox = tmp / "inbox"
            data_csv = tmp / "data" / "weekly_metrics.csv"
            status_json = tmp / "data" / "status.json"

            # website 는 정상 파일 드롭
            web_dir = inbox / "website"
            web_dir.mkdir(parents=True, exist_ok=True)
            (web_dir / "web.csv").write_text(
                "week_start,week_end,channel,lead_value,diag_value,result_value,posts_count,as_of\n"
                "2026-12-07,2026-12-13,website,210,1100,3,2,2026-12-14\n",
                encoding="utf-8",
            )

            # youtube API 어댑터에 강제 예외 + 민감정보 포함 고장 주입
            def broken_youtube() -> dict:
                raise RuntimeError("인증 실패: contact 010-1234-5678, user@example.test")

            summary = run_ingest(
                config_path=CONFIG_PATH,
                data_csv=data_csv,
                inbox_dir=inbox,
                status_json=status_json,
                week_end=dt.date(2026, 12, 13),
                api_adapters={"youtube": broken_youtube},
            )
            self.assertEqual(summary["channels"]["youtube"]["status"], "error")
            self.assertEqual(summary["channels"]["website"]["status"], "ok")
            self.assertEqual(summary["upsert"]["total"], 1)

            raw_status = status_json.read_text(encoding="utf-8")
            self.assertNotIn("010-1234-5678", raw_status)
            self.assertNotIn("user@example.test", raw_status)
            self.assertIn("[PHONE_REDACTED]", raw_status)
            self.assertIn("[EMAIL_REDACTED]", raw_status)

            # guard 단독 호출 확인
            g = guard("fail_test", lambda: 1 / 0)
            self.assertFalse(g["ok"])
            self.assertEqual(g["status"], "error")
            self.assertEqual(mask_pii("카드 1234-5678-9012-3456"), "카드 [CARD_REDACTED]")


class TestDemoAndFallback(unittest.TestCase):
    def test_demo_cli_generates_complete_html(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "review.py"), "--demo"],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        sample_html = ROOT / "examples" / "sample_report.html"
        self.assertTrue(sample_html.exists())
        text = sample_html.read_text(encoding="utf-8")

        # 필수 섹션 검증
        for marker in ('id="dashboard"', 'id="verdict"', 'id="channels"', 'id="appendix"'):
            self.assertIn(marker, text)
        # 8개 채널 카드 모두 존재
        for cid in ("website", "youtube", "naver_blog", "brunch", "naver_premium", "instagram", "linkedin", "tistory"):
            self.assertIn(f'id="ch-{cid}"', text)
        # 2패널 SVG 및 이중축 금지 속성 8개 확인
        self.assertEqual(text.count('data-panels="2" data-dual-axis="false"'), 8)
        # 카피라이트 푸터 확인
        self.assertIn("BuildnWrite. All rights reserved.", text)

    def test_llm_fallback_and_hallucination_guard(self) -> None:
        cfg = load_channels_config(CONFIG_PATH)
        weekly = read_weekly_metrics(ROOT / "examples" / "sample_weekly_metrics.csv")
        model = build_review_model(config=cfg, weekly_rows=weekly, post_rows=[])

        with tempfile.TemporaryDirectory() as td:
            tmp = Path(td)
            # 1) 파일 없음 폴백
            j_missing, note_missing = load_judgment_safe(tmp / "nonexistent.json")
            self.assertEqual(j_missing, {})
            self.assertTrue(note_missing)

            # 2) 빈 파일 폴백
            empty_f = tmp / "empty.json"
            empty_f.write_text("", encoding="utf-8")
            j_empty, note_empty = load_judgment_safe(empty_f)
            self.assertEqual(j_empty, {})
            self.assertTrue(note_empty)

            # 3) 깨진 JSON 폴백
            broken_f = tmp / "broken.json"
            broken_f.write_text("{invalid json", encoding="utf-8")
            j_broken, note_broken = load_judgment_safe(broken_f)
            self.assertEqual(j_broken, {})
            self.assertIn("파싱 실패", note_broken)

            # 폴백 상태에서 HTML 정상 생성
            html_out = render_html(model, j_broken, fallback_note=note_broken)
            self.assertIn('id="dashboard"', html_out)
            self.assertIn('id="ch-linkedin"', html_out)

        # 환각 차단: 존재하지 않는 cause ID 는 렌더링되지 않고 원인 미확인 처리
        fake_judgment = {
            "events": [
                {
                    "channel": "website",
                    "week": "2026-11-09",
                    "cause": ["hallucinated-id-999"],
                    "text": "지어낸 사건 설명입니다.",
                }
            ]
        }
        html_guarded = render_html(model, fake_judgment)
        self.assertNotIn("지어낸 사건 설명입니다.", html_guarded)
        self.assertIn("원인 미확인", html_guarded)

    def test_chart_svg_splits_missing_segments(self) -> None:
        wks = [f"2026-09-{i:02d}" for i in range(1, 13)]
        line = [10, 12, 11, None, 15, 16, 14, 18, 17, 19, 20, 21]
        bars = [100, 110, 105, None, 120, 125, 115, 130, 128, 135, 140, 145]
        svg = chart_svg("선행", "진단", line, bars, wks, {})
        # 결측으로 인해 선 path가 2개 구간으로 분리되어야 한다
        self.assertEqual(svg.count('class="ln"'), 2)


if __name__ == "__main__":
    unittest.main()

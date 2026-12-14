#!/usr/bin/env python3
"""표준 라이브러리(zipfile + ElementTree) 기반 LinkedIn Creator Analytics .xlsx 파서.

외부 패키지(openpyxl 등) 없이 OOXML(.xlsx) 파일의 시트, 공유 문자열, 셀 좌표를 직접 읽는다.
한국어 UI('검색', '참여', '팔로워', '인기 게시물')와 영어 UI('Discovery', 'Engagement',
'Followers', 'Top posts') 시트 이름을 모두 지원한다.
"""
from __future__ import annotations

import datetime as dt
import re
import sys
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.common import parse_date, to_float, week_bounds  # noqa: E402

_NS_MAIN = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
_NS_REL = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_NS_PKG_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
_CELL_REF_RE = re.compile(r"^([A-Za-z]+)(\d+)$")


def _col_to_index(col_letters: str) -> int:
    idx = 0
    for ch in col_letters.upper():
        idx = idx * 26 + (ord(ch) - ord("A") + 1)
    return idx - 1


def _load_shared_strings(zf: zipfile.ZipFile) -> list[str]:
    if "xl/sharedStrings.xml" not in zf.namelist():
        return []
    root = ET.fromstring(zf.read("xl/sharedStrings.xml"))
    strings: list[str] = []
    for si in root.findall(f"{{{_NS_MAIN}}}si"):
        texts = [t.text or "" for t in si.iter(f"{{{_NS_MAIN}}}t")]
        strings.append("".join(texts))
    return strings


def _workbook_sheet_targets(zf: zipfile.ZipFile) -> list[tuple[str, str]]:
    """(시트 이름, zip 내부 경로) 목록을 반환한다."""
    if "xl/workbook.xml" not in zf.namelist():
        return []
    wb_root = ET.fromstring(zf.read("xl/workbook.xml"))
    rel_map: dict[str, str] = {}
    rels_path = "xl/_rels/workbook.xml.rels"
    if rels_path in zf.namelist():
        rels_root = ET.fromstring(zf.read(rels_path))
        for rel in rels_root.findall(f"{{{_NS_PKG_REL}}}Relationship"):
            rid = rel.attrib.get("Id", "")
            target = rel.attrib.get("Target", "").lstrip("/")
            if not target.startswith("xl/"):
                target = "xl/" + target
            rel_map[rid] = target

    sheets: list[tuple[str, str]] = []
    sheets_el = wb_root.find(f"{{{_NS_MAIN}}}sheets")
    if sheets_el is None:
        return sheets
    for sh in sheets_el.findall(f"{{{_NS_MAIN}}}sheet"):
        name = sh.attrib.get("name", "")
        rid = sh.attrib.get(f"{{{_NS_REL}}}id", "")
        target = rel_map.get(rid)
        if target and target in zf.namelist():
            sheets.append((name, target))
    return sheets


def _parse_sheet_xml(xml_bytes: bytes, shared: list[str]) -> list[list[str]]:
    root = ET.fromstring(xml_bytes)
    sheet_data = root.find(f"{{{_NS_MAIN}}}sheetData")
    if sheet_data is None:
        return []
    rows: list[list[str]] = []
    for row_el in sheet_data.findall(f"{{{_NS_MAIN}}}row"):
        cells: dict[int, str] = {}
        max_col = -1
        seq_col = 0
        for c_el in row_el.findall(f"{{{_NS_MAIN}}}c"):
            ref = c_el.attrib.get("r", "")
            m = _CELL_REF_RE.match(ref)
            col_idx = _col_to_index(m.group(1)) if m else seq_col
            seq_col = col_idx + 1
            ctype = c_el.attrib.get("t", "")
            val = ""
            if ctype == "s":
                v_el = c_el.find(f"{{{_NS_MAIN}}}v")
                if v_el is not None and v_el.text is not None:
                    sidx = int(v_el.text)
                    val = shared[sidx] if 0 <= sidx < len(shared) else ""
            elif ctype == "inlineStr":
                texts = [t.text or "" for t in c_el.iter(f"{{{_NS_MAIN}}}t")]
                val = "".join(texts)
            else:
                v_el = c_el.find(f"{{{_NS_MAIN}}}v")
                if v_el is not None and v_el.text is not None:
                    val = v_el.text
            cells[col_idx] = val.strip()
            if col_idx > max_col:
                max_col = col_idx
        if max_col >= 0:
            rows.append([cells.get(i, "") for i in range(max_col + 1)])
    return rows


def read_xlsx_sheets(path: Path) -> dict[str, list[list[str]]]:
    """OOXML .xlsx 파일의 모든 시트를 {시트명: 행 리스트} 형태로 읽는다."""
    with zipfile.ZipFile(path, "r") as zf:
        shared = _load_shared_strings(zf)
        result: dict[str, list[list[str]]] = {}
        for name, target in _workbook_sheet_targets(zf):
            result[name] = _parse_sheet_xml(zf.read(target), shared)
        return result


def _find_sheet(sheets: dict[str, list[list[str]]], candidates: tuple[str, ...]) -> list[list[str]]:
    lower_map = {k.strip().lower(): v for k, v in sheets.items()}
    for cand in candidates:
        key = cand.lower()
        if key in lower_map:
            return lower_map[key]
    for name, rows in sheets.items():
        low = name.strip().lower()
        if any(c.lower() in low for c in candidates):
            return rows
    return []


def _parse_date_range(text: str) -> tuple[dt.date | None, dt.date | None]:
    if not text:
        return None, None
    for sep in ("~", " - ", " to "):
        if sep in text:
            left, _, right = text.partition(sep)
            return parse_date(left.strip()), parse_date(right.strip())
    return None, None


def parse_linkedin_xlsx(path: Path) -> dict[str, Any]:
    """LinkedIn Creator Analytics .xlsx 파일을 파싱해 요약 지표와 표준 주간 행을 반환한다."""
    sheets = read_xlsx_sheets(path)
    if not sheets:
        raise ValueError(f"읽을 수 있는 시트가 없습니다: {path.name}")

    export_start: dt.date | None = None
    export_end: dt.date | None = None
    impressions: float | None = None
    members_reached: float | None = None
    total_followers: float | None = None

    # 1) 검색 / Discovery 시트
    discovery_rows = _find_sheet(sheets, ("검색", "Discovery", "Overview"))
    for row in discovery_rows:
        if len(row) < 2:
            continue
        k, v = row[0].strip(), row[1].strip()
        kl = k.lower()
        if ("전반적인 성과" in k or "overall performance" in kl) and v:
            export_start, export_end = _parse_date_range(v)
        elif "노출수" in k or kl == "impressions":
            impressions = to_float(v)
        elif "회원 도달" in k or "members reached" in kl:
            members_reached = to_float(v)

    # 2) 참여 / Engagement 시트 (일별 노출수, 참여수)
    daily_dates: list[dt.date] = []
    daily_impressions = 0.0
    daily_engagements = 0.0
    has_daily_imp = False
    has_daily_eng = False
    engagement_rows = _find_sheet(sheets, ("참여", "Engagement"))
    for row in engagement_rows:
        if len(row) < 2:
            continue
        d = parse_date(row[0])
        if not d:
            continue
        daily_dates.append(d)
        imp_v = to_float(row[1]) if len(row) > 1 else None
        eng_v = to_float(row[2]) if len(row) > 2 else None
        if imp_v is not None:
            daily_impressions += imp_v
            has_daily_imp = True
        if eng_v is not None:
            daily_engagements += eng_v
            has_daily_eng = True

    if impressions is None and has_daily_imp:
        impressions = daily_impressions

    # 3) 팔로워 / Followers 시트
    new_followers = 0.0
    has_new_followers = False
    follower_rows = _find_sheet(sheets, ("팔로워", "Followers"))
    for row in follower_rows:
        if len(row) < 2:
            continue
        k, v = row[0].strip(), row[1].strip()
        if "총 팔로워" in k or "total followers" in k.lower():
            total_followers = to_float(v)
            continue
        d = parse_date(k)
        if d:
            daily_dates.append(d)
            nf = to_float(v)
            if nf is not None:
                new_followers += nf
                has_new_followers = True

    # 4) 인기 게시물 / Top posts 시트 (기간 내 게시물 수 추정)
    post_urls: set[str] = set()
    top_rows = _find_sheet(sheets, ("인기 게시물", "Top posts"))
    if not export_start and daily_dates:
        export_start = min(daily_dates)
    if not export_end and daily_dates:
        export_end = max(daily_dates)
    if not export_start or not export_end:
        raise ValueError(f"기간 정보를 찾을 수 없습니다: {path.name}")

    for row in top_rows:
        padded = row + [""] * max(0, 7 - len(row))
        for url_col, date_col in ((0, 1), (4, 5)):
            url = padded[url_col].strip()
            posted = parse_date(padded[date_col])
            if url.startswith("http") and posted and export_start <= posted <= export_end:
                post_urls.add(url)

    # 선행 지표: 노출 1천 회당 팔로워 순증
    lead_value: float | None = None
    if has_new_followers and impressions and impressions > 0:
        lead_value = round(new_followers / impressions * 1000.0, 2)

    # 표준 주간 창(7일 export 면 그대로, 아니면 export_end 기준 주간 범위)
    if (export_end - export_start).days == 6:
        ws, we = export_start, export_end
    else:
        ws, we = week_bounds(export_end)

    mtime_date = dt.date.fromtimestamp(path.stat().st_mtime)
    as_of = max(export_end, mtime_date).isoformat()
    note_parts = [f"파일: {path.name}"]
    if total_followers is not None:
        note_parts.append(f"총 팔로워 {int(total_followers):,}")
    if members_reached is not None:
        note_parts.append(f"회원 도달 {int(members_reached):,}")

    weekly_row = {
        "week_start": ws.isoformat(),
        "week_end": we.isoformat(),
        "channel": "linkedin",
        "lead_value": lead_value,
        "diag_value": impressions,
        "result_value": daily_engagements if has_daily_eng else None,
        "posts_count": len(post_urls) if post_urls else None,
        "as_of": as_of,
        "source": "linkedin_xlsx",
        "note": ", ".join(note_parts),
    }

    return {
        "export_start": export_start.isoformat(),
        "export_end": export_end.isoformat(),
        "impressions": impressions,
        "members_reached": members_reached,
        "engagements": daily_engagements if has_daily_eng else None,
        "new_followers": new_followers if has_new_followers else None,
        "total_followers": total_followers,
        "posts_count": len(post_urls),
        "weekly_row": weekly_row,
    }

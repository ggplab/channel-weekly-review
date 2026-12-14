#!/usr/bin/env python3
"""8개 채널 주간 성과 결정적 판정, 튄 주 탐지, 12주 2패널 SVG 차트 및 단일 HTML 리포트 생성기.

표준 라이브러리만으로 100% 동작한다.
- classify(cfg, metric): 순수 함수로 상승(up), 하강(down), 유지(flat), 미확인(unk), 건수(count) 판정
- find_spikes(series, min_change): 12주 중앙값 + MAD 기반 수정 z-score >= 3.5 이상치 탐지
- chart_svg(...): 위=선행 지표 선, 아래=진단 지표 막대 2패널 SVG (이중축 금지, 결측은 끊긴 구간)
- LLM 해석 JSON(judgment.json)이 없거나 깨져도 안전하게 폴백해 숫자 및 차트 리포트를 완성한다.
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import re
import statistics
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.common import (  # noqa: E402
    CONFIG_PATH,
    DEFAULT_DATA_CSV,
    DEFAULT_POSTS_CSV,
    DEFAULT_STATUS_JSON,
    latest_completed_sunday,
    load_channels_config,
    mask_pii,
    parse_date,
    read_posts,
    read_weekly_metrics,
    recent_weeks,
    to_float,
)

DEFAULT_TEMPLATE = ROOT / "templates" / "weekly.html"
DEFAULT_REPORTS_DIR = ROOT / "reports"
EXAMPLES_DIR = ROOT / "examples"

Z_SPIKE_DEFAULT = 3.5
MIN_SPIKE_POINTS_DEFAULT = 6

STATUS_TEXT = {
    "up": "▲ 상승",
    "down": "▼ 하강",
    "flat": "유지",
    "unk": "미확인",
    "count": "건수",
}

MODE_LABEL = {
    "api": "API",
    "export": "파일 드롭",
    "manual": "캡처/수기",
}


# ═══ 순수 함수: 판정과 튄 주 탐지 ═══════════════════════════════
def _esc(val: Any) -> str:
    return html.escape(str(val if val is not None else ""), quote=True)


def _d(val: Any) -> dt.date | None:
    return parse_date(val)


def _md(val: Any) -> str:
    d = _d(val)
    return f"{d.month}/{d.day}" if d else "?"


def window_ok(w: list[str] | tuple[str, str] | None, pw: list[str] | tuple[str, str] | None) -> bool:
    """두 비교 창이 길이가 같고(±1일) 바로 이어지는지(간격 ±1일) 확인한다."""
    if not w or not pw or len(w) < 2 or len(pw) < 2:
        return False
    s1, e1, s2, e2 = _d(w[0]), _d(w[1]), _d(pw[0]), _d(pw[1])
    if None in (s1, e1, s2, e2):
        return False
    len1 = (e1 - s1).days + 1
    len2 = (e2 - s2).days + 1
    return abs(len1 - len2) <= 1 and abs((s1 - e2).days - 1) <= 1


def classify(cfg: dict[str, Any], m: dict[str, Any]) -> tuple[str, str]:
    """순수 함수: (상태, 사유) 반환. 상태는 up | down | flat | unk | count."""
    v = m.get("value")
    if v is None:
        return "unk", m.get("reason") or "값 없음"
    if m.get("partial"):
        return "unk", m.get("reason") or "일부 데이터 미확인"
    kind = cfg.get("kind", "count")
    if kind == "tally":
        return "count", ""
    p = m.get("prev")
    if p is None:
        return "unk", m.get("prev_reason") or "전주 값 없음"
    w = m.get("window")
    asof = _d(m.get("as_of"))
    wend = _d(w[1]) if (w and len(w) >= 2) else None
    if asof and wend and asof < wend:
        return "unk", f"옛 값(수집 {asof.month}/{asof.day}이 창 끝 {wend.month}/{wend.day}보다 이릅니다)"
    if not window_ok(w, m.get("prev_window")):
        return "unk", "두 주의 집계 창이 다릅니다"
    if kind == "rate" and p == 0:
        return "unk", "전주 값이 0인 비율입니다"
    mc = cfg.get("min_change")
    if mc is None:
        return "unk", "최소 변화폭이 설정되지 않았습니다"
    diff = round(float(v) - float(p), 6)
    if abs(diff) >= float(mc):
        return ("up" if diff > 0 else "down"), ""
    return "flat", ""


def find_spikes(
    series: list[float | None],
    min_change: float,
    z_thr: float = Z_SPIKE_DEFAULT,
    min_n: int = MIN_SPIKE_POINTS_DEFAULT,
) -> list[dict[str, Any]]:
    """12주 시계열에서 중앙값과 MAD 기반 수정 z-score >= z_thr 이상치를 탐지한다."""
    vals = [(i, float(v)) for i, v in enumerate(series) if v is not None]
    if len(vals) < min_n:
        return []
    xs = [v for _, v in vals]
    med = statistics.median(xs)
    mad = statistics.median([abs(x - med) for x in xs])
    out: list[dict[str, Any]] = []
    for i, v in vals:
        dev = v - med
        if abs(dev) < min_change:
            continue
        if mad == 0:
            z = None
            ok = abs(dev) >= 2 * min_change
        else:
            z = 0.6745 * abs(dev) / mad
            ok = z >= z_thr
        if ok:
            out.append(
                {
                    "index": i,
                    "value": v,
                    "median": med,
                    "dir": "up" if dev > 0 else "down",
                    "z": round(z, 1) if z is not None else None,
                }
            )
    return out


def fmt_v(cfg: dict[str, Any], v: float | None) -> str:
    if v is None:
        return "미확인"
    f = cfg.get("fmt", "int")
    if f == "signed":
        return f"{v:+,.0f}"
    if f == "ratio2":
        return f"{v:.2f}"
    if f == "pct1":
        return f"{v:.1f}%"
    if f == "pct2":
        return f"{v:.2f}%"
    if f == "cases":
        return f"{v:,.0f}건"
    if f == "posts":
        return f"{v:,.0f}편"
    if f == "krw":
        if abs(v) >= 10000:
            man = v / 10000.0
            return f"{man:,.1f}만 원" if not float(man).is_integer() else f"{int(man):,}만 원"
        return f"{v:,.0f}원"
    return f"{v:,.0f}" if float(v).is_integer() else f"{v:,.2f}"


# ═══ 데이터 조립 ═══════════════════════════════════════════════
def _determine_end_date(rows: list[dict[str, str]], explicit_end: dt.date | None) -> dt.date:
    if explicit_end:
        return explicit_end
    ends = [_d(r.get("week_end")) for r in rows]
    valid = [d for d in ends if d is not None]
    if valid:
        return max(valid)
    return latest_completed_sunday()


def load_judgment_safe(path: Path | None) -> tuple[dict[str, Any], str]:
    """AI 판단 JSON을 안전하게 읽는다. 없거나 깨져도 빈 dict로 폴백한다."""
    if not path:
        return {}, "판단 JSON 경로가 지정되지 않아 숫자 리포트만 생성했습니다."
    if not path.exists():
        return {}, f"판단 파일({path.name})이 없어 숫자 리포트만 생성했습니다."
    try:
        raw = path.read_text(encoding="utf-8").strip()
        if not raw:
            return {}, f"판단 파일({path.name})이 비어 있어 숫자 리포트만 생성했습니다."
        parsed = json.loads(raw)
        if not isinstance(parsed, dict):
            return {}, "판단 JSON 최상위가 객체가 아니어서 폴백했습니다."
        return parsed, ""
    except Exception as exc:  # noqa: BLE001
        return {}, f"판단 JSON 파싱 실패로 폴백했습니다({type(exc).__name__})."


def load_status_safe(path: Path | None) -> dict[str, Any] | None:
    if not path or not path.exists():
        return None
    try:
        parsed = json.loads(path.read_text(encoding="utf-8"))
        return parsed if isinstance(parsed, dict) else None
    except Exception:  # noqa: BLE001
        return None


def build_review_model(
    *,
    config: dict[str, Any],
    weekly_rows: list[dict[str, str]],
    post_rows: list[dict[str, str]],
    end_date: dt.date | None = None,
) -> dict[str, Any]:
    """CSV 데이터와 채널 설정으로 12주 판정 모델, 튄 주, 사건 후보, 발행 약속을 계산한다."""
    n_weeks = int(config.get("weeks", 12))
    z_thr = float(config.get("spike_z_threshold", Z_SPIKE_DEFAULT))
    min_pts = int(config.get("spike_min_points", MIN_SPIKE_POINTS_DEFAULT))

    end_d = _determine_end_date(weekly_rows, end_date)
    wks = recent_weeks(end_d, n=n_weeks)
    week_starts = [ws.isoformat() for ws, _ in wks]

    # (week_start, channel) -> row 매핑
    row_index: dict[tuple[str, str], dict[str, str]] = {}
    for r in weekly_rows:
        ws_d = _d(r.get("week_start"))
        if not ws_d:
            continue
        row_index[(ws_d.isoformat(), r["channel"])] = r

    # 발행 글 인덱스: (channel, week_start) -> list[post]
    posts_by_ch_week: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for p in post_rows:
        pd = _d(p.get("published_date"))
        if not pd:
            continue
        ch = p["channel"]
        for ws, we in wks:
            if ws <= pd <= we:
                posts_by_ch_week.setdefault((ch, ws.isoformat()), []).append(
                    {
                        "published_date": pd.isoformat(),
                        "post_id": p.get("post_id") or "",
                        "title": mask_pii(p.get("title") or "(제목 없음)"),
                        "url": p.get("url") or "",
                        "views": to_float(p.get("views")),
                        "engagement": to_float(p.get("engagement")),
                        "note": mask_pii(p.get("note") or ""),
                    }
                )
                break

    channels_out: list[dict[str, Any]] = []
    status_counts = {"up": 0, "down": 0, "flat": 0, "unk": 0}
    promises_out: list[dict[str, Any]] = []

    for ch_cfg in config.get("channels", []):
        if not ch_cfg.get("enabled", True):
            continue
        cid = ch_cfg["id"]
        lead_cfg = ch_cfg["lead"]
        diag_cfg = ch_cfg["diag"]
        res_cfg = ch_cfg.get("result")

        lead_series: list[float | None] = []
        diag_series: list[float | None] = []
        res_series: list[float | None] = []
        posts_series: list[int] = []
        windows_series: list[list[str] | None] = []
        as_of_series: list[str | None] = []

        for ws, we in wks:
            wk_key = ws.isoformat()
            raw = row_index.get((wk_key, cid))
            if raw:
                lead_series.append(to_float(raw.get("lead_value")))
                diag_series.append(to_float(raw.get("diag_value")))
                res_series.append(to_float(raw.get("result_value")))
                p_cnt = to_float(raw.get("posts_count"))
                if p_cnt is not None:
                    posts_series.append(int(p_cnt))
                else:
                    posts_series.append(len(posts_by_ch_week.get((cid, wk_key), [])))
                r_ws = _d(raw.get("week_start")) or ws
                r_we = _d(raw.get("week_end")) or we
                windows_series.append([r_ws.isoformat(), r_we.isoformat()])
                as_of_series.append(raw.get("as_of") or None)
            else:
                lead_series.append(None)
                diag_series.append(None)
                res_series.append(None)
                posts_series.append(len(posts_by_ch_week.get((cid, wk_key), [])))
                windows_series.append([ws.isoformat(), we.isoformat()])
                as_of_series.append(None)

        cur_w = windows_series[-1]
        prv_w = windows_series[-2] if len(windows_series) >= 2 else None
        cur_asof = as_of_series[-1]
        prv_asof = as_of_series[-2] if len(as_of_series) >= 2 else None

        def _make_metric(m_cfg: dict[str, Any], ser: list[float | None], role: str) -> dict[str, Any]:
            m_obj = {
                "value": ser[-1],
                "prev": ser[-2] if len(ser) >= 2 else None,
                "window": cur_w,
                "prev_window": prv_w,
                "as_of": cur_asof,
                "prev_as_of": prv_asof,
                "series": ser,
                "reason": "이번 주 수집 값 없음" if ser[-1] is None else None,
            }
            st, why = classify(m_cfg, m_obj)
            return {
                "role": role,
                "cfg": m_cfg,
                "metric": m_obj,
                "status": st,
                "why": why,
            }

        lead_row = _make_metric(lead_cfg, lead_series, "lead")
        diag_row = _make_metric(diag_cfg, diag_series, "diag")
        rows = [lead_row, diag_row]
        if res_cfg:
            rows.append(_make_metric(res_cfg, res_series, "result"))

        ch_status = lead_row["status"]
        if ch_status in status_counts:
            status_counts[ch_status] += 1

        # 튄 주 탐지 (선행 지표 + 진단 지표)
        raw_spikes: list[dict[str, Any]] = []
        for r_item in (lead_row, diag_row):
            mc = r_item["cfg"]
            if mc.get("kind") == "tally" or mc.get("min_change") is None:
                continue
            for sp in find_spikes(r_item["metric"]["series"], float(mc["min_change"]), z_thr=z_thr, min_n=min_pts):
                raw_spikes.append(
                    {
                        **sp,
                        "metric_id": mc["id"],
                        "metric_name": mc["name"],
                        "role": r_item["role"],
                        "week": week_starts[sp["index"]],
                    }
                )

        # 최대 3개 튄 주 유지 (중앙값 대비 이탈 비율 큰 순)
        by_week: dict[str, list[dict[str, Any]]] = {}
        for sp in raw_spikes:
            by_week.setdefault(sp["week"], []).append(sp)
        top_weeks = sorted(
            by_week,
            key=lambda w: -max(abs(x["value"] - x["median"]) / max(abs(x["median"]), 1.0) for x in by_week[w]),
        )[:3]
        keep_weeks = set(top_weeks)
        spikes = [sp for sp in raw_spikes if sp["week"] in keep_weeks]

        # 튄 주 사건 후보(candidates) 매칭
        candidates: dict[str, list[dict[str, str]]] = {}
        for wk in sorted(keep_weeks):
            matched_posts = sorted(
                posts_by_ch_week.get((cid, wk), []),
                key=lambda p: -(p["views"] or 0.0),
            )[:5]
            cand_list: list[dict[str, str]] = []
            for idx, p in enumerate(matched_posts, start=1):
                extra_bits = []
                if p["views"] is not None:
                    extra_bits.append(f"조회 {int(p['views']):,}")
                if p["engagement"] is not None:
                    extra_bits.append(f"반응 {int(p['engagement']):,}")
                if p["note"]:
                    extra_bits.append(p["note"])
                suffix = f" ({', '.join(extra_bits)})" if extra_bits else ""
                cand_list.append(
                    {
                        "id": f"{cid}-{wk}-{idx}",
                        "text": f"{_md(p['published_date'])} 발행 「{p['title']}」{suffix}",
                        "source": "posts.csv",
                    }
                )
            candidates[wk] = cand_list

        goal = int(ch_cfg.get("weekly_goal", 1))
        promises_out.append(
            {
                "channel_id": cid,
                "name": ch_cfg["name"],
                "goal": goal,
                "vals": posts_series,
                "met_weeks": sum(1 for v in posts_series if v >= goal),
                "total_weeks": len(posts_series),
            }
        )

        channels_out.append(
            {
                "cfg": ch_cfg,
                "status": ch_status,
                "lead": lead_row,
                "diag": diag_row,
                "rows": rows,
                "spikes": spikes,
                "candidates": candidates,
                "posts_this_week": posts_series[-1] if posts_series else 0,
            }
        )

    return {
        "week": {"start": wks[-1][0].isoformat(), "end": wks[-1][1].isoformat()},
        "week_starts": week_starts,
        "counts": status_counts,
        "channels": channels_out,
        "promises": promises_out,
        "rules": {
            "weeks": n_weeks,
            "spike_z_threshold": z_thr,
            "spike_min_points": min_pts,
        },
    }


def build_llm_input_payload(model: dict[str, Any]) -> dict[str, Any]:
    """Claude Code가 judgment.json 을 작성할 때 읽는 간결한 사실 입력 페이로드를 생성한다."""
    channels_brief = []
    for c in model["channels"]:
        cfg = c["cfg"]
        metrics_brief = []
        for r in c["rows"]:
            m = r["metric"]
            metrics_brief.append(
                {
                    "role": r["role"],
                    "id": r["cfg"]["id"],
                    "name": r["cfg"]["name"],
                    "value": m["value"],
                    "prev": m["prev"],
                    "formatted": fmt_v(r["cfg"], m["value"]),
                    "prev_formatted": fmt_v(r["cfg"], m["prev"]) if m["prev"] is not None else None,
                    "status": r["status"],
                    "why": r["why"],
                }
            )
        channels_brief.append(
            {
                "id": cfg["id"],
                "name": cfg["name"],
                "collection_mode": cfg.get("collection_mode"),
                "status": c["status"],
                "weekly_goal": cfg.get("weekly_goal"),
                "posts_this_week": c["posts_this_week"],
                "metrics": metrics_brief,
                "spikes": c["spikes"],
                "candidates": c["candidates"],
            }
        )
    return {
        "week": model["week"],
        "counts": model["counts"],
        "channels": channels_brief,
    }


# ═══ 인라인 SVG 2패널 차트 (이중축 금지) ═══════════════════════
def chart_svg(
    label_line: str,
    label_bar: str,
    line: list[float | None],
    bars: list[float | None],
    week_starts: list[str],
    spike_no: dict[str, str],
    spike_panel: dict[str, set[str]] | None = None,
    fmt_line=lambda v: f"{v:,.0f}",
    fmt_bar=lambda v: f"{v:,.0f}",
    name: str = "",
) -> str:
    """12주 인라인 SVG 2패널 차트. 위 패널은 선행 지표(선), 아래 패널은 진단 지표(막대).

    이중축을 사용하지 않으며, 각 패널은 독립된 세로 스케일을 가진다.
    결측값(None)은 0으로 잇지 않고 선이 끊긴 빈 구간으로 그린다.
    """
    W, H, L, R = 420, 226, 8, 8
    n = max(len(week_starts), 1)
    step = (W - L - R) / n
    xs = [L + (i + 0.5) * step for i in range(n)]
    badge_y, band0 = 12, 24
    top0, top1 = 44, 114
    bot0, bot1 = 144, 196
    sp = spike_panel or {}

    aria = f"{name} 12주 추이, 위 패널 선행 지표 {label_line}, 아래 패널 진단 지표 {label_bar}"
    P = [f'<svg class="cht" viewBox="0 0 {W} {H}" role="img" aria-label="{_esc(aria)}" data-panels="2" data-dual-axis="false">']

    def lbl(x: float, y: float, text: str, cls: str = "tv", anchor: str = "middle") -> str:
        return f'<text class="{cls}" x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}">{_esc(text)}</text>'

    def anchor_for(i: int) -> tuple[str, float]:
        if i == n - 1:
            return "end", xs[i] + step / 2 - 1
        if i == 0:
            return "start", xs[i] - step / 2 + 1
        return "middle", xs[i]

    # 1) 튄 주 배경 띠 + 상단 번호 배지
    for i, wk in enumerate(week_starts):
        if wk in spike_no:
            P.append(
                f'<rect class="band" x="{xs[i] - step / 2 + 1:.1f}" y="{band0}" width="{step - 2:.1f}" height="{bot1 - band0}" rx="6"/>'
                f'<circle class="sb" cx="{xs[i]:.1f}" cy="{badge_y}" r="8.5"/>'
                f'<text class="sn" x="{xs[i]:.1f}" y="{badge_y + 3.5:.1f}" text-anchor="middle">{_esc(spike_no[wk])}</text>'
            )

    # 패널 구분 소제목 (독립 패널임을 시각적으로 명시)
    P.append(lbl(L + 2, top0 - 11, f"선행: {label_line}", "plbl", "start"))
    P.append(lbl(L + 2, bot0 - 11, f"진단: {label_bar}", "plbl", "start"))

    # 2) 위 패널: 선행 지표 (선 + 연한 영역, 결측 시 선 끊김)
    lv = [v for v in line if v is not None]
    if lv:
        lo = min(0.0, min(lv))
        hi = max(lv)
        hi = hi * 1.15 if hi > 0 else hi
        if hi <= lo:
            hi = lo + 1.0

        def yv(v: float) -> float:
            return top1 - (v - lo) / (hi - lo) * (top1 - top0)

        if lo < 0:
            P.append(f'<line class="grid" x1="{L}" x2="{W - R}" y1="{yv(0.0):.1f}" y2="{yv(0.0):.1f}"/>')
        P.append(f'<line class="grid" x1="{L}" x2="{W - R}" y1="{top1}" y2="{top1}"/>')

        segs: list[list[tuple[float, float]]] = []
        cur: list[tuple[float, float]] = []
        for i, v in enumerate(line):
            if v is None:
                if cur:
                    segs.append(cur)
                cur = []
            else:
                cur.append((xs[i], yv(v)))
        if cur:
            segs.append(cur)

        base_y = yv(0.0) if lo < 0 else float(top1)
        for seg in segs:
            if len(seg) > 1:
                d = " ".join(f'{"M" if k == 0 else "L"}{x:.1f},{y:.1f}' for k, (x, y) in enumerate(seg))
                P.append(
                    f'<path class="ar" d="{d} L{seg[-1][0]:.1f},{base_y:.1f} L{seg[0][0]:.1f},{base_y:.1f} Z"/>'
                    f'<path class="ln" d="{d}"/>'
                )
        for i, v in enumerate(line):
            if v is None:
                continue
            last = i == n - 1
            cls = "pt last" if last else "pt"
            P.append(
                f'<circle class="{cls}" cx="{xs[i]:.1f}" cy="{yv(v):.1f}" r="{4.2 if last else 2.5}">'
                f'<title>{_md(week_starts[i])} 주 {_esc(fmt_line(v))}</title></circle>'
            )
        for i, v in enumerate(line):
            if v is None:
                continue
            last = i == n - 1
            if last or (week_starts[i] in spike_no and "line" in sp.get(week_starts[i], {"line"})):
                a, x = anchor_for(i)
                P.append(lbl(x, max(yv(v) - 8, band0 + 13), fmt_line(v), "tv", a))
    else:
        P.append(lbl(W / 2, (top0 + top1) / 2, "값 없음(미확인)", "tk"))

    # 3) 아래 패널: 진단 지표 (독립 스케일 막대)
    bv = [v for v in bars if v is not None]
    if bv:
        bmx = max(max(bv), 0.0)
        bmn = min(min(bv), 0.0)
        if bmx == bmn:
            bmx = bmn + 1.0

        def yb(v: float) -> float:
            return bot1 - (v - bmn) / (bmx - bmn) * (bot1 - bot0)

        z = yb(0.0)
        P.append(f'<line class="grid" x1="{L}" x2="{W - R}" y1="{z:.1f}" y2="{z:.1f}"/>')
        bw = step * 0.56
        for i, v in enumerate(bars):
            if v is None:
                continue
            x0 = xs[i] - bw / 2
            last = i == n - 1
            neg = v < 0
            h = abs(z - yb(v))
            if v != 0:
                h = max(h, 2.0)
            top = z - h if not neg else z
            if h > 0:
                rad = min(4.0, h / 2, bw / 2)
                cls = "bar" + (" neg" if neg else "") + (" last" if last else "")
                if not neg:
                    d = (
                        f"M{x0:.1f},{z:.1f} V{top + rad:.1f} "
                        f"Q{x0:.1f},{top:.1f} {x0 + rad:.1f},{top:.1f} "
                        f"H{x0 + bw - rad:.1f} Q{x0 + bw:.1f},{top:.1f} {x0 + bw:.1f},{top + rad:.1f} "
                        f"V{z:.1f} Z"
                    )
                else:
                    btm = z + h
                    d = (
                        f"M{x0:.1f},{z:.1f} V{btm - rad:.1f} "
                        f"Q{x0:.1f},{btm:.1f} {x0 + rad:.1f},{btm:.1f} "
                        f"H{x0 + bw - rad:.1f} Q{x0 + bw:.1f},{btm:.1f} {x0 + bw:.1f},{btm - rad:.1f} "
                        f"V{z:.1f} Z"
                    )
                P.append(f'<path class="{cls}" d="{d}"><title>{_md(week_starts[i])} 주 {_esc(fmt_bar(v))}</title></path>')
            wk = week_starts[i]
            if last or (wk in spike_no and ("bar" in sp.get(wk, set()) or not lv or line[i] is None)):
                a, x = anchor_for(i)
                P.append(lbl(x, (z + h + 11) if neg else (top - 4), fmt_bar(v), "tv", a))
    else:
        P.append(lbl(W / 2, (bot0 + bot1) / 2, "값 없음(미확인)", "tk"))

    # x축 주 시작일 눈금
    ticks = [i for i in range(0, max(n - 2, 1), 3)]
    if (n - 1) not in ticks:
        ticks.append(n - 1)
    for i in ticks:
        P.append(lbl(xs[i], H - 8, _md(week_starts[i]), "tk"))
    P.append("</svg>")
    return "".join(P)


# ═══ HTML 렌더링 ═══════════════════════════════════════════════
def _chip(st: str, text: str | None = None) -> str:
    return f'<span class="chip {_esc(st)}">{_esc(text or STATUS_TEXT.get(st, st))}</span>'


def _spike_items(ch: dict[str, Any], judgment: dict[str, Any]) -> tuple[dict[str, str], dict[str, set[str]], list[dict[str, Any]]]:
    spikes = ch["spikes"]
    weeks = sorted({sp["week"] for sp in spikes})
    no_map = {wk: str(i + 1) for i, wk in enumerate(weeks)}
    panel_map: dict[str, set[str]] = {}
    for sp in spikes:
        panel_map.setdefault(sp["week"], set()).add("line" if sp["role"] == "lead" else "bar")

    events_map = {
        (e.get("channel"), e.get("week")): e
        for e in (judgment.get("events") or [])
        if isinstance(e, dict)
    }
    cfg_by_id = {r["cfg"]["id"]: r["cfg"] for r in ch["rows"]}
    items: list[dict[str, Any]] = []
    for wk in weeks:
        tags = []
        for sp in [s for s in spikes if s["week"] == wk]:
            mc = cfg_by_id[sp["metric_id"]]
            arrow = "▲" if sp["dir"] == "up" else "▼"
            tags.append(f"{mc['name']} {fmt_v(mc, sp['value'])}, 12주 중앙값 {fmt_v(mc, sp['median'])} {arrow}")

        ev = events_map.get((ch["cfg"]["id"], wk))
        cands_for_wk = ch["candidates"].get(wk, [])
        cand_by_id = {x["id"]: x for x in cands_for_wk}
        text: str | None = None
        if ev and ev.get("cause") and ev.get("text"):
            ids = ev["cause"] if isinstance(ev["cause"], list) else [ev["cause"]]
            # 환각 차단: 모든 cause ID가 실제 candidates 에 존재할 때만 해설 채택
            if ids and all(i in cand_by_id for i in ids):
                cleaned = mask_pii(str(ev["text"]).strip())
                if not re.search(r"\([^()]*\)\.?\s*$", cleaned):
                    srcs = ", ".join(dict.fromkeys(cand_by_id[i]["source"] for i in ids))
                    cleaned += f" (출처: {srcs})"
                text = cleaned
        ws_d = _d(wk)
        range_txt = f"{_md(wk)}~{_md(ws_d + dt.timedelta(days=6))}" if ws_d else wk
        items.append({"no": no_map[wk], "range": range_txt, "tags": tags, "text": text, "cands": cands_for_wk})
    return no_map, panel_map, items


def _render_dashboard(model: dict[str, Any], judgment: dict[str, Any]) -> str:
    cn = model["counts"]
    wk = model["week"]
    rv = judgment.get("review") if isinstance(judgment.get("review"), dict) else {}
    default_headline = f"상승 {cn['up']}개, 유지 {cn['flat']}개, 하강 {cn['down']}개, 미확인 {cn['unk']}개 채널입니다."
    headline = mask_pii(judgment.get("headline") or default_headline)
    one_action = mask_pii(rv.get("one") or "판단 JSON을 연결하면 이번 주 집중 행동 한 가지가 여기에 표시됩니다.")

    # 왼쪽 상단: 요약 판단 + 상태 카운트
    left_top = (
        '<div class="pn">'
        f'<p class="sec-label">핵심 요약 ({_md(wk["start"])}~{_md(wk["end"])})</p>'
        f'<p class="headline-txt">{_esc(headline)}</p>'
        f'<div class="one-box"><b>이번 주 한 가지</b>{_esc(one_action)}</div>'
        '<div class="stat-strip">'
        f'<div class="stat-pill up"><b>{cn["up"]}</b><span>상승</span></div>'
        f'<div class="stat-pill flat"><b>{cn["flat"]}</b><span>유지</span></div>'
        f'<div class="stat-pill down"><b>{cn["down"]}</b><span>하강</span></div>'
        f'<div class="stat-pill unk"><b>{cn["unk"]}</b><span>미확인</span></div>'
        "</div>"
        "</div>"
    )

    # 왼쪽 하단: 이번 주 발행 약속 요약
    p_rows_html = []
    met_this_week = 0
    for p in model["promises"]:
        cur = p["vals"][-1] if p["vals"] else 0
        goal = p["goal"]
        if cur >= goal:
            cls, lab = "ok", f"달성 ({cur}/{goal}편)"
            met_this_week += 1
        elif cur > 0:
            cls, lab = "part", f"진행 ({cur}/{goal}편)"
        else:
            cls, lab = "miss", f"미발행 (0/{goal}편)"
        p_rows_html.append(
            f'<div class="promise-row"><span>{_esc(p["name"])}</span>'
            f'<span class="promise-badge {cls}">{_esc(lab)}</span></div>'
        )
    left_bottom = (
        '<div class="pn">'
        f'<p class="sec-label">이번 주 발행 약속 ({met_this_week}/{len(model["promises"])} 달성)</p>'
        f'<div class="promise-summary">{"".join(p_rows_html)}</div>'
        "</div>"
    )

    # 오른쪽 상단: 12주 발행 약속 잔디
    wk_labels = [_md(w) for w in model["week_starts"]]
    grass_cells = ['<span></span>'] + [f'<span class="wk">{_esc(w)}</span>' for w in wk_labels] + ['<span></span>']
    for p in model["promises"]:
        n = len(p["vals"])
        grass_cells.append(f'<span class="nm">{_esc(p["name"])}</span>')
        for i, val in enumerate(p["vals"]):
            cls = "ok" if val >= p["goal"] else ("part" if val > 0 else "miss")
            if i == n - 1:
                cls += " now"
            grass_cells.append(
                f'<span class="c {cls}" title="{_esc(p["name"])} {wk_labels[i]} 주 {val}편 (목표 {p["goal"]}편)"></span>'
            )
        grass_cells.append(f'<span class="tl">{p["met_weeks"]}/{p["total_weeks"]}</span>')

    right_top = (
        '<div class="pn">'
        '<p class="sec-label">12주 발행 약속 잔디</p>'
        f'<div class="gw"><div class="grass">{"".join(grass_cells)}</div></div>'
        '<div class="grass-lg">'
        '<span><i style="background:var(--grass-ok)"></i>목표 달성</span>'
        '<span><i style="background:var(--grass-part)"></i>일부 발행</span>'
        '<span><i style="background:var(--grass-miss)"></i>미발행</span>'
        "</div>"
        "</div>"
    )

    # 오른쪽 하단: 8개 채널 빠른 스냅샷 카드
    qcards = []
    for c in model["channels"]:
        cfg = c["cfg"]
        lead_r = c["lead"]
        val = lead_r["metric"]["value"]
        qcards.append(
            f'<a class="qcard" href="#ch-{_esc(cfg["id"])}">'
            f'<div class="qh"><span class="qn">{_esc(cfg["name"])}</span>{_chip(c["status"])}</div>'
            f'<div class="qv{" unk" if val is None else ""}">{_esc(fmt_v(lead_r["cfg"], val))}</div>'
            f'<div class="qk">{_esc(lead_r["cfg"]["name"])}</div>'
            "</a>"
        )
    right_bottom = (
        '<div class="pn">'
        f'<p class="sec-label">8개 채널 선행 지표 한눈에 보기</p>'
        f'<div class="quick-grid">{"".join(qcards)}</div>'
        "</div>"
    )

    return (
        '<section class="db" id="dashboard">'
        f'<div class="db-left">{left_top}{left_bottom}</div>'
        f'<div class="db-right">{right_top}{right_bottom}</div>'
        "</section>"
    )


def _render_verdict4(judgment: dict[str, Any], fallback_note: str) -> str:
    rv = judgment.get("review") if isinstance(judgment.get("review"), dict) else {}
    boxes = [
        ("vg", "잘된 것", rv.get("good")),
        ("vb", "나빠진 것", rv.get("bad")),
        ("vu", "아직 모르는 것", rv.get("unknown")),
        ("vo", "이번 주 한 가지", rv.get("one")),
    ]
    inner = "".join(
        f'<div class="{cls}"><b>{lab}</b>{_esc(mask_pii(val)) if val else "(AI 판단 미입력, 숫자 리포트 모드)"}</div>'
        for cls, lab, val in boxes
    )
    note_html = f'<p class="note" style="margin-top:10px">{_esc(fallback_note)}</p>' if fallback_note else ""
    return f'<section class="pn" id="verdict"><p class="sec-label">종합 검토 4줄</p><div class="vd4">{inner}</div>{note_html}</section>'


def _render_channel_card(ch: dict[str, Any], judgment: dict[str, Any], week_starts: list[str]) -> str:
    cfg = ch["cfg"]
    lead_r = ch["lead"]
    diag_r = ch["diag"]
    lead_val = lead_r["metric"]["value"]
    lead_prev = lead_r["metric"]["prev"]
    mode_txt = MODE_LABEL.get(cfg.get("collection_mode", "manual"), "수기")

    hero_bits = []
    if lead_val is not None and lead_prev is not None:
        hero_bits.append(f"전주 {fmt_v(lead_r['cfg'], lead_prev)}")
    w = lead_r["metric"].get("window")
    if w:
        hero_bits.append(f"집계 창 {_md(w[0])}~{_md(w[1])}")
    if lead_r["why"]:
        hero_bits.append(lead_r["why"])

    no_map, panel_map, sp_items = _spike_items(ch, judgment)
    legend = (
        '<div class="lg">'
        f'<span><i></i>선행: {_esc(lead_r["cfg"]["name"])}</span>'
        f'<span><i class="b"></i>진단: {_esc(diag_r["cfg"]["name"])}</span>'
        + ('<span><i class="s"></i>튄 주</span>' if no_map else "")
        + "</div>"
    )
    svg = chart_svg(
        lead_r["cfg"]["name"],
        diag_r["cfg"]["name"],
        lead_r["metric"]["series"],
        diag_r["metric"]["series"],
        week_starts,
        no_map,
        panel_map,
        fmt_line=lambda v, cf=lead_r["cfg"]: fmt_v(cf, v),
        fmt_bar=lambda v, cf=diag_r["cfg"]: fmt_v(cf, v),
        name=cfg["name"],
    )

    # 튄 주 콜아웃
    ev_html = ""
    if sp_items:
        lis = []
        for it in sp_items:
            tags = "".join(f'<span class="tag">{_esc(t)}</span>' for t in it["tags"])
            if it["text"]:
                body = f"<p>{_esc(it['text'])}</p>"
            else:
                body = '<p class="none">원인 미확인</p>'
                if it["cands"]:
                    cand_lis = "".join(f"<li>{_esc(x['text'])} ({_esc(x['source'])})</li>" for x in it["cands"])
                    body += f'<details class="sub-fold"><summary>사건 후보 {len(it["cands"])}개 보기</summary><ul class="rules-list">{cand_lis}</ul></details>'
            lis.append(
                f'<li class="ev"><div class="eh"><span class="no">{_esc(it["no"])}</span>'
                f'<b>{_esc(it["range"])} 주</b>{tags}</div>{body}</li>'
            )
        ev_html = f'<ol class="evs">{"".join(lis)}</ol>'

    # 3층 지표 행
    role_badge = {"lead": "선행", "diag": "진단", "result": "결과"}
    rows_html = []
    for r in ch["rows"]:
        m = r["metric"]
        v = m["value"]
        prev_txt = f"전주 {fmt_v(r['cfg'], m['prev'])}" if m["prev"] is not None else ""
        sub_txt = r["why"] or (m["reason"] if v is None else "")
        sub_el = f'<span class="s">{_esc(sub_txt)}</span>' if sub_txt else ""
        rows_html.append(
            '<div class="mr">'
            f'<span class="n">{_esc(r["cfg"]["name"])}<i>{role_badge.get(r["role"], "")}</i></span>'
            f'<span class="p">{_esc(prev_txt)}</span>'
            f'<b class="v">{_esc(fmt_v(r["cfg"], v))}</b>'
            f'{_chip(r["status"])}'
            f"{sub_el}"
            "</div>"
        )

    # 접힌 12주 수치표
    spk_set = {(s["metric_id"], s["week"]) for s in ch["spikes"]}
    head_cells = "".join(f"<th>{_md(w)}</th>" for w in week_starts)
    body_rows = []
    for r in ch["rows"]:
        tds = []
        for i, val in enumerate(r["metric"]["series"]):
            cls = "num sp" if (r["cfg"]["id"], week_starts[i]) in spk_set else "num"
            txt = fmt_v(r["cfg"], val) if val is not None else "없음"
            tds.append(f'<td class="{cls}">{_esc(txt)}</td>')
        body_rows.append(f'<tr><th>{_esc(r["cfg"]["name"])}</th>{"".join(tds)}</tr>')
    table_fold = (
        '<details class="sub-fold"><summary>12주 수치표 펼치기</summary>'
        f'<div class="tw"><table><thead><tr><th>지표</th>{head_cells}</tr></thead>'
        f'<tbody>{"".join(body_rows)}</tbody></table></div></details>'
    )

    chart_note = f'<p class="note">{_esc(cfg["chart_note"])}</p>' if cfg.get("chart_note") else ""

    return (
        f'<article class="pn ch" id="ch-{_esc(cfg["id"])}">'
        '<div class="ch-h">'
        f'<div class="ch-h-left"><h3>{_esc(cfg["name"])}</h3><span class="mode-badge">{_esc(mode_txt)}</span></div>'
        f'{_chip(ch["status"])}'
        "</div>"
        '<div class="hero">'
        f'<div class="k">{_esc(lead_r["cfg"]["name"])} (선행 기준 지표)</div>'
        f'<div class="v{" unk" if lead_val is None else ""}">{_esc(fmt_v(lead_r["cfg"], lead_val))}</div>'
        f'<p class="note">{_esc(", ".join(hero_bits))}</p>'
        "</div>"
        f"{legend}{svg}{chart_note}{ev_html}"
        f'<div class="mrs">{"".join(rows_html)}</div>'
        f"{table_fold}"
        "</article>"
    )


def _render_appendix(model: dict[str, Any], status_data: dict[str, Any] | None) -> str:
    # 1) 전체 8채널 주간 요약표
    sum_rows = []
    for c in model["channels"]:
        cfg = c["cfg"]
        lead_r, diag_r = c["lead"], c["diag"]
        res_r = next((r for r in c["rows"] if r["role"] == "result"), None)
        sum_rows.append(
            "<tr>"
            f'<td><b>{_esc(cfg["name"])}</b></td>'
            f'<td>{_esc(MODE_LABEL.get(cfg.get("collection_mode", "manual"), "수기"))}</td>'
            f'<td>{_chip(c["status"])}</td>'
            f'<td class="num">{_esc(fmt_v(lead_r["cfg"], lead_r["metric"]["value"]))}</td>'
            f'<td class="num">{_esc(fmt_v(diag_r["cfg"], diag_r["metric"]["value"]))}</td>'
            f'<td class="num">{_esc(fmt_v(res_r["cfg"], res_r["metric"]["value"])) if res_r else "없음"}</td>'
            f'<td class="num">{c["posts_this_week"]}/{cfg.get("weekly_goal", 1)}편</td>'
            "</tr>"
        )
    summary_table = (
        "<div>"
        '<p class="sec-label">전체 채널 이번 주 수치표</p>'
        '<div class="tw"><table><thead><tr>'
        "<th>채널</th><th>수집 방식</th><th>판정</th><th>선행 지표</th><th>진단 지표</th><th>결과 지표</th><th>발행/목표</th>"
        f'</tr></thead><tbody>{"".join(sum_rows)}</tbody></table></div>'
        "</div>"
    )

    # 2) 수집 상태 표 (status.json 기반)
    if status_data and isinstance(status_data.get("channels"), dict):
        st_rows = []
        for cid, info in status_data["channels"].items():
            step_desc = ", ".join(
                f"{s.get('adapter')}: {s.get('status')} ({s.get('reason') or '정상'})"
                for s in info.get("steps", [])
            )
            st_rows.append(
                "<tr>"
                f'<td><b>{_esc(info.get("name", cid))}</b></td>'
                f'<td>{_esc(info.get("status", "unknown"))}</td>'
                f'<td class="num">{int(info.get("rows_collected", 0))}행</td>'
                f'<td>{_esc(mask_pii(step_desc))}</td>'
                "</tr>"
            )
        status_block = (
            "<div>"
            f'<p class="sec-label">수집 상태 (실행 시각: {_esc(status_data.get("ran_at", "미기록"))})</p>'
            '<div class="tw"><table><thead><tr><th>채널</th><th>상태</th><th>수집 행</th><th>상세</th></tr></thead>'
            f'<tbody>{"".join(st_rows)}</tbody></table></div>'
            "</div>"
        )
    else:
        status_block = (
            "<div>"
            '<p class="sec-label">수집 상태</p>'
            '<p class="note">status.json 이 없습니다. 데모 모드이거나 수동 CSV 직접 실행 상태입니다.</p>'
            "</div>"
        )

    # 3) 판정 규칙 요약
    z_thr = model["rules"]["spike_z_threshold"]
    rules_block = (
        "<div>"
        '<p class="sec-label">판정 규칙과 3층 지표 원칙</p>'
        '<ul class="rules-list">'
        "<li>채널 판정 칩은 선행 지표 하나로만 결정합니다. 진단 지표나 결과 지표의 등락은 채널 칩을 바꾸지 않습니다.</li>"
        "<li>상승과 하강은 설정 파일(config/channels.json)의 최소 변화폭(min_change) 이상일 때만 판정하며, 그 안쪽은 유지로 둡니다.</li>"
        "<li>값 없음, 전주 값 없음, 수집 시각이 창 끝보다 이른 옛 값, 창 길이 불일치, 전주가 0인 비율은 모두 미확인(unk)으로 처리합니다.</li>"
        f"<li>튄 주는 12주 시계열의 중앙값과 MAD 기준 수정 z-score {z_thr} 이상이면서 최소 변화폭 이상 벗어난 주입니다.</li>"
        "<li>차트는 위 패널(선행)과 아래 패널(진단)로 분리해 이중축 왜곡을 없애고, 결측 구간은 0으로 잇지 않고 끊어 표시합니다.</li>"
        "</ul>"
        "</div>"
    )

    return (
        '<details class="appx" id="appendix">'
        "<summary>부록: 전체 수치표, 수집 상태, 판정 규칙</summary>"
        f'<div class="appx-body">{summary_table}{status_block}{rules_block}</div>'
        "</details>"
    )


def render_html(
    model: dict[str, Any],
    judgment: dict[str, Any],
    *,
    template_path: Path = DEFAULT_TEMPLATE,
    status_data: dict[str, Any] | None = None,
    fallback_note: str = "",
    demo: bool = False,
) -> str:
    wk = model["week"]
    report_date = (_d(wk["end"]) + dt.timedelta(days=1)) if _d(wk["end"]) else dt.date.today()
    title = f"{report_date.isoformat()} 주간 채널 회고" + (" (데모)" if demo else "")

    header = (
        '<header class="top-header">'
        "<div>"
        f'<div class="kicker">{"DEMO REPORT" if demo else "WEEKLY CHANNEL REVIEW"}</div>'
        f'<h1>{_esc(title)}</h1>'
        "</div>"
        f'<div class="meta-badge"><span>대상 주</span><b>{wk["start"]}~{wk["end"]}</b>'
        f'<span>채널</span><b>{len(model["channels"])}개</b></div>'
        "</header>"
    )
    dashboard = _render_dashboard(model, judgment)
    verdict = _render_verdict4(judgment, fallback_note)
    cards = (
        '<section id="channels">'
        '<h2 class="sec-title">채널별 12주 추이 (선행 지표 + 진단 지표)</h2>'
        '<div class="chs">'
        + "".join(_render_channel_card(c, judgment, model["week_starts"]) for c in model["channels"])
        + "</div></section>"
    )
    appendix = _render_appendix(model, status_data)

    body = header + dashboard + verdict + cards + appendix
    tpl = template_path.read_text(encoding="utf-8")
    footer_left = "합성 데모 데이터로 생성된 미리보기 리포트" if demo else "channel-weekly-review 로컬 리포트"
    return (
        tpl.replace("{{title}}", _esc(title))
        .replace("{{body}}", body)
        .replace("{{footer_left}}", _esc(footer_left))
        .replace("{{year}}", str(report_date.year))
    )


def main() -> int:
    ap = argparse.ArgumentParser(description="8개 채널 주간 성과 판정 및 단일 HTML 리포트 생성")
    ap.add_argument("--demo", action="store_true", help="examples/ 합성 데모 데이터로 examples/sample_report.html 생성")
    ap.add_argument("--config", type=Path, default=CONFIG_PATH)
    ap.add_argument("--data", type=Path, default=DEFAULT_DATA_CSV)
    ap.add_argument("--posts", type=Path, default=DEFAULT_POSTS_CSV)
    ap.add_argument("--judgment", type=Path, default=ROOT / "data" / "judgment.json")
    ap.add_argument("--status", type=Path, default=DEFAULT_STATUS_JSON)
    ap.add_argument("--template", type=Path, default=DEFAULT_TEMPLATE)
    ap.add_argument("--end", help="대상 주 종료일 YYYY-MM-DD (기본: 데이터 최신 주 종료일)")
    ap.add_argument("--out", type=Path, default=None, help="출력 HTML 경로 (기본: reports/YYYY-MM-DD.html)")
    ap.add_argument("--prepare-json", type=Path, default=None, help="AI 판단 입력용 요약 JSON 출력 경로")
    args = ap.parse_args()

    if args.demo:
        data_path = EXAMPLES_DIR / "sample_weekly_metrics.csv"
        posts_path = EXAMPLES_DIR / "sample_posts.csv"
        judgment_path = EXAMPLES_DIR / "sample_judgment.json"
        status_path = None
        out_path = args.out or (EXAMPLES_DIR / "sample_report.html")
    else:
        data_path = args.data
        posts_path = args.posts
        judgment_path = args.judgment
        status_path = args.status
        out_path = args.out

    config = load_channels_config(args.config)
    weekly_rows = read_weekly_metrics(data_path)
    post_rows = read_posts(posts_path)
    end_d = parse_date(args.end) if args.end else None

    model = build_review_model(
        config=config,
        weekly_rows=weekly_rows,
        post_rows=post_rows,
        end_date=end_d,
    )

    if args.prepare_json:
        payload = build_llm_input_payload(model)
        args.prepare_json.parent.mkdir(parents=True, exist_ok=True)
        args.prepare_json.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"AI 판단 입력 JSON 생성: {args.prepare_json}")
        if args.out is None and not args.demo:
            return 0

    judgment, fallback_note = load_judgment_safe(judgment_path)
    status_data = load_status_safe(status_path)

    html_out = render_html(
        model,
        judgment,
        template_path=args.template,
        status_data=status_data,
        fallback_note=fallback_note,
        demo=args.demo,
    )

    if out_path is None:
        wk_end = _d(model["week"]["end"]) or latest_completed_sunday()
        report_date = wk_end + dt.timedelta(days=1)
        out_path = DEFAULT_REPORTS_DIR / f"{report_date.isoformat()}.html"

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(html_out, encoding="utf-8")
    cn = model["counts"]
    print(
        f"리포트 생성 완료: {out_path} "
        f"(대상 주 {model['week']['start']}~{model['week']['end']}, "
        f"상승 {cn['up']}, 유지 {cn['flat']}, 하강 {cn['down']}, 미확인 {cn['unk']})"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

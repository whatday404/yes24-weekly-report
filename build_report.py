# -*- coding: utf-8 -*-
"""
수집된 YES24 CSV 파일들(누적 주차별)과 주간 핵심 뉴스 CSV(data/weekly_news_*.csv)를 읽어
'눈여겨봐야 할 핵심 베스트셀러' + '우리 팀 판매지수' + '4개 카테고리 주간 핵심 뉴스'
리포트(index.html)를 자동 생성하는 스크립트
"""
import glob
import json
import os
import re
from collections import Counter
from datetime import datetime
from report_data import now_kst, date_tag, valid_market, CATEGORIES
import pandas as pd


def extract_date_tag(filename: str) -> str:
    m = re.search(r"(\d{8})", filename)
    return m.group(1) if m else "00000000"


def format_date_label(date_tag: str) -> str:
    if len(date_tag) == 8 and date_tag.isdigit():
        return f"{date_tag[:4]}.{date_tag[4:6]}.{date_tag[6:8]}"
    return date_tag


def load_all_csvs(pattern: str) -> dict:
    files = sorted(glob.glob(pattern), key=extract_date_tag)
    result = {}
    for f in files:
        tag = extract_date_tag(f)
        try:
            df = pd.read_csv(f).fillna("")
            result[tag] = df.to_dict(orient="records")
        except Exception as e:
            print(f"[경고] {f} 읽기 실패: {e}")
    return result


def parse_pub_date(s: str):
    """'2026년 12월' -> (2026, 12)"""
    m = re.search(r"(\d{4})년\s*(\d{1,2})월", str(s))
    if m:
        return int(m.group(1)), int(m.group(2))
    m2 = re.search(r"(\d{4})[-.](\d{1,2})", str(s))
    if m2:
        return int(m2.group(1)), int(m2.group(2))
    return (0, 0)


def extract_cross_keyword(it_rows: list, econ_rows: list):
    """IT·모바일과 경제·경영 TOP 100 도서명에서 공통으로 많이 등장하는 키워드 자동 추출"""
    candidates = [
        "AI", "클로드", "챗GPT", "제미나이", "트렌드", "바이브", "에이전트",
        "주식", "투자", "ETF", "코인", "경제", "부동산", "마케팅", "엑셀", "프롬프트"
    ]
    def count(rows, kw):
        # Count books, not occurrences, and avoid matching AI inside unrelated Latin words.
        pattern = r"(?<![A-Za-z])" + re.escape(kw) + r"(?![A-Za-z])" if kw.isascii() else re.escape(kw)
        return sum(bool(re.search(pattern, str(r.get("도서명", "")), re.I)) for r in rows)

    best_kw = "AI"
    best_score = -1
    for kw in candidates:
        c_it = count(it_rows, kw)
        c_econ = count(econ_rows, kw)
        if not c_it or not c_econ:
            continue
        score = min(c_it, c_econ) * 5 + (c_it + c_econ)
        if score > best_score:
            best_score = score
            best_kw = kw
    if best_score < 0:
        return "", 0, 0
    it_cnt = count(it_rows, best_kw)
    econ_cnt = count(econ_rows, best_kw)
    return best_kw, it_cnt, econ_cnt


def curate_market_rows(rows_cur: list, rows_prev: list, latest_ym: tuple):
    """100위 전체에서 눈여겨볼 도서만 자동 선별 + 시장 관찰 메모 생성"""
    prev_map = {str(r.get("상품링크", "")): r for r in rows_prev}
    cur_y, cur_m = latest_ym

    def is_recent(pub_str, months=2):
        y, m = parse_pub_date(pub_str)
        if y == 0:
            return False
        return 0 <= (cur_y * 12 + cur_m) - (y * 12 + m) <= months

    curated = []
    for r in rows_cur:
        url = str(r.get("상품링크", ""))
        rank = int(r["순위"]) if str(r.get("순위", "")).isdigit() else 999
        pub_date = str(r.get("출간일", ""))
        prev = prev_map.get(url)

        diff_val = None
        diff_type = "same"
        diff_label = "-"
        memos = []

        if prev_map:
            if not prev:
                diff_type = "new"
                diff_label = "NEW"
                memos.append("직전 정상 수집 대비 신규 진입")
            else:
                prev_rank = int(prev["순위"]) if str(prev.get("순위", "")).isdigit() else 999
                diff_val = prev_rank - rank
                if diff_val >= 5:
                    diff_type = "up"
                    diff_label = f"▲ {diff_val}"
                    memos.append(f"🔥 급상승 (+{diff_val}계단)")
                elif diff_val > 0:
                    diff_type = "up"
                    diff_label = f"▲ {diff_val}"
                elif diff_val < 0:
                    diff_type = "down"
                    diff_label = f"▼ {abs(diff_val)}"

        if rank == 1:
            memos.append("분야 1위")
        elif rank <= 10:
            memos.append("TOP 10 최상위권")

        if is_recent(pub_date, months=2) and rank <= 50:
            memos.append("최근 출간 신간 강세")

        keep = (
            rank <= 10
            or (diff_type == "new" and rank <= 50)
            or (diff_val is not None and diff_val >= 5)
            or (is_recent(pub_date, months=2) and rank <= 30)
        )
        if keep:
            item = dict(r)
            cur, old = sales(r), sales(prev or {})
            item["salesChange"] = f"{cur-old:+,}" if None not in (cur, old) else "-"
            item["diff_label"] = diff_label
            item["diff_type"] = diff_type
            item["memo"] = " · ".join(memos) if memos else "주목 도서"
            curated.append(item)

    return curated[:18]


def sales(row):
    value = str(row.get("판매지수", "")).replace(",", "").strip()
    return int(value) if value.isdigit() else None


def pick_new_books(rows, previous, ym, limit=6):
    old = {r["상품링크"]: r for r in previous}
    recent, upcoming = [], []
    for row in rows:
        y, m = parse_pub_date(row.get("출간일"))
        if not 1 <= m <= 12:
            continue
        age = (ym[0] - y) * 12 + ym[1] - m
        if age > 1:
            continue
        prior = old.get(row["상품링크"], {})
        gain = int(prior.get("순위", row["순위"])) - int(row["순위"])
        cur, prev = sales(row), sales(prior)
        delta = cur - prev if None not in (cur, prev) else None
        item = dict(row, upcoming=age < 0, gain=gain, delta=delta)
        (upcoming if age < 0 else recent).append(item)
    recent.sort(key=lambda r: int(r["순위"]))
    upcoming.sort(key=lambda r: int(r["순위"]))
    # Reserve two places for the strongest rank and index gains.
    picks = recent[:max(0, limit - 3)]
    for key in ("gain", "delta"):
        candidates = [r for r in recent if r not in picks and (r[key] or 0) > 0]
        if candidates:
            picks.append(max(candidates, key=lambda r: r[key]))
    picks.extend(r for r in recent if r not in picks)
    return picks[:max(0, limit - bool(upcoming))] + upcoming[:1]


def team_signal(values):
    if len(values) >= 4 and None not in values[-4:] and all(a > b for a, b in zip(values[-4:], values[-3:])):
        return "▼ 3회 연속 하락"
    if len(values) >= 3 and None not in values[-3:] and values[-3] < values[-2] < values[-1]:
        return "▲ 2회 연속 상승"
    return ""


def team_rank(gid, category, lookup):
    if not gid.isdigit():
        return "순위 미확인"
    for cat, books in lookup.items():
        for url, info in books.items():
            if url.rstrip("/").split("/")[-1] == gid and gid.isdigit():
                return f'{cat} {info["rank"]}위'
    if not lookup:
        return "순위 미확인"
    if any(cat.replace("·", "") in category.replace(" ", "").replace("·", "") for cat in lookup):
        return "TOP 100 밖"
    return "분야 미수집" if category else "분야 미확인"


def build_html(require_today=False):
    raw_top100 = load_all_csvs("yes24_top100_*.csv")
    top100_by_date = {d: rows for d, rows in raw_top100.items() if valid_market(rows, d)}
    incomplete_dates = sorted(set(raw_top100) - set(top100_by_date))
    team_by_date = load_all_csvs("yes24_team_sales_*.csv")
    news_by_date = load_all_csvs("data/weekly_news_*.csv")
    if not news_by_date:
        news_by_date = load_all_csvs("weekly_news_*.csv")

    # Only verified complete ranking snapshots are used for rankings and comparisons.
    all_dates = sorted(top100_by_date)
    team_by_date = {d: rows for d, rows in team_by_date.items() if rows}
    news_by_date = {d: rows for d, rows in news_by_date.items() if rows}
    if not all_dates:
        raise RuntimeError("정상 TOP100 데이터가 없습니다. 기존 리포트를 유지합니다.")
    if require_today:
        today = date_tag()
        if today not in top100_by_date or today not in team_by_date or today not in news_by_date:
            raise RuntimeError("오늘의 시장·팀·뉴스 중 일부 자료가 없습니다. 발행하지 않습니다.")
        if set(r.get("카테고리") for r in news_by_date[today]) != {"AI·테크 & 업무 자동화", "직장인·커리어 & 조직 문화", "거시경제 & 소비·재테크", "마케팅·브랜딩 & 뉴미디어"}:
            raise RuntimeError("뉴스 카테고리 누락")
        if any("보도매체수" not in r for r in news_by_date[today]):
            raise RuntimeError("오늘 뉴스가 기존 방식으로 생성되었습니다. 새 수집을 확인하세요.")
        if not any(r.get("상태") == "OK" for r in team_by_date[today]):
            raise RuntimeError("우리 팀 판매지수 확인 실패")
    latest_date = all_dates[-1]
    updated_at = now_kst().strftime("%Y-%m-%d %H:%M KST")

    weekly_payload = {}
    for i, d in enumerate(all_dates):
        latest_ym = (int(d[:4]), int(d[4:6]))
        prev_d = all_dates[i - 1] if i >= 1 else None
        rows_cur = top100_by_date.get(d, [])
        rows_prev = top100_by_date.get(prev_d, []) if prev_d else []

        it_cur = [r for r in rows_cur if r.get("분야") == "IT·모바일"]
        it_prev = [r for r in rows_prev if r.get("분야") == "IT·모바일"]
        econ_cur = [r for r in rows_cur if r.get("분야") == "경제·경영"]
        econ_prev = [r for r in rows_prev if r.get("분야") == "경제·경영"]

        kw, it_cnt, econ_cnt = extract_cross_keyword(it_cur, econ_cur)

        pub_counts = {}
        for cat, crows in [("IT·모바일", it_cur), ("경제·경영", econ_cur)]:
            cnt = Counter(str(r.get("출판사", "")).strip() for r in crows if r.get("출판사"))
            pub_counts[cat] = []
            for pub, count in cnt.most_common(10):
                values = [sales(r) for r in crows if str(r.get("출판사", "")).strip() == pub]
                pub_counts[cat].append({"pub": pub, "count": count, "total": sum(values) if None not in values else None})

        weekly_payload[d] = {
            "label": format_date_label(d) + (" (최신)" if d == latest_date else ""),
            "crossKeyword": kw,
            "crossDesc": f"IT·모바일({it_cnt}종) ↔ 경제·경영({econ_cnt}종) 교차 핵심 키워드: 「{kw}」" if kw else "두 분야 공통 키워드 없음",
            "curated": {
                "IT·모바일": curate_market_rows(it_cur, it_prev, latest_ym),
                "경제·경영": curate_market_rows(econ_cur, econ_prev, latest_ym),
            },
            "newBooks": {
                "IT·모바일": pick_new_books(it_cur, it_prev, latest_ym),
                "경제·경영": pick_new_books(econ_cur, econ_prev, latest_ym),
            },
            "pubCounts": pub_counts,
            "allTop100": {
                "IT·모바일": {str(r.get("상품링크", "")): r for r in it_cur},
                "경제·경영": {str(r.get("상품링크", "")): r for r in econ_cur},
            },
        }

    trend_data = {}
    for cat in ["IT·모바일", "경제·경영"]:
        latest_top4 = weekly_payload[latest_date]["curated"][cat][:4]
        series = []
        colors = ["#2563eb", "#059669", "#d97706", "#dc2626"]
        for idx, b in enumerate(latest_top4):
            url = str(b.get("상품링크", ""))
            pts = []
            for d in all_dates:
                found = weekly_payload[d]["allTop100"][cat].get(url)
                pts.append(int(found["순위"]) if found and str(found.get("순위", "")).isdigit() else None)
            title = str(b.get("도서명", ""))
            series.append({
                "label": title[:18] + "…" if len(title) > 18 else title,
                "data": pts,
                "color": colors[idx % len(colors)],
            })
        trend_data[cat] = {
            "weeks": [format_date_label(d) for d in all_dates],
            "series": series,
        }

    rank_lookup = {}
    for d in all_dates:
        rank_lookup[d] = {}
        for cat in ["IT·모바일", "경제·경영"]:
            rank_lookup[d][cat] = {
                url: {"rank": r.get("순위", ""), "sales": r.get("판매지수", "")}
                for url, r in weekly_payload[d]["allTop100"][cat].items()
            }
        del weekly_payload[d]["allTop100"]

    team_dates = sorted(team_by_date.keys())
    team_map = {}
    for d in team_dates:
        for r in team_by_date[d]:
            gid = str(r.get("goods_id", r.get("도서명", "")))
            if gid not in team_map:
                team_map[gid] = {
                    "id": gid,
                    "category": str(r.get("분야", "")),
                    "title": str(r.get("도서명", "")),
                    "url": str(r.get("상품링크") or r.get("링크") or ""),
                    "history": {}, "statuses": {},
                }
            # Accept legacy and new schema; do not silently treat missing/fallback values as fresh.
            info = team_map[gid]
            info["category"] = str(r.get("분야") or info["category"])
            info["url"] = str(r.get("상품링크") or r.get("링크") or info["url"])
            info["title"] = str(r.get("도서명") or info["title"])
            status = str(r.get("상태") or "LEGACY")
            val = r.get("판매지수", "")
            try:
                sales_num = int(float(val)) if str(val).strip() != "" else None
            except Exception:
                sales_num = None
            if sales_num is None or sales_num <= 0 or status not in ("OK", "LEGACY"):
                sales_num = None
            team_map[gid]["history"][d] = sales_num
            team_map[gid]["statuses"][d] = status if sales_num is not None or status == "FALLBACK_PREV" else "MISSING"

    team_list = []
    for gid, info in team_map.items():
        hist_vals = [info["history"].get(d) for d in team_dates]
        latest_val = hist_vals[-1] if hist_vals else None
        prev_val = hist_vals[-2] if len(hist_vals) >= 2 else None
        statuses = [info["statuses"].get(d, "MISSING") for d in team_dates]
        diff_num = (latest_val - prev_val) if (latest_val is not None and prev_val is not None) else None
        team_list.append({
            "id": gid,
            "category": info["category"],
            "title": info["title"],
            "url": info["url"],
            "history": hist_vals,
            "latest": latest_val,
            "prev": prev_val,
            "statuses": statuses,
            "diff": diff_num,
            "signal": team_signal(hist_vals),
            "rankLabel": team_rank(gid, info["category"], rank_lookup.get(team_dates[-1], {})),
        })
    team_list.sort(key=lambda x: (x["latest"] is not None, x["latest"] or 0), reverse=True)

    news_dates = sorted(news_by_date.keys())

    payload = {
        "updatedAt": updated_at,
        "allDates": all_dates,
        "dateLabels": {d: format_date_label(d) for d in sorted(set(all_dates + team_dates + news_dates))},
        "incompleteDates": incomplete_dates,
        "latestTeamDate": team_dates[-1] if team_dates else None,
        "latestNewsDate": news_dates[-1] if news_dates else None,
        "latestDate": latest_date,
        "weeklyData": weekly_payload,
        "rankLookup": rank_lookup,
        "trendData": trend_data,
        "teamDates": team_dates,
        "teamDateLabels": [format_date_label(d) for d in team_dates],
        "teamBooks": team_list,
        "newsDates": news_dates,
        "newsByDate": news_by_date,
    }
    json_str = json.dumps(payload, ensure_ascii=False).replace("<", r"\u003c").replace(">", r"\u003e").replace("&", r"\u0026")

    html = f"""<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>IT · 경제경영 · 우리 팀 · 주간 뉴스 리포트 (YES24 자동수집)</title>
  <link rel="stylesheet" href="https://cdn.jsdelivr.net/gh/orioncactus/pretendard/dist/web/static/pretendard.css" />
  <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
  <style>
    :root {{
      --bg:#f6f8fb; --card:#ffffff; --text:#111827; --muted:#6b7280; --border:#e5e7eb;
      --primary:#2563eb; --primary-light:#eff6ff; --team:#7e22ce; --team-light:#f3e8ff;
      --news:#0f766e; --news-light:#ccfbf1;
      --up:#dc2626; --down:#2563eb; --new-bg:#fef3c7; --new-text:#b45309;
      --it-badge:#e0e7ff; --it-text:#3730a3; --econ-badge:#dcfce7; --econ-text:#166534;
    }}
    * {{ box-sizing:border-box; margin:0; padding:0; }}
    body {{ font-family:'Pretendard',-apple-system,BlinkMacSystemFont,sans-serif; background:var(--bg); color:var(--text); line-height:1.5; padding:24px; }}
    .container {{ max-width:1240px; margin:0 auto; }}
    header {{ display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:16px; margin-bottom:20px; }}
    h1 {{ font-size:24px; font-weight:800; letter-spacing:-0.02em; }}
    .subtitle {{ font-size:13px; color:var(--muted); margin-top:4px; }}
    .badge-store {{ display:inline-block; background:#111827; color:#fff; font-size:11px; font-weight:700; padding:3px 8px; border-radius:999px; margin-left:8px; vertical-align:middle; }}
    .controls {{ display:flex; flex-wrap:wrap; gap:8px; align-items:center; }}
    .week-select {{ border:2px solid var(--primary); background:#fff; color:var(--primary); padding:7px 12px; border-radius:8px; font-size:13px; font-weight:700; cursor:pointer; outline:none; }}
    .tab-btn {{ border:1px solid var(--border); background:var(--card); color:var(--text); padding:8px 16px; border-radius:8px; font-size:13px; font-weight:700; cursor:pointer; }}
    .tab-btn.active {{ background:var(--primary); color:#fff; border-color:var(--primary); }}
    .tab-btn.team-tab.active {{ background:var(--team); border-color:var(--team); }}
    .tab-btn.news-tab.active {{ background:var(--news); border-color:var(--news); }}
    .search-input {{ border:1px solid var(--border); background:var(--card); padding:8px 12px; border-radius:8px; font-size:13px; width:210px; outline:none; }}
    .search-input:focus {{ border-color:var(--primary); }}

    .cross-banner {{
      background:linear-gradient(90deg,#eff6ff 0%,#f0fdf4 100%);
      border:1px solid #bfdbfe; border-radius:12px; padding:14px 18px;
      margin-bottom:20px; display:flex; flex-wrap:wrap; align-items:center;
      justify-content:space-between; gap:12px;
    }}
    .cross-title {{ font-size:12px; font-weight:700; color:var(--primary); letter-spacing:0.03em; }}
    .cross-desc {{ font-size:14px; font-weight:600; color:var(--text); margin-top:2px; }}
    .cross-chip {{ background:#fff; border:1px solid #dbeafe; color:#1e40af; padding:6px 12px; border-radius:999px; font-size:12px; font-weight:700; cursor:pointer; }}
    .cross-chip:hover {{ background:var(--primary-light); }}

    .kpi-grid {{ display:grid; grid-template-columns:repeat(4,1fr); gap:16px; margin-bottom:20px; }}
    @media (max-width:960px) {{ .kpi-grid {{ grid-template-columns:repeat(2,1fr); }} }}
    @media (max-width:560px) {{ .kpi-grid {{ grid-template-columns:1fr; }} }}
    .kpi-card {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:16px 18px; box-shadow:0 1px 2px rgba(0,0,0,0.03); display:flex; flex-direction:column; gap:6px; }}
    .kpi-label {{ font-size:12px; font-weight:600; color:var(--muted); }}
    .kpi-value {{ font-size:24px; font-weight:800; color:var(--text); letter-spacing:-0.02em; }}
    .kpi-sub {{ font-size:12px; color:var(--muted); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }}
    .kpi-card.highlight {{ border-color:#d8b4fe; background:linear-gradient(135deg,#faf5ff 0%,#fff 100%); }}
    .kpi-card.highlight .kpi-label {{ color:var(--team); }}

    .grid-2 {{ display:grid; grid-template-columns:1.35fr 1fr; gap:20px; margin-bottom:20px; }}
    @media (max-width:960px) {{ .grid-2 {{ grid-template-columns:1fr; }} }}
    .card {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:20px; box-shadow:0 1px 2px rgba(0,0,0,0.03); margin-bottom:20px; }}
    .card-header {{ display:flex; justify-content:space-between; align-items:center; margin-bottom:14px; gap:8px; flex-wrap:wrap; }}
    .card-title {{ font-size:16px; font-weight:700; }}
    .card-note {{ font-size:12px; color:var(--muted); }}
    .mini-btn {{ border:1px solid #d8b4fe; background:var(--team-light); color:var(--team); padding:4px 10px; border-radius:6px; font-size:11px; font-weight:700; cursor:pointer; }}

    .table-wrap {{ overflow-x:auto; }}
    table {{ width:100%; border-collapse:collapse; font-size:13px; }}
    th {{ text-align:left; padding:10px 8px; border-bottom:2px solid var(--border); color:var(--muted); font-weight:600; white-space:nowrap; background:#f9fafb; }}
    td {{ padding:11px 8px; border-bottom:1px solid var(--border); vertical-align:middle; }}
    tr:hover td {{ background:#f9fafb; }}
    tr.selected-row td {{ background:#faf5ff; }}
    .diff-badge {{ display:inline-block; font-size:11px; font-weight:700; padding:2px 7px; border-radius:999px; white-space:nowrap; }}
    .diff-up {{ background:#fee2e2; color:var(--up); }}
    .diff-down {{ background:#dbeafe; color:var(--down); }}
    .diff-new {{ background:var(--new-bg); color:var(--new-text); }}
    .diff-same {{ background:#f3f4f6; color:var(--muted); }}
    .cat-badge {{ font-size:11px; font-weight:700; padding:2px 7px; border-radius:6px; white-space:nowrap; }}
    .cat-it {{ background:var(--it-badge); color:var(--it-text); }}
    .cat-econ {{ background:var(--econ-badge); color:var(--econ-text); }}
    .cat-etc {{ background:#f3f4f6; color:#374151; }}
    .book-title {{ font-weight:700; color:var(--text); text-decoration:none; }}
    .book-title:hover {{ color:var(--primary); text-decoration:underline; }}
    .book-meta {{ font-size:12px; color:var(--muted); margin-top:2px; }}
    .memo-text {{ font-size:12px; color:#374151; font-weight:600; }}
    .spark-cell {{ width:100px; text-align:center; }}

    .new-grid {{ display:grid; grid-template-columns:repeat(auto-fill,minmax(280px,1fr)); gap:16px; }}
    .new-card {{ border:1px solid var(--border); border-radius:10px; padding:16px; background:#fff; display:flex; flex-direction:column; justify-content:space-between; }}
    .new-card h3 {{ font-size:15px; font-weight:700; margin:8px 0 4px; }}
    .tag {{ display:inline-block; font-size:11px; background:#f3f4f6; color:#374151; padding:2px 8px; border-radius:999px; margin-right:4px; font-weight:600; }}

    .news-grid {{ display:grid; grid-template-columns:repeat(2,1fr); gap:20px; }}
    @media (max-width:900px) {{ .news-grid {{ grid-template-columns:1fr; }} }}
    .news-cat-card {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:20px; box-shadow:0 1px 2px rgba(0,0,0,0.03); }}
    .news-cat-header {{ display:flex; justify-content:space-between; align-items:center; border-bottom:2px solid var(--news-light); padding-bottom:10px; margin-bottom:12px; }}
    .news-cat-title {{ font-size:16px; font-weight:800; color:var(--news); }}
    .news-item {{ display:flex; gap:10px; padding:11px 0; border-bottom:1px solid var(--border); align-items:flex-start; }}
    .news-item:last-child {{ border-bottom:none; padding-bottom:0; }}
    .news-rank {{ flex-shrink:0; width:22px; height:22px; border-radius:6px; background:var(--news-light); color:var(--news); font-size:12px; font-weight:800; display:flex; align-items:center; justify-content:center; margin-top:2px; }}
    .news-body {{ flex:1; min-width:0; }}
    .news-title {{ display:block; font-size:14px; font-weight:700; color:var(--text); text-decoration:none; line-height:1.4; }}
    .news-title:hover {{ color:var(--news); text-decoration:underline; }}
    .news-meta {{ display:flex; flex-wrap:wrap; gap:6px; align-items:center; margin-top:5px; font-size:12px; color:var(--muted); }}
    .news-score {{ background:#f0fdfa; border:1px solid #99f6e4; color:#0f766e; font-size:11px; font-weight:700; padding:1px 6px; border-radius:999px; }}
    .news-kw {{ background:#f3f4f6; color:#374151; font-size:11px; font-weight:600; padding:1px 6px; border-radius:4px; }}

    .empty-msg {{ padding:24px; text-align:center; color:var(--muted); font-size:13px; }}
    .hidden {{ display:none !important; }}
    footer {{ margin-top:24px; text-align:center; font-size:12px; color:var(--muted); }}
  </style>
</head>
<body>
  <div class="container">
    <header>
      <div>
        <h1>IT · 경제경영 · 우리 팀 · 주간 뉴스 리포트 <span class="badge-store">YES24 자동큐레이션</span></h1>
        <div class="subtitle" id="headerSubtitle">최종 자동 업데이트: <span id="updatedAt"></span> · 100위 핵심 도서 + 4개 카테고리 핵심 뉴스 자동 선별</div>
      </div>
      <div class="controls">
        <select id="weekSelect" class="week-select" onchange="changeWeek(this.value)"></select>
        <button class="tab-btn active" onclick="setCategory('IT·모바일', this)">IT·모바일</button>
        <button class="tab-btn" onclick="setCategory('경제·경영', this)">경제·경영</button>
        <button class="tab-btn team-tab" onclick="setCategory('우리 팀', this)">우리 팀</button>
        <button class="tab-btn news-tab" onclick="setCategory('주간 뉴스', this)">주간 핵심 뉴스</button>
        <input type="text" id="searchInput" class="search-input" placeholder="도서명, 뉴스, 키워드..." oninput="render()" />
      </div>
    </header>

    <div class="subtitle" id="dataQuality" style="margin-bottom:12px;color:#92400e;"></div>
    <div class="cross-banner" id="crossBanner">
      <div>
        <div class="cross-title">IT × 경제경영 교차 키워드 알림</div>
        <div class="cross-desc" id="crossDesc"></div>
      </div>
      <button class="cross-chip" id="crossBtn">관련 도서 모아보기</button>
    </div>

    <div id="marketSection">
      <div class="grid-2">
        <div class="card" style="margin-bottom:0;">
          <div class="card-header">
            <div class="card-title" id="trendChartTitle">주요 도서 순위 누적 추이</div>
            <div class="card-note">낮을수록 상위권 (1위 최상단)</div>
          </div>
          <canvas id="trendChart" height="190"></canvas>
        </div>
        <div class="card" style="margin-bottom:0;">
          <div class="card-header">
            <div class="card-title" id="pubChartTitle">TOP 100 출판사별 점유 수 (상위 10)</div>
            <div class="card-note" id="pubChartNote"></div>
          </div>
          <canvas id="pubChart" height="190"></canvas>
        </div>
      </div>

      <div class="card" style="margin-top:20px;">
        <div class="card-header">
          <div class="card-title" id="bestCardTitle">눈여겨볼 베스트셀러 핵심 요약 (최근 3회 정상 수집 비교)</div>
          <div class="card-note">순위 / 판매지수 · 직전 정상 수집 대비 🔥 5계단 이상 상승 · NEW 신규 진입 · 지수는 판매부수와 다릅니다</div>
        </div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th>분야</th>
                <th>도서명 / 저자 · 출판사</th>
                <th style="text-align:center;" id="colW1">-</th>
                <th style="text-align:center;" id="colW2">-</th>
                <th style="text-align:center;" id="colW3">-</th>
                <th style="text-align:center;">순위 / 지수 변동</th>
                <th>시장 관찰 메모</th>
              </tr>
            </thead>
            <tbody id="bestTableBody"></tbody>
          </table>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <div class="card-title" id="newCardTitle">눈에 띄는 최신 신간</div>
          <div class="card-note">수집 당월·전월 표기 중 상위권과 순위·지수 상승 도서 · 미래월은 예정 1종까지</div>
        </div>
        <div class="new-grid" id="newBooksGrid"></div>
      </div>
    </div>

    <div id="teamSection" class="hidden">
      <div class="kpi-grid">
        <div class="kpi-card">
          <div class="kpi-label">추적 중인 도서</div>
          <div class="kpi-value" id="kpiTotal">-</div>
          <div class="kpi-sub" id="kpiTotalSub">-</div>
        </div>
        <div class="kpi-card highlight">
          <div class="kpi-label">현재 판매지수 1위</div>
          <div class="kpi-value" id="kpiLeaderSales" style="color:var(--team);">-</div>
          <div class="kpi-sub" id="kpiLeaderTitle">-</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">전체 평균 판매지수</div>
          <div class="kpi-value" id="kpiAvg">-</div>
          <div class="kpi-sub">수집 확인된 도서 기준</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">수집 누적 회차</div>
          <div class="kpi-value" id="kpiWeeks">-</div>
          <div class="kpi-sub" id="kpiLatest">-</div>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <div>
            <div class="card-title">판매지수 추이 비교 (선택 도서 꺾은선)</div>
            <div class="card-note">아래 표에서 체크박스를 선택하면 해당 도서의 추이 선만 표시됩니다. (기본: 판매지수 상위 5종)</div>
          </div>
          <button class="mini-btn" onclick="resetTeamSelection()">상위 5종 기본 보기</button>
        </div>
        <canvas id="teamLineChart" height="110"></canvas>
      </div>

      <div class="card">
        <div class="card-header">
          <div class="card-title">우리 팀 도서 YES24 판매지수</div>
          <div class="card-note">개별 상품 페이지 실데이터 자동 수집</div>
        </div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th style="text-align:center; width:44px;">비교</th>
                <th>분야</th>
                <th>도서명</th>
                <th style="text-align:center;" id="tCol1">-</th>
                <th style="text-align:center;" id="tCol2">-</th>
                <th style="text-align:center;" id="tCol3">최신</th>
                <th style="text-align:center;">직전 수집 대비</th>
                <th style="text-align:center;">최근 추이</th>
              </tr>
            </thead>
            <tbody id="teamTableBody"></tbody>
          </table>
        </div>
      </div>
    </div>

    <div id="newsSection" class="hidden">
      <div class="card" style="margin-bottom:20px;">
        <div class="card-header" style="margin-bottom:0;">
          <div>
            <div class="card-title">주간 핵심 뉴스 브리핑 (최근 7일 · 카테고리별 TOP 5)</div>
            <div class="card-note" id="newsDateNote">출판시장 제외 4개 핵심 카테고리 · 홍보성/단신 제거 · 유사 보도 매체 수 우선 선별</div>
          </div>
        </div>
      </div>
      <div class="news-grid" id="newsGrid"></div>
    </div>

    <footer>
      본 리포트는 GitHub Actions가 매주 월요일 오전 자동으로 YES24 도서 데이터와 핵심 뉴스를 수집·큐레이션해 생성합니다.
    </footer>
  </div>

  <script>
    const DATA = {json_str};
    document.getElementById("updatedAt").textContent = DATA.updatedAt;
    const dateLabel = d => DATA.dateLabels[d] || "없음";
    document.getElementById("dataQuality").textContent = `시장: ${{dateLabel(DATA.latestDate)}} · 우리 팀: ${{dateLabel(DATA.latestTeamDate)}} · 뉴스: ${{dateLabel(DATA.latestNewsDate)}}` +
      (DATA.incompleteDates.length ? ` · 불완전 시장 데이터 제외: ${{DATA.incompleteDates.join(", ")}}` : "");

    let currentWeek = DATA.latestDate;
    let currentCategory = "IT·모바일";
    let trendChartInstance = null;
    let pubChartInstance = null;
    let teamLineChartInstance = null;
    const palette = ["#7e22ce","#2563eb","#059669","#d97706","#dc2626","#0891b2","#4f46e5","#be185d"];
    let selectedTeamIds = new Set(DATA.teamBooks.filter(b => b.latest !== null).slice(0, 5).map(b => b.id));

    const weekSelect = document.getElementById("weekSelect");
    function resetDateSelect() {{
      const dates = currentCategory === "주간 뉴스" ? DATA.newsDates : DATA.allDates;
      weekSelect.replaceChildren();
      [...dates].reverse().forEach(d => {{
        const opt = document.createElement("option");
        opt.value = d;
        opt.textContent = dateLabel(d) + (d === dates.at(-1) ? " (최신)" : "");
        weekSelect.appendChild(opt);
      }});
      weekSelect.disabled = currentCategory === "우리 팀" || !dates.length;
      weekSelect.style.display = currentCategory === "우리 팀" ? "none" : "";
      currentWeek = dates.includes(currentWeek) ? currentWeek : dates.at(-1);
      weekSelect.value = currentWeek || "";
    }}
    resetDateSelect();

    function changeWeek(d) {{ currentWeek = d; render(); }}
    function setCategory(cat, btn) {{
      currentCategory = cat;
      currentWeek = cat === "주간 뉴스" ? DATA.latestNewsDate : DATA.latestDate;
      resetDateSelect();
      document.querySelectorAll(".tab-btn").forEach(b => b.classList.remove("active"));
      btn.classList.add("active");
      render();
    }}
    function filterByKeyword(kw) {{
      document.getElementById("searchInput").value = kw;
      render();
    }}
    function toggleTeamBook(id) {{
      if (selectedTeamIds.has(id)) selectedTeamIds.delete(id);
      else selectedTeamIds.add(id);
      renderTeam();
    }}
    function resetTeamSelection() {{
      selectedTeamIds = new Set(DATA.teamBooks.filter(b => b.latest !== null).slice(0, 5).map(b => b.id));
      renderTeam();
    }}
    function esc(v) {{
      return String(v ?? "").replace(/[&<>"']/g, ch => ({{"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}}[ch]));
    }}
    function safeLink(v) {{
      try {{ const url = new URL(String(v)); return url.protocol === "https:" || url.protocol === "http:" ? esc(url.href) : "#"; }}
      catch {{ return "#"; }}
    }}
    function fmtNum(v) {{
      if (v === null || v === undefined || v === "") return "-";
      const n = Number(v);
      return isNaN(n) ? esc(v) : n.toLocaleString();
    }}
    function buildSparklineSVG(history) {{
      const nums = (history || []).filter(v => v !== null && v !== undefined);
      if (nums.length === 0) return `<span style="font-size:11px;color:#9ca3af;">-</span>`;
      if (nums.length === 1) {{
        return `<svg width="84" height="22" viewBox="0 0 84 22"><line x1="6" y1="11" x2="78" y2="11" stroke="#e5e7eb" stroke-width="1.5" stroke-dasharray="3,3"/><circle cx="42" cy="11" r="3.5" fill="#7e22ce"/></svg>`;
      }}
      const min = Math.min(...nums), max = Math.max(...nums), range = max - min || 1;
      const pts = nums.map((v, i) => `${{(4 + (i/(nums.length-1))*76).toFixed(1)}},${{(18 - ((v-min)/range)*14).toFixed(1)}}`).join(" ");
      return `<svg width="84" height="22" viewBox="0 0 84 22"><polyline fill="none" stroke="#7e22ce" stroke-width="2" points="${{pts}}"/></svg>`;
    }}

    function renderNews() {{
      const q = document.getElementById("searchInput").value.trim().toLowerCase();
      const newsDates = DATA.newsDates || [];
      const noteEl = document.getElementById("newsDateNote");
      const gridEl = document.getElementById("newsGrid");

      if (!newsDates.length) {{
        noteEl.textContent = "수집된 뉴스 CSV가 아직 없습니다.";
        gridEl.innerHTML = `<div class="card empty-msg" style="grid-column:1/-1;">수집된 주간 뉴스 데이터가 없습니다. news_collector.py 실행 결과를 확인해 주세요.</div>`;
        return;
      }}

      const targetDate = newsDates.includes(currentWeek) ? currentWeek : newsDates.at(-1);

      const rows = (DATA.newsByDate[targetDate] || []).filter(r =>
        !q || `${{r["카테고리"]}} ${{r["제목"]}} ${{r["언론사"]}} ${{r["키워드"]}}`.toLowerCase().includes(q)
      );
      const legacyNews = (DATA.newsByDate[targetDate] || []).some(r => r["보도매체수"] === undefined);
      noteEl.textContent = `기준일: ${{dateLabel(targetDate)}} · 총 ${{rows.length}}건 선별됨` + (legacyNews ? " · 기존 자료: 검색 누락·점수 중복 가능" : " · 홍보성/단신 제외 · 유사 보도 매체 수 순");

      if (!rows.length) {{
        gridEl.innerHTML = `<div class="card empty-msg" style="grid-column:1/-1;">검색 조건에 맞는 뉴스가 없습니다.</div>`;
        return;
      }}

      const grouped = {{}};
      rows.forEach(r => {{
        const cat = r["카테고리"] || "기타";
        if (!grouped[cat]) grouped[cat] = [];
        grouped[cat].push(r);
      }});

      gridEl.innerHTML = Object.entries(grouped).map(([cat, items]) => `
        <div class="news-cat-card">
          <div class="news-cat-header">
            <div class="news-cat-title">${{esc(cat)}}</div>
            <span class="tag">${{items.length}}건</span>
          </div>
          ${{items.map((item, idx) => `
            <div class="news-item">
              <div class="news-rank">${{esc(item["순위"] || (idx + 1))}}</div>
              <div class="news-body">
                <a class="news-title" href="${{safeLink(item["링크"])}}" target="_blank" rel="noopener">${{esc(item["제목"])}}</a>
                <div class="news-meta">
                  <span>${{esc(item["언론사"] || "뉴스")}}</span>
                  <span>·</span>
                  <span>${{esc(item["발행일"] || "-")}}</span>
                  <span class="news-score">${{item["보도매체수"] !== undefined ? `매체 ${{esc(item["보도매체수"])}}곳` : `기존 점수 ${{esc(item["반응점수"] ?? "-")}} (중복 가능)`}}</span>
                  ${{item["키워드"] ? `<span class="news-kw">${{esc(item["키워드"])}}</span>` : ""}}
                </div>
              </div>
            </div>
          `).join("")}}
        </div>
      `).join("");
    }}

    function renderTeam() {{
      const all = DATA.teamBooks;
      const confirmed = all.filter(b => b.latest !== null);
      const avg = confirmed.length ? Math.round(confirmed.reduce((a,b) => a + b.latest, 0) / confirmed.length) : 0;
      const leader = confirmed[0];

      document.getElementById("kpiTotal").textContent = `${{all.length}}종`;
      document.getElementById("kpiTotalSub").textContent = `확인 완료 ${{confirmed.length}}종 · 미확인 ${{all.length - confirmed.length}}종`;
      document.getElementById("kpiLeaderSales").textContent = leader ? fmtNum(leader.latest) : "-";
      document.getElementById("kpiLeaderTitle").textContent = leader ? leader.title : "-";
      document.getElementById("kpiAvg").textContent = fmtNum(avg);
      document.getElementById("kpiWeeks").textContent = `${{DATA.teamDates.length}}회차`;
      document.getElementById("kpiLatest").textContent = `최신: ${{dateLabel(DATA.latestTeamDate)}}`;

      const tDates = DATA.teamDates;
      const last3 = [tDates[tDates.length-3]||null, tDates[tDates.length-2]||null, tDates[tDates.length-1]||null];
      document.getElementById("tCol1").textContent = last3[0] ? DATA.dateLabels[last3[0]] : "-";
      document.getElementById("tCol2").textContent = last3[1] ? DATA.dateLabels[last3[1]] : "-";
      document.getElementById("tCol3").textContent = last3[2] ? DATA.dateLabels[last3[2]] + " (최신)" : "최신";

      const q = document.getElementById("searchInput").value.trim().toLowerCase();
      const filtered = all.filter(b => !q || `${{esc(b.category)}} ${{esc(b.title)}}`.toLowerCase().includes(q));
      document.getElementById("teamTableBody").innerHTML = filtered.length ? filtered.map(b => {{
        const catClass = b.category === "IT·모바일" ? "cat-it" : b.category === "경제·경영" ? "cat-econ" : "cat-etc";
        const isChecked = selectedTeamIds.has(b.id);
        const hLen = b.history.length;
        const v1 = hLen >= 3 ? b.history[hLen-3] : null;
        const v2 = hLen >= 2 ? b.history[hLen-2] : null;
        const v3 = hLen >= 1 ? b.history[hLen-1] : null;
        const showValue = (value, status) => status === "FALLBACK_PREV" ? "미확인 (직전값 참조)" : fmtNum(value);
        let diffHtml = `<span class="diff-badge diff-same">-</span>`;
        if (b.diff !== null) {{
          if (b.diff > 0) diffHtml = `<span class="diff-badge diff-up">▲ ${{fmtNum(b.diff)}}</span>`;
          else if (b.diff < 0) diffHtml = `<span class="diff-badge diff-down">▼ ${{fmtNum(Math.abs(b.diff))}}</span>`;
          else diffHtml = `<span class="diff-badge diff-same">0</span>`;
        }}
        return `
          <tr class="${{isChecked ? 'selected-row' : ''}}">
            <td style="text-align:center;"><input type="checkbox" ${{isChecked ? 'checked' : ''}} data-id="${{esc(b.id)}}" onchange="toggleTeamBook(this.dataset.id)" style="cursor:pointer; accent-color:#7e22ce;" /></td>
            <td><span class="cat-badge ${{catClass}}">${{esc(b.category)}}</span></td>
            <td><a class="book-title" href="${{safeLink(b.url)}}" target="_blank" rel="noopener noreferrer">${{esc(b.title)}}</a><div class="book-meta">${{esc(b.rankLabel)}} ${{esc(b.signal)}}</div></td>
            <td style="text-align:center; color:#6b7280; font-size:12px;">${{showValue(v1,b.statuses[hLen-3])}}</td>
            <td style="text-align:center; color:#6b7280; font-size:12px;">${{showValue(v2,b.statuses[hLen-2])}}</td>
            <td style="text-align:center; font-weight:700; background:#faf5ff;">${{showValue(v3,b.statuses[hLen-1])}}</td>
            <td style="text-align:center;">${{diffHtml}}</td>
            <td class="spark-cell">${{buildSparklineSVG(b.history)}}</td>
          </tr>`;
      }}).join("") : `<tr><td colspan="8" class="empty-msg">검색 조건에 맞는 도서가 없습니다.</td></tr>`;

      const sel = all.filter(b => selectedTeamIds.has(b.id) && b.latest !== null);
      if (teamLineChartInstance) teamLineChartInstance.destroy();
      teamLineChartInstance = new Chart(document.getElementById("teamLineChart"), {{
        type: "line",
        data: {{
          labels: DATA.teamDateLabels,
          datasets: sel.map((b, i) => ({{
            label: b.title.length > 18 ? b.title.slice(0,18)+"…" : b.title,
            data: b.history,
            borderColor: palette[i % palette.length],
            backgroundColor: palette[i % palette.length],
            tension: 0.3, borderWidth: 2, pointRadius: 4
          }}))
        }},
        options: {{ responsive:true, plugins:{{ legend:{{ position:"bottom", labels:{{ boxWidth:12, font:{{ size:11 }} }} }} }}, scales:{{ y:{{ beginAtZero:true }} }} }}
      }});
    }}

    function render() {{
      const isTeam = currentCategory === "우리 팀";
      const isNews = currentCategory === "주간 뉴스";
      document.getElementById("marketSection").classList.toggle("hidden", isTeam || isNews);
      document.getElementById("crossBanner").classList.toggle("hidden", isTeam || isNews);
      document.getElementById("teamSection").classList.toggle("hidden", !isTeam);
      document.getElementById("newsSection").classList.toggle("hidden", !isNews);

      if (isTeam) {{ renderTeam(); return; }}
      if (isNews) {{ renderNews(); return; }}

      const w = DATA.weeklyData[currentWeek];
      const q = document.getElementById("searchInput").value.trim().toLowerCase();

      document.getElementById("crossDesc").textContent = w.crossDesc;
      const crossBtn = document.getElementById("crossBtn");
      crossBtn.textContent = `${{w.crossKeyword}} 관련 도서 모아보기`;
      crossBtn.disabled = !w.crossKeyword;
      crossBtn.onclick = () => filterByKeyword(w.crossKeyword);

      document.getElementById("trendChartTitle").textContent = `${{currentCategory}} 핵심 도서 순위 누적 추이`;
      document.getElementById("pubChartTitle").textContent = `${{currentCategory}} TOP 100 출판사별 점유 수`;
      document.getElementById("pubChartNote").textContent = "출판사 | 판매지수 합계 · 막대는 진입 종수";
      document.getElementById("bestCardTitle").textContent = `${{currentCategory}} 눈여겨볼 베스트셀러 핵심 요약 (최근 3회 정상 수집 비교)`;
      document.getElementById("newCardTitle").textContent = `${{currentCategory}} 눈에 띄는 최신 신간 (${{w.label}})`;

      const trendInfo = DATA.trendData[currentCategory];
      if (trendChartInstance) trendChartInstance.destroy();
      trendChartInstance = new Chart(document.getElementById("trendChart"), {{
        type: "line",
        data: {{
          labels: trendInfo.weeks,
          datasets: trendInfo.series.map(s => ({{
            label: s.label, data: s.data, borderColor: s.color, backgroundColor: s.color, tension: 0.3, borderWidth: 2, pointRadius: 4
          }}))
        }},
        options: {{
          responsive: true,
          plugins: {{ legend: {{ position: "bottom", labels: {{ boxWidth: 12, font: {{ size: 11 }} }} }} }},
          scales: {{ y: {{ reverse: true, min: 1, ticks: {{ stepSize: 1 }} }} }}
        }}
      }});

      const pubs = w.pubCounts[currentCategory] || [];
      if (pubChartInstance) pubChartInstance.destroy();
      pubChartInstance = new Chart(document.getElementById("pubChart"), {{
        type: "bar",
        data: {{
          labels: pubs.map(p => p.pub + "  |  " + fmtNum(p.total)),
          datasets: [{{ label:"TOP 100 도서 수", data: pubs.map(p => p.count), backgroundColor: currentCategory === "IT·모바일" ? "#2563eb" : "#059669", borderRadius: 6 }}]
        }},
        options: {{ indexAxis:"y", responsive:true, plugins:{{ legend:{{ display:false }} }}, scales:{{ x:{{ beginAtZero:true, ticks:{{ stepSize:1 }} }} }} }}
      }});

      const idx = DATA.allDates.indexOf(currentWeek);
      const d1 = idx >= 2 ? DATA.allDates[idx-2] : null;
      const d2 = idx >= 1 ? DATA.allDates[idx-1] : null;
      const d3 = currentWeek;
      document.getElementById("colW1").textContent = d1 ? DATA.dateLabels[d1] : "-";
      document.getElementById("colW2").textContent = d2 ? DATA.dateLabels[d2] : "-";
      document.getElementById("colW3").textContent = DATA.dateLabels[d3] + " (선택)";

      const rows = (w.curated[currentCategory] || []).filter(r =>
        !q || `${{esc(r["도서명"])}} ${{esc(r["저자"])}} ${{esc(r["출판사"])}} ${{esc(r.memo)}}`.toLowerCase().includes(q)
      );
      const fmtRank = (d, url) => {{
        if (!d) return `<span style="color:#9ca3af;">-</span>`;
        const info = (DATA.rankLookup[d] && DATA.rankLookup[d][currentCategory] && DATA.rankLookup[d][currentCategory][url]);
        if (!info || !info.rank) return `<span style="color:#9ca3af;">-</span>`;
        return `<strong>${{esc(info.rank)}}위</strong><br>${{fmtNum(info.sales)}}`;
      }};

      document.getElementById("bestTableBody").innerHTML = rows.length ? rows.map(r => {{
        const diffClass = r.diff_type === "up" ? "diff-up" : r.diff_type === "down" ? "diff-down" : r.diff_type === "new" ? "diff-new" : "diff-same";
        const catClass = currentCategory === "IT·모바일" ? "cat-it" : "cat-econ";
        const url = r["상품링크"];
        return `
          <tr>
            <td><span class="cat-badge ${{catClass}}">${{currentCategory}}</span></td>
            <td>
              <a class="book-title" href="${{safeLink(url)}}" target="_blank" rel="noopener noreferrer">${{esc(r["도서명"])}}</a>
              <div class="book-meta">${{esc(r["저자"])}} | ${{esc(r["출판사"])}} · ${{esc(r["출간일"])}}</div>
            </td>
            <td style="text-align:center; font-size:12px;">${{fmtRank(d1, url)}}</td>
            <td style="text-align:center; font-size:12px;">${{fmtRank(d2, url)}}</td>
            <td style="text-align:center; font-size:12px; background:#f9fafb;">${{fmtRank(d3, url)}}</td>
            <td style="text-align:center;"><span class="diff-badge ${{diffClass}}">${{esc(r.diff_label)}}</span><br><small>${{esc(r.salesChange)}}</small></td>
            <td class="memo-text">${{esc(r.memo)}}</td>
          </tr>`;
      }}).join("") : `<tr><td colspan="7" class="empty-msg">조건에 맞는 핵심 도서가 없습니다.</td></tr>`;

      const nbooks = (w.newBooks[currentCategory] || []).filter(n =>
        !q || `${{esc(n["도서명"])}} ${{esc(n["저자"])}} ${{esc(n["출판사"])}}`.toLowerCase().includes(q)
      );
      const catClass = currentCategory === "IT·모바일" ? "cat-it" : "cat-econ";
      document.getElementById("newBooksGrid").innerHTML = nbooks.length ? nbooks.map(n => `
        <div class="new-card">
          <div>
            <span class="cat-badge ${{catClass}}">${{currentCategory}}</span>
            <span class="tag">${{n.upcoming ? "출간 예정 표기 · " : ""}}${{esc(n["출간일"])}}</span>
            <span class="tag">${{esc(n["순위"])}}위${{n.gain > 0 ? " ▲" + n.gain : ""}}</span>
            <div class="book-meta">판매지수 ${{fmtNum(n["판매지수"])}}${{n.delta === null ? "" : " (" + (n.delta > 0 ? "+" : "") + fmtNum(n.delta) + ")"}}</div>
            <h3><a class="book-title" href="${{safeLink(n["상품링크"])}}" target="_blank" rel="noopener noreferrer">${{esc(n["도서명"])}}</a></h3>
            <div class="book-meta">${{esc(n["저자"])}} | ${{esc(n["출판사"])}} | ${{esc(n["판매가"] ? n["판매가"] + "원" : "-")}}</div>
          </div>
        </div>
      `).join("") : `<div class="empty-msg">조건에 맞는 최신 신간이 없습니다.</div>`;
    }}

    render();
  </script>
</body>
</html>
"""
    with open("index.html", "w", encoding="utf-8") as f:
        f.write(html)
    print(f"핵심 큐레이션 + 주간 뉴스 버전 index.html 생성 완료 ({updated_at})")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser()
    parser.add_argument("--require-today", action="store_true")
    build_html(parser.parse_args().require_today)

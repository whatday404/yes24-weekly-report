# -*- coding: utf-8 -*-
"""
수집된 YES24 CSV 파일들(누적 주차별)을 읽어
1) 최근 3주 비교표 (순위/판매지수/변동)
2) 출판사별 TOP 100 분포 그래프
3) 우리 팀 21종 KPI 카드 · 선택형 꺾은선 추이 · 스파크라인
4) 검색 · 주차 선택 · IT/경제/우리 팀 탭 전환
을 모두 포함한 단일 HTML 대시보드(index.html)를 자동 생성하는 스크립트
"""
import glob
import json
import os
import re
from datetime import datetime
import pandas as pd


def extract_date_tag(filename: str) -> str:
    m = re.search(r"(\d{8})", filename)
    return m.group(1) if m else "00000000"


def format_date_label(date_tag: str) -> str:
    if len(date_tag) == 8 and date_tag.isdigit():
        return f"{date_tag[:4]}.{date_tag[4:6]}.{date_tag[6:8]}"
    return date_tag


def load_all_csvs(pattern: str) -> dict:
    """날짜 태그별로 CSV 데이터를 읽어 dict로 반환 (오래된 순 -> 최신 순)"""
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


def build_html():
    top100_by_date = load_all_csvs("yes24_top100_*.csv")
    team_by_date = load_all_csvs("yes24_team_sales_*.csv")

    all_dates = sorted(set(list(top100_by_date.keys()) + list(team_by_date.keys())))
    if not all_dates:
        print("수집된 CSV 파일이 없습니다. yes24_auto_collector.py를 먼저 실행하세요.")
        return

    latest_date = all_dates[-1]
    updated_at = datetime.now().strftime("%Y-%m-%d %H:%M")

    # 최근 3개 주차(날짜) 추출
    recent_dates = all_dates[-3:]

    # 1. TOP 100 데이터 & 출판사 분포 집계
    pub_counts_by_date = {}
    for d in all_dates:
        rows = top100_by_date.get(d, [])
        pub_counts_by_date[d] = {}
        for cat in ["IT·모바일", "경제·경영"]:
            counts = {}
            for r in rows:
                if r.get("분야") == cat and r.get("출판사"):
                    pub = str(r["출판사"]).strip()
                    counts[pub] = counts.get(pub, 0) + 1
            sorted_pubs = sorted(counts.items(), key=lambda x: x[1], reverse=True)[:15]
            pub_counts_by_date[d][cat] = [{"pub": k, "count": v} for k, v in sorted_pubs]

    # 2. 우리 팀 21종 누적 이력 구성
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
                    "url": str(r.get("상품링크", "")),
                    "history": {},
                }
            val = r.get("판매지수", "")
            try:
                sales_num = int(float(val)) if str(val).strip() != "" else None
            except Exception:
                sales_num = None
            team_map[gid]["history"][d] = sales_num

    team_list = []
    for gid, info in team_map.items():
        hist_vals = [info["history"].get(d) for d in team_dates]
        latest_val = hist_vals[-1] if hist_vals else None
        prev_val = hist_vals[-2] if len(hist_vals) >= 2 else None
        diff_num = None
        if latest_val is not None and prev_val is not None:
            diff_num = latest_val - prev_val
        team_list.append({
            "id": gid,
            "category": info["category"],
            "title": info["title"],
            "url": info["url"],
            "history": hist_vals,
            "latest": latest_val,
            "prev": prev_val,
            "diff": diff_num,
        })

    # 최신 판매지수 내림차순 정렬
    team_list.sort(key=lambda x: (x["latest"] is not None, x["latest"] or 0), reverse=True)

    payload = {
        "updatedAt": updated_at,
        "allDates": all_dates,
        "dateLabels": {d: format_date_label(d) for d in all_dates},
        "recentDates": recent_dates,
        "latestDate": latest_date,
        "top100ByDate": top100_by_date,
        "pubCountsByDate": pub_counts_by_date,
        "teamDates": team_dates,
        "teamDateLabels": [format_date_label(d) for d in team_dates],
        "teamBooks": team_list,
    }
    json_str = json.dumps(payload, ensure_ascii=False)

    html = f"""<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>YES24 IT · 경제경영 · 우리 팀 주간 자동 리포트</title>
  <link rel="stylesheet" href="https://cdn.jsdelivr.net/gh/orioncactus/pretendard/dist/web/static/pretendard.css" />
  <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
  <style>
    :root {{
      --bg:#f6f8fb; --card:#ffffff; --text:#111827; --muted:#6b7280; --border:#e5e7eb;
      --primary:#2563eb; --primary-light:#eff6ff; --team:#7e22ce; --team-light:#f3e8ff;
      --up:#dc2626; --down:#2563eb; --new-bg:#fef3c7; --new-text:#b45309;
      --it-badge:#e0e7ff; --it-text:#3730a3; --econ-badge:#dcfce7; --econ-text:#166534;
    }}
    * {{ box-sizing:border-box; margin:0; padding:0; }}
    body {{ font-family:'Pretendard',-apple-system,BlinkMacSystemFont,sans-serif; background:var(--bg); color:var(--text); line-height:1.5; padding:24px; }}
    .container {{ max-width:1280px; margin:0 auto; }}
    header {{ display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:14px; margin-bottom:20px; }}
    h1 {{ font-size:23px; font-weight:800; letter-spacing:-0.02em; }}
    .badge-store {{ display:inline-block; background:#111827; color:#fff; font-size:11px; font-weight:700; padding:3px 8px; border-radius:999px; margin-left:6px; vertical-align:middle; }}
    .subtitle {{ font-size:13px; color:var(--muted); margin-top:4px; }}
    .controls {{ display:flex; flex-wrap:wrap; gap:8px; align-items:center; }}
    .week-select {{ border:2px solid var(--primary); background:#fff; color:var(--primary); padding:7px 12px; border-radius:8px; font-size:13px; font-weight:700; cursor:pointer; outline:none; }}
    .tab-btn {{ border:1px solid var(--border); background:var(--card); color:var(--text); padding:8px 15px; border-radius:8px; font-size:13px; font-weight:700; cursor:pointer; }}
    .tab-btn.active {{ background:var(--primary); color:#fff; border-color:var(--primary); }}
    .tab-btn.team-tab.active {{ background:var(--team); border-color:var(--team); }}
    .search-input {{ border:1px solid var(--border); background:var(--card); padding:8px 12px; border-radius:8px; font-size:13px; width:210px; outline:none; }}
    .search-input:focus {{ border-color:var(--primary); }}

    .kpi-grid {{ display:grid; grid-template-columns:repeat(4,1fr); gap:16px; margin-bottom:20px; }}
    @media (max-width:960px) {{ .kpi-grid {{ grid-template-columns:repeat(2,1fr); }} }}
    @media (max-width:560px) {{ .kpi-grid {{ grid-template-columns:1fr; }} }}
    .kpi-card {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:16px 18px; display:flex; flex-direction:column; gap:5px; }}
    .kpi-card.highlight {{ border-color:#d8b4fe; background:linear-gradient(135deg,#faf5ff 0%,#fff 100%); }}
    .kpi-label {{ font-size:12px; font-weight:600; color:var(--muted); }}
    .kpi-card.highlight .kpi-label {{ color:var(--team); }}
    .kpi-value {{ font-size:24px; font-weight:800; letter-spacing:-0.02em; }}
    .kpi-sub {{ font-size:12px; color:var(--muted); white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }}

    .card {{ background:var(--card); border:1px solid var(--border); border-radius:12px; padding:20px; margin-bottom:20px; }}
    .card-header {{ display:flex; justify-content:space-between; align-items:center; margin-bottom:14px; gap:8px; flex-wrap:wrap; }}
    .card-title {{ font-size:16px; font-weight:700; }}
    .card-note {{ font-size:12px; color:var(--muted); }}
    .mini-btn {{ border:1px solid #d8b4fe; background:var(--team-light); color:var(--team); padding:4px 10px; border-radius:6px; font-size:11px; font-weight:700; cursor:pointer; }}

    .table-wrap {{ overflow-x:auto; }}
    table {{ width:100%; border-collapse:collapse; font-size:13px; }}
    th {{ text-align:left; padding:10px 8px; border-bottom:2px solid var(--border); color:var(--muted); font-weight:600; white-space:nowrap; background:#f9fafb; }}
    td {{ padding:10px 8px; border-bottom:1px solid var(--border); vertical-align:middle; }}
    tr:hover td {{ background:#f9fafb; }}
    tr.selected-row td {{ background:#faf5ff; }}
    .book-title {{ font-weight:700; color:var(--text); text-decoration:none; }}
    .book-title:hover {{ color:var(--primary); text-decoration:underline; }}
    .book-meta {{ font-size:12px; color:var(--muted); margin-top:2px; }}
    .cat-badge {{ font-size:11px; font-weight:700; padding:2px 7px; border-radius:6px; white-space:nowrap; }}
    .cat-it {{ background:var(--it-badge); color:var(--it-text); }}
    .cat-econ {{ background:var(--econ-badge); color:var(--econ-text); }}
    .cat-etc {{ background:#f3f4f6; color:#374151; }}
    .diff-badge {{ display:inline-block; font-size:11px; font-weight:700; padding:2px 7px; border-radius:999px; white-space:nowrap; }}
    .diff-up {{ background:#fee2e2; color:var(--up); }}
    .diff-down {{ background:#dbeafe; color:var(--down); }}
    .diff-new {{ background:var(--new-bg); color:var(--new-text); }}
    .diff-same {{ background:#f3f4f6; color:var(--muted); }}
    .spark-cell {{ width:100px; text-align:center; }}
    .empty-msg {{ padding:24px; text-align:center; color:var(--muted); font-size:13px; }}
    .hidden {{ display:none !important; }}
    footer {{ margin-top:24px; text-align:center; font-size:12px; color:var(--muted); }}
  </style>
</head>
<body>
  <div class="container">
    <header>
      <div>
        <h1>IT · 경제경영 · 우리 팀 도서 시장 리포트 <span class="badge-store">YES24 자동수집</span></h1>
        <div class="subtitle" id="headerSubtitle">최종 자동 업데이트: <span id="updatedAt"></span> · GitHub Actions 매주 월요일 09:00 자동 갱신</div>
      </div>
      <div class="controls">
        <select id="weekSelect" class="week-select" onchange="changeWeek(this.value)"></select>
        <button class="tab-btn active" onclick="setTab('IT·모바일', this)">IT·모바일 TOP 100</button>
        <button class="tab-btn" onclick="setTab('경제·경영', this)">경제·경영 TOP 100</button>
        <button class="tab-btn team-tab" onclick="setTab('우리 팀', this)">우리 팀 (21종)</button>
        <input type="text" id="searchInput" class="search-input" placeholder="도서명, 저자, 출판사 검색..." oninput="render()" />
      </div>
    </header>

    <!-- 시장 섹션 (IT·모바일 / 경제·경영) -->
    <div id="marketSection">
      <div class="kpi-grid">
        <div class="kpi-card">
          <div class="kpi-label">수집 도서 수</div>
          <div class="kpi-value" id="mKpiCount">-</div>
          <div class="kpi-sub">YES24 주간 베스트셀러 TOP 100</div>
        </div>
        <div class="kpi-card highlight">
          <div class="kpi-label">현재 1위 도서</div>
          <div class="kpi-value" style="font-size:16px; color:var(--team); line-height:1.3;" id="mKpiTopTitle">-</div>
          <div class="kpi-sub" id="mKpiTopPub">-</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">최다 진입 출판사</div>
          <div class="kpi-value" style="font-size:20px;" id="mKpiTopPubName">-</div>
          <div class="kpi-sub" id="mKpiTopPubCnt">-</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">신규 진입 (직전 주 대비)</div>
          <div class="kpi-value" id="mKpiNew">-</div>
          <div class="kpi-sub" id="mKpiCompareNote">데이터 누적 시 자동 계산</div>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <div class="card-title" id="pubChartTitle">출판사별 TOP 100 점유 도서 수 (상위 15개 출판사)</div>
          <div class="card-note" id="pubChartNote">YES24 실제 TOP 100 기준</div>
        </div>
        <canvas id="pubChart" height="105"></canvas>
      </div>

      <div class="card">
        <div class="card-header">
          <div class="card-title" id="listTitle">주간 베스트셀러 1~100위 (최근 3주 비교)</div>
          <div class="card-note">매주 월요일 수집 데이터가 자동으로 오른쪽 열에 누적됩니다.</div>
        </div>
        <div class="table-wrap">
          <table>
            <thead>
              <tr>
                <th style="width:60px; text-align:center;">순위</th>
                <th>도서명 / 저자 · 출판사</th>
                <th style="text-align:center;" id="colW1">-</th>
                <th style="text-align:center;" id="colW2">-</th>
                <th style="text-align:center;" id="colW3">-</th>
                <th style="text-align:center;">순위 변동</th>
                <th>출간일</th>
                <th>판매가</th>
              </tr>
            </thead>
            <tbody id="bestBody"></tbody>
          </table>
        </div>
      </div>
    </div>

    <!-- 우리 팀 섹션 -->
    <div id="teamSection" class="hidden">
      <div class="kpi-grid">
        <div class="kpi-card">
          <div class="kpi-label">추적 중인 도서</div>
          <div class="kpi-value" id="tKpiTotal">-</div>
          <div class="kpi-sub" id="tKpiSub">-</div>
        </div>
        <div class="kpi-card highlight">
          <div class="kpi-label">판매지수 1위 도서</div>
          <div class="kpi-value" style="color:var(--team);" id="tKpiLeaderVal">-</div>
          <div class="kpi-sub" id="tKpiLeaderTitle">-</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">전체 평균 판매지수</div>
          <div class="kpi-value" id="tKpiAvg">-</div>
          <div class="kpi-sub">수집 확인된 도서 기준</div>
        </div>
        <div class="kpi-card">
          <div class="kpi-label">수집 누적 주차</div>
          <div class="kpi-value" id="tKpiWeeks">-</div>
          <div class="kpi-sub" id="tKpiLatest">-</div>
        </div>
      </div>

      <div class="card">
        <div class="card-header">
          <div>
            <div class="card-title">우리 팀 도서 판매지수 추이 비교 (선택 도서 꺾은선)</div>
            <div class="card-note">아래 표에서 체크박스를 선택하면 해당 도서의 추이 선만 표시됩니다. (기본: 상위 5종)</div>
          </div>
          <button class="mini-btn" onclick="resetTeamSelection()">상위 5종 기본 보기</button>
        </div>
        <canvas id="teamLineChart" height="105"></canvas>
      </div>

      <div class="card">
        <div class="card-header">
          <div class="card-title">우리 팀 도서 21종 개별 판매지수 상세</div>
          <div class="card-note">전종 개별 상품 페이지(goods URL) 실데이터 기준</div>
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
                <th style="text-align:center;" id="tCol3">최신 판매지수</th>
                <th style="text-align:center;">전주 대비</th>
                <th style="text-align:center;">추이</th>
              </tr>
            </thead>
            <tbody id="teamBody"></tbody>
          </table>
        </div>
      </div>
    </div>

    <footer>
      본 리포트는 GitHub Actions가 매주 월요일 오전 9시 자동으로 YES24 데이터를 수집해 생성합니다.
    </footer>
  </div>

  <script>
    const DATA = {json_str};
    document.getElementById("updatedAt").textContent = DATA.updatedAt;

    let currentWeek = DATA.latestDate;
    let currentTab = "IT·모바일";
    let pubChart = null;
    let teamLineChart = null;
    const palette = ["#7e22ce","#2563eb","#059669","#d97706","#dc2626","#0891b2","#4f46e5","#be185d"];
    let selectedTeamIds = new Set(DATA.teamBooks.filter(b => b.latest !== null).slice(0, 5).map(b => b.id));

    // 주차 드롭다운 세팅 (최신 순)
    const weekSelect = document.getElementById("weekSelect");
    [...DATA.allDates].reverse().forEach(d => {{
      const opt = document.createElement("option");
      opt.value = d;
      opt.textContent = DATA.dateLabels[d] + (d === DATA.latestDate ? " (최신)" : "");
      weekSelect.appendChild(opt);
    }});

    function changeWeek(d) {{ currentWeek = d; render(); }}
    function setTab(tab, btn) {{
      currentTab = tab;
      document.querySelectorAll(".tab-btn").forEach(b => b.classList.remove("active"));
      btn.classList.add("active");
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
    function fmtNum(v) {{
      if (v === null || v === undefined || v === "") return "-";
      const n = Number(v);
      return isNaN(n) ? v : n.toLocaleString();
    }}
    function buildSparkline(vals) {{
      const nums = vals.filter(v => v !== null && v !== undefined);
      if (nums.length === 0) return `<span style="font-size:11px;color:#9ca3af;">-</span>`;
      if (nums.length === 1) {{
        return `<svg width="84" height="22" viewBox="0 0 84 22"><line x1="6" y1="11" x2="78" y2="11" stroke="#e5e7eb" stroke-width="1.5" stroke-dasharray="3,3"/><circle cx="42" cy="11" r="3.5" fill="#7e22ce"/></svg>`;
      }}
      const min = Math.min(...nums), max = Math.max(...nums), range = max - min || 1;
      const pts = nums.map((v, i) => `${{(4 + (i/(nums.length-1))*76).toFixed(1)}},${{(18 - ((v-min)/range)*14).toFixed(1)}}`).join(" ");
      return `<svg width="84" height="22" viewBox="0 0 84 22"><polyline fill="none" stroke="#7e22ce" stroke-width="2" points="${{pts}}"/></svg>`;
    }}

    function renderTeam() {{
      const q = document.getElementById("searchInput").value.trim().toLowerCase();
      const all = DATA.teamBooks;
      const confirmed = all.filter(b => b.latest !== null);
      const avg = confirmed.length ? Math.round(confirmed.reduce((a,b) => a + b.latest, 0) / confirmed.length) : 0;
      const leader = confirmed[0];

      document.getElementById("tKpiTotal").textContent = `${{all.length}}종`;
      document.getElementById("tKpiSub").textContent = `확인 완료 ${{confirmed.length}}종 · 미확인 ${{all.length - confirmed.length}}종`;
      document.getElementById("tKpiLeaderVal").textContent = leader ? fmtNum(leader.latest) : "-";
      document.getElementById("tKpiLeaderTitle").textContent = leader ? leader.title : "-";
      document.getElementById("tKpiAvg").textContent = fmtNum(avg);
      document.getElementById("tKpiWeeks").textContent = `${{DATA.teamDates.length}}회차`;
      document.getElementById("tKpiLatest").textContent = `최신 수집: ${{DATA.dateLabels[DATA.latestDate] || "-"}}`;

      // 최근 3개 회차 컬럼 헤더
      const tDates = DATA.teamDates;
      const last3 = [tDates[tDates.length-3]||null, tDates[tDates.length-2]||null, tDates[tDates.length-1]||null];
      document.getElementById("tCol1").textContent = last3[0] ? DATA.dateLabels[last3[0]] : "-";
      document.getElementById("tCol2").textContent = last3[1] ? DATA.dateLabels[last3[1]] : "-";
      document.getElementById("tCol3").textContent = last3[2] ? DATA.dateLabels[last3[2]] + " (최신)" : "최신";

      const filtered = all.filter(b => !q || `${{b.category}} ${{b.title}}`.toLowerCase().includes(q));
      document.getElementById("teamBody").innerHTML = filtered.length ? filtered.map(b => {{
        const catClass = b.category === "IT·모바일" ? "cat-it" : b.category === "경제·경영" ? "cat-econ" : "cat-etc";
        const isChecked = selectedTeamIds.has(b.id);
        const hLen = b.history.length;
        const v1 = hLen >= 3 ? b.history[hLen-3] : null;
        const v2 = hLen >= 2 ? b.history[hLen-2] : null;
        const v3 = hLen >= 1 ? b.history[hLen-1] : null;
        let diffHtml = `<span class="diff-badge diff-same">-</span>`;
        if (b.diff !== null) {{
          if (b.diff > 0) diffHtml = `<span class="diff-badge diff-up">▲ ${{fmtNum(b.diff)}}</span>`;
          else if (b.diff < 0) diffHtml = `<span class="diff-badge diff-down">▼ ${{fmtNum(Math.abs(b.diff))}}</span>`;
          else diffHtml = `<span class="diff-badge diff-same">0</span>`;
        }}
        return `
          <tr class="${{isChecked ? 'selected-row' : ''}}">
            <td style="text-align:center;"><input type="checkbox" ${{isChecked ? 'checked' : ''}} onchange="toggleTeamBook('${{b.id}}')" style="cursor:pointer; accent-color:#7e22ce;" /></td>
            <td><span class="cat-badge ${{catClass}}">${{b.category}}</span></td>
            <td><a class="book-title" href="${{b.url}}" target="_blank">${{b.title}}</a></td>
            <td style="text-align:center; color:#6b7280; font-size:12px;">${{fmtNum(v1)}}</td>
            <td style="text-align:center; color:#6b7280; font-size:12px;">${{fmtNum(v2)}}</td>
            <td style="text-align:center; font-weight:700; background:#faf5ff;">${{fmtNum(v3)}}</td>
            <td style="text-align:center;">${{diffHtml}}</td>
            <td class="spark-cell">${{buildSparkline(b.history)}}</td>
          </tr>`;
      }}).join("") : `<tr><td colspan="8" class="empty-msg">검색 조건에 맞는 도서가 없습니다.</td></tr>`;

      const sel = all.filter(b => selectedTeamIds.has(b.id) && b.latest !== null);
      if (teamLineChart) teamLineChart.destroy();
      teamLineChart = new Chart(document.getElementById("teamLineChart"), {{
        type: "line",
        data: {{
          labels: DATA.teamDateLabels,
          datasets: sel.map((b, i) => ({{
            label: b.title.length > 20 ? b.title.slice(0,20)+"…" : b.title,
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
      const isTeam = currentTab === "우리 팀";
      document.getElementById("marketSection").classList.toggle("hidden", isTeam);
      document.getElementById("teamSection").classList.toggle("hidden", !isTeam);
      if (isTeam) {{ renderTeam(); return; }}

      const q = document.getElementById("searchInput").value.trim().toLowerCase();
      const idx = DATA.allDates.indexOf(currentWeek);
      const d1 = idx >= 2 ? DATA.allDates[idx-2] : null;
      const d2 = idx >= 1 ? DATA.allDates[idx-1] : null;
      const d3 = currentWeek;

      document.getElementById("colW1").textContent = d1 ? DATA.dateLabels[d1] : "-";
      document.getElementById("colW2").textContent = d2 ? DATA.dateLabels[d2] : "-";
      document.getElementById("colW3").textContent = DATA.dateLabels[d3] + " (선택)";

      const rows1 = d1 ? (DATA.top100ByDate[d1] || []).filter(r => r["분야"] === currentTab) : [];
      const rows2 = d2 ? (DATA.top100ByDate[d2] || []).filter(r => r["분야"] === currentTab) : [];
      const rows3 = (DATA.top100ByDate[d3] || []).filter(r => r["분야"] === currentTab);

      const map1 = Object.fromEntries(rows1.map(r => [r["상품링크"], r]));
      const map2 = Object.fromEntries(rows2.map(r => [r["상품링크"], r]));

      // KPI 계산
      document.getElementById("mKpiCount").textContent = `${{rows3.length}}권`;
      const top1 = rows3[0];
      document.getElementById("mKpiTopTitle").textContent = top1 ? top1["도서명"] : "-";
      document.getElementById("mKpiTopPub").textContent = top1 ? `${{top1["저자"]}} | ${{top1["출판사"]}}` : "-";

      const pubs = (DATA.pubCountsByDate[d3] && DATA.pubCountsByDate[d3][currentTab]) || [];
      document.getElementById("mKpiTopPubName").textContent = pubs[0] ? pubs[0].pub : "-";
      document.getElementById("mKpiTopPubCnt").textContent = pubs[0] ? `TOP 100 중 ${{pubs[0].count}}종 진입` : "-";

      let newCnt = 0;
      if (d2) {{
        rows3.forEach(r => {{ if (!map2[r["상품링크"]]) newCnt++; }});
        document.getElementById("mKpiNew").textContent = `${{newCnt}}종`;
        document.getElementById("mKpiCompareNote").textContent = `${{DATA.dateLabels[d2]}} 대비 신규 진입`;
      }} else {{
        document.getElementById("mKpiNew").textContent = "첫 수집";
        document.getElementById("mKpiCompareNote").textContent = "다음 주부터 자동 계산";
      }}

      // 출판사 차트
      document.getElementById("pubChartTitle").textContent = `${{currentTab}} 출판사별 TOP 100 점유 도서 수 (상위 15개 출판사)`;
      document.getElementById("pubChartNote").textContent = `${{DATA.dateLabels[d3]}} · YES24 실제 TOP 100 기준`;
      if (pubChart) pubChart.destroy();
      pubChart = new Chart(document.getElementById("pubChart"), {{
        type: "bar",
        data: {{
          labels: pubs.map(p => p.pub),
          datasets: [{{ label:"TOP 100 도서 수", data: pubs.map(p => p.count), backgroundColor: currentTab === "IT·모바일" ? "#2563eb" : "#059669", borderRadius: 6 }}]
        }},
        options: {{ indexAxis:"y", responsive:true, plugins:{{ legend:{{ display:false }} }}, scales:{{ x:{{ beginAtZero:true, ticks:{{ stepSize:1 }} }} }} }}
      }});

      // 순위표 (최근 3주 비교)
      const filtered = rows3.filter(r => !q || `${{r["도서명"]}} ${{r["저자"]}} ${{r["출판사"]}}`.toLowerCase().includes(q));
      document.getElementById("listTitle").textContent = `${{currentTab}} 주간 베스트셀러 (${{filtered.length}}종 · 최근 3주 비교)`;
      document.getElementById("bestBody").innerHTML = filtered.length ? filtered.map(r => {{
        const r1 = map1[r["상품링크"]];
        const r2 = map2[r["상품링크"]];
        const rank3 = Number(r["순위"]);
        let diffHtml = `<span class="diff-badge diff-same">-</span>`;
        if (d2) {{
          if (!r2) diffHtml = `<span class="diff-badge diff-new">NEW</span>`;
          else {{
            const diff = Number(r2["순위"]) - rank3;
            if (diff > 0) diffHtml = `<span class="diff-badge diff-up">▲ ${{diff}}</span>`;
            else if (diff < 0) diffHtml = `<span class="diff-badge diff-down">▼ ${{Math.abs(diff)}}</span>`;
          }}
        }}
        const fmtCell = (item) => item ? `<strong>${{item["순위"]}}위</strong>` : `<span style="color:#9ca3af;">-</span>`;
        return `
          <tr>
            <td style="text-align:center;"><strong>${{r["순위"]}}</strong></td>
            <td>
              <a class="book-title" href="${{r["상품링크"]}}" target="_blank">${{r["도서명"]}}</a>
              <div class="book-meta">${{r["저자"]}} | ${{r["출판사"]}}</div>
            </td>
            <td style="text-align:center; font-size:12px;">${{fmtCell(r1)}}</td>
            <td style="text-align:center; font-size:12px;">${{fmtCell(r2)}}</td>
            <td style="text-align:center; font-size:12px; background:#f9fafb;"><strong>${{r["순위"]}}위</strong></td>
            <td style="text-align:center;">${{diffHtml}}</td>
            <td style="font-size:12px; color:#6b7280; white-space:nowrap;">${{r["출간일"]}}</td>
            <td style="font-size:12px; white-space:nowrap;">${{r["판매가"] ? r["판매가"] + "원" : "-"}}</td>
          </tr>`;
      }}).join("") : `<tr><td colspan="8" class="empty-msg">검색 조건에 맞는 도서가 없습니다.</td></tr>`;
    }}

    render();
  </script>
</body>
</html>
"""
    with open("index.html", "w", encoding="utf-8") as f:
        f.write(html)
    print(f"업그레이드된 index.html 생성 완료 ({updated_at}, 누적 주차: {len(all_dates)}회)")


if __name__ == "__main__":
    build_html()

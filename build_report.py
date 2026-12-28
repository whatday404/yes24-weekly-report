# -*- coding: utf-8 -*-
"""
수집된 YES24 CSV 파일을 읽어 단일 HTML 대시보드(index.html)를 자동 생성하는 스크립트
"""
import glob
import json
import os
from datetime import datetime
import pandas as pd

def get_latest_csv(pattern: str):
    files = sorted(glob.glob(pattern))
    return files[-1] if files else None

def build_html():
    top100_file = get_latest_csv("yes24_top100_*.csv")
    team_file = get_latest_csv("yes24_team_sales_*.csv")

    if not top100_file and not team_file:
        print("수집된 CSV 파일이 없습니다. yes24_auto_collector.py를 먼저 실행하세요.")
        return

    top100_data = []
    if top100_file:
        df_top = pd.read_csv(top100_file).fillna("")
        top100_data = df_top.to_dict(orient="records")

    team_data = []
    if team_file:
        df_team = pd.read_csv(team_file).fillna("")
        team_data = df_team.to_dict(orient="records")

    updated_at = datetime.now().strftime("%Y-%m-%d %H:%M")

    # 출판사별 TOP 100 집계
    pub_counts = {}
    for cat in ["IT·모바일", "경제·경영"]:
        counts = {}
        for row in top100_data:
            if row.get("분야") == cat and row.get("출판사"):
                pub = str(row["출판사"])
                counts[pub] = counts.get(pub, 0) + 1
        sorted_pubs = sorted(counts.items(), key=lambda x: x[1], reverse=True)[:15]
        pub_counts[cat] = [{"pub": k, "count": v} for k, v in sorted_pubs]

    payload = {
        "updatedAt": updated_at,
        "top100": top100_data,
        "team": team_data,
        "pubCounts": pub_counts,
    }
    json_str = json.dumps(payload, ensure_ascii=False)

    html = f"""<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>YES24 IT · 경제경영 · 우리 팀 자동 리포트</title>
  <link rel="stylesheet" href="https://cdn.jsdelivr.net/gh/orioncactus/pretendard/dist/web/static/pretendard.css" />
  <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
  <style>
    :root {{ --bg:#f6f8fb; --card:#fff; --text:#111827; --muted:#6b7280; --border:#e5e7eb; --primary:#2563eb; --team:#7e22ce; }}
    * {{ box-sizing:border-box; margin:0; padding:0; }}
    body {{ font-family:'Pretendard',sans-serif; background:var(--bg); color:var(--text); padding:24px; }}
    .container {{ max-width:1240px; margin:0 auto; }}
    header {{ display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:12px; margin-bottom:20px; }}
    h1 {{ font-size:22px; font-weight:800; }}
    .sub {{ font-size:13px; color:var(--muted); margin-top:4px; }}
    .controls {{ display:flex; gap:8px; flex-wrap:wrap; }}
    .tab-btn {{ border:1px solid var(--border); background:#fff; padding:8px 16px; border-radius:8px; font-size:13px; font-weight:700; cursor:pointer; }}
    .tab-btn.active {{ background:var(--primary); color:#fff; border-color:var(--primary); }}
    .tab-btn.team.active {{ background:var(--team); border-color:var(--team); }}
    .card {{ background:#fff; border:1px solid var(--border); border-radius:12px; padding:20px; margin-bottom:20px; }}
    .card-title {{ font-size:16px; font-weight:700; margin-bottom:12px; }}
    table {{ width:100%; border-collapse:collapse; font-size:13px; }}
    th, td {{ padding:10px 8px; border-bottom:1px solid var(--border); text-align:left; }}
    th {{ color:var(--muted); font-weight:600; background:#f9fafb; }}
    a {{ color:var(--text); text-decoration:none; font-weight:600; }}
    a:hover {{ color:var(--primary); text-decoration:underline; }}
    .hidden {{ display:none !important; }}
  </style>
</head>
<body>
  <div class="container">
    <header>
      <div>
        <h1>YES24 IT · 경제경영 · 우리 팀 자동 리포트</h1>
        <div class="sub">최종 자동 업데이트: <span id="updatedAt"></span> (GitHub Actions 자동 수집)</div>
      </div>
      <div class="controls">
        <button class="tab-btn active" onclick="setTab('IT·모바일', this)">IT·모바일 TOP 100</button>
        <button class="tab-btn" onclick="setTab('경제·경영', this)">경제·경영 TOP 100</button>
        <button class="tab-btn team" onclick="setTab('우리 팀', this)">우리 팀 (21종)</button>
      </div>
    </header>

    <div id="marketSection">
      <div class="card">
        <div class="card-title" id="pubTitle">출판사별 TOP 100 점유 도서 수 (상위 15개 출판사)</div>
        <canvas id="pubChart" height="100"></canvas>
      </div>
      <div class="card" style="overflow-x:auto;">
        <div class="card-title" id="listTitle">주간 베스트셀러 1~100위 전체</div>
        <table>
          <thead><tr><th>순위</th><th>도서명</th><th>저자</th><th>출판사</th><th>출간일</th><th>판매가</th><th>판매지수</th></tr></thead>
          <tbody id="bestBody"></tbody>
        </table>
      </div>
    </div>

    <div id="teamSection" class="hidden">
      <div class="card" style="overflow-x:auto;">
        <div class="card-title">우리 팀 도서 21종 개별 판매지수</div>
        <table>
          <thead><tr><th>분야</th><th>도서명</th><th>판매지수</th><th>수집일</th></tr></thead>
          <tbody id="teamBody"></tbody>
        </table>
      </div>
    </div>
  </div>

  <script>
    const DATA = {json_str};
    document.getElementById("updatedAt").textContent = DATA.updatedAt;
    let currentTab = "IT·모바일";
    let pubChart = null;

    function setTab(tab, btn) {{
      currentTab = tab;
      document.querySelectorAll(".tab-btn").forEach(b => b.classList.remove("active"));
      btn.classList.add("active");
      render();
    }}

    function render() {{
      const isTeam = currentTab === "우리 팀";
      document.getElementById("marketSection").classList.toggle("hidden", isTeam);
      document.getElementById("teamSection").classList.toggle("hidden", !isTeam);

      if (isTeam) {{
        document.getElementById("teamBody").innerHTML = DATA.team.map(r => `
          <tr>
            <td>${{r["분야"]}}</td>
            <td><a href="${{r["상품링크"]}}" target="_blank">${{r["도서명"]}}</a></td>
            <td><strong>${{r["판매지수"] ? Number(r["판매지수"]).toLocaleString() : "-"}}</strong></td>
            <td>${{r["수집일"]}}</td>
          </tr>
        `).join("");
        return;
      }}

      const pubs = DATA.pubCounts[currentTab] || [];
      if (pubChart) pubChart.destroy();
      pubChart = new Chart(document.getElementById("pubChart"), {{
        type: "bar",
        data: {{
          labels: pubs.map(p => p.pub),
          datasets: [{{ label: "TOP 100 진입 도서 수", data: pubs.map(p => p.count), backgroundColor: currentTab === "IT·모바일" ? "#2563eb" : "#059669", borderRadius: 6 }}]
        }},
        options: {{ indexAxis: "y", responsive: true, plugins: {{ legend: {{ display: false }} }}, scales: {{ x: {{ beginAtZero: true, ticks: {{ stepSize: 1 }} }} }} }}
      }});

      const rows = DATA.top100.filter(r => r["분야"] === currentTab);
      document.getElementById("listTitle").textContent = `${{currentTab}} 주간 베스트셀러 1~100위 (${{rows.length}}종)`;
      document.getElementById("bestBody").innerHTML = rows.map(r => `
        <tr>
          <td><strong>${{r["순위"]}}</strong></td>
          <td><a href="${{r["상품링크"]}}" target="_blank">${{r["도서명"]}}</a></td>
          <td>${{r["저자"]}}</td>
          <td>${{r["출판사"]}}</td>
          <td>${{r["출간일"]}}</td>
          <td>${{r["판매가"] ? r["판매가"] + "원" : "-"}}</td>
          <td><strong>${{r["판매지수"] ? Number(r["판매지수"]).toLocaleString() : "-"}}</strong></td>
        </tr>
      `).join("");
    }}
    render();
  </script>
</body>
</html>
"""
    with open("index.html", "w", encoding="utf-8") as f:
        f.write(html)
    print(f"index.html 생성 완료 ({updated_at})")

if __name__ == "__main__":
    build_html()

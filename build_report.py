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
    it_text = " ".join(str(r.get("도서명", "")) for r in it_rows)
    econ_text = " ".join(str(r.get("도서명", "")) for r in econ_rows)

    best_kw = "AI"
    best_score = -1
    for kw in candidates:
        c_it = it_text.lower().count(kw.lower())
        c_econ = econ_text.lower().count(kw.lower())
        score = min(c_it, c_econ) * 5 + (c_it + c_econ)
        if score > best_score:
            best_score = score
            best_kw = kw
    it_cnt = it_text.lower().count(best_kw.lower())
    econ_cnt = econ_text.lower().count(best_kw.lower())
    return best_kw, it_cnt, econ_cnt


def curate_market_rows(rows_cur: list, rows_prev: list, latest_ym: tuple):
    """100위 전체에서 눈여겨볼 도서만 자동 선별 + 시장 관찰 메모 생성"""
    prev_map = {str(r.get("상품링크", "")): r for r in rows_prev}
    cur_y, cur_m = latest_ym

    def is_recent(pub_str, months=2):
        y, m = parse_pub_date(pub_str)
        if y == 0:
            return False
        return (cur_y * 12 + cur_m) - (y * 12 + m) <= months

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
                memos.append("전주 대비 신규 진입")
            else:
                prev_rank = int(prev["순위"]) if str(prev.get("순위", "")).isdigit() else 999
                diff_val = prev_rank - rank
                if diff_val >= 5:
                    diff_type = "up"
                    diff_label = f"▲ {diff_val}"
                    memos.append(f"급상승 (+{diff_val}계단)")
                elif diff_val > 0:
                    diff_type = "up"
                    diff_label = f"▲ {diff_val}"
                elif diff_val < 0:
                    diff_type = "down"
                    diff_label = f"▼ {abs(diff_val)}"

        if rank

# -*- coding: utf-8 -*-
"""
YES24 IT·모바일 / 경제·경영 TOP 100 + 우리 팀 도서 21종 판매지수 자동 수집 스크립트
실행 환경: 내 PC(Python 3) 또는 Google Colab
필수 패키지 설치: pip install requests beautifulsoup4 pandas
"""
import re
import time
from datetime import datetime
import requests
from bs4 import BeautifulSoup
import pandas as pd

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8",
}

# 예스24 국내도서 주간 베스트셀러 카테고리 번호
CATEGORIES = {
    "IT·모바일": "001001003",
    "경제·경영": "001001025",
}

# 우리 팀 추적 도서 21종 (전종 개별 goods URL)
TEAM_BOOKS = [
    ("경제·경영", "제미나이 주식투자", "184276313"),
    ("경제·경영", "나도 해볼까? 요즘 코인 투자", "189752153"),
    ("경제·경영", "제로클릭", "171566846"),
    ("IT·모바일", "포토샵+일러스트레이터 CC 2026 무작정 따라하기", "170998602"),
    ("IT·모바일", "웹소설 오늘부터 씁니다", "199799560"),
    ("사회·정치", "전국 1등급 족보로 완성하는 디지털교육연구대회", "184394026"),
    ("IT·모바일", "교실이 달라진다! 선생님을 위한 제미나이 노트북", "199976981"),
    ("IT·모바일", "GPT-6 아스트라 무작정 따라하기", "202247521"),
    ("IT·모바일", "매일 30초 엑셀 레벨업", "199466743"),
    ("경제·경영", "잼비의 첫 재테크", "193409072"),
    ("IT·모바일", "캔바로 만든 디자인, 돈이 됩니다", "190216116"),
    ("IT·모바일", "AI 디자인", "199441409"),
    ("경제·경영", "2027 대한민국 트렌드", "195776621"),
    ("IT·모바일", "프리미어 프로 + 애프터 이펙트 CC 2026 무작정 따라하기", "176914166"),
    ("IT·모바일", "첫 바이브 코딩 무작정 따라하기", "195074161"),
    ("IT·모바일", "AI 편집 디자인", "196019732"),
    ("IT·모바일", "고민하는 교사를 위한 AI 에듀테크 무작정 따라하기", "203593557"),
    ("IT·모바일", "제미나이, 저는 이렇게 쓰고 있어요", "194327921"),
    ("IT·모바일", "AI 영상 제작", "127102247"),
    ("예술", "마음 속 캐릭터를 만들 수 있게 돕습니다", "180485701"),
    ("경제·경영", "ETF 쉽게 고르기", "204325250"),
]


def fetch_bestseller_top100(category_name: str, category_number: str) -> list[dict]:
    """YES24 주간 베스트셀러 1~100위(페이지 1~5, 각 20~24권) 수집"""
    rows = []
    today = datetime.now().strftime("%Y-%m-%d")

    for page in range(1, 6):
        url = (
            f"https://www.yes24.com/Product/Category/BestSeller"
            f"?categoryNumber={category_number}&pageNumber={page}&pageSize=24"
        )
        res = requests.get(url, headers=HEADERS, timeout=15)
        res.raise_for_status()
        soup = BeautifulSoup(res.text, "html.parser")

        items = soup.select("ul#yesBestList > li")
        if not items:
            break

        for item in items:
            rank_el = item.select_one("em.ico.rank")
            title_el = item.select_one("a.gd_name")
            auth_el = item.select_one("span.authPub.info_auth")
            pub_el = item.select_one("span.authPub.info_pub")
            date_el = item.select_one("span.authPub.info_date")
            price_el = item.select_one("strong.txt_num em.yes_b")
            sales_el = item.select_one("span.saleNum")

            if not title_el:
                continue

            rank = int(rank_el.get_text(strip=True)) if rank_el and rank_el.get_text(strip=True).isdigit() else len(rows) + 1
            if rank > 100:
                continue

            href = title_el.get("href", "")
            full_url = f"https://www.yes24.com{href}" if href.startswith("/") else href
            sales_txt = sales_el.get_text(strip=True) if sales_el else ""
            sales_num = int(re.sub(r"[^0-9]", "", sales_txt)) if re.search(r"\d+", sales_txt) else None

            rows.append({
                "수집일": today,
                "분야": category_name,
                "순위": rank,
                "도서명": title_el.get_text(strip=True),
                "저자": auth_el.get_text(" ", strip=True) if auth_el else "",
                "출판사": pub_el.get_text(strip=True) if pub_el else "",
                "출간일": date_el.get_text(strip=True) if date_el else "",
                "판매가": price_el.get_text(strip=True) if price_el else "",
                "판매지수": sales_num,
                "상품링크": full_url,
            })

        time.sleep(0.8)  # 서버 부하 방지

    return rows


def fetch_team_sales() -> list[dict]:
    """우리 팀 도서 21종 개별 상품 페이지 판매지수 수집"""
    rows = []
    today = datetime.now().strftime("%Y-%m-%d")

    for category, title, goods_id in TEAM_BOOKS:
        url = f"https://www.yes24.com/product/goods/{goods_id}"
        try:
            res = requests.get(url, headers=HEADERS, timeout=15)
            res.raise_for_status()
            soup = BeautifulSoup(res.text, "html.parser")
            sales_el = soup.select_one("span.gd_sellNum")
            sales_txt = sales_el.get_text(" ", strip=True) if sales_el else ""
            m = re.search(r"판매지수\s*([0-9,]+)", sales_txt)
            sales_num = int(m.group(1).replace(",", "")) if m else None
        except Exception as e:
            sales_num = None
            print(f"[경고] {title} ({goods_id}) 조회 실패: {e}")

        rows.append({
            "수집일": today,
            "분야": category,
            "도서명": title,
            "goods_id": goods_id,
            "판매지수": sales_num,
            "상품링크": url,
        })
        time.sleep(0.5)

    return rows


if __name__ == "__main__":
    date_tag = datetime.now().strftime("%Y%m%d")

    all_best = []
    for cat_name, cat_no in CATEGORIES.items():
        print(f"[{cat_name}] TOP 100 수집 중...")
        all_best.extend(fetch_bestseller_top100(cat_name, cat_no))

    df_best = pd.DataFrame(all_best)
    best_file = f"yes24_top100_{date_tag}.csv"
    df_best.to_csv(best_file, index=False, encoding="utf-8-sig")
    print(f"-> 저장 완료: {best_file} ({len(df_best)}건)")

    print("[우리 팀 21종] 개별 판매지수 수집 중...")
    df_team = pd.DataFrame(fetch_team_sales())
    team_file = f"yes24_team_sales_{date_tag}.csv"
    df_team.to_csv(team_file, index=False, encoding="utf-8-sig")
    print(f"-> 저장 완료: {team_file} ({len(df_team)}건)")

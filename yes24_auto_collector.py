# -*- coding: utf-8 -*-
"""
YES24 IT·모바일 / 경제·경영 TOP 100 + 신간 + 우리 팀 도서 21종 판매지수 자동 수집 스크립트
실행 환경: GitHub Actions / 내 PC(Python 3) / Google Colab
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
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
}

# 예스24 국내도서 카테고리 번호
CATEGORIES = {
    "IT·모바일": "001001003",
    "경제·경영": "001001025",
}

# 우리 팀 추적 도서 21종 (분야, 도서명, goods_id)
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


def clean_author(raw: str) -> str:
    """저자명에서 '정보 더 보기/감추기' 이후 중복 텍스트와 불필요한 공백 제거"""
    if not raw:
        return ""
    s = str(raw).strip()
    if "정보 더 보기" in s:
        s = s.split("정보 더 보기")[0].strip()
    s = re.sub(r"\s+저$", "", s)
    s = re.sub(r"\s*,\s*", ", ", s)
    s = re.sub(r"\s*/\s*", " / ", s)
    return s.strip()


def extract_number(text: str) -> str:
    """문자열에서 숫자만 추출"""
    if not text:
        return "0"
    digits = re.sub(r"[^0-9]", "", text)
    return digits if digits else "0"


def fetch_bestseller_top100(category_name: str, category_number: str) -> list[dict]:
    """YES24 주간 베스트셀러 1~100위 수집"""
    rows = []
    today = datetime.now().strftime("%Y-%m-%d")

    for page in range(1, 6):
        url = (
            "https://www.yes24.com/Product/Category/BestSeller"
            f"?categoryNumber={category_number}&pageNumber={page}&pageSize=24"
        )
        try:
            res = requests.get(url, headers=HEADERS, timeout=15)
            res.raise_for_status()
        except Exception as e:
            print(f"[오류] {category_name} 베스트셀러 {page}페이지 요청 실패: {e}")
            continue

        soup = BeautifulSoup(res.text, "html.parser")
        items = soup.select("ul#yesBestList > li")
        if not items:
            break

        for item in items:
            rank_el = item.select_one(".ico.rank")
            title_el = item.select_one("a.gd_name")
            if not rank_el or not title_el:
                continue

            rank = int(extract_number(rank_el.get_text(strip=True)))
            if rank > 100:
                continue

            title = title_el.get_text(strip=True)
            href = title_el.get("href", "")
            link = f"https://www.yes24.com{href}" if href.startswith("/") else href

            author_el = item.select_one(".authPub.info_auth")
            author = clean_author(author_el.get_text(" ", strip=True) if author_el else "")

            pub_el = item.select_one(".authPub.info_pub a")
            pub = pub_el.get_text(strip=True) if pub_el else ""

            date_el = item.select_one(".authPub.info_date")
            pub_date = date_el.get_text(strip=True) if date_el else ""

            price_el = item.select_one(".info_price .yes_b")
            price = price_el.get_text(strip=True) if price_el else ""

            sales_el = item.select_one(".saleNum")
            sales_index = extract_number(sales_el.get_text(strip=True)) if sales_el else "0"

            rows.append({
                "수집일": today,
                "분야": category_name,
                "순위": rank,
                "도서명": title,
                "저자": author,
                "출판사": pub,
                "출간일": pub_date,
                "판매가": price,
                "판매지수": sales_index,
                "상품링크": link,
            })

        time.sleep(0.5)

    return rows


def fetch_new_books(category_name: str, category_number: str, limit: int = 24) -> list[dict]:
    """YES24 분야별 최신 신간(새로나온 책) 수집"""
    rows = []
    today = datetime.now().strftime("%Y-%m-%d")
    url = (
        "https://www.yes24.com/Product/Category/NewProduct"
        f"?categoryNumber={category_number}&pageNumber=1&pageSize={limit}"
    )
    try:
        res = requests.get(url, headers=HEADERS, timeout=15)
        res.raise_for_status()
    except Exception as e:
        print(f"[오류] {category_name} 신간 요청 실패: {e}")
        return rows

    soup = BeautifulSoup(res.text, "html.parser")
    items = soup.select("ul#yesNewList > li") or soup.select("ul#yesBestList > li")

    for item in items:
        title_el = item.select_one("a.gd_name")
        if not title_el:
            continue

        title = title_el.get_text(strip=True)
        href = title_el.get("href", "")
        link = f"https://www.yes24.com{href}" if href.startswith("/") else href

        author_el = item.select_one(".authPub.info_auth")
        author = clean_author(author_el.get_text(" ", strip=True) if author_el else "")

        pub_el = item.select_one(".authPub.info_pub a")
        pub = pub_el.get_text(strip=True) if pub_el else ""

        date_el = item.select_one(".authPub.info_date")
        pub_date = date_el.get_text(strip=True) if date_el else ""

        price_el = item.select_one(".info_price .yes_b")
        price = price_el.get_text(strip=True) if price_el else ""

        sales_el = item.select_one(".saleNum")
        sales_index = extract_number(sales_el.get_text(strip=True)) if sales_el else "0"

        rows.append({
            "수집일": today,
            "분야": category_name,
            "도서명": title,
            "저자": author,
            "출판사": pub,
            "출간일": pub_date,
            "판매가": price,
            "판매지수": sales_index,
            "상품링크": link,
        })

    return rows


def fetch_team_sales() -> list[dict]:
    """우리 팀 도서 21종 상품 페이지에서 판매지수 직접 수집"""
    rows = []
    today = datetime.now().strftime("%Y-%m-%d")

    for category, title, goods_id in TEAM_BOOKS:
        url = f"https://www.yes24.com/product/goods/{goods_id}"
        sales_index = "0"
        try:
            res = requests.get(url, headers=HEADERS, timeout=15)
            res.raise_for_status()
            soup = BeautifulSoup(res.text, "html.parser")
            sales_el = soup.select_one(".gd_sellNum")
            if sales_el:
                m = re.search(r"판매지수\s*([0-9,]+)", sales_el.get_text(" ", strip=True))
                if m:
                    sales_index = m.group(1).replace(",", "")
        except Exception as e:
            print(f"[오류] 팀 도서({title}, {goods_id}) 조회 실패: {e}")

        rows.append({
            "수집일": today,
            "분야": category,
            "도서명": title,
            "goods_id": goods_id,
            "판매지수": sales_index,
            "상품링크": url,
        })
        time.sleep(0.4)

    return rows


def main():
    date_tag = datetime.now().strftime("%Y%m%d")

    # 1. 베스트셀러 TOP 100 수집
    top100_rows = []
    for cat_name, cat_num in CATEGORIES.items():
        print(f"[수집 중] {cat_name} 베스트셀러 TOP 100...")
        top100_rows.extend(fetch_bestseller_top100(cat_name, cat_num))

    top100_df = pd.DataFrame(top100_rows)
    top100_file = f"yes24_top100_{date_tag}.csv"
    top100_df.to_csv(top100_file, index=False, encoding="utf-8-sig")
    print(f"[완료] {top100_file} 저장 ({len(top100_df)}행)")

    # 2. 신간(새로나온 책) 별도 수집
    new_rows = []
    for cat_name, cat_num in CATEGORIES.items():
        print(f"[수집 중] {cat_name} 최신 신간...")
        new_rows.extend(fetch_new_books(cat_name, cat_num, limit=24))

    new_df = pd.DataFrame(new_rows)
    new_file = f"yes24_new_{date_tag}.csv"
    new_df.to_csv(new_file, index=False, encoding="utf-8-sig")
    print(f"[완료] {new_file} 저장 ({len(new_df)}행)")

    # 3. 우리 팀 도서 21종 판매지수 수집
    print("[수집 중] 우리 팀 도서 21종 판매지수...")
    team_rows = fetch_team_sales()
    team_df = pd.DataFrame(team_rows)
    team_file = f"yes24_team_sales_{date_tag}.csv"
    team_df.to_csv(team_file, index=False, encoding="utf-8-sig")
    print(f"[완료] {team_file} 저장 ({len(team_df)}행)")


if __name__ == "__main__":
    main()

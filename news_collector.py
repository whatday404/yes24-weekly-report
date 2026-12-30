import os
import time
from pathlib import Path
from report_data import date_tag, now_kst
import re
import html
import urllib.parse
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from difflib import SequenceMatcher
from typing import List, Dict

import pandas as pd
import requests
from bs4 import BeautifulSoup

# ==========================================
# 설정값
# ==========================================
DAYS_BACK = 7          # 최근 7일 기사만 수집
TOP_N_PER_CATEGORY = 5 # 카테고리별 상위 5개만 선별

# 출판시장 제외 4개 카테고리 및 핵심 키워드
CATEGORIES = {
    "AI·테크 & 업무 자동화": [
        "생성형 AI", "AI 에이전트", "챗GPT", "노코드", "업무 자동화", "프롬프트"
    ],
    "직장인·커리어 & 조직 문화": [
        "이직", "번아웃", "리더십", "HR 트렌드", "주4일제", "직장인 자기계발"
    ],
    "거시경제 & 소비·재테크": [
        "금리", "환율", "연금", "절세", "ETF", "소비 트렌드"
    ],
    "마케팅·브랜딩 & 뉴미디어": [
        "숏폼 마케팅", "유튜브 알고리즘", "뉴스레터", "커뮤니티 마케팅", "브랜딩"
    ],
}

# 제외할 홍보·단신성 키워드
EXCLUDE_KEYWORDS = [
    "[포토]", "[사진]", "[인사]", "[부고]", "[동정]", "사전예약",
    "모집", "개최", "성료", "출시 기념", "할인 이벤트", "웨비나"
]

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
    )
}


def clean_text(text: str) -> str:
    if not text:
        return ""
    text = html.unescape(text)
    text = re.sub(r"<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def is_similar(a: str, b: str, threshold: float = 0.6) -> bool:
    return SequenceMatcher(None, a, b).ratio() >= threshold


def fetch_google_news_rss(query: str) -> List[Dict]:
    encoded_q = urllib.parse.quote(f"{query} when:{DAYS_BACK}d")
    url = f"https://news.google.com/rss/search?q={encoded_q}&hl=ko&gl=KR&ceid=KR:ko"
    for attempt in range(3):
        try:
            resp = requests.get(url, headers=HEADERS, timeout=15)
            resp.raise_for_status()
            break
        except requests.RequestException as exc:
            print(f"[WARN] RSS 요청 실패 ({query}, {attempt+1}/3): {exc}")
            if attempt == 2:
                raise RuntimeError(f"뉴스 검색 누락: {query}") from exc
            response = getattr(exc, 'response', None)
            retry = response.headers.get('Retry-After', '') if response is not None else ''
            if retry.isdigit() and int(retry) > 120:
                raise RuntimeError('RSS 서버 요청 제한: 이번 수집 중단') from exc
            time.sleep(max(10 * 2**attempt, int(retry) if retry.isdigit() else 0))

    soup = BeautifulSoup(resp.content, "xml")
    if soup.find("rss") is None or soup.find("channel") is None:
        raise RuntimeError(f"RSS 응답 형식 오류: {query}")
    items = soup.find_all("item")
    now_utc = datetime.now(timezone.utc)
    cutoff = now_utc - timedelta(days=DAYS_BACK)

    results = []
    for item in items:
        raw_title = clean_text(item.title.text if item.title else "")
        link = item.link.text.strip() if item.link else ""
        source = clean_text(item.source.text if item.source else "")
        pub_raw = item.pubDate.text if item.pubDate else ""

        if not raw_title or not link:
            continue

        # 제외어 필터링
        if any(ex in raw_title for ex in EXCLUDE_KEYWORDS):
            continue

        # 제목 끝 "- 언론사명" 분리
        title = raw_title
        if " - " in raw_title:
            parts = raw_title.rsplit(" - ", 1)
            title = parts[0].strip()
            if not source:
                source = parts[1].strip()

        # 발행일 파싱 및 7일 이내 확인
        try:
            pub_dt = parsedate_to_datetime(pub_raw)
            if pub_dt.tzinfo is None:
                pub_dt = pub_dt.replace(tzinfo=timezone.utc)
            if pub_dt < cutoff:
                continue
            pub_str = pub_dt.astimezone(timezone(timedelta(hours=9))).strftime("%Y-%m-%d")
        except (ValueError, TypeError, OverflowError):
            continue
        if pub_dt > now_utc + timedelta(minutes=5):
            continue

        results.append({
            "title": title,
            "link": link,
            "source": source,
            "pub_date": pub_str,
            "pub_dt": pub_dt,
            "matched_keyword": query,
        })
    return results


def collect_category_news(category: str, keywords: List[str]) -> List[Dict]:
    pool = []
    for kw in keywords:
        pool.extend(fetch_google_news_rss(kw))
        time.sleep(2)

    # 반응/중요도 점수 계산 (중복 보도 빈도 + 최신성)
    deduped = []
    for item in pool:
        matched_cluster = None
        for existing in deduped:
            if item["link"] == existing["link"] or is_similar(item["title"], existing["title"]):
                matched_cluster = existing
                break

        if matched_cluster:
            # Count different named outlets, never repeated keyword hits.
            if item["source"]:
                matched_cluster["sources"].add(item["source"].casefold().strip())
            matched_cluster["score"] = len(matched_cluster["sources"])
            if item["matched_keyword"] not in matched_cluster["keywords"]:
                matched_cluster["keywords"].append(item["matched_keyword"])
        else:
            item["sources"] = {item["source"].casefold().strip()} if item["source"] else set()
            item["score"] = len(item["sources"])
            item["keywords"] = [item["matched_keyword"]]
            deduped.append(item)

    # 최종 점수: 보도 빈도(score) 우선, 동점이면 최신순
    deduped.sort(key=lambda x: (x["score"], x["pub_dt"]), reverse=True)

    selected = []
    for rank, item in enumerate(deduped[:TOP_N_PER_CATEGORY], start=1):
        selected.append({
            "카테고리": category,
            "순위": rank,
            "제목": item["title"],
            "언론사": item["source"],
            "발행일": item["pub_date"],
            "보도매체수": item["score"],
            "키워드": ", ".join(item["keywords"]),
            "링크": item["link"],
        })
    return selected


def main():
    today_str = date_tag()
    print(f"=== 주간 핵심 뉴스 수집 시작 ({today_str}, 최근 {DAYS_BACK}일) ===")

    all_rows = []
    for category, keywords in CATEGORIES.items():
        rows = collect_category_news(category, keywords)
        print(f"[INFO] {category}: {len(rows)}건 선별 완료")
        if not rows:
            raise RuntimeError(f"뉴스 수집 결과 없음: {category}")
        all_rows.extend(rows)

    os.makedirs("data", exist_ok=True)
    out_path = os.path.join("data", f"weekly_news_{today_str}.csv")
    df = pd.DataFrame(all_rows)
    tmp = Path(out_path).with_suffix('.tmp')
    df.to_csv(tmp, index=False, encoding="utf-8-sig")
    tmp.replace(out_path)
    print(f"=== 뉴스 저장 완료: {out_path} (총 {len(df)}건) ===")


if __name__ == "__main__":
    main()

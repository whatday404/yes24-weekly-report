import io
import os
import re
import time
import json
from report_data import date_tag, now_kst
from typing import Dict, List, Optional, Tuple

import pandas as pd
import requests
from bs4 import BeautifulSoup
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload, MediaIoBaseDownload

# ==========================================
# 설정값 (환경에 맞게 필요시 수정)
# ==========================================
# 공유 드라이브 내 '우리팀_도서목록.xlsx' 파일 ID
BOOKLIST_FILE_ID = "1kHkSCVmd4Bc79ue8WWMO9EUsXspfn3QP"
# 'yes24-uploader' 공유 드라이브(또는 루트 폴더) ID
PARENT_FOLDER_ID = os.environ.get("GDRIVE_FOLDER_ID", "0AGSQQU9dfbdlUk9PVA")
# 수집된 CSV를 저장할 하위 폴더 이름
DATA_FOLDER_NAME = "data"

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/122.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
}

REQUEST_DELAY_SEC = 1.5  # 요청 간 지연 시간 (초)
MAX_RETRIES = 2          # 판매지수 0 또는 오류 시 재시도 횟수


def get_drive_service():
    """GitHub Actions 환경 변수(GDRIVE_SERVICE_ACCOUNT_JSON) 또는 로컬 키 파일로 Drive API 인증"""
    sa_json = os.environ.get("GDRIVE_SERVICE_ACCOUNT_JSON")
    if sa_json:
        info = json.loads(sa_json)
        creds = service_account.Credentials.from_service_account_info(
            info, scopes=["https://www.googleapis.com/auth/drive"]
        )
    elif os.path.exists("service_account.json"):
        creds = service_account.Credentials.from_service_account_file(
            "service_account.json", scopes=["https://www.googleapis.com/auth/drive"]
        )
    else:
        raise RuntimeError(
            "Google Drive 인증 정보가 없습니다. "
            "GDRIVE_SERVICE_ACCOUNT_JSON 환경 변수 또는 service_account.json 파일을 확인하세요."
        )
    return build("drive", "v3", credentials=creds)


def find_or_create_data_folder(service, parent_id: str, folder_name: str = DATA_FOLDER_NAME) -> str:
    """yes24-uploader 내 'data' 폴더 ID를 찾고 없으면 생성"""
    query = (
        f"'{parent_id}' in parents and name = '{folder_name}' "
        "and mimeType = 'application/vnd.google-apps.folder' and trashed = false"
    )
    res = (
        service.files()
        .list(
            q=query,
            fields="files(id, name)",
            supportsAllDrives=True,
            includeItemsFromAllDrives=True,
        )
        .execute()
    )
    files = res.get("files", [])
    if files:
        return files[0]["id"]

    meta = {
        "name": folder_name,
        "mimeType": "application/vnd.google-apps.folder",
        "parents": [parent_id],
    }
    folder = service.files().create(body=meta, fields="id", supportsAllDrives=True).execute()
    return folder["id"]


def extract_goods_id(url: str) -> Optional[str]:
    """YES24 상품 URL에서 goods_id(숫자) 추출"""
    if not url or not isinstance(url, str):
        return None
    m = re.search(r"/goods/(\d+)", url)
    if m:
        return m.group(1)
    m = re.search(r"(\d{6,})", url)
    return m.group(1) if m else None


def load_team_books_from_drive(service, file_id: str) -> List[Dict[str, str]]:
    """Google Drive의 '우리팀_도서목록.xlsx'를 읽어 추적여부가 'O'인 도서 목록 반환"""
    request = service.files().get_media(fileId=file_id, supportsAllDrives=True)
    buf = io.BytesIO()
    downloader = MediaIoBaseDownload(buf, request)
    done = False
    while not done:
        _, done = downloader.next_chunk()
    buf.seek(0)

    df = pd.read_excel(buf)
    df.columns = [str(c).strip() for c in df.columns]

    books = []
    for _, row in df.iterrows():
        track = str(row.get("추적여부", "")).strip().upper()
        if track != "O":
            continue
        link = str(row.get("링크", "")).strip()
        goods_id = extract_goods_id(link)
        if not goods_id:
            continue
        title_hint = str(row.get("도서명", "")).strip()
        if title_hint.lower() == "nan":
            title_hint = ""
        books.append({"goods_id": goods_id, "url": link, "title_hint": title_hint})
    return list({b["goods_id"]: b for b in books}.values())


def load_latest_team_sales(service, data_folder_id: str, today_str: str) -> Dict[str, Dict]:
    """data 폴더에서 가장 최근 yes24_team_sales_*.csv 파일을 읽어 직전값 캐시로 반환"""
    query = (
        f"'{data_folder_id}' in parents and name contains 'yes24_team_sales_' "
        "and mimeType = 'text/csv' and trashed = false"
    )
    res = (
        service.files()
        .list(
            q=query,
            fields="files(id, name)",
            orderBy="name desc",
            pageSize=100,
            supportsAllDrives=True,
            includeItemsFromAllDrives=True,
        )
        .execute()
    )
    files = [f for f in res.get("files", []) if re.fullmatch(r"yes24_team_sales_\d{8}\.csv", f["name"]) and f["name"] < f"yes24_team_sales_{today_str}.csv"]
    if not files:
        return {}

    latest_file_id = files[0]["id"]
    print(f"[INFO] 직전 데이터 참조 파일: {files[0]['name']}")
    request = service.files().get_media(fileId=latest_file_id, supportsAllDrives=True)
    buf = io.BytesIO()
    downloader = MediaIoBaseDownload(buf, request)
    done = False
    while not done:
        _, done = downloader.next_chunk()
    buf.seek(0)

    prev_df = pd.read_csv(buf)
    cache = {}
    for _, r in prev_df.iterrows():
        gid = str(r.get("goods_id", "")).strip()
        if gid and str(r.get("상태", "OK")) == "OK":
            cache[gid] = r.to_dict()
    return cache


def fetch_book_detail(goods_id: str) -> Tuple[str, str, int]:
    """YES24 상품 상세 페이지에서 (도서명, 분야, 판매지수) 수집"""
    url = f"https://www.yes24.com/product/goods/{goods_id}"
    resp = requests.get(url, headers=HEADERS, timeout=15)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "html.parser")

    # 도서명
    title_el = soup.select_one("h2.gd_name")
    title = title_el.get_text(strip=True) if title_el else ""

    # 분야 (카테고리 경로에서 상위 2단계 추출)
    cat_els = soup.select("#infoset_goodsCate div.infoSetCont_wrap dl dd ul li a")
    category = ""
    if cat_els:
        cats = [el.get_text(strip=True) for el in cat_els[:3] if el.get_text(strip=True)]
        category = " > ".join(cats)

    # 판매지수
    sales_index = 0
    sell_el = soup.select_one("span.gd_sellNum")
    if sell_el:
        text = sell_el.get_text(" ", strip=True)
        m = re.search(r"판매지수\s*([\d,]+)", text)
        if m:
            sales_index = int(m.group(1).replace(",", ""))

    return title, category, sales_index


def collect_team_sales(books: List[Dict[str, str]], prev_cache: Dict[str, Dict], today_str: str) -> pd.DataFrame:
    """우리 팀 도서 목록의 판매지수를 수집 (지연 + 2회 재시도 + 직전값 유지)"""
    rows = []
    for idx, book in enumerate(books, start=1):
        gid = book["goods_id"]
        title = book["title_hint"]
        category = ""
        sales_index = 0
        status = "OK"

        for attempt in range(1, MAX_RETRIES + 2):
            try:
                fetched_title, fetched_cat, fetched_sales = fetch_book_detail(gid)
                if fetched_title:
                    title = fetched_title
                if fetched_cat:
                    category = fetched_cat
                if fetched_sales > 0:
                    sales_index = fetched_sales
                    status = "OK"
                    break
                else:
                    print(f"[WARN] ({idx}/{len(books)}) {gid} 판매지수 0 감지 (시도 {attempt}/{MAX_RETRIES + 1})")
                    status = "ZERO_RETRY"
            except Exception as e:
                print(f"[ERROR] ({idx}/{len(books)}) {gid} 수집 오류 (시도 {attempt}/{MAX_RETRIES + 1}): {e}")
                status = "ERROR"

            if attempt <= MAX_RETRIES:
                time.sleep(REQUEST_DELAY_SEC * attempt)

        # 끝까지 0이거나 실패한 경우 직전 날짜 값으로 방어
        if sales_index == 0 and gid in prev_cache:
            prev_val = prev_cache[gid].get("판매지수", 0)
            try:
                prev_val_int = int(prev_val)
            except (ValueError, TypeError):
                prev_val_int = 0
            if prev_val_int > 0:
                sales_index = prev_val_int
                if not category:
                    category = str(prev_cache[gid].get("분야", ""))
                status = "FALLBACK_PREV"
                print(f"[INFO] {gid} 판매지수 누락 방지 → 직전값({sales_index}) 유지")

        rows.append(
            {
                "수집일자": today_str,
                "goods_id": gid,
                "도서명": title,
                "분야": category,
                "판매지수": sales_index,
                "상태": status,
                "링크": book["url"],
            }
        )
        time.sleep(REQUEST_DELAY_SEC)

    return pd.DataFrame(rows)


def upload_csv_to_drive(service, local_path: str, folder_id: str, remote_name: str):
    """생성된 CSV 파일을 Google Drive 'data' 폴더에 업로드 (동일 파일명 존재 시 업데이트)"""
    query = (
        f"'{folder_id}' in parents and name = '{remote_name}' and trashed = false"
    )
    res = (
        service.files()
        .list(
            q=query,
            fields="files(id)",
            supportsAllDrives=True,
            includeItemsFromAllDrives=True,
        )
        .execute()
    )
    files = res.get("files", [])
    media = MediaFileUpload(local_path, mimetype="text/csv", resumable=True)

    if files:
        service.files().update(
            fileId=files[0]["id"], media_body=media, supportsAllDrives=True
        ).execute()
        print(f"[INFO] 기존 파일 업데이트 완료: {remote_name}")
    else:
        meta = {"name": remote_name, "parents": [folder_id]}
        service.files().create(
            body=meta, media_body=media, fields="id", supportsAllDrives=True
        ).execute()
        print(f"[INFO] 신규 파일 업로드 완료: {remote_name}")


def main():
    today_str = date_tag()
    print(f"=== YES24 자동 수집 시작 ({today_str}) ===")

    service = get_drive_service()
    data_folder_id = find_or_create_data_folder(service, PARENT_FOLDER_ID, DATA_FOLDER_NAME)
    print(f"[INFO] data 폴더 ID: {data_folder_id}")

    books = load_team_books_from_drive(service, BOOKLIST_FILE_ID)
    print(f"[INFO] 추적 대상 도서 수(추적여부='O'): {len(books)}권")

    if not books:
        raise RuntimeError("추적 대상 도서가 없습니다. 기존 리포트를 유지합니다.")
    prev_cache = load_latest_team_sales(service, data_folder_id, today_str)
    team_df = collect_team_sales(books, prev_cache, today_str)

    out_name = f"yes24_team_sales_{today_str}.csv"
    team_df.to_csv(out_name, index=False, encoding="utf-8-sig")
    print(f"=== 수집 완료: {out_name} ===")


if __name__ == "__main__":
    main()

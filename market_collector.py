"""Restore the original YES24 TOP100 collector; publish only a complete snapshot."""
import re
import time
from pathlib import Path
from urllib.parse import urljoin, urlparse

import pandas as pd
import requests
from bs4 import BeautifulSoup
from report_data import CATEGORIES, date_tag, valid_market

HEADERS = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36', 'Accept-Language': 'ko-KR,ko;q=0.9,en-US;q=0.7'}
BASE = 'https://www.yes24.com'

def text(item, selector):
    el = item.select_one(selector)
    return el.get_text(' ', strip=True) if el else ''

def number(value):
    digits = re.sub(r'[^0-9]', '', value)
    return int(digits) if digits else None

def parse_page(html, category, tag):
    today = f'{tag[:4]}-{tag[4:6]}-{tag[6:8]}'
    rows = []
    for item in BeautifulSoup(html, 'html.parser').select('ul#yesBestList > li'):
        rank = number(text(item, '.ico.rank'))
        anchor = item.select_one('a.gd_name')
        if not rank or rank > 100 or not anchor:
            continue
        link = urljoin(BASE, anchor.get('href', ''))
        if urlparse(link).hostname != 'www.yes24.com' or not re.search(r'/goods/\d+', link, re.I):
            continue
        title = anchor.get_text(' ', strip=True)
        if not title:
            continue
        author = text(item, '.authPub.info_auth').split('정보 더 보기')[0].strip()
        author = re.sub(r'\s+저$', '', author)
        rows.append({'수집일': today, '분야': category, '순위': rank, '도서명': title,
                     '저자': author, '출판사': text(item, '.authPub.info_pub a'),
                     '출간일': text(item, '.authPub.info_date'), '판매가': text(item, '.info_price .yes_b'),
                     '판매지수': number(text(item, '.saleNum')), '상품링크': link})
    return rows

def collect_page(session, category, catnum, page, tag):
    expected = set(range((page-1)*24+1, min(page*24,100)+1))
    url = f'{BASE}/Product/Category/BestSeller?categoryNumber={catnum}&pageNumber={page}&pageSize=24'
    for attempt in range(3):
        try:
            res = session.get(url, headers=HEADERS, timeout=20)
            res.raise_for_status()
            rows = parse_page(res.text, category, tag)
            if len(rows) == len(expected) and {r['순위'] for r in rows} == expected:
                return rows
            raise ValueError(f'expected {len(expected)} ranks, received {len(rows)}')
        except (requests.RequestException, ValueError) as exc:
            print(f'[WARN] {category} page {page}, attempt {attempt+1}: {exc}')
            if attempt == 2:
                raise RuntimeError(f'{category} page {page} incomplete; retaining previous report') from exc
            # Respect Retry-After; otherwise back off, not rapid repeated requests.
            response = getattr(exc, 'response', None)
            retry = response.headers.get('Retry-After', '') if response is not None else ''
            if retry.isdigit() and int(retry) > 120:
                raise RuntimeError('Server requests longer wait; aborting this run') from exc
            time.sleep(max(5 * (2**attempt), int(retry) if retry.isdigit() else 0))

def collect_market(tag):
    rows = []
    with requests.Session() as session:
        for category, catnum in CATEGORIES.items():
            for page in range(1,6):
                rows.extend(collect_page(session, category, catnum, page, tag))
                time.sleep(1.5)
    if not valid_market(rows, tag):
        raise RuntimeError('TOP100 validation failed: no incomplete snapshot will be written')
    return rows

def main():
    tag = date_tag()
    rows = collect_market(tag)
    path = Path(f'yes24_top100_{tag}.csv')
    tmp = path.with_suffix('.tmp')
    pd.DataFrame(rows).to_csv(tmp, index=False, encoding='utf-8-sig')
    tmp.replace(path)
    print(f'[OK] {path}: 100 IT + 100 economy books')

if __name__ == '__main__':
    main()

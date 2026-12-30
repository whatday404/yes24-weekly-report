"""Shared report dates and validation. Korean local time defines a snapshot."""
import os
from datetime import datetime
from zoneinfo import ZoneInfo
from urllib.parse import urlparse

KST = ZoneInfo('Asia/Seoul')
CATEGORIES = {'IT·모바일': '001001003', '경제·경영': '001001025'}

def now_kst():
    return datetime.now(KST)

def date_tag():
    return os.environ.get('REPORT_DATE') or now_kst().strftime('%Y%m%d')

def valid_market(rows, tag=None):
    """Reject missing ranks, duplicate products, malformed links or dates."""
    if len(rows) != 200:
        return False
    expected_date = f'{tag[:4]}-{tag[4:6]}-{tag[6:8]}' if tag else None
    for cat in CATEGORIES:
        subset = [r for r in rows if r.get('분야') == cat]
        try:
            ranks = [int(r['순위']) for r in subset]
            if any(float(r['순위']) != rank for r, rank in zip(subset, ranks)):
                return False
        except (KeyError, TypeError, ValueError):
            return False
        links = [str(r.get('상품링크', '')) for r in subset]
        if len(subset) != 100 or set(ranks) != set(range(1, 101)) or len(set(links)) != 100:
            return False
        if any(not str(r.get('도서명', '')).strip() or (expected_date and r.get('수집일') != expected_date) for r in subset):
            return False
        if any(urlparse(link).scheme != 'https' or urlparse(link).hostname not in ('www.yes24.com','yes24.com') for link in links):
            return False
    return True

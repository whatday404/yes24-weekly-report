import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import pandas as pd
import requests
from report_data import valid_market, CATEGORIES, date_tag
import market_collector
import news_collector
import build_report
import upload_to_gdrive


def rows(tag):
    day = f'{tag[:4]}-{tag[4:6]}-{tag[6:8]}'
    return [{'수집일': day, '분야': cat, '순위': r, '도서명': f'AI 책 {r}', '출판사':'테스트', '출간일':'2026년 12월', '상품링크': f'https://www.yes24.com/product/goods/{1000000 + j*1000+r}'} for j,cat in enumerate(CATEGORIES) for r in range(1,101)]

class ReportTests(unittest.TestCase):
    def test_complete_only(self):
        data = rows('20261228')
        self.assertTrue(valid_market(data, '20261228'))
        self.assertFalse(valid_market(data[:-1], '20261228'))
        self.assertFalse(valid_market(data[:-1]+[data[-2]], '20261228'))
        self.assertFalse(valid_market(data, '20261229'))

    def test_korean_date(self):
        t = datetime(2026,12,27,23,30,tzinfo=timezone.utc).astimezone(ZoneInfo('Asia/Seoul'))
        with patch.dict(os.environ, {}, clear=True), patch('report_data.now_kst', return_value=t):
            self.assertEqual(date_tag(),'20261228')

    def test_page_retries_and_rejects_missing(self):
        session = Mock()
        session.get.return_value.text = '<html></html>'
        with patch('market_collector.time.sleep'):
            with self.assertRaises(RuntimeError):
                market_collector.collect_page(session,'IT·모바일','001001003',1,'20261230')
        self.assertEqual(session.get.call_count,3)

    def test_news_dedup(self):
        t = datetime.now(timezone.utc)
        hit = dict(title='같은 AI 뉴스',link='https://example.org/one',source='매체A',pub_dt=t,pub_date='2026-12-30',matched_keyword='AI')
        with patch('news_collector.fetch_google_news_rss', side_effect=[[dict(hit)], [dict(hit,matched_keyword='자동화'), dict(hit,source='매체B',link='https://example.org/two',matched_keyword='자동화')]]), patch('news_collector.time.sleep'):
            out = news_collector.collect_category_news('분야',['AI','자동화'])
        self.assertEqual(len(out),1)
        self.assertEqual(out[0]['보도매체수'],2)

    def test_news_rate_limit_fails(self):
        resp=Mock(status_code=429,headers={'Retry-After':'1'})
        resp.raise_for_status.side_effect=requests.HTTPError('429',response=resp)
        with patch('news_collector.requests.get',return_value=resp) as req, patch('news_collector.time.sleep'):
            with self.assertRaises(RuntimeError):
                news_collector.fetch_google_news_rss('AI')
        self.assertEqual(req.call_count,3)

    def test_upload_only_current_files(self):
        original = Path.cwd()
        with tempfile.TemporaryDirectory() as tmp:
            try:
                os.chdir(tmp)
                for name in ('yes24_top100_20261228.csv', 'yes24_team_sales_20261228.csv', 'yes24_top100_20261230.csv', 'yes24_team_sales_20261230.csv'):
                    Path(name).write_text('fixture')
                with patch.dict(os.environ, {'REPORT_DATE':'20261230','GDRIVE_SERVICE_ACCOUNT_JSON':'{}','GDRIVE_FOLDER_ID':'root'}), patch('upload_to_gdrive.service_account.Credentials.from_service_account_info'), patch('upload_to_gdrive.build'), patch('upload_to_gdrive.find_or_create_data_folder', return_value='data'), patch('upload_to_gdrive.upload_csv_to_drive') as upload:
                    upload_to_gdrive.main()
                self.assertEqual([c.args[1] for c in upload.call_args_list], ['yes24_top100_20261230.csv','yes24_team_sales_20261230.csv','yes24_team_sales_20261230.csv'])
                self.assertEqual([c.args[2] for c in upload.call_args_list], ['root','root','data'])
            finally:
                os.chdir(original)

    def test_partial_data_and_fallback(self):
        original = Path.cwd()
        with tempfile.TemporaryDirectory() as tmp:
            try:
                os.chdir(tmp)
                Path('data').mkdir()
                pd.DataFrame(rows('20261228')).to_csv('yes24_top100_20261228.csv',index=False)
                pd.DataFrame(rows('20261229')[:-1]).to_csv('yes24_top100_20261229.csv',index=False)
                pd.DataFrame([{'goods_id':'123','도서명':'책','분야':'IT·모바일','판매지수':50,'상품링크':'https://www.yes24.com/product/goods/123'}]).to_csv('yes24_team_sales_20261228.csv',index=False)
                pd.DataFrame([{'goods_id':'123','도서명':'책','분야':'IT·모바일','판매지수':50,'상태':'FALLBACK_PREV','링크':'https://www.yes24.com/product/goods/123'}]).to_csv('yes24_team_sales_20261230.csv',index=False)
                pd.DataFrame([{'카테고리':'테스트','제목':'테스트'}]).to_csv('data/weekly_news_20261230.csv',index=False)
                build_report.build_html()
                result = Path('index.html').read_text()
                data = json.loads(re.search(r'const DATA = (.*);',result).group(1))
                self.assertEqual(data['latestDate'],'20261228')
                self.assertEqual(data['latestTeamDate'],'20261230')
                self.assertEqual(data['latestNewsDate'],'20261230')
                self.assertEqual(data['incompleteDates'],['20261229'])
                self.assertIsNone(data['teamBooks'][0]['latest'])
                self.assertIsNone(data['teamBooks'][0]['diff'])
                with patch.dict(os.environ,{'REPORT_DATE':'20261230'}):
                    with self.assertRaises(RuntimeError):
                        build_report.build_html(require_today=True)
                self.assertEqual(Path('index.html').read_text(),result)
            finally:
                os.chdir(original)

if __name__ == '__main__':
    unittest.main()

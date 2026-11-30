import json
from copy import deepcopy
from decimal import Decimal as D
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from polyarb.core import utc_now_secs
from polyarb.engine import analyze, analyze_capture, scan_live
from polyarb.paper import PaperPortfolio
from polyarb.report import write_reports
from scanner import demo_capture, main, parse_args

class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.capture=demo_capture()
    def analyze(self,cap=None):
        return analyze_capture(cap or self.capture,shares=D('10'),fee_rate=D('.07'),
                               buffer_rate=D('.01'),max_age=D('60'),max_skew=D('10'))
    def test_demo_catches_edge_and_rejections(self):
        r=self.analyze()
        self.assertEqual(r.discovered,4)
        self.assertEqual(len(r.opportunities),1)
        self.assertGreater(r.quotes[0].theoretical_edge,D('.10'))
        self.assertEqual(r.reasons['insufficient_depth'],1)
        self.assertEqual(r.reasons['ineligible_market'],1)
        self.assertEqual(r.reasons['nonpositive_edge'],1)
    def test_stale_books_do_not_generate_candidates(self):
        cap=deepcopy(self.capture)
        for book in cap['books']:
            if book['asset_id'] in ('Y1','N1'):
                book['timestamp']=str(D(cap['captured_at'])-D('120'))
        self.assertFalse(self.analyze(cap).opportunities)
    def test_missing_leg_book_skips_candidate(self):
        cap=deepcopy(self.capture)
        cap['books']=[b for b in cap['books'] if b['asset_id']!='N1']
        self.assertEqual(self.analyze(cap).reasons['missing_book'],1)
    def test_duplicate_market_skipped(self):
        cap=deepcopy(self.capture); cap['markets'].append(cap['markets'][0])
        self.assertEqual(self.analyze(cap).reasons['duplicate_pair'],1)
    def test_fee_sensitivity_removes_opportunity(self):
        a=analyze_capture(self.capture,shares=D('10'),fee_rate=D('.07'),buffer_rate=D('.01'),max_age=D('60'),max_skew=D('10'))
        b=analyze_capture(self.capture,shares=D('10'),fee_rate=D('.20'),buffer_rate=D('.01'),max_age=D('60'),max_skew=D('10'))
        self.assertGreater(a.quotes[0].theoretical_edge,b.quotes[0].theoretical_edge)
    def test_paper_rejects_repeat_and_limits(self):
        q=self.analyze().quotes[0]
        p=PaperPortfolio(D('100'))
        self.assertEqual(p.consider(q,min_profit=D('0.02'),fraction_per_market=D('.05')),'market_budget_limit')
        self.assertEqual(p.consider(q,min_profit=D('0.02'),fraction_per_market=D('.5')),'paper_entry_added')
        self.assertEqual(p.consider(q,min_profit=D('0.02'),fraction_per_market=D('.5')),'already_simulated')
        self.assertEqual(len(p.positions),1)
        self.assertEqual(D(p.as_dict()['realized_pnl']),D('0'))
    def test_paper_ledger_persists(self):
        q=self.analyze().quotes[0]
        with TemporaryDirectory() as tmp:
            fp=Path(tmp)/'paper.json'
            p=PaperPortfolio(D('500'))
            p.consider(q,min_profit=D('.01'),fraction_per_market=D('.1'))
            p.save(fp)
            reload=PaperPortfolio.load(fp,initial_cash=D('500'))
            self.assertEqual(reload.free_cash,p.free_cash)
            self.assertEqual(len(reload.positions),1)
            with self.assertRaises(ValueError):
                PaperPortfolio.load(fp,initial_cash=D('300'))
    def test_reports_html_escapes_external_text(self):
        from dataclasses import replace
        r=self.analyze()
        r.quotes[0] = replace(r.quotes[0], question='<img src=x onerror=alert(1)>')
        with TemporaryDirectory() as td:
            p=Path(td)
            html=write_reports(r,p,paper=PaperPortfolio(D('500')))
            self.assertTrue(html.exists())
            self.assertIn('market_id', (p/'opportunities.csv').read_text())
            self.assertEqual(json.loads((p/'report.json').read_text())['theoretical_candidates'],1)
            self.assertIn('(not realized)',html.read_text())
            self.assertIn('&lt;img',html.read_text())
            self.assertNotIn('<img src=x onerror=',html.read_text())
    def test_market_question_formula_is_safe_in_csv(self):
        from polyarb.report import safe_csv_cell
        self.assertEqual(safe_csv_cell('=1+1'), "'=1+1")
        self.assertEqual(safe_csv_cell('Hello'), 'Hello')

    def test_live_client_batches_pairs(self):
        from polyarb.core import get_pair
        from polyarb.api import DataAPIError
        m=self.capture['markets']
        books={b['asset_id']:b for b in self.capture['books']}
        fake=Mock()
        fake.markets.return_value=m
        fake.books.side_effect=lambda ids: {i:books[i] for i in ids if i in books}
        result, cap=scan_live(fake,count=4,shares=D('10'),fee_rate=D('.07'),
                              buffer_rate=D('.01'),max_age=D('60'),max_skew=D('10'))
        self.assertEqual(fake.books.call_count,1)
        self.assertEqual(len(result.opportunities),1)
        self.assertEqual(cap['source'],'live_public_api')
    def test_live_partial_error_cannot_create_candidate(self):
        from polyarb.api import DataAPIError
        fake=Mock()
        fake.markets.return_value=self.capture['markets']
        fake.books.side_effect=DataAPIError('simulated api unavailable')
        result,_=scan_live(fake,count=4,shares=D('10'),fee_rate=D('.07'),
                           buffer_rate=D('.01'),max_age=D('60'),max_skew=D('10'))
        self.assertEqual(len(result.opportunities),0)
        self.assertEqual(len(result.errors),1)
    def test_cli_rejects_negative_cash(self):
        with self.assertRaises(SystemExit):parse_args(['--paper-cash','-1'])
    def test_cli_rejects_nan(self):
        with self.assertRaises(SystemExit):parse_args(['--shares','nan'])
    def test_cli_rejects_invalid_replay(self):
        with self.assertRaises(SystemExit):parse_args(['--mode','replay'])
    def test_demo_full_cli_creates_files_and_paper(self):
        with TemporaryDirectory() as td:
            rc=main(['--mode','demo','--paper','--out-dir',td,'--save-snapshot'])
            self.assertEqual(rc,0)
            for name in ['opportunities.csv','dashboard.html','paper_portfolio.json','report.json','snapshot.json']:
                self.assertTrue((Path(td)/name).exists(),name)
            portfolio=json.loads((Path(td)/'paper_portfolio.json').read_text())
            self.assertEqual(len(portfolio['positions']),1)
            # Repeating a scan should not double-count the same hypothetical hedge.
            rc=main(['--mode','demo','--paper','--out-dir',td])
            self.assertEqual(rc,0)
            self.assertEqual(len(json.loads((Path(td)/'paper_portfolio.json').read_text())['positions']),1)
            # Snapshot can be analyzed reproducibly even when its date has passed.
            replay=main(['--mode','replay','--input',str(Path(td)/'snapshot.json'),
                         '--out-dir',str(Path(td)/'replayed')])
            self.assertEqual(replay,0)

if __name__=='__main__':unittest.main()

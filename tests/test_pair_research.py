"""Offline checks for independent watchlist studies."""
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import archive
import lab
import research
import team


class PairResearch(unittest.TestCase):
    def test_symbol_specific_sources(self):
        url=archive.url_for('ETHUSDT','2025-01')
        self.assertEqual(url,'https://data.binance.vision/data/spot/monthly/klines/ETHUSDT/1m/ETHUSDT-1m-2025-01.zip')
        with self.assertRaises(ValueError):
            archive.url_for('UNKNOWN','2025-01')
        with self.assertRaises(ValueError):
            archive.url_for('ETHUSDT','2025-13')

    def test_wrong_digest_never_becomes_evidence(self):
        with tempfile.TemporaryDirectory() as folder,patch.object(archive,'ROOT',Path(folder)), \
                patch.object(archive,'fetch',side_effect=[b'bad  ETHUSDT-1m-2025-01.zip',b'bad']):
            with self.assertRaises(ValueError):
                archive.download('2025-01','ETHUSDT')
            self.assertFalse(list(Path(folder).glob('*.zip')))

    def test_pair_specific_sizing_and_losses(self):
        # Synthetic branch inputs only. A stop within one DOGE quantity step
        # of the risk budget must never result in a fractional coin.
        import csv,io
        bars=[(0,1,1,1,1,'calm','breakout',False),
              (60,1,1,0.9,1,'calm','wait',False)]
        output=io.StringIO()
        filters=research.assumptions('DOGEUSDT')
        self.assertEqual(float(filters['step']),1)
        self.assertEqual(filters['min_value'],5)
        result=lab.simulate(bars,2,record=csv.writer(output),spec=filters)
        self.assertEqual(result['losses'],1)
        self.assertLess(result['net'],0)
        self.assertEqual(float(next(csv.reader(io.StringIO(output.getvalue())))[3]),8)

    def test_no_cross_pair_archive_substitution(self):
        with tempfile.TemporaryDirectory() as folder,patch.object(archive,'ROOT',Path(folder)):
            with self.assertRaises(FileNotFoundError) as missing:
                lab.market(2025,[],[],1,symbol='SOLUSDT')
            self.assertIn('SOLUSDT',str(missing.exception))

    def test_report_has_own_symbol_and_complete_months(self):
        import json
        btc=json.loads(research.OUT.read_text())
        self.assertFalse(research.matches(btc,'ETHUSDT'))
        self.assertTrue(research.matches(btc,'BTCUSDT'))
        btc['sources'].pop()
        self.assertFalse(research.matches(btc,'BTCUSDT'))

    def test_dashboard_missing_pair_never_inherits_btc(self):
        import dashboard,json
        btc=json.loads(research.OUT.read_text())
        with patch('dashboard.report',return_value=btc):
            studies=dashboard.studies()
        self.assertEqual(list(studies),['BTCUSDT'])
        self.assertEqual(len(studies['BTCUSDT']['results']),len(btc['results']))
        self.assertNotIn('sources',studies['BTCUSDT'])

    def test_dashboard_comparison_rejects_incomplete_scores(self):
        import dashboard,json
        btc=json.loads(research.OUT.read_text())
        btc['results'][0]['net']=None
        with patch('dashboard.report',return_value=btc):
            self.assertFalse(dashboard.studies())

    def test_overlong_minutes_are_gaps(self):
        # The Binance archive contains a candle ending 61.539 seconds after open.
        sources,gaps=[],[]
        lab.market(2021,sources,gaps,4,symbol='SOLUSDT')
        self.assertIn(['2021-04-25T04:00:00+00:00','2021-04-25T08:45:00+00:00',285],gaps)

    def test_stale_revision_is_unavailable(self):
        import dashboard,json
        study=json.loads(research.OUT.read_text())
        study['version']='old'
        with patch('dashboard.report',return_value=study):
            self.assertFalse(dashboard.studies())

    def test_all_studies_reconcile_with_their_own_sources(self):
        import dashboard,json
        studies=dashboard.studies()
        self.assertEqual(set(studies),set(team.PAIRS))
        first_test={'SOLUSDT':2022,'DOGEUSDT':2021}
        for symbol,study in studies.items():
            with self.subTest(symbol=symbol):
                report=json.loads(research.output(symbol).read_text())
                self.assertEqual(report['filters'],research.assumptions(symbol))
                self.assertEqual(report['results'][0]['year'],first_test.get(symbol,2020))
                self.assertEqual({r['interval'] for r in study['results']},{1,15,60})
                for source in report['sources']:
                    path=archive.ROOT/Path(source['url']).name
                    self.assertTrue(path.name.startswith(symbol+'-1m-'))
                    self.assertEqual(archive.verify(path),source)
                for row in report['results']:
                    self.assertEqual(row['train'],row['year']-1)
                    self.assertEqual(row['stop'],lab.select(row['training']))
                    self.assertFalse(row['passed'])
                    self.assertTrue(0<=row['losses']<=row['trades'])

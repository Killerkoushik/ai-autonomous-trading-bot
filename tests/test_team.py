import csv
import datetime as dt
import gzip
import io
import json
from pathlib import Path
import tempfile
import tomllib
import unittest
from unittest.mock import patch
import zipfile

import archive
import broker
import coordinator
import journal
import lab
import team

BASE = dict(age=3, skew=0, regime='calm', equity=20, day_open=20, peak=20)


class Safety(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        path = archive.ROOT/'BTCUSDT-1m-2020-03.zip'
        archive.verify(path)
        with zipfile.ZipFile(path) as z:
            with z.open(path.stem+'.csv') as data:
                end = int(dt.datetime(2020,3,12,10,48,tzinfo=dt.UTC).timestamp())
                cls.rows = [r for r in csv.reader(io.TextIOWrapper(data))
                            if end-62*60 <= int(r[0])//1000 < end]
                cls.end = end

    def setUp(self):
        self.db = journal.connect(':memory:')
        self.addCleanup(self.db.close)

    def test_flash_crash(self):
        observed = coordinator.classify(self.rows,self.end+1,self.end+1)
        self.assertEqual((observed['regime'],observed['signal']), ('free fall','wait'))
        self.assertIn('Unsafe or unknown regime',team.shield(**{**BASE,'regime':observed['regime']}))

    def test_duplicate_order_event(self):
        with tempfile.TemporaryDirectory() as folder:
            file = Path(folder)/'store'
            db = journal.connect(file)
            self.assertTrue(journal.incident(db,'test-ref','unexpected'))
            db.close()
            db = journal.connect(file)
            self.assertFalse(journal.incident(db,'test-ref','unexpected'))
            self.assertEqual(db.execute('SELECT COUNT(*) FROM incidents').fetchone()[0],1)
            self.assertTrue(journal.unresolved(db))
            db.close()

    def test_missed_stop(self):
        journal.incident(self.db,'test-ref','missed stop')
        result = broker.pilot(**BASE, missed=True, unsettled=journal.unresolved(self.db))
        self.assertIn('Stop missed',result['reasons'])
        self.assertIn('Unresolved order',result['reasons'])
        self.assertEqual(result['action'],'blocked')

    def test_stale_feed(self):
        with self.assertRaisesRegex(ValueError,'Stale'):
            coordinator.classify(self.rows,self.end+91,self.end+91)
        self.assertIn('Stale or future price',team.shield(**{**BASE,'age':91}))

    def test_api_timeout(self):
        with patch('broker.get_json',side_effect=TimeoutError) as api:
            event = coordinator.observe(self.db)
            self.assertEqual(api.call_count,1)
        self.assertEqual((event['warning'],event['action']),('TimeoutError','blocked'))
        journal.incident(self.db,'test-ref','timeout')
        self.assertIn('Unresolved order',broker.pilot(**BASE,unsettled=journal.unresolved(self.db))['reasons'])

    def test_timezone_error(self):
        with self.assertRaisesRegex(ValueError,'Clock'):
            coordinator.classify(self.rows,self.end+19800,self.end)
        local = dt.datetime.fromtimestamp(self.end,coordinator.ZONE)
        self.assertEqual(local.strftime('%H:%M'),'16:18')
        self.assertEqual(local.timestamp(),self.end)

    def test_partial_fill_event(self):
        journal.incident(self.db,'test-ref','partial')
        with patch('broker.get_json') as api:
            result = broker.pilot(**BASE,approved=True,unsettled=journal.unresolved(self.db))
            api.assert_not_called()
        self.assertIn('Unresolved order',result['reasons'])
        self.assertIn('profit unknown',coordinator.describe(self.db))

    def test_limits_including_exact_boundary(self):
        for equity, why in [(19.4,'Day stopped'),(17,'Shutdown')]:
            self.assertIn(why,team.shield(**{**BASE,'equity':equity}))

    def test_risk_size_and_stop(self):
        price = float(self.rows[-1][4])
        stop = price*0.98
        size = team.quantity(20,price,stop)
        self.assertGreater(size,0)
        self.assertLessEqual(size*(price*team.BUY-stop*team.SELL),0.2)
        for qty, limit in [(2*size,stop),(size,price),(size,None)]:
            self.assertIn('Size or stop invalid',team.shield(**BASE,price=price,size=qty,stop=limit))

    def test_no_bypass(self):
        for approval in (False,True):
            with patch.dict(team.S,kill_switch=False),patch('broker.get_json') as api:
                verdict = broker.pilot(**BASE,approved=approval)
                api.assert_not_called()
            self.assertIn(team.CASH_REASON,verdict['reasons'])
            self.assertEqual(verdict['action'],'blocked')
            self.assertEqual('No specific permission' in verdict['reasons'],not approval)
        for dd in [-1,0,1,float('nan')]:
            self.assertFalse(team.passes(1,dd))

    def test_unknown_delivery_not_repeated(self):
        def bad(_):
            raise TimeoutError
        self.assertIn('unknown',journal.once(self.db,'day','summary',bad))
        self.assertEqual(journal.once(self.db,'day','summary',self.fail),'already recorded')

    def test_regime_suppression(self):
        for regime in team.REGIMES[2:]:
            for row in self.rows:
                c = float(row[4])
                self.assertEqual(team.strategist(regime,c,c,c,c),'wait')

    def test_exam_and_trade_reconciliation(self):
        evidence = json.loads(coordinator.EVIDENCE.read_text())
        with gzip.open(team.HOME/'reports/estimated-trades.csv.gz','rt') as f:
            data = list(csv.DictReader(f))
        self.assertEqual(len(evidence['sources']),84)
        self.assertEqual([p['test'] for p in evidence['periods']],list(range(2020,2026)))
        for p in evidence['periods']:
            self.assertEqual(p['train']+1,p['test'])
            self.assertEqual(lab.select(p['training']),p['stop'])
            trades = [r for r in data if r['entry_utc'].startswith(str(p['test']))]
            self.assertEqual(len(trades),p['trades'])
            self.assertAlmostEqual(sum(float(r['net_usdt_estimate']) for r in trades),p['net']*lab.CASH/100)
            self.assertFalse(p['passed'])

    def test_cards(self):
        cards = list((team.HOME/'.codex/agents').glob('*.toml'))
        self.assertEqual(len(cards),6)
        for file in cards:
            card = tomllib.loads(file.read_text())
            self.assertEqual(card['name'],file.stem)
            self.assertEqual(card['model_reasoning_effort'],'high')
            self.assertEqual(card['model'],'gpt-6.3-astra')
            self.assertIn('.codex/agents/'+file.name,card['developer_instructions'])

    def test_connections_default_disconnected(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(broker,'PRIVATE',Path(folder)), patch('broker.get_json') as api:
            self.assertEqual(broker.account_status(),'Testnet disconnected')
            self.assertEqual(broker.telegram('local check'),'local only')
            api.assert_not_called()

    def test_closed_candle_only(self):
        # The minute ending at 10:48 is still forming one second before that time.
        before = coordinator.classify(self.rows,self.end-1,self.end-1)
        self.assertEqual(before['closed'],team.utc(self.end-60))
        self.assertEqual(before['close'],float(self.rows[-2][4]))
        self.assertEqual(before,coordinator.classify(self.rows[:-1],self.end-1,self.end-1))

    def test_missing_minute_rejected(self):
        with self.assertRaisesRegex(ValueError,'Incomplete'):
            coordinator.classify(self.rows[:10]+self.rows[11:],self.end,self.end)

    def test_night_job_failure_is_visible(self):
        import night
        fresh = journal.connect
        with patch('night.journal.connect',side_effect=lambda:fresh(':memory:')), \
             patch('night.write_report') as output, patch('night.run_role',side_effect=TimeoutError):
            self.assertEqual(night.review(),1)
            self.assertIn('No verified response',output.call_args.args[1])
            self.assertEqual(output.call_args.args[1].count('No verified response'),6)

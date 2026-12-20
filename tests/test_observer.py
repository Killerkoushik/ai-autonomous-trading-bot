from datetime import UTC, datetime
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import archive
import broker
import coordinator
import dashboard
import journal
import research
import team


class Enrollment(unittest.TestCase):
    def test_testnet_read_only_and_keyring_order(self):
        # Dummy strings never leave the process. No financial values or simulated fills.
        pair = ('X'*40,'Y'*40)
        account = dict(accountType='SPOT', canTrade=True, canWithdraw=False, balances=[])
        with patch('broker.get_json',return_value=account) as read, patch('broker.store_private') as store:
            self.assertFalse(broker.enroll(pair,False)['ok'])
            read.assert_not_called()
            result = broker.enroll(pair,True)
            self.assertTrue(result['ok'])
            request = read.call_args.args[0]
            self.assertEqual(request.get_method(),'GET')
            self.assertEqual(request.full_url.split('?')[0],'https://testnet.binance.vision/api/v3/account')
            self.assertIsNone(result['free'])
            self.assertFalse(any(val in json.dumps(result) for val in pair))
            store.assert_called_once_with('spot-testnet',pair)

    def test_unverified_never_saved(self):
        with patch('broker.get_json') as read, patch('broker.store_private') as store:
            for flag in [True,None,'false']:
                read.return_value = dict(accountType='SPOT',canTrade=True,canWithdraw=flag)
                self.assertFalse(broker.enroll(('X'*40,'Y'*40),True)['ok'])
            read.side_effect = TimeoutError('private failure text')
            self.assertNotIn('private failure text',str(broker.enroll(('X'*40,'Y'*40),True)))
            store.assert_not_called()

    def test_storage_failure(self):
        with patch('broker.probe',return_value={'ok':True}),patch('broker.store_private',side_effect=OSError):
            self.assertFalse(broker.enroll(('X'*40,'Y'*40),True)['ok'])


class Dashboard(unittest.TestCase):
    def setUp(self):
        self.db=journal.connect(':memory:')
        self.addCleanup(self.db.close)

    def test_empty_and_invalid_feed(self):
        self.assertFalse(dashboard.recent(self.db,datetime.now(UTC).timestamp())['fresh'])
        with patch('broker.get_json',side_effect=TimeoutError):
            coordinator.observe(self.db)
        current=dashboard.recent(self.db,datetime.now(UTC).timestamp())
        self.assertFalse(current['fresh'])
        self.assertEqual(current['warnings'],1)
        self.assertEqual(current['last']['action'],'blocked')

    def test_no_automatic_account_reads_or_duplicate_notification(self):
        with tempfile.TemporaryDirectory() as root,patch.object(broker,'PRIVATE',Path(root)), \
                patch('coordinator.write_report'),patch('broker.saved_account') as saved, \
                patch('broker.telegram') as tg,patch('coordinator.subprocess.run') as notify:
            day=datetime.now(coordinator.ZONE)
            coordinator.daily(self.db,day)
            coordinator.daily(self.db,day)
            saved.assert_not_called()
            tg.assert_not_called()
            self.assertEqual(notify.call_count,1)

    def test_clock_cutoff(self):
        self.assertEqual(research.horizon(datetime(2026,1,1,tzinfo=UTC)),(2025,12))
        self.assertEqual(research.horizon(datetime(2026,12,20,tzinfo=UTC)),(2026,11))

    def test_original_replay_and_new_sources(self):
        study=json.loads(research.OUT.read_text())
        original=dashboard.report('evidence.json')
        for p in original['periods']:
            replay=next(r for r in study['results'] if r['year']==p['test'] and r['interval']==1)
            for k in ('net','dd','trades','shutdown','stop'):
                self.assertEqual(replay[k],p[k])
        for meta in study['sources']:
            self.assertEqual(archive.verify(archive.ROOT/Path(meta['url']).name),meta)
        for r in study['results']:
            self.assertFalse(r['passed'])
            self.assertEqual(r['stop'],research.lab.select(r['training']))

    def test_partial_windows_do_not_generate_signals(self):
        import zipfile
        import csv
        import io
        path=archive.ROOT/'BTCUSDT-1m-2025-01.zip'
        with zipfile.ZipFile(path) as f, f.open(path.stem+'.csv') as raw:
            rows=csv.reader(io.TextIOWrapper(raw))
            bars=[(*team.candle(next(rows)),'calm','wait',False) for _ in range(1000)]
        with patch('research.strategist',return_value='breakout'):
            series=research.resignal(bars,15)
            self.assertTrue(all(row[6]=='wait' for row in series[:914]))
            self.assertEqual(series[914][6],'breakout')
            self.assertTrue(all((row[0]+60)%900==0 for row in series if row[6]!='wait'))
            bars[906]=(*bars[906][:-1],True)
            self.assertTrue(all(row[6]=='wait' for row in research.resignal(bars,15)))

"""Offline plumbing tests. No injected signals are used by the live session."""
from pathlib import Path
import tempfile
import unittest
from urllib.error import HTTPError
from unittest.mock import patch

import json
import scanner
import forward
import team

# Public Binance BTCUSDT depth snapshot. Exchange clock queried just afterward
# at 2026-12-20 10:11:37.774 UTC. Probe began at 10:11:36.134 UTC.
DEPTH={'lastUpdateId':105727514012,'bids':[['46446.03000000','19.01210000']],
       'asks':[['46446.04000000','0.19100000']]}
STAMP=1797761497.774


class ResearchChecks(unittest.TestCase):
    def setUp(self):
        self.start=int(STAMP)-60
        self.s=forward.begin(self.start)
        with patch('forward.time.time',side_effect=[STAMP-1,STAMP,STAMP]), \
                patch('forward.get_json',side_effect=[DEPTH,{'serverTime':1797761497774}]) as read:
            self.book=forward.sample(0)
            self.assertEqual([call.args[0] for call in read.call_args_list],[forward.DEPTH,forward.CLOCK])
        # Deliberate branch inputs, no claims about a market signal or execution.
        fixture=json.loads((Path(__file__).parent/'fixtures/spot-pairs-exchangeInfo.json').read_text())
        spec=scanner.limits(next(r for r in fixture['rows'] if r['symbol']=='BTCUSDT'))
        self.event=dict(symbol='BTCUSDT',selected='BTCUSDT',limits=spec,trigger=self.book['bid'],
                        closed=STAMP-10,seen=STAMP-1,signal='breakout',regime='calm')

    def test_strictly_forward_and_expiry(self):
        self.event['closed']=self.start
        forward.step(self.s,self.book,self.event,STAMP)
        self.assertEqual(self.s['checks'],0)
        self.assertEqual(self.s['marks'],0)
        self.assertEqual(forward.step(self.s,self.book,self.event,self.s['end']),[])
        self.assertEqual(self.s['end']-self.s['start'],3600)

    def test_stale_and_duplicate_books(self):
        with self.assertRaises(ValueError):
            forward.step(self.s,self.book,self.event,STAMP+10)
        forward.step(self.s,self.book,self.event,STAMP)
        with self.assertRaises(ValueError):
            forward.step(self.s,self.book,self.event,STAMP)
        self.assertEqual(self.s['checks'],1)

    def test_unsafe_or_no_signal(self):
        for regime,signal in [('free fall','breakout'),('nervous','rebound'),('calm','wait')]:
            s=forward.begin(self.start)
            forward.step(s,self.book,dict(self.event,regime=regime,signal=signal),STAMP)
            self.assertIsNone(s['entry'])
            self.assertEqual(s['net'],0)

    def test_late_signal_cannot_enter(self):
        exact_close=int(STAMP//60)*60
        notes=forward.step(self.s,self.book,dict(self.event,closed=exact_close),STAMP)
        self.assertEqual(notes[-1]['reason'],'Signal over 30 seconds old')
        self.assertIsNone(self.s['entry'])

    def test_costs_and_gap_latch(self):
        forward.step(self.s,self.book,self.event,STAMP)
        leg=self.s['entry']
        self.assertIsNotNone(leg)
        self.assertLessEqual(leg['qty']*(leg['ask']*team.BUY-leg['stop']*team.SELL),0.2)
        self.assertAlmostEqual(self.s['net'],leg['qty']*(self.book['bid']*team.SELL-leg['ask']*team.BUY))
        self.assertLess(self.s['net'],0)
        forward.fault(self.s,STAMP+1)
        self.assertTrue(self.s['halt'])
        self.assertFalse(forward.reliable(self.s))
        self.assertEqual(self.s['completed'],0)

    def run_poll(self, failures, *, delay=0, stop=False, seconds=5, observations=None, stream=None, recover=False):
        # One final poll of an open test scenario. Only time, the observer and
        # HTTP are simulated. Use the actual session loop, SQLite and report.
        forward.step(self.s,self.book,self.event,STAMP)
        self.s['end']=STAMP+5+seconds
        now=STAMP+5
        self.requests=[]
        feed=forward.PriceFeed()
        if stream:
            stream(feed,now)
        def advance(duration):
            nonlocal now
            now+=duration
            if recover and now==STAMP+10:
                self.publish(feed,now,offset=2)
            if stop:
                forward.STOP.touch()

        def read(url,**kwargs):
            self.requests.append((url,kwargs.get('timeout')))
            if url==forward.CLOCK:
                return {'serverTime':now*1000}
            self.assertEqual(url,forward.DEPTH)
            if failures:
                result=failures.pop(0)
                if isinstance(result,Exception):
                    raise result
                return result
            advance(delay)
            return dict(DEPTH,lastUpdateId=DEPTH['lastUpdateId']+1)

        with tempfile.TemporaryDirectory() as tmp, patch('forward.HOME',Path(tmp)), \
                patch('forward.DB',Path(tmp)/'test.sqlite'),patch('forward.STOP',Path(tmp)/'STOP'), \
                patch('forward.live_signal',return_value=self.event,side_effect=observations), \
                patch('forward.PriceFeed',return_value=feed),patch.object(feed,'start'), \
                patch('forward.get_json',side_effect=read), \
                patch('forward.time.time',side_effect=lambda:now),patch('forward.time.monotonic',side_effect=lambda:now), \
                patch('forward.time.sleep',side_effect=advance):
            (Path(tmp)/'reports').mkdir()
            db=forward.connect()
            forward.save(db,self.s,STAMP,self.book,[])
            db.close()
            forward.run(self.start)
            self.report=(Path(tmp)/'reports/forward.md').read_text()
            return forward.status()

    def publish(self,feed,now,offset=1):
        feed.set_clock(now,now,now)
        frame=dict(stream='btcusdt@depth5',data=dict(DEPTH,lastUpdateId=DEPTH['lastUpdateId']+offset))
        feed.ingest(json.dumps(frame),now)

    def test_stream_primary_avoids_rest_and_records_source(self):
        state=self.run_poll([],stream=self.publish)
        self.assertEqual(self.requests,[])
        self.assertEqual(state['book']['transport'],'WebSocket')
        self.assertIn('btcusdt@depth5',state['source'])
        self.assertEqual(state['seen'],2)
        self.assertEqual(state['marks'],1)
        self.assertIn('WebSocket',self.report)

    def test_repeated_stream_falls_back_to_rest(self):
        state=self.run_poll([],stream=lambda feed,now:self.publish(feed,now,0))
        self.assertEqual(state['book']['transport'],'REST')
        self.assertEqual(state['feed_counts']['REST'],1)
        self.assertEqual(state['entry'],self.s['entry'])
        self.assertIn('Repeated or older update',self.report)
        self.assertIn('REST backup',self.report)

    def test_missing_clock_and_dual_failure_do_not_reuse_last_price(self):
        def without_clock(feed,now):
            feed.ingest(json.dumps(dict(stream='btcusdt@depth5',data=dict(DEPTH,lastUpdateId=DEPTH['lastUpdateId']+1))),now)
        state=self.run_poll([TimeoutError('secret')]*3,stream=without_clock)
        self.assertEqual(state['status'],'stopped')
        self.assertFalse(forward.reliable(state))
        self.assertIn('No fresh clock check',self.report)
        self.assertIn('TimeoutError',self.report)
        self.assertIn('remaining_ms',self.report)
        self.assertNotIn('secret',self.report)

    def test_blocked_observer_cannot_be_bypassed_by_either_feed(self):
        state=self.run_poll([],stream=self.publish,observations=[ValueError('secret')])
        self.assertFalse(forward.reliable(state))
        self.assertIn('Observer',self.report)
        self.assertNotIn('secret',self.report)
        self.assertEqual(self.requests,[])

    def test_verified_stream_resumes_after_backup_without_duplicate_entry(self):
        state=self.run_poll([],seconds=10,recover=True)
        self.assertEqual(state['transport'],'WebSocket')
        self.assertEqual(state['feed_counts'],{'REST':1,'WebSocket':1})
        self.assertEqual((state['seen'],state['marks'],state['checks']),(3,1,1))
        self.assertEqual(len(self.requests),2)
        self.assertIn('Using REST backup',self.report)
        self.assertIn('Using WebSocket',self.report)

    def test_rate_limit_blocks_next_poll_when_flat(self):
        # No simulated position, so the study continues but may not keep calling REST.
        self.event['signal']='wait'
        state=self.run_poll([HTTPError(forward.DEPTH,429,'limit',{'Retry-After':'30'},None)],seconds=10)
        self.assertEqual(len(self.requests),1)
        self.assertEqual(state['seen'],1)
        self.assertIn('HTTP 429',self.report)

    def test_reconnect_inside_poll_keeps_one_scenario(self):
        state=self.run_poll([TimeoutError('do not log'),ConnectionResetError()])
        self.assertEqual(state['status'],'completed')
        self.assertEqual((state['seen'],state['checks'],state['marks']),(2,1,1))
        self.assertEqual(state['entry'],self.s['entry'])
        self.assertIsNone(state['warning'])
        self.assertTrue(forward.reliable(state))
        self.assertGreater(state['book']['received'],STAMP+5)
        self.assertIn('reconnected',self.report.lower())
        self.assertNotIn('do not log',self.report)
        self.assertTrue(all(0<timeout<=5 for _,timeout in self.requests))

    def test_persistent_disconnect_stops_with_unknown_result(self):
        state=self.run_poll([TimeoutError() for _ in range(10)])
        self.assertGreater(len(self.requests),1)
        self.assertLessEqual(len(self.requests),3)
        self.assertEqual(state['status'],'stopped')
        self.assertEqual(state['seen'],1)
        self.assertFalse(forward.reliable(state))
        self.assertIn('Unknown',self.report)

    def test_late_recovery_cannot_fill_a_gap(self):
        state=self.run_poll([TimeoutError()],delay=4.9)
        self.assertGreater(len(self.requests),1)
        self.assertFalse(forward.reliable(state))
        self.assertEqual(state['seen'],1)
        self.assertNotIn('reconnected',self.report.lower())

    def test_stop_during_retry_prevents_another_request(self):
        state=self.run_poll([TimeoutError()],stop=True)
        self.assertEqual(state['halt'],'Stopped by user')
        self.assertEqual(len(self.requests),1)
        self.assertFalse(forward.reliable(state))

    def test_no_retry_after_expiry(self):
        state=self.run_poll([TimeoutError()],seconds=0.1)
        self.assertEqual(len(self.requests),1)
        self.assertFalse(forward.reliable(state))

    def test_no_retry_after_rate_limit(self):
        state=self.run_poll([HTTPError(forward.DEPTH,429,'rate limit',{},None)])
        self.assertEqual(len(self.requests),1)
        self.assertFalse(forward.reliable(state))

    def test_unchanged_quote_needs_a_new_update(self):
        state=self.run_poll([DEPTH])
        self.assertEqual(state['seen'],2)
        self.assertGreater(state['seq'],DEPTH['lastUpdateId'])
        self.assertIn('UnchangedBook',self.report)

    def test_repeated_quotes_never_count_as_recovery(self):
        state=self.run_poll([DEPTH]*3)
        self.assertEqual(state['seen'],1)
        self.assertFalse(forward.reliable(state))
        self.assertNotIn('reconnected',self.report.lower())

    def test_retry_cannot_bypass_a_new_observer_block(self):
        state=self.run_poll([TimeoutError()],observations=[self.event,ValueError('Pending reconciliation')])
        self.assertEqual(len(self.requests),1)
        self.assertFalse(forward.reliable(state))
        self.assertNotIn('reconnected',self.report.lower())

    def test_completed_report_without_signals(self):
        with tempfile.TemporaryDirectory() as tmp,patch('forward.DB',Path(tmp)/'log.sqlite'),patch('forward.HOME',Path(tmp)):
            (Path(tmp)/'reports').mkdir()
            db=forward.connect()
            self.addCleanup(db.close)
            notes=forward.step(self.s,self.book,dict(self.event,signal='wait'),STAMP)
            forward.save(db,self.s,STAMP,self.book,notes)
            forward.finish(db,self.s,self.s['end'])
            self.assertIn('No exchange orders',(Path(tmp)/'reports/forward.md').read_text())
            state=forward.status()
            self.assertEqual(state['status'],'completed')
            self.assertEqual(state['marks'],0)
            self.assertEqual(len(state['points']),1)

    def test_emergency_stop_overrides_start(self):
        with tempfile.TemporaryDirectory() as tmp,patch('forward.STOP',Path(tmp)/'STOP'),patch('forward.subprocess.run') as run:
            forward.STOP.touch()
            self.assertIn('lock',forward.launch())
            run.assert_not_called()

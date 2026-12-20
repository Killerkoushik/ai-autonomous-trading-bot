"""Offline public-feed checks. Times and update numbers are test inputs."""
import asyncio
import json
import threading
import time
import unittest
from unittest.mock import patch

import forward
from test_forward import DEPTH, STAMP


class FeedChecks(unittest.TestCase):
    def setUp(self):
        self.feed=forward.PriceFeed()
        self.frame=json.dumps({'stream':'btcusdt@depth5','data':DEPTH})
        self.seq=DEPTH['lastUpdateId']

    def quote(self,at=STAMP,seen=STAMP-1,previous=0,symbol='BTCUSDT'):
        return self.feed.quote(symbol,previous,seen,at)

    def test_only_verified_fresh_books_from_selected_stream(self):
        self.feed.ingest(self.frame,STAMP)
        self.assertIsNone(self.quote()[0])  # No clock yet
        self.feed.set_clock(STAMP,STAMP,STAMP)
        book,reason=self.quote()
        self.assertIsNone(reason)
        self.assertEqual(book['seq'],self.seq)
        self.assertEqual(book['transport'],'WebSocket')
        self.assertIn('btcusdt@depth5',book['source'])
        for kwargs in [dict(at=STAMP+4),dict(at=STAMP-1),dict(seen=STAMP+1),
                       dict(previous=self.seq),dict(symbol='ETHUSDT')]:
            with self.subTest(kwargs=kwargs):
                self.assertIsNone(self.quote(**kwargs)[0])

    def test_stale_clock_and_malformed_or_regressing_updates_are_rejected(self):
        self.feed.set_clock(STAMP,STAMP,STAMP)
        self.feed.ingest(self.frame,STAMP+6)
        self.assertIsNone(self.quote(at=STAMP+6)[0])
        self.feed.set_clock(STAMP+6,STAMP+6,STAMP+6)
        for frame in [dict(DEPTH,lastUpdateId=self.seq-1),dict(DEPTH,asks=[]),
                      dict(DEPTH,bids=DEPTH['asks']),dict(DEPTH,lastUpdateId=True),
                      dict(DEPTH,bids=['12']),dict(DEPTH,bids=[[True,True]])]:
            with self.assertRaises(ValueError):
                self.feed.ingest(json.dumps(dict(stream='btcusdt@depth5',data=frame)),STAMP+6)
        with self.assertRaises(ValueError):
            self.feed.ingest(json.dumps(dict(stream='unknown@depth5',data=DEPTH)),STAMP+6)
        with self.assertRaises(ValueError):
            self.feed.set_clock(STAMP,STAMP,STAMP+10)
        self.assertIsNone(self.quote(at=STAMP+6)[0])

    def test_disconnect_clears_quotes_then_reconnects(self):
        feed=self.feed
        frame=self.frame
        calls=[]
        class Connection:
            async def __aenter__(self):
                calls.append(1)
                if len(calls)==2:
                    self_test.assertIsNone(feed.quote('BTCUSDT',0,0,time.time())[0])
                return self
            async def __aexit__(self,*exc):
                return False
            async def recv(self):
                if len(calls)==1 and hasattr(self,'sent'):
                    raise ConnectionResetError('sensitive detail')
                self.sent=True
                if len(calls)==2:
                    feed.stop.set()
                return frame
        self_test=self
        now=time.time()
        feed.set_clock(now,now,now)
        with patch('feeds.connect',side_effect=lambda *a,**k:Connection()):
            asyncio.run(asyncio.wait_for(feed.listen(),3))
        log=json.dumps(feed.drain())
        self.assertIn('ConnectionResetError',log)
        self.assertNotIn('sensitive detail',log)
        self.assertIn('restored',log.lower())
        self.assertEqual(len(calls),2)

    def test_rest_wall_deadline_ignores_late_worker(self):
        release=threading.Event()
        try:
            with patch('forward.get_json',side_effect=lambda *a,**k:release.wait(2)):
                started=time.monotonic()
                with self.assertRaises(TimeoutError):
                    forward.public_read(forward.DEPTH,started+0.08)
                self.assertLess(time.monotonic()-started,1)
        finally:
            release.set()

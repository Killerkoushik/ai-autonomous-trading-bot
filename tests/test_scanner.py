"""Real Binance quotes and filters. Explicit test signals exercise selection only."""
from datetime import datetime
from decimal import Decimal
import json
from pathlib import Path
import unittest
from unittest.mock import patch

import broker
import coordinator
import forward
import scanner
import team


def fixture(name):
    path=Path(__file__).parent/'fixtures'/('spot-pairs-'+name+'.json')
    return json.loads(path.read_text())


INFO=fixture('exchangeInfo')['rows']
BOOK=fixture('bookTicker')
QUOTES={r['symbol']:r for r in BOOK['rows']}
T=datetime.fromisoformat(BOOK['received']).timestamp()
CLOSE=int(T//60)*60


def setup_row(sym):
    # Inject a regime/trigger for unit testing, never an observation or profit.
    q=QUOTES[sym]
    return dict(symbol=sym,closed=team.utc(CLOSE),skew=0,action='blocked',
                reasons=[team.CASH_REASON],source=scanner.feed(sym),regime='calm',
                signal='breakout',close=float(q['askPrice']),prior_low=float(q['bidPrice']),
                prior_high=float(q['bidPrice']))


def market(sym):
    row=setup_row(sym)
    spec=scanner.limits(next(i for i in INFO if i['symbol']==sym))
    scanner.evaluate(row,QUOTES[sym],spec,20)
    return row


def event(rows):
    chosen=scanner.rank(rows)
    return dict(markets=rows,selected=chosen,scan_closed=team.utc(CLOSE),action='blocked',
                observed=team.utc(T),symbol=chosen or rows[0]['symbol'])


class MultiPair(unittest.TestCase):
    def test_filters_and_shared_risk(self):
        for sym in scanner.PAIRS:
            r=market(sym)
            self.assertEqual(r['reason'],'Eligible')
            q=r['quantity']
            ask=r['book']['ask']
            self.assertEqual(Decimal(str(q))%Decimal(r['limits']['step']),0)
            self.assertLessEqual(q*ask*team.BUY,20)
            self.assertLessEqual(q*ask*(team.BUY-0.98*team.SELL),0.20)
            self.assertGreaterEqual(q*ask*0.98,r['limits']['min_value'])
        self.assertNotEqual(market('DOGEUSDT')['limits']['step'],market('BTCUSDT')['limits']['step'])

    def test_score_tie_and_higher_confirmation(self):
        rows=[market(s) for s in scanner.PAIRS]
        target=next(r for r in rows if r['symbol']=='ETHUSDT')
        target['score']=max(x['score'] for x in rows)+1
        self.assertEqual(scanner.rank(rows),'ETHUSDT')
        self.assertEqual(target['rank'],1)
        self.assertEqual(scanner.rank(list(reversed(rows))),'ETHUSDT')
        for x in rows:
            x['score']=0
        self.assertEqual(scanner.rank(rows),min(rows,key=lambda r:r['spread_bps'])['symbol'])
        for x in rows:
            x['reason']='Defensive regime'
        self.assertIsNone(scanner.rank(rows))

    def test_only_top_candidate_and_held_market(self):
        rows=[market(s) for s in scanner.PAIRS]
        eth=next(r for r in rows if r['symbol']=='ETHUSDT')
        eth['score']=max(r['score'] for r in rows)+1
        s=forward.begin(CLOSE-1)
        batch=event(rows)
        pick=forward.choose_event(s,batch)
        self.assertEqual(pick['symbol'],'ETHUSDT')
        book=dict(eth['book'],symbol='ETHUSDT',received=T,seq=1)
        forward.step(s,book,pick,T)
        self.assertEqual(s['entry']['symbol'],'ETHUSDT')
        self.assertEqual(s['marks'],1)
        later=[market(sym) for sym in scanner.PAIRS]
        later[0]['score']=eth['score']+2
        follow=forward.choose_event(s,event(later))
        self.assertEqual(follow['symbol'],'ETHUSDT')
        self.assertEqual(follow['signal'],'wait')
        with self.assertRaises(ValueError):
            forward.step(s,dict(book,symbol='BTCUSDT',seq=2),follow,T)
        self.assertEqual(s['marks'],1)

    def test_invalid_book_or_unavailable(self):
        row=market('SOLUSDT')
        quote=row['book']
        self.assertEqual(scanner.executable(20,dict(quote,ask_qty=0),row['trigger'],row['limits'])[0],0)
        with patch.dict(team.A,maximum_spread_percent=0):
            self.assertEqual(scanner.executable(20,quote,row['trigger'],row['limits'])[1],'Spread too wide')
        self.assertEqual(scanner.executable(1,quote,row['trigger'],row['limits'])[0],0)
        with self.assertRaises(ValueError):
            scanner.limits(dict(INFO[0],status='HALT'))

    def test_reject_tampered_or_incomplete_scan_and_missing_selection(self):
        s=forward.begin(CLOSE-1)
        batch=event([market(sym) for sym in scanner.PAIRS])
        with self.assertRaises(ValueError):
            forward.choose_event(s,dict(batch,selected=None))
        with self.assertRaises(ValueError):
            forward.choose_event(s,dict(batch,markets=batch['markets'][:-1]))
        pick=forward.choose_event(s,batch)
        quote=dict(market(pick['symbol'])['book'],symbol=pick['symbol'],received=T,seq=1)
        forward.step(s,quote,dict(pick,selected=None),T)
        self.assertEqual(s['marks'],0)

    def test_reentry_after_symbol_change_uses_own_sequence(self):
        s=forward.begin(CLOSE-1)
        s['seq_by_pair']['BTCUSDT']=1000
        row=market('DOGEUSDT')
        snap=dict(row['book'],symbol='DOGEUSDT',received=T,seq=1)
        data=dict(symbol='DOGEUSDT',signal='wait',closed=CLOSE,seen=T,regime='ranging')
        forward.step(s,snap,data,T)
        self.assertEqual(s['seq_by_pair'],{'BTCUSDT':1000,'DOGEUSDT':1})

    def test_isolated_stale_or_missing_pair(self):
        def fake(url):
            if url==scanner.INFO:
                return {'symbols':INFO}
            if url==scanner.QUOTES:
                return BOOK['rows']
            if url==broker.PUBLIC+'time':
                return {'serverTime':T*1000}
            if url==scanner.feed('ETHUSDT'):
                raise TimeoutError
            return next(sym for sym in scanner.PAIRS if url==scanner.feed(sym))

        def reading(sym,now,server):
            row=setup_row(sym)
            if sym=='BNBUSDT':
                row['closed']=team.utc(CLOSE-60)
            return dict(row,age=T-CLOSE)

        with patch('broker.get_json',side_effect=fake),patch('scanner.time.time',return_value=T):
            scan=scanner.scan(reading,False)
        self.assertNotIn(scan['selected'],[None,'ETHUSDT','BNBUSDT'])
        self.assertTrue(all(m['action']=='blocked' for m in scan['markets']))
        self.assertEqual([m['symbol'] for m in scan['markets'] if 'warning' in m],['ETHUSDT','BNBUSDT'])
        self.assertEqual(sum(m.get('rank')==1 for m in scan['markets']),1)

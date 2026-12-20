"""Research-only forward estimates. No account, order, keyring or historical replay."""
from contextlib import closing
from datetime import datetime
from http.client import HTTPException
import json
import math
import sqlite3
import subprocess
import sys
import time
from urllib.error import HTTPError

import scanner
from broker import FEED, PUBLIC, get_json
from feeds import (CLOCK, STREAM_URL, PriceFeed, InvalidQuote, UnchangedBook,
                   bounded_read, cause, parse_book)
from team import A, DAILY, FEE, HOME, LIMIT, R, S, SELL, SLIP, BUY, utc

def depth(symbol):
    if symbol not in scanner.PAIRS:
        raise InvalidQuote('Unmonitored market')
    return PUBLIC+'depth?symbol='+symbol+'&limit=5'


DEPTH = PUBLIC+'depth?symbol=BTCUSDT&limit=5'
DB = HOME/'state'/'forward.sqlite3'
PERIOD = 3600
POLL = 5
RETRY_DELAYS = (0.5, 1.0)
INVALID_INPUT = (ValueError, KeyError, TypeError, IndexError, OverflowError)
STOP = HOME/'STOP'


def begin(start):
    return dict(start=start,end=start+PERIOD,status='running',cash=A['starting_usdt'],
                equity=A['starting_usdt'],peak=A['starting_usdt'],drawdown=0,
                entry=None,net=0,realized=0,marks=0,completed=0,signals=0,checks=0,
                fees=0,slippage=0,warning=None,warnings=0,halt=None,
                last_close=start,regime='waiting',signal='waiting',book=None,
                seen=0,seq=0,seq_by_pair={},updated=start,source=DEPTH,signal_source=FEED,
                watchlist=list(scanner.PAIRS),symbol=scanner.PAIRS[0],selected=None,
                stop_percent=max(R['stop_candidates_percent']),reward=R['take_profit_in_risk_units'],
                fee_percent=R['fee_percent'],slip_percent=R['slippage_percent'])


def public_read(url,deadline):
    remaining=deadline-time.monotonic()
    if remaining<=0:
        raise TimeoutError('Poll ended')
    return bounded_read(get_json,url,min(2,remaining))


def sample(previous,symbol='BTCUSDT',*,deadline=None):
    """Clock is a separate observation. REST depth has no exchange event timestamp."""
    if deadline is None:
        deadline=time.monotonic()+POLL
    started=time.time()
    try:
        raw=public_read(depth(symbol),deadline)
    except Exception as exc:
        exc.stage='REST depth'
        raise
    received=time.time()
    try:
        server=public_read(CLOCK,deadline)['serverTime']/1000
    except Exception as exc:
        exc.stage='REST clock'
        raise
    now=time.time()
    if not 0 <= received-started <= now-started <= POLL:
        raise InvalidQuote('Late response')
    if not abs(now-server) <= S['maximum_clock_error_seconds']:
        raise InvalidQuote('Clock disagreement')
    book=parse_book(raw,symbol,previous,received)
    return dict(book,server=server,clock_checked=now,transport='REST',source=depth(symbol))


def live_signal(s):
    # Read only the current observer's newest event. Never replay missed minutes.
    with closing(sqlite3.connect((HOME/'state/journal.sqlite3').as_uri()+'?mode=ro',uri=True,timeout=0.5)) as db:
        if db.execute('SELECT 1 FROM incidents LIMIT 1').fetchone():
            raise InvalidQuote('Pending reconciliation')
        row=db.execute('SELECT body FROM events ORDER BY id DESC LIMIT 1').fetchone()
    if not row:
        raise InvalidQuote('No observation')
    return choose_event(s,json.loads(row[0]))


def choose_event(s,event):
    """Pin the valuation feed while invested. A new leader cannot replace that position."""
    if event.get('action')!='blocked' or not event.get('scan_closed'):
        raise InvalidQuote('Missing watchlist scan')
    if s.get('watchlist')!=list(scanner.PAIRS):
        raise InvalidQuote('Watchlist changed during test')
    rows=event.get('markets',[])
    if sorted(r['symbol'] for r in rows)!=sorted(scanner.PAIRS):
        raise InvalidQuote('Incomplete watchlist')
    winner=event.get('selected')
    if scanner.rank(rows)!=winner:
        raise InvalidQuote('Rank mismatch')
    held=s['entry']['symbol'] if s['entry'] else None
    symbol=held or winner or event['symbol']
    item=next(r for r in rows if r['symbol']==symbol)
    if (item.get('warning') or item.get('source')!=scanner.feed(symbol)
            or item.get('action')!='blocked' or item.get('closed')!=event['scan_closed']):
        raise InvalidQuote('Invalid market reading')
    closed=datetime.fromisoformat(item['closed']).timestamp()
    seen=datetime.fromisoformat(event['observed']).timestamp()
    if not 0<=seen-closed<=S['maximum_price_age_seconds'] or not abs(item['skew'])<=S['maximum_clock_error_seconds']:
        raise InvalidQuote('Observation outside limits')
    return dict(symbol=symbol,selected=winner,closed=closed,seen=seen,
                signal=item['signal'] if symbol==winner else 'wait',regime=item['regime'],
                close=item['close'],shield=item['reasons'],limits=item['limits'],
                trigger=item.get('trigger'),score=item.get('score'))


def note(at,reason,**details):
    return dict(at=utc(at),reason=reason,**details)


def mark(s,book):
    leg=s['entry']
    value=s['cash']+(leg['qty']*book['bid']*SELL if leg else 0)
    s['equity']=value
    s['net']=value-A['starting_usdt']
    s['peak']=max(s['peak'],value)
    s['drawdown']=max(s['drawdown'],1-value/s['peak'])
    if value<=s['peak']*(1-LIMIT):
        s['halt']='Peak loss limit'
    elif value<=A['starting_usdt']*(1-DAILY):
        s['halt']='Daily loss limit'


def step(s,book,event,now):
    """One hypothetical path only. Pilot stays blocked for all observed signals."""
    if s['status']!='running' or not s['start']<=now<s['end'] or s['halt']:
        return []
    symbol=event['symbol']
    if (symbol not in scanner.PAIRS or book.get('symbol')!=symbol
            or (s['entry'] and s['entry']['symbol']!=symbol)):
        raise InvalidQuote('Book belongs to a different market')
    if not (event['closed']<=event['seen'] and s['start']<=book['received']<=now and now-book['received']<=POLL and
            book['seq']>s['seq_by_pair'].get(symbol,0) and 0<=book['received']-event['seen']<=S['maximum_price_age_seconds']
            and 0<=now-event['closed']<=S['maximum_price_age_seconds']):
        raise InvalidQuote('Stale sample')
    s['seq_by_pair'][symbol]=book['seq']
    s.update(symbol=symbol,source=book.get('source',depth(symbol)),signal_source=scanner.feed(symbol),
             book=book,seq=book['seq'],warning=None,updated=now)
    s['seen']+=1
    notes=[]
    fresh=event['closed']>s['last_close']
    signal=event['signal']
    if fresh:
        s.update(last_close=event['closed'],regime=event['regime'],signal=signal,
                 selected=event.get('selected'),score=event.get('score'))
        s['checks']+=1
        s['signals']+=int(signal!='wait')
        notes.append(note(now,'Minute reviewed',**{k:v for k,v in event.items() if k!='limits'}))
    mark(s,book)
    leg=s['entry']
    if leg:
        bid=book['bid']
        reason=s['halt'] or ('Stop threshold' if bid<=leg['stop'] else
                            'Take-profit threshold' if bid>=leg['target'] else None)
        if reason:
            if book['bid_qty']<leg['qty']:
                s['halt']='Insufficient observed bid size. Exit value uncertain'
                return notes+[note(now,s['halt'])]
            gross=leg['qty']*bid
            s['fees']+=gross*(1-SLIP)*FEE
            s['slippage']+=gross*SLIP
            s['cash']+=gross*SELL
            pnl=s['cash']-leg['basis']
            s['realized']+=pnl
            s['entry']=None
            s['completed']+=1
            notes.append(note(now,reason,symbol=symbol,bid=bid,qty=leg['qty'],estimated_net=pnl))
        return notes
    if not fresh or signal=='wait' or s['halt']:
        return notes
    if (event['regime'],signal) not in {('calm','breakout'),('ranging','rebound')}:
        return notes+[note(now,'Unsafe regime or signal mismatch')]
    if now-event['closed']>30:
        return notes+[note(now,'Signal over 30 seconds old')]
    ask=book['ask']
    stop=ask*(1-s['stop_percent']/100)
    if event.get('selected')!=symbol or not event.get('trigger') or not event.get('limits'):
        return notes+[note(now,'Missing selection evidence',symbol=symbol)]
    qty,reason=scanner.executable(s['cash'],book,event['trigger'],event['limits'])
    if not qty:
        return notes+[note(now,reason,symbol=symbol)]
    target=ask+(ask-stop)*s['reward']
    s['entry']=dict(symbol=symbol,ask=ask,qty=qty,basis=s['cash'],stop=stop,target=target,at=utc(now))
    gross=ask*qty
    s['fees']+=gross*(1+SLIP)*FEE
    s['slippage']+=gross*SLIP
    s['cash']-=gross*BUY
    s['marks']+=1
    mark(s,book)
    notes.append(note(now,'Hypothetical '+signal,symbol=symbol,ask=ask,qty=qty,stop=stop,target=target))
    return notes


def fault(s,now):
    s['warnings']+=1
    s['warning']='Missing, stale or invalid feed. No estimate made this cycle.'
    if s['entry']:
        s['halt']='Position path uncertain after a feed gap'
    return [note(now,s['halt'] or s['warning'])]


def connect():
    db=sqlite3.connect(DB,timeout=6)
    db.executescript('''
        CREATE TABLE IF NOT EXISTS sessions (start INTEGER PRIMARY KEY, state TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS samples (start INTEGER, observed REAL, snapshot TEXT, notes TEXT);
        CREATE INDEX IF NOT EXISTS by_run ON samples(start,observed);
    ''')
    return db


def save(db,s,now,book,notes):
    s['updated']=now
    with db:
        db.execute('INSERT OR REPLACE INTO sessions VALUES(?,?)',
                   (s['start'],json.dumps(s,allow_nan=False)))
        db.execute('INSERT INTO samples VALUES(?,?,?,?)',
                   (s['start'],now,json.dumps(book,allow_nan=False),json.dumps(notes,allow_nan=False)))


def events(db,start):
    rows=db.execute("SELECT notes FROM samples WHERE start=? AND notes!='[]' ORDER BY rowid",(start,))
    items=[item for row in rows for item in json.loads(row[0])]
    return sorted(items,key=lambda item:datetime.fromisoformat(item['at']))


def status():
    if not DB.exists():
        return None
    with closing(connect()) as db:
        row=db.execute('SELECT state FROM sessions ORDER BY start DESC LIMIT 1').fetchone()
        if not row:
            return None
        s=json.loads(row[0])
        s['events']=events(db,s['start'])[-50:][::-1]
        s['points']=[]
        for observed,raw in db.execute("SELECT observed,snapshot FROM samples WHERE start=? AND snapshot!='null' ORDER BY rowid DESC",(s['start'],)):
            snap=json.loads(raw)
            if snap.get('symbol','BTCUSDT')!=s.get('symbol','BTCUSDT'):
                break
            s['points'].append([observed,snap['bid']])
        s['points'].reverse()
    return s


def reliable(s):
    return not s['entry'] or (not s['warning'] and not s['halt'] and
                              s['updated']-s['book']['received']<=20)


def summary(s,log):
    value=f"{s['net']:+.5f} USDT" if reliable(s) else 'Unknown. Open exposure could not be valued reliably.'
    position='No open scenario.'
    if s['entry']:
        position=('Open scenario valued at the last usable bid after estimated exit costs. No forced close.'
                  if reliable(s) else 'Open scenario left unvalued. No forced close.')
    lines=['# Live paper research · Binance Spot','',
           'Watchlist — '+', '.join(s.get('watchlist',['BTCUSDT']))+'. One shared virtual balance. Only the top eligible signal per minute may enter. Open scenarios stay on the original pair.',
           'Ranking uses the percentage move above the signal trigger minus quoted round-trip friction in basis points. It does not forecast a return.', '',f"Started {utc(s['start'])} · {s['status']} at {utc(s['updated'])}.",
           '',f"Binance Spot supplied {s['seen']} usable order-book snapshots and {s['checks']} new closed minutes. Warnings — {s['warnings']}.",
           f"WebSocket samples — {s.get('feed_counts',{}).get('WebSocket',0)}. REST backup samples — {s.get('feed_counts',{}).get('REST',0)}.",
           f"Public stream — `{STREAM_URL}`. Quote and clock receipt times use UTC.",
           f"Signals — {s['signals']}. Hypothetical entries — {s['marks']}. Completed scenarios — {s['completed']}.",
           f"Estimated net change on {A['starting_usdt']} virtual USDT — {value}",
           f"Largest observed estimated decline — {100*s['drawdown']:.4f}%.",
           f"Estimated fees on modeled legs — {s['fees']:.6f} USDT. Estimated slippage — {s['slippage']:.6f} USDT.",
           position,
           s['halt'] or 'No early stop.', '',
           'No exchange orders or account actions. Cash benchmark and trading restrictions remain active. A single hour cannot establish profitability.',
           '',f"Newly observed closed minutes determine signals using the running monitor’s 60-minute context. Hypothetical entry uses the next observed ask. Exit uses the sampled bid. Stop {s['stop_percent']}%, target {s['stop_percent']*s['reward']}%. Estimated fees {s['fee_percent']}% and slippage {s['slip_percent']}% per side. No funding. Missed moves between samples and delays can distort estimates.",
           '',f"[Quotes]({scanner.QUOTES}) · [Pair filters]({scanner.INFO}) · [Clock]({CLOCK}). Book times are local UTC receipt times. No historical replay.",
           *[f"{sym} [minutes]({scanner.feed(sym)}) and [depth]({depth(sym)})" for sym in s['watchlist']],
           '', '| Observed UTC | Event | Detail |','|---|---|---|']
    for item in log:
        detail=', '.join(f'{k} {v}' for k,v in item.items() if k not in ('at','reason','closed','seen','shield'))
        lines.append(f"| {item['at']} | {item['reason']} | {detail} |")
    return '\n'.join(lines)+'\n'


def finish(db,s,now):
    if not s['checks'] and not s['halt']:
        s['halt']='No usable closed minutes. Test inconclusive'
    s['status']='stopped' if s['halt'] else 'completed'
    save(db,s,now,None,[note(now,'Research session stopped' if s['halt'] else 'One hour ended',
                              outcome=s['halt'] or 'Completed')])
    report=summary(s,events(db,s['start']))
    for name in [f"forward-{s['start']}.md",'forward.md']:
        path=HOME/'reports'/name
        tmp=path.with_suffix('.tmp')
        tmp.write_text(report)
        tmp.replace(path)


def stopped(s,origin):
    now=time.time()
    if STOP.exists() or (HOME/'state'/f"end-{s['start']}").exists():
        s['halt']='Stopped by user'
    elif abs(now-time.monotonic()-origin)>5 or now<s['start']:
        s['halt']='System clock changed'
    elif s['entry'] and now-s['book']['received']>20:
        s['halt']='Gap with open scenario'
    return bool(s['halt'])


def poll(db,s,tick,origin,feed):
    """Accept at most one verified quote within the original five-second check."""
    deadline=tick+min(POLL,s['end']-time.time())
    log=feed.drain()
    symbol=s['entry']['symbol'] if s['entry'] else s['symbol']
    stage='Observer'
    reason='Deadline expired'
    started=time.time()
    for attempt in range(len(RETRY_DELAYS)+1):
        if stopped(s,origin):
            break
        if time.monotonic()>=deadline or time.time()>=s['end']:
            break
        started=time.time()
        stage='Observer'
        try:
            event=live_signal(s)
            symbol=event['symbol']
        except INVALID_INPUT+(OSError,sqlite3.Error) as exc:
            reason=cause(exc)
            break

        previous=s['seq_by_pair'].get(symbol,0)
        quote,why=feed.quote(symbol,previous,max(s['start'],event['seen']),time.time())
        if quote is None:
            stage='REST depth'
            if feed.rest_delay():
                reason='REST temporarily paused by server'
                break
            if not attempt and (why!=s.get('backup_reason') or s.get('transport')!='REST'):
                log.append(note(time.time(),'Checking REST backup',symbol=symbol,cause=why))
            try:
                quote=sample(previous,symbol,deadline=deadline)
            except (OSError,HTTPException,UnchangedBook,json.JSONDecodeError) as exc:
                stage=getattr(exc,'stage',stage)
                reason=cause(exc)
                if isinstance(exc,HTTPError) and (exc.code not in (500,502,503,504)
                                                  or 'Retry-After' in (exc.headers or {})):
                    feed.defer_rest(exc)
                    break
                if attempt==len(RETRY_DELAYS) or stopped(s,origin):
                    break
                delay=RETRY_DELAYS[attempt]
                remaining=deadline-time.monotonic()
                if remaining<=delay:
                    reason+=' (no time for retry)'
                    break
                s['warning']='Price update unavailable. Reconnecting.'
                now=time.time()
                log.append(note(now,s['warning'],symbol=symbol,retry=attempt+1,stage=stage,
                                cause=reason,started=utc(started),remaining_ms=int(remaining*1000)))
                save(db,s,now,None,log)
                log=[]
                time.sleep(delay)
                continue
            except INVALID_INPUT as exc:
                stage=getattr(exc,'stage',stage)
                reason=cause(exc)
                break

        stage=quote['transport']+' validation'
        if stopped(s,origin):
            break
        now=time.time()
        if now>=s['end'] or time.monotonic()>=deadline:
            reason='Late response'
            break
        try:
            notes=step(s,quote,event,now)
        except INVALID_INPUT as exc:
            reason=cause(exc)
            break
        transport=quote['transport']
        counts=s.setdefault('feed_counts',{'WebSocket':0,'REST':0})
        counts[transport]+=1
        if attempt:
            s['warnings']+=1
            log.append(note(now,'Price feed reconnected',symbol=symbol,retries=attempt,feed=transport))
        if transport!=s.get('transport'):
            log.append(note(now,'Using '+('REST backup' if transport=='REST' else 'WebSocket'),
                            symbol=symbol,seq=quote['seq'],received=utc(quote['received'])))
        s.update(transport=transport,backup_reason=why)
        save(db,s,now,quote,log+feed.drain()+notes)
        return

    now=time.time()
    log.extend(feed.drain())
    if not stopped(s,origin):
        log.append(note(now,'Price check failed',symbol=symbol,stage=stage,cause=reason,
                        started=utc(started),remaining_ms=max(0,int((deadline-time.monotonic())*1000)),
                        last_quote=utc(s['book']['received']) if s['book'] else 'none'))
        log.extend(fault(s,now))
    if log:
        save(db,s,now,None,log)


def run(start):
    with closing(connect()) as db:
        row=db.execute('SELECT state FROM sessions WHERE start=?',(start,)).fetchone()
        s=json.loads(row[0]) if row else begin(start)
        if s['status']!='running':
            return
        if not row:
            save(db,s,time.time(),None,[note(start,'Research session started')])
        elif s['entry'] and s['warning'] and not s['halt']:
            s['halt']='Position path uncertain after a feed gap'
        origin=time.time()-time.monotonic()
        with closing(PriceFeed()) as feed:
            if time.time()<s['end'] and not stopped(s,origin):
                feed.start()
            while time.time()<s['end'] and not s['halt']:
                tick=time.monotonic()
                poll(db,s,tick,origin,feed)
                if not s['halt']:
                    time.sleep(max(0,min(s['end']-time.time(),POLL-(time.monotonic()-tick))))
            remaining=feed.drain()
            if remaining:
                save(db,s,time.time(),None,remaining)
            finish(db,s,time.time())


def launch():
    if STOP.exists():
        return 'Emergency lock active. No session started.'
    start=int(time.time())
    result=subprocess.run(['systemd-run','--user','--collect','--unit=spot-forward',
                           '--property=Restart=on-failure','--property=RestartSec=5',
                           '--property=UMask=0077','--property=NoNewPrivileges=yes',
                           '/usr/bin/python3',str(HOME/'forward.py'),str(start)],
                          timeout=10,capture_output=True)
    return 'One-hour research session requested.' if result.returncode==0 else 'Could not start a second session. Check the timer.'


if __name__=='__main__':
    run(int(sys.argv[1]))

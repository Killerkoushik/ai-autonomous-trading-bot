"""Single contact. Observe once a minute. Nothing here can place or change orders."""
from collections import Counter
from datetime import datetime, UTC
import json
import sys
import time
import subprocess
from zoneinfo import ZoneInfo

import broker
import journal
import scanner
from team import A, HOME, N, PAIRS, S, T, candle, scout, strategist, utc

ZONE = ZoneInfo(T['timezone'])
REPORTS = HOME/'reports'
EVIDENCE = REPORTS/'evidence.json'


def write_report(name, text):
    path = REPORTS/name
    temp = path.with_suffix('.tmp')
    temp.write_text(text+'\n')
    temp.replace(path)


def classify(rows, now, server):
    if abs(now-server) > S['maximum_clock_error_seconds']:
        raise ValueError('Clock disagreement')
    bars = [candle(r) for r in rows if int(r[0])/1000+60 <= min(server,now)][-N-1:]
    if len(bars) != N+1 or any(b[0]-a[0]!=60 for a,b in zip(bars,bars[1:])):
        raise ValueError('Incomplete history')
    if any(float(r[5]) <= 0 or int(r[8]) <= 0 for r in rows if bars[0][0] <= int(r[0])/1000 <= bars[-1][0]):
        raise ValueError('Inactive history')
    stamp, _, h, l, c = bars[-1]
    if not 0 <= now-stamp-60 <= S['maximum_price_age_seconds']:
        raise ValueError('Stale price')
    high, low = max(b[2] for b in bars[:-1]), min(b[3] for b in bars[:-1])
    regime = scout(c,bars[0][4],max(h,high),min(l,low))
    signal = strategist(regime,c,bars[-2][4],high,low)
    return dict(closed=utc(stamp+60),close=c,prior_high=high,prior_low=low,
                regime=regime, signal=signal,age=now-stamp-60,skew=now-server)


def observe(db):
    try:
        event=scanner.scan(classify,journal.unresolved(db))
    except Exception as exc:
        balance=A['starting_usdt']
        policy=broker.pilot(age=-1,skew=float('inf'),regime='unknown',
                            equity=balance,day_open=balance,peak=balance,unsettled=True)
        event=dict(regime='unknown',signal='wait',age=-1,skew=None,warning=type(exc).__name__,
                   observed=utc(time.time()),source=scanner.INFO,selected=None,markets=[],**policy)
    journal.log(db,event)
    return event


def overview_text(latest, fresh):
    if not fresh or not latest.get('markets'):
        return 'No fresh multi-pair scan. Stand by.'
    parts=[m['symbol'][:-4]+' '+m['regime'] for m in latest['markets']]
    choice=latest.get('selected')
    pick='Top research signal — '+choice if choice else 'No qualifying setup'
    return ', '.join(parts)+'. '+pick+'.'


def describe(db, account='Account not checked'):
    history = journal.events(db,int(time.time())-86400)
    checks = [item for item in history if 'regime' in item]
    latest = checks[-1] if checks else {}
    fresh = latest.get('closed') and 0 <= time.time()-datetime.fromisoformat(latest['closed']).timestamp() <= S['maximum_price_age_seconds']
    market_note=overview_text(latest,fresh)
    signals = Counter(item['signal'] for item in checks)
    proposed = signals['breakout']+signals['rebound']
    issues = sum('warning' in item for item in checks)
    try:
        periods = json.loads(EVIDENCE.read_text())['periods']
        lab = f"{sum(p['passed'] for p in periods)} of {len(periods)} years passed."
    except Exception:
        lab = 'Evidence unavailable. Blocked.'
    blocked = f'blocked {proposed} signals' if proposed else 'kept orders disabled. No signals needed a veto'
    ledger = ('Unresolved incident. Holdings and profit unknown.' if journal.unresolved(db)
              else 'Local observer started with '+str(A['starting_usdt'])+' USDT. No open trades. Trading P&L 0 USDT.')
    return '\n'.join([
        'Binance Spot • Observation only • '+datetime.now(ZONE).strftime('%d %b %Y %H:%M IST'),
        f"Scout — {market_note} Minute ending {latest.get('closed','unavailable')}.",
        f"Strategist shortlisted {signals['breakout']} breakout and {signals['rebound']} rebound signals over the last 24 hours.",
        'Lab estimated BTC-only history. '+lab,
        f'Shield {blocked}. The trading lock is on. Cash has zero drawdown and we cannot beat that.',
        'Pilot sent no orders. '+account+'. Exchange holdings and profit unknown.',
        f'Journal recorded {len(checks)} checks with {issues} feed warnings. '+ledger,
        'One decision for a future review — keep observation only or request another research idea. Silence keeps the block.'])


def deliver(message):
    if (broker.PRIVATE/'telegram').is_file():
        return broker.telegram(message)
    try:
        result = subprocess.run(['notify-send','--app-name=Spot Observer',
                                 'Spot Observer · Daily review',
                                 'Your daily summary is ready in Journal. Orders remain locked.'],
                                timeout=5,capture_output=True)
        if result.returncode == 0:
            return 'local summary and desktop notification requested'
    except (OSError,subprocess.TimeoutExpired):
        pass
    return 'local only'


def daily(db, now):
    day = now.date().isoformat()
    if db.execute('SELECT 1 FROM summaries WHERE day=?',(day,)).fetchone():
        return
    message = describe(db)
    status = journal.once(db,day,message,deliver)
    write_report('daily.md',message.replace('\n','  \n')+'\n\nDelivery — '+status)


def main(command):
    db = journal.connect()
    if command == 'status':
        print(describe(db))
        return
    if command not in ('once','watch'):
        raise ValueError('Use status, once or watch')
    while True:
        event = observe(db)
        print(json.dumps({k:v for k,v in event.items() if k!='markets'}), flush=True)
        if command == 'once':
            break
        now = datetime.now(ZONE)
        if now.strftime('%H:%M') >= T['daily_message_time']:
            daily(db,now)
        time.sleep(60-((time.time()-4)%60))


if __name__ == '__main__':
    main(sys.argv[1] if len(sys.argv)>1 else 'status')

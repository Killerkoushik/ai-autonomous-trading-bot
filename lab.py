"""Historical estimates only. Never imported by Pilot."""
from collections import Counter, deque
import csv
from datetime import datetime, UTC
import gzip
import io
import json
import zipfile

import archive
import scanner
from team import (A, BUY, CASH_REASON, DAILY, HOME, LIMIT, N, R, REGIMES, SELL,
                  candle, passes, quantity, scout, strategist, utc)

OUT = HOME / 'reports'
CASH = A['starting_usdt']
STOPS = R['stop_candidates_percent']


def market(year, sources, gaps, month_count=12, *, symbol="BTCUSDT"):
    window, hi, lo = deque(), deque(), deque()
    counts = Counter()
    bars = []
    expected = int(datetime(year, 1, 1, tzinfo=UTC).timestamp())
    for month in archive.months(year)[:month_count]:
        archive.url_for(symbol,month)
        path = archive.ROOT / f'{symbol}-1m-{month}.zip'
        sources.append(archive.verify(path))
        start = int(datetime.fromisoformat(month+'-01T00:00:00+00:00').timestamp())
        end = int(datetime(year+(month.endswith('-12')), int(month[-2:])%12+1, 1, tzinfo=UTC).timestamp())
        with zipfile.ZipFile(path) as zf, zf.open(path.stem+'.csv') as f:
            for row in csv.reader(io.TextIOWrapper(f)):
                if int(row[8]) == 0 or float(row[5]) == 0:
                    continue
                scale = 1000000 if int(row[0]) >= 10**15 else 1000
                if not 59 * scale <= int(row[6]) - int(row[0]) < 60 * scale:
                    continue
                t, o, h, l, c = candle(row)
                if not start <= t < end or t < expected:
                    raise ValueError('Unsorted archive')
                gap = t != expected
                if gap:
                    gaps.append([utc(expected), utc(t), (t-expected)//60])
                    window.clear()
                    hi.clear()
                    lo.clear()
                expected = t+60
                regime, signal = 'warming up', 'wait'
                if len(window) == N:
                    high, low = hi[0][2], lo[0][3]
                    regime = scout(c, window[0][4], max(high,h), min(low,l))
                    signal = strategist(regime, c, window[-1][4], high, low)
                    if hi[0] is window[0]:
                        hi.popleft()
                    if lo[0] is window[0]:
                        lo.popleft()
                    window.popleft()
                bar = (t,o,h,l,c,regime,signal,gap)
                bars.append(bar)
                counts[regime] += 1
                while hi and hi[-1][2] <= h:
                    hi.pop()
                while lo and lo[-1][3] >= l:
                    lo.pop()
                window.append(bar)
                hi.append(bar)
                lo.append(bar)
    if expected != end:
        raise ValueError('Incomplete year')
    return bars, counts


def simulate(bars, percent, only=None, record=None, *, spec=None):
    cash = equity = peak = opening = CASH
    worst = qty = trades = losses = pauses = crossed = 0
    day = pending = halt = None
    paused = False
    fraction = percent/100
    for i, (t,o,h,l,c,regime,signal,gap) in enumerate(bars):
        today = (t+19800)//86400  # Asia/Kolkata, fixed UTC+05:30 in these years
        if day != today:
            day, opening, paused = today, equity, False
        if pending and not gap and not paused:
            reason, reference = pending
            stop = reference*(1-fraction)
            target = reference*(1+R['take_profit_in_risk_units']*fraction)
            # Price-capped entry. Skip if the open gaps above the cap or through protection.
            if stop < o <= reference:
                qty = (quantity(cash, reference, stop) if spec is None
                       else scanner.paper_size(cash,reference,stop,spec))
                if qty:
                    basis, entered, entry = cash, t, o
                    cash -= qty*o*BUY
        pending = None
        if qty:
            crossed += int(gap)
            floor = max(opening*(1-DAILY), peak*(1-LIMIT))
            barrier = max(stop, (floor-cash)/(qty*SELL))
            why, price = None, c
            if o <= barrier or l <= barrier:
                why, price = ('risk limit' if barrier > stop else 'stop'), min(o,barrier)
            elif h >= target:
                why, price = 'take profit', target
            elif t-entered >= R['maximum_hold_minutes']*60 or i == len(bars)-1:
                why = 'time limit' if i < len(bars)-1 else 'period end'
            adverse = cash + qty*(price if why in ('stop','risk limit') else l)*SELL
            equity = cash + qty*price*SELL
            worst = max(worst, 1-adverse/peak)
            if why:
                losses += int(equity < basis)
                if record:
                    record.writerow([utc(entered), reason, entry, qty, stop, target, utc(t),
                                     why, price, equity-basis, equity])
                cash, qty, trades = equity, 0, trades+1
            if adverse <= peak*(1-LIMIT)+1e-10:
                halt = utc(t)
                break
            if adverse <= opening*(1-DAILY)+1e-10:
                paused, pauses = True, pauses+1
            peak = max(peak, equity)
        if not qty and not paused and signal != 'wait' and (not only or signal == only):
            pending = signal, c
    return dict(stop=percent, net=(equity/CASH-1)*100, dd=worst*100, trades=trades,
                losses=losses, day_stops=pauses, shutdown=halt, exposed_gaps=crossed)


def select(scores):
    return max(scores, key=lambda s: (s['net']-s['dd'], -s['dd'], -s['stop']))['stop']


def examine():
    OUT.mkdir(exist_ok=True)
    sources, gaps, periods, switches = [], [], [], []
    previous = None
    with gzip.open(OUT/'estimated-trades.csv.gz','wt') as output:
        record = csv.writer(output)
        record.writerow('entry_utc playbook observed_open btc_estimate stop_trigger target_trigger exit_minute_utc exit_reason modeled_reference net_usdt_estimate equity_estimate'.split())
        for year in range(2019,2026):
            chosen = select(previous) if previous else None
            bars, counts = market(year,sources,gaps)
            print(year, len(bars), chosen, flush=True)
            if previous:
                scores = simulate(bars,chosen,record=record)
                isolated = {p:simulate(bars,chosen,p) for p in ['breakout','rebound']}
                periods.append(dict(train=year-1, test=year, training=previous, **scores,
                                    counts=counts, minutes=len(bars), isolated=isolated,
                                    passed=passes(scores['net'], scores['dd'])))
                # Descriptive check only. Find worst trailing one-hour close change after testing.
                j = min((i for i in range(N,len(bars)) if bars[i][5] in REGIMES),
                        key=lambda i:bars[i][4]/bars[i-N][4])
                segment = bars[j-N:j+1]
                unsafe = [b for b in segment if b[5] in REGIMES[2:]]
                switches.append([year, utc(bars[j][0]+60), (bars[j][4]/bars[j-N][4]-1)*100,
                                 segment[0][5], utc(unsafe[0][0]+60) if unsafe else 'none',
                                 bars[j][5], sum(b[6]!='wait' for b in segment),
                                 sum(b[6]!='wait' for b in unsafe)])
            previous = [simulate(bars,s) for s in STOPS]
            del bars
    results = dict(created= datetime.now(UTC).isoformat(), periods=periods, sources=sources,
                   gaps=gaps, crashes=switches, next_research_stop=select(previous))
    (OUT/'evidence.json').write_text(json.dumps(results,indent=2)+'\n')
    render(results)


def render(data):
    rows = ['# BTC/USDT historical exam', '', '**Blocked.** '+CASH_REASON,
            '', 'Calculated '+data['created']+'. All strategy results are estimates. Cash returned 0% with 0% drawdown in USDT in every period.',
            '', '| Tune | Unseen test (UTC) | Stop | Trades | Net | Drawdown | Daily stops | Shutdown UTC | Pass |',
            '|---|---|---:|---:|---:|---:|---:|---|---|']
    for p in data['periods']:
        rows.append(f"| {p['train']} | {p['test']} | {p['stop']}% | {p['trades']} | {p['net']:.2f}% | {p['dd']:.2f}% | {p['day_stops']} | {p['shutdown'] or 'No'} | No |")
    rows += ['', '## Crash check', '', 'Worst continuous 60-minute close change of each test year, identified after replay. Each time marks a closed bar. Defensive means nervous or free fall. Signals early in a crash can still lose. This measures the rule even after a simulated shutdown.',
             '', '| Year | End UTC | Change | Start regime | First defensive close UTC in window | End regime | Signals | Signals while defensive |',
             '|---|---|---:|---|---|---|---:|---:|']
    for y, end, change, before, first, after, signals, unsafe in data['crashes']:
        rows.append(f'| {y} | {end} | {change:.2f}% | {before} | {first} | {after} | {signals} | {unsafe} |')
    rows += ['', '## How to read this', '',
             f"Each January starts a separate {CASH} USDT experiment. Shutdown stays latched for that experiment. Annual resets do not authorize a restart. Choose the stop with highest net return minus drawdown on the preceding year only. Freeze it before loading the next year. No target-driven retuning.",
             '', 'A calm uptrend can trigger a breakout above the prior hour. A range can trigger a rebound near the low. Both defensive states suppress entries. The evidence file includes separate replays per entry rule, minutes per regime and every training score.',
             '', f"Completed candles only. One long position. Size from the signal close and estimated round-trip risk. The next open must be below or at the price cap and above the stop. Model exits at stop, target, risk barrier, time limit or final close. Stop first for ambiguous candles. Worse opening gaps count. Costs per side are estimated at {R['fee_percent']}% fee and {R['slippage_percent']}% slippage with {R['funding_percent']}% spot funding. Quantity and minimum filters are assumptions. Taxes excluded.",
             '', 'Drawdown measures adverse lows or modeled stop exits from prior peak net closing equity. Day limits reset at midnight in India. The model assumes timely protective exits and sufficient liquidity. Minute bars cannot prove fills, queue priority, manual permission timing or intraminute paths.',
             '', f"Verified {len(data['sources'])} monthly [Binance Spot archives](https://github.com/binance/binance-public-data). Missing, shortened or inactive minutes across all years including training: {sum(g[2] for g in data['gaps'])} in {len(data['gaps'])} gaps. No interpolation. Each gap clears signals and requires fresh history. Positions crossing test gaps: {sum(p['exposed_gaps'] for p in data['periods'])}. Stops during missing minutes cannot be verified.",
             '', 'See [evidence](evidence.json) for UTC retrieval times, links, checksums and gaps. [Estimated trades](estimated-trades.csv.gz) contains hypothetical trades only.']
    (OUT/'exam.md').write_text('\n'.join(rows)+'\n')


if __name__ == '__main__':
    examine()

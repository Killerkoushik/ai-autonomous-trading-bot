"""Lab only. Evaluate pre-specified slower entry ideas. No parameter deployment."""
from collections import deque
from datetime import datetime, UTC
import hashlib
import json

import zipfile
import scanner
import archive
import lab
from team import HOME, PAIRS, R, N, scout, strategist, utc, passes

OUT = HOME/'reports'/'intervals.json'
INTERVALS = (1, 15, 60)


def resignal(bars, minutes):
    """Keep one-minute fills and risk checks. Signals require 60 complete prior bars."""
    if minutes == 1:
        return bars
    history = deque(maxlen=N)
    result = []
    chunk = []
    for t,o,h,l,c,regime,_,gap in bars:
        if gap:
            chunk.clear()
            history.clear()
        chunk.append((h,l,c))
        signal = 'wait'
        if (t//60+1) % minutes == 0:
            if len(chunk) == minutes:
                top = max(x[0] for x in chunk)
                bottom = min(x[1] for x in chunk)
                if len(history) == N and regime in ('calm','ranging'):
                    high = max(x[0] for x in history)
                    low = min(x[1] for x in history)
                    slow = scout(c,history[0][2],max(top,high),min(bottom,low))
                    signal = strategist(slow,c,history[-1][2],high,low)
                history.append((top,bottom,c))
            chunk.clear()
        result.append((t,o,h,l,c,regime,signal,gap))
    return result


def horizon(now):
    # Last completely closed calendar month, never today's unfinished month.
    return (now.year-1,12) if now.month == 1 else (now.year,now.month-1)


FILTERS=HOME/'data'/'research-filters.json'


def assumptions(symbol):
    # A dated snapshot is only an estimate of past exchange filters.
    snapshot=json.loads(FILTERS.read_text())
    if snapshot['source']!=scanner.INFO:
        raise ValueError('Unexpected filter source')
    row,=[r for r in snapshot['rows'] if r['symbol']==symbol]
    spec=scanner.limits(row)
    spec['min_value']=max(spec['min_value'],R['minimum_order_usdt'])
    if symbol=='BTCUSDT':
        spec['step']=str(R['quantity_step_btc'])
    return dict(spec,source=snapshot['source'],received=snapshot['received'])


def signature():
    return hashlib.sha256(b''.join((HOME/p).read_bytes() for p in
                          ('team.py','lab.py','research.py','archive.py','scanner.py',
                           'rules.toml',FILTERS))).hexdigest()


def output(symbol):
    if symbol not in PAIRS:
        raise ValueError('Unknown research pair')
    return OUT if symbol=='BTCUSDT' else OUT.with_name(f'intervals-{symbol}.json')


def matches(report,symbol):
    """Do not show a renamed, mixed or partial study under another pair."""
    try:
        if report.get('symbol','BTCUSDT')!=symbol:
            return False
        end,n=report['through']
        start=archive.FIRST_YEAR.get(symbol,2019)
        if not start<end or not 1<=n<=12 or (end,n)>horizon(datetime.now(UTC)):
            return False
        urls=[archive.url_for(symbol,m) for year in range(start,end+1)
              for m in archive.months(year)[:n if year==end else 12]]
        expected=[(year,n if year==end else 12,i) for year in range(start+1,end+1) for i in INTERVALS]
        return (urls==[s['url'] for s in report['sources']] and
                expected==[(r['year'],r['months'],r['interval']) for r in report['results']])
    except (ValueError,TypeError,KeyError,AttributeError):
        return False


def run_pair(symbol):
    path=output(symbol)
    year_end,month_end=horizon(datetime.now(UTC))
    version=signature()
    if path.exists():
        try:
            prior=json.loads(path.read_text())
            if (matches(prior,symbol) and prior['through']==[year_end,month_end]
                    and prior.get('version')==version):
                # Cached calculations still require the exact verified source set.
                for source in prior['sources']:
                    if archive.verify(archive.ROOT/source['url'].rsplit('/',1)[1])!=source:
                        raise ValueError('Archive changed')
                return prior
        except ValueError:
            pass
    archive.prepare(symbol,year_end,month_end)
    filters=assumptions(symbol)
    # Retain the original BTC arithmetic for exact reconciliation with the exam.
    spec=None if symbol=='BTCUSDT' else filters
    first=archive.FIRST_YEAR.get(symbol,2019)
    sources,gaps,results,training=[],[],[],{}
    for year in range(first,year_end+1):
        n=month_end if year==year_end else 12
        chosen={m:lab.select(samples) for m,samples in training.items()}
        bars,_=lab.market(year,sources,gaps,n,symbol=symbol)
        for m in INTERVALS:
            series=resignal(bars,m)
            if year>first:
                score=lab.simulate(series,chosen[m],spec=spec)
                results.append(dict(interval=m,year=year,months=n,**score,train=year-1,
                                    training=training[m],passed=passes(score['net'],score['dd'])))
            if year<year_end:
                training[m]=[lab.simulate(series,s,spec=spec) for s in lab.STOPS]
            del series
        del bars
        print('Research complete',symbol,year,flush=True)
    report=dict(symbol=symbol,version=version,through=[year_end,month_end],filters=filters,
                created=utc(datetime.now(UTC).timestamp()),results=results,sources=sources,gaps=gaps)
    if not matches(report,symbol):
        raise ValueError('Incomplete research')
    tmp=path.with_suffix('.tmp')
    tmp.write_text(json.dumps(report,indent=2,allow_nan=False)+'\n')
    tmp.replace(path)
    return report


def run():
    """Keep the original BTC report for the nightly review and refresh each independent study."""
    studies={}
    for symbol in PAIRS:
        try:
            report=run_pair(symbol)
            studies[symbol]={k:report[k] for k in ('results','created','through')}
        except (OSError,ValueError,KeyError,zipfile.BadZipFile) as exc:
            print('Research unavailable',symbol,str(exc),flush=True)
    if 'BTCUSDT' not in studies:
        raise ValueError('Reference study unavailable')
    return dict(studies['BTCUSDT'],studies=studies)


def summary(data):
    lines=['## Historical tests by pair','',
           'Binance Spot estimates after fees and slippage. Each year and pair starts with a separate 20 USDT. Each interval uses the preceding full year for that pair to choose the stop. Exits use one-minute candles. Partial periods are not annualized.',
           '', 'Order sizes use the saved Binance filter snapshot as a historical estimate and a minimum of 5 USDT. The original BTC study retains its configured quantity step. Results with gaps during open positions are uncertain. No settings changed.']
    studies=data.get('studies',{'BTCUSDT':data})
    for symbol in PAIRS:
        if symbol not in studies:
            lines.append(f'\n{symbol} results unavailable. No other pair can substitute.')
            continue
        study=studies[symbol]
        lines.extend(['',f"### {symbol} · calculated {study['created']}",'',
            f"[Binance archives, UTC retrieval times, checksums and gaps]({output(symbol).name})",'',
            '| Period UTC | Entry | Trades | Losing trades | Net return | Peak decline | Exposure gaps | Pass |',
            '|---|---:|---:|---:|---:|---:|---:|---|'])
        for r in study['results']:
            lines.append(f"| {r['year']} Jan–{r['months']:02} | {r['interval']} min | {r['trades']} | {r.get('losses','—')} | {r['net']:.2f}% | {r['dd']:.2f}% | {r['exposed_gaps']} | {'Yes' if r['passed'] else 'No'} |")
    return '\n'.join(lines)


if __name__ == '__main__':
    text=summary(run())
    OUT.with_suffix('.md').write_text(text+'\n')
    print(text)

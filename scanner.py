"""Concurrent Spot scan, same-minute comparison, one research candidate."""
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal, ROUND_DOWN
import json
import math
import time
from urllib.parse import urlencode

import broker
from team import A, BUY, SELL, HOME, N, PAIRS, R, RISK, S, utc

QUERY = urlencode({'symbols':json.dumps(PAIRS,separators=(',',':'))})
INFO = broker.PUBLIC+'exchangeInfo?'+QUERY
QUOTES = broker.PUBLIC+'ticker/bookTicker?'+QUERY
SIGNAL_AGE = 30


def feed(symbol):
    if symbol not in PAIRS:
        raise ValueError('Unknown symbol')
    return broker.PUBLIC+f'klines?symbol={symbol}&interval=1m&limit={N+2}'


def limits(row):
    if (row['symbol'] not in PAIRS or row['status']!='TRADING'
            or row['quoteAsset']!='USDT' or row['isSpotTradingAllowed'] is not True):
        raise ValueError('Spot unavailable')
    fields={f['filterType']:f for f in row['filters']}
    lot=fields['LOT_SIZE']
    market=fields.get('MARKET_LOT_SIZE',{})
    value=fields.get('NOTIONAL') or fields['MIN_NOTIONAL']
    steps=[Decimal(lot['stepSize']),Decimal(market.get('stepSize','0'))]
    step=max(steps)
    if not step.is_finite() or step<=0 or any(x>0 and step%x for x in steps):
        raise ValueError('Incompatible steps')
    maximum=float(lot['maxQty'])
    market_max=float(market.get('maxQty',0))
    spec=dict(step=str(step),minimum=max(float(lot['minQty']),float(market.get('minQty',0))),
              maximum=min(maximum,market_max) if market_max>0 else maximum,
              min_value=float(value['minNotional']),max_value=float(value.get('maxNotional',1e30)))
    if not all(math.isfinite(float(x)) and float(x)>0 for x in spec.values()):
        raise ValueError('Bad filters')
    return spec


def paper_size(cash,ask,stop,spec):
    if not all(math.isfinite(x) and x>0 for x in (cash,ask,stop)) or stop>=ask:
        return 0
    units=min(cash/(ask*BUY),cash*RISK/(ask*BUY-stop*SELL),spec['maximum'],spec['max_value']/ask)
    step=Decimal(spec['step'])
    qty=float((Decimal(str(units))/step).to_integral_value(rounding=ROUND_DOWN)*step)
    if (not spec['minimum']<=qty<=spec['maximum'] or qty*stop<spec['min_value']
            or qty*ask>spec['max_value'] or qty*ask*BUY>cash+1e-10
            or qty*(ask*BUY-stop*SELL)>cash*RISK+1e-10):
        return 0
    return qty


def executable(cash,book,trigger,spec):
    bid,ask=book['bid'],book['ask']
    if not all(math.isfinite(book[k]) and book[k]>0 for k in ('bid','ask','bid_qty','ask_qty')) or bid>=ask:
        return 0,'Invalid book'
    if (ask/bid-1)*100>A['maximum_spread_percent']:
        return 0,'Spread too wide'
    if bid<trigger:
        return 0,'Price fell below trigger'
    stop=ask*(1-max(R['stop_candidates_percent'])/100)
    qty=paper_size(cash,ask,stop,spec)
    if not qty or bid<=stop:
        return 0,'Size outside limits'
    if qty>min(book['ask_qty'],book['bid_qty']):
        return 0,'Insufficient top-of-book size'
    return qty,'Eligible'


def evaluate(item,quote,spec,cash):
    """Measure confirmation in basis points after quoted spread and estimated costs."""
    book={k:float(quote[field]) for k,field in (
        ('bid','bidPrice'),('ask','askPrice'),('bid_qty','bidQty'),('ask_qty','askQty'))}
    if not all(math.isfinite(v) and v>0 for v in book.values()) or book['ask']<=book['bid']:
        raise ValueError('Bad book')
    item.update(limits=spec,book=book,spread_bps=10000*(book['ask']/book['bid']-1))
    if item['regime'] not in ('calm','ranging'):
        item['reason']='Defensive regime'
        return
    if item['signal']=='wait':
        item['reason']='No setup'
        return
    high,low=item['prior_high'],item['prior_low']
    if (item['regime'],item['signal'])==('calm','breakout'):
        trigger=high
    elif (item['regime'],item['signal'])==('ranging','rebound'):
        trigger=low+(high-low)*R['range_rebound_fraction']
    else:
        item['reason']='Signal mismatch'
        return
    if not low<=trigger<=item['close']:
        item['reason']='Unconfirmed signal'
        return
    qty,reason=executable(cash,book,trigger,spec)
    item.update(quantity=qty,trigger=trigger,reason=reason)
    if qty:
        confirmation=(item['close']/trigger-1)*10000
        friction=(book['ask']*BUY/(book['bid']*SELL)-1)*10000
        item.update(confirmation_bps=confirmation,cost_bps=friction,score=confirmation-friction)


def rank(rows):
    choices=[x for x in rows if x.get('reason')=='Eligible' and math.isfinite(x['score'])]
    choices.sort(key=lambda x:(-x['score'],x['spread_bps'],x['symbol']))
    for i,item in enumerate(choices,1):
        item['rank']=i
    return choices[0]['symbol'] if choices else None


def scan(classify,unsettled):
    # Check market availability first. Never reuse stale or missing filters.
    info={r['symbol']:r for r in broker.get_json(INFO)['symbols']}
    with ThreadPoolExecutor(max_workers=6) as pool:
        downloads={sym:pool.submit(broker.get_json,feed(sym)) for sym in PAIRS}
    before=time.time()
    quotes={q['symbol']:q for q in broker.get_json(QUOTES)}
    received=time.time()
    server=broker.get_json(broker.PUBLIC+'time')['serverTime']/1000
    now=time.time()
    if not 0<=received-before<=now-before<=5 or not abs(now-server)<=S['maximum_clock_error_seconds']:
        raise ValueError('Quote timing')
    close_time=int(min(now,server)//60)*60
    cash=A['starting_usdt']
    rows=[]
    for symbol in PAIRS:
        item=dict(symbol=symbol,source=feed(symbol),signal='wait',regime='unknown')
        try:
            item.update(classify(downloads[symbol].result(),now,server))
            if item['closed']!=utc(close_time):
                raise ValueError('Different minute')
            evaluate(item,quotes[symbol],limits(info[symbol]),cash)
            if item['age']>SIGNAL_AGE:
                item['reason']='Late scan'
            if unsettled or (HOME/'STOP').exists():
                item['reason']='Safety hold'
        except Exception as exc:
            item.update(regime='unknown',signal='wait',reason='Unavailable',warning=type(exc).__name__)
        item.update(broker.pilot(age=item.get('age',-1),skew=now-server,regime=item['regime'],
                                 equity=cash,day_open=cash,peak=cash,unsettled=unsettled))
        rows.append(item)
    winner=rank(rows)
    # The reference is only a display fallback. Never promote it to a signal.
    ref=next((r for r in rows if r['symbol']==winner),None) or next((r for r in rows if 'warning' not in r),rows[0])
    result=dict(ref,markets=rows,selected=winner,observed=utc(now),quote_received=utc(received),
                quote_source=QUOTES,filter_source=INFO,scan_closed=utc(close_time))
    if not winner:
        result['signal']='wait'
    return result

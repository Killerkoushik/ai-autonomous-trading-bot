"""Read only local data for the desktop. Never stream credentials or arbitrary files."""
from datetime import datetime, UTC
import csv
import gzip
import json
import math
import time
from contextlib import closing

from coordinator import REPORTS, describe
import journal
import research
from team import A, S, T, HOME, PAIRS, utc


def recent(db, now):
    checks = [x for x in journal.events(db,int(now)-86400) if 'regime' in x]
    last = checks[-1] if checks else {}
    symbol=last.get('symbol',A['pair'])
    points = {}
    for e in checks:
        if 'markets' in e:
            e=next((r for r in e['markets'] if r['symbol']==symbol and not r.get('warning')),{})
        elif symbol!=A['pair']:
            continue
        if e.get('closed') and math.isfinite(e['close']) and e['close']>0:
            stamp = int(datetime.fromisoformat(e['closed']).timestamp())
            if stamp <= now:
                points[stamp] = e['close']
    fresh = bool(points and last.get('closed') == utc(max(points))
                 and 0 <= now-max(points) <= S['maximum_price_age_seconds'])
    return dict(fresh=fresh, points=sorted(points.items()),checks=len(checks),
                warnings=sum('warning' in x for x in checks), incident=journal.unresolved(db),
                last=last, signals=sum(x.get('signal') in ('rebound','breakout') for x in checks),
                log=[{k:x.get(k) for k in ('closed','close','symbol','selected','signal','regime','warning','observed')} for x in checks[-100:][::-1]], brief=describe(db))


def read(name):
    try:
        return (REPORTS/name).read_text()
    except OSError:
        return ''


def report(name):
    try:
        data = json.loads(read(name))
        return data if isinstance(data,dict) else {}
    except ValueError:
        return {}


def studies():
    """Only send display fields from complete, symbol-specific reports to WebKit."""
    result={}
    try:
        version=research.signature()
    except OSError:
        return {}
    fields=('year','months','interval','stop','net','dd','trades','losses','exposed_gaps')
    for symbol in PAIRS:
        study=report(research.output(symbol).name)
        if study.get('version')!=version or not research.matches(study,symbol):
            continue
        try:
            rows=[]
            for item in study['results']:
                row={key:item[key] for key in fields}
                if (not all(math.isfinite(v) for v in row.values()) or row['dd']<0
                        or not 0<=row['losses']<=row['trades'] or row['exposed_gaps']<0
                        or item['train']!=row['year']-1 or item['passed'] is not False):
                    raise ValueError('Invalid historical results')
                row['shutdown']=bool(item['shutdown'])
                rows.append(row)
            result[symbol]=dict(created=study['created'],results=rows,
                                step=study['filters']['step'],filtersAt=study['filters']['received'])
        except (ValueError,TypeError,KeyError,OverflowError):
            continue
    return result


def snapshot():
    now = time.time()
    try:
        with closing(journal.connect()) as db:
            reading = recent(db,now)
    except Exception:
        reading = dict(fresh=False,points=[],checks=0,warnings=0,incident=True,last={},
                       signals=0,log=[],brief='The journal is unavailable. Orders remain locked.')
    review = report('review-run.json')
    exam = report('evidence.json')
    return dict(**reading, now=now,watchlist=PAIRS, capital=A['starting_usdt'], risk=S, schedule=T,
                stopped=(HOME/'STOP').exists(),review=review,exam=exam.get('periods',[]),
                studies=studies(),daily=read('daily.md'),notes=read('improvements.md'))


def ledger():
    with gzip.open(REPORTS/'estimated-trades.csv.gz','rt') as f:
        return list(csv.DictReader(f))[::-1]

"""Fetch verified Binance Spot candles. Refuse partial or corrupt archives."""
import concurrent.futures
import datetime as dt
import hashlib
import json
import re
import time
import zipfile
from pathlib import Path
from urllib.request import urlopen
from urllib.error import HTTPError

from team import PAIRS

ROOT = Path(__file__).resolve().parent / 'data'
BASE = 'https://data.binance.vision/data/spot/monthly/klines/'
# First January-to-December training windows, excluding partial listing years.
FIRST_YEAR = {'SOLUSDT': 2021, 'DOGEUSDT': 2020}


def url_for(symbol,month):
    if symbol not in PAIRS or not re.fullmatch(r'[0-9]{4}-(0[1-9]|1[0-2])',month):
        raise ValueError('Invalid archive request')
    return f'{BASE}{symbol}/1m/{symbol}-1m-{month}.zip'


def fetch(url):
    for attempt in range(3):
        try:
            with urlopen(url, timeout=35) as response:
                return response.read()
        except OSError as exc:
            if attempt == 2 or (isinstance(exc,HTTPError) and exc.code < 500):
                raise
            time.sleep(2 ** attempt)


def verify(path):
    meta = json.loads(path.with_suffix('.json').read_text())
    symbol,month=path.stem.split('-1m-')
    if meta['url'] != url_for(symbol,month) or hashlib.sha256(path.read_bytes()).hexdigest() != meta['sha256']:
        raise ValueError(f'Archive checksum failure {path.name}')
    return meta


def download(month,symbol='BTCUSDT'):
    url=url_for(symbol,month)
    path = ROOT / f'{symbol}-1m-{month}.zip'
    if path.exists() and path.with_suffix('.json').exists():
        verify(path)
        return
    digest, name = fetch(url + '.CHECKSUM').decode().split()
    data = fetch(url)
    if name.lstrip('*') != path.name or hashlib.sha256(data).hexdigest() != digest:
        raise ValueError('Bad checksum ' + month)
    path.write_bytes(data)
    with zipfile.ZipFile(path) as zf:
        if zf.namelist() != [path.stem + '.csv'] or zf.testzip() is not None:
            raise ValueError('Bad ZIP ' + month)
    meta = dict(url=url, sha256=digest, retrieved_utc=dt.datetime.now(dt.UTC).isoformat())
    path.with_suffix('.json').write_text(json.dumps(meta) + '\n')
    print('Verified', symbol, month, flush=True)


def months(year):
    return [f'{year}-{month:02}' for month in range(1, 13)]


def prepare(symbol,year_end,month_end):
    months_needed=[month for year in range(FIRST_YEAR.get(symbol,2019),year_end+1)
                   for month in months(year)[:month_end if year==year_end else 12]]
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        jobs={pool.submit(download,month,symbol):month for month in reversed(months_needed)}
        errors=[]
        for job in concurrent.futures.as_completed(jobs):
            if job.exception():
                errors.append((jobs[job],str(job.exception())))
    if errors:
        raise ValueError(f'{symbol} missing verified archives: {errors}')


if __name__ == '__main__':
    ROOT.mkdir(exist_ok=True)
    today=dt.datetime.now(dt.UTC).date()
    last=today.replace(day=1)-dt.timedelta(days=1)
    failures=[]
    for symbol in PAIRS:
        try:
            prepare(symbol,last.year,last.month)
        except ValueError as exc:
            failures.append(str(exc))
    if failures:
        raise SystemExit('\n'.join(failures))

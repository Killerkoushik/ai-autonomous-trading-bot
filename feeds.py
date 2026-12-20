"""Public Binance Spot quotes. Background workers never touch the study or database."""
import asyncio
from collections import deque
from concurrent.futures import Future
from email.utils import parsedate_to_datetime
import json
import math
import threading
import time
from urllib.error import HTTPError, URLError

from broker import PUBLIC, get_json
from team import PAIRS, S, utc

try:
    from websockets.legacy.client import connect
except ImportError:
    connect = None

STREAMS = {s.lower()+'@depth5': s for s in PAIRS}
STREAM_URL = 'wss://data-stream.binance.vision/stream?streams=' + '/'.join(STREAMS)
CLOCK = PUBLIC+'time'
MAX_BOOK_AGE = 3
MAX_CLOCK_AGE = 5
# Abandoned DNS/socket calls must not accumulate or write a late result into the study.
_slots = threading.BoundedSemaphore(2)


class UnchangedBook(ValueError):
    pass


class InvalidQuote(ValueError):
    """Only fixed, non-sensitive messages belong here."""


def cause(exc):
    if isinstance(exc, HTTPError):
        return 'HTTP '+str(exc.code)
    if isinstance(exc, URLError):
        return 'URLError / '+type(exc.reason).__name__
    if isinstance(exc, InvalidQuote):
        return str(exc)
    return type(exc).__name__


def bounded_read(read, url, timeout):
    """Enforce elapsed time even when name resolution or a socket outlasts its timeout."""
    if timeout <= 0 or not _slots.acquire(blocking=False):
        raise TimeoutError('Public read budget exhausted')
    result = Future()

    def worker():
        try:
            result.set_result(read(url, timeout=timeout))
        except Exception as exc:
            result.set_exception(exc)
        finally:
            _slots.release()

    threading.Thread(target=worker,daemon=True).start()
    return result.result(timeout=timeout)


def parse_book(raw, symbol, previous, received):
    try:
        bids,asks = raw['bids'][0],raw['asks'][0]
        if not all(isinstance(row,list) and len(row)==2 and
                   all(type(v) in (str,int,float) for v in row) for row in (bids,asks)):
            raise ValueError
        bid,bq = map(float,bids)
        ask,aq = map(float,asks)
        seq = raw['lastUpdateId']
    except (TypeError,ValueError,KeyError,IndexError,OverflowError) as exc:
        raise InvalidQuote('Malformed depth') from exc
    if (symbol not in PAIRS or type(seq) is not int or seq <= 0 or seq < previous
            or not all(math.isfinite(x) and x > 0 for x in (bid,bq,ask,aq)) or bid >= ask):
        raise InvalidQuote('Invalid depth or older update')
    if seq == previous:
        raise UnchangedBook('Repeated book')
    return dict(symbol=symbol,received=received,bid=bid,ask=ask,bid_qty=bq,ask_qty=aq,seq=seq)


class PriceFeed:
    """One combined connection, one latest snapshot per pair, and a separate time check."""
    def __init__(self):
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.books = {}
        self.clock = None
        self.resume_at = 0
        self.events = deque(maxlen=100)
        self.state = 'Connecting'
        self.threads = []
        self.loop = self.task = None

    def _note(self,reason,**details):
        self.events.append(dict(at=utc(time.time()),reason=reason,**details))

    def drain(self):
        with self.lock:
            events = list(self.events)
            self.events.clear()
            return events

    def ingest(self,frame,received):
        message = json.loads(frame)
        if not isinstance(message,dict) or not isinstance(message.get('stream'),str):
            raise InvalidQuote('Malformed stream message')
        stream = message['stream']
        symbol = STREAMS.get(stream)
        if not symbol:
            raise InvalidQuote('Unexpected stream')
        book = parse_book(message.get('data'),symbol,0,received)
        with self.lock:
            last = self.books.get(symbol)
            if last and book['seq'] < last['seq']:
                raise InvalidQuote('Stream update went backwards')
            if not last or book['seq'] > last['seq']:
                self.books[symbol] = book
            if self.state != 'Connected':
                self._note('WebSocket connected' if self.state=='Connecting' else 'WebSocket restored',
                           symbol=symbol,seq=book['seq'])
                self.state = 'Connected'
        return symbol

    def set_clock(self,started,received,server):
        with self.lock:
            if (not 0 <= received-started <= MAX_CLOCK_AGE or
                    not abs(received-server) <= S['maximum_clock_error_seconds']):
                self.clock = None
                raise InvalidQuote('Clock disagreement or delay')
            self.clock = (received,server)

    def quote(self,symbol,previous,earliest,now):
        with self.lock:
            book = self.books.get(symbol)
            if not book:
                return None,self.state if self.state!='Connected' else 'Waiting for pair'
            if not 0 <= now-book['received'] <= MAX_BOOK_AGE or book['received'] < earliest:
                return None,'Stale or pre-scan quote'
            if book['seq'] <= previous:
                return None,'Repeated or older update'
            if not self.clock or not 0 <= now-self.clock[0] <= MAX_CLOCK_AGE:
                return None,'No fresh clock check'
            checked,server = self.clock
            return dict(book,server=server,clock_checked=checked,transport='WebSocket',
                        source=STREAM_URL,stream=symbol.lower()+'@depth5'),None

    def rest_delay(self):
        with self.lock:
            return max(0,self.resume_at-time.monotonic())

    def defer_rest(self,exc):
        # A rate limit covers both depth and server time, across polling cycles.
        header = (exc.headers or {}).get('Retry-After')
        if exc.code not in (418,429) and header is None:
            return
        try:
            delay = int(header) if str(header).isdigit() else parsedate_to_datetime(header).timestamp()-time.time()
        except (TypeError,ValueError,OverflowError,AttributeError):
            delay = 3600 if exc.code==418 else 60
        with self.lock:
            self.resume_at = max(self.resume_at,time.monotonic()+max(1,min(86400,delay)))
            self._note('REST paused',cause=cause(exc),retry_seconds=round(self.resume_at-time.monotonic()))

    def _clock_loop(self):
        failed = False
        while not self.stop.is_set():
            delay = self.rest_delay()
            if delay:
                self.stop.wait(delay)
                continue
            started = time.time()
            try:
                server = get_json(CLOCK,timeout=2)['serverTime']/1000
                self.set_clock(started,time.time(),server)
            except Exception as exc:
                with self.lock:
                    self.clock = None
                    self._note('Clock check failed',source=CLOCK,cause=cause(exc),started=utc(started))
                failed = True
                if isinstance(exc,HTTPError):
                    self.defer_rest(exc)
            else:
                if failed:
                    with self.lock:
                        self._note('Clock check restored',source=CLOCK)
                failed = False
            self.stop.wait(2)

    async def listen(self):
        self.loop = asyncio.get_running_loop()
        self.task = asyncio.current_task()
        delay = 1
        while not self.stop.is_set():
            try:
                async with connect(STREAM_URL,open_timeout=5,close_timeout=1,
                                   ping_interval=20,ping_timeout=10,max_queue=16,max_size=32768) as ws:
                    last = dict.fromkeys(PAIRS,time.monotonic())
                    connected = time.monotonic()
                    try:
                        while not self.stop.is_set():
                            frame = await asyncio.wait_for(ws.recv(),timeout=5)
                            symbol = self.ingest(frame,time.time())
                            now = time.monotonic()
                            last[symbol] = now
                            if now-min(last.values()) > 8:
                                raise InvalidQuote('Missing pair updates')
                            if now-connected >= 15:
                                delay = 1
                    finally:
                        with self.lock:
                            self.books.clear()
                            self.state = 'Reconnecting'
            except Exception as exc:
                with self.lock:
                    self.state = 'Reconnecting'
                    self._note('WebSocket disconnected',cause=cause(exc),retry_seconds=delay,
                               stage='stream' if isinstance(exc,InvalidQuote) else 'connection')
                await asyncio.sleep(delay)
                delay = min(30,delay*2)

    def _stream_loop(self):
        try:
            asyncio.run(self.listen())
        except asyncio.CancelledError:
            pass

    def start(self):
        if connect is None:
            self.state = 'WebSocket library unavailable'
            self._note(self.state)
            return
        for fn in (self._stream_loop,self._clock_loop):
            thread = threading.Thread(target=fn,daemon=True)
            thread.start()
            self.threads.append(thread)

    def close(self):
        self.stop.set()
        if self.loop and self.task:
            try:
                self.loop.call_soon_threadsafe(self.task.cancel)
            except RuntimeError:
                pass  # Loop already closed.
        for thread in self.threads:
            thread.join(timeout=1)

import json
from pathlib import Path
import sqlite3
import time
from team import HOME


def connect(path=HOME/'state'/'journal.sqlite3'):
    db = sqlite3.connect(path, timeout=8)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS events (
            id INTEGER PRIMARY KEY, observed INTEGER NOT NULL, body TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS incidents (
            ref TEXT PRIMARY KEY, state TEXT NOT NULL, observed INTEGER NOT NULL);
        CREATE TABLE IF NOT EXISTS summaries (
            day TEXT PRIMARY KEY, body TEXT NOT NULL, status TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS events_time ON events(observed);
    """)
    return db


def log(db, event):
    with db:
        db.execute('INSERT INTO events(observed,body) VALUES(?,?)',
                   (int(time.time()),json.dumps(event, allow_nan=False)))


def incident(db, ref, state):
    """Latch every unexpected external order event. Never resubmit or assume a fill."""
    if state not in ('timeout','partial','missed stop','unexpected'):
        raise ValueError('Unknown incident')
    with db:
        cursor = db.execute('INSERT OR IGNORE INTO incidents VALUES(?,?,?)',(ref,state,int(time.time())))
        new = bool(cursor.rowcount)
        db.execute('INSERT INTO events(observed,body) VALUES(?,?)',
                   (int(time.time()),json.dumps(dict(ref=ref,incident=state,duplicate=not new))))
    return new


def unresolved(db):
    return bool(db.execute('SELECT 1 FROM incidents LIMIT 1').fetchone())


def events(db, since):
    return [json.loads(r[0]) for r in db.execute(
        'SELECT body FROM events WHERE observed>=? ORDER BY id',(since,))]


def once(db, day, message, deliver):
    # Commit before sending. Ambiguous timeouts must not result in a second delivery.
    with db:
        row = db.execute("INSERT OR IGNORE INTO summaries VALUES(?,?,'pending')",(day,message))
    if not row.rowcount:
        return 'already recorded'
    try:
        state = deliver(message)
    except Exception:
        state = 'delivery unknown, check manually'
    with db:
        db.execute('UPDATE summaries SET status=? WHERE day=?',(state,day))
    return state

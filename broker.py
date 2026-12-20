"""Pilot has no order endpoint. Only read the signed Spot Testnet account."""
from decimal import Decimal
import hashlib
import hmac
import json
from pathlib import Path
import re
import time
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener

from team import CASH_REASON, N, S, shield, utc

PUBLIC = 'https://data-api.binance.vision/api/v3/'
FEED = PUBLIC + 'klines?symbol=BTCUSDT&interval=1m&limit=' + str(N+2)
TESTNET = 'https://testnet.binance.vision/api/v3/account'
PRIVATE = Path.home()/'.config'/'spot-observer'


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def get_json(request, *, timeout=10):
    with build_opener(NoRedirect).open(request, timeout=timeout) as response:
        return json.load(response)


def keyring():
    import gi
    gi.require_version('Secret','1')
    from gi.repository import Secret
    schema = Secret.Schema.new('local.spot.observer', Secret.SchemaFlags.NONE,
                               {'service':Secret.SchemaAttributeType.STRING})
    return Secret, schema


def private_pair(name):
    if not (PRIVATE/name).exists():
        return None
    secret, schema = keyring()
    pair = secret.password_lookup_sync(schema, {'service':name}, None)
    if not pair:
        raise ValueError('Keyring unavailable')
    return pair.splitlines()


def probe(pair):
    """Signed read only. Never return a raw response, key, URL or broker error."""
    key, secret = pair
    if not all(isinstance(x,str) and re.fullmatch(r'[A-Za-z0-9_-]{16,160}',x) for x in pair):
        return {'ok':False,'message':'Check both fields. Use an HMAC key from Spot Testnet.'}
    try:
        query = urlencode({'timestamp':int(time.time()*1000), 'recvWindow':5000})
        signature = hmac.new(secret.encode(),query.encode(),hashlib.sha256).hexdigest()
        response = get_json(Request(TESTNET+'?'+query+'&signature='+signature,
                                    headers={'X-MBX-APIKEY':key}))
        if (response.get('accountType') != 'SPOT' or response.get('canTrade') is not True
                or response.get('canWithdraw') is not False):
            return {'ok':False,'message':'The account check could not confirm Spot trading with withdrawals off. Keep using public data. Do not increase permissions.'}
        funds = next((x for x in response['balances'] if x['asset']=='USDT'),None)
        amount = Decimal(funds['free']) if funds else None
        if amount is not None and (not amount.is_finite() or amount < 0):
            raise ValueError()
        return {'ok':True,'message':'Testnet account verified. Orders remain locked.',
                'at':utc(time.time()),'free':str(amount) if amount is not None else None}
    except Exception:
        return {'ok':False,'message':'Testnet did not confirm this key. Check your connection, clock and account read access. Never use a live key.'}


def saved_account():
    try:
        pair = private_pair('spot-testnet')
        if pair:
            return probe(pair)
        return {'ok':False,'message':'Testnet disconnected'}
    except Exception:
        return {'ok':False,'message':'Unlock the desktop keyring to check Testnet.'}


def account_status():
    return saved_account()['message']


def store_private(name,pair):
    secret, schema = keyring()
    PRIVATE.mkdir(mode=0o700,parents=True,exist_ok=True)
    if not secret.password_store_sync(schema,{'service':name},secret.COLLECTION_DEFAULT,
                                      'Spot Observer '+name,'\n'.join(pair),None):
        raise RuntimeError('Keyring unavailable')
    (PRIVATE/name).touch(mode=0o600)


def enroll(pair,confirmed):
    if confirmed is not True:
        return {'ok':False,'message':'Confirm that this is a restricted Testnet key.'}
    result = probe(pair)
    if result['ok']:
        try:
            store_private('spot-testnet',pair)
        except Exception:
            return {'ok':False,'message':'Testnet responded, but setup could not finish. Unlock your desktop keyring and retry.'}
    return result


def telegram(message):
    pair = private_pair('telegram')
    if not pair:
        return 'local only'
    token, chat = pair
    if not re.fullmatch(r'\d+:[\w-]+',token) or not re.fullmatch(r'-?\d+',chat):
        raise ValueError('Invalid channel')
    body = urlencode({'chat_id':chat,'text':message}).encode()
    result = get_json(Request('https://api.telegram.org/bot'+token+'/sendMessage',data=body))
    return 'delivered' if result.get('ok') is True else 'delivery failed'


def pilot(**context):
    blocks = shield(**context)
    if CASH_REASON not in blocks or not S['research_only']:
        raise RuntimeError('Policy integrity failure. No order route.')
    return {'action':'blocked','reasons':blocks}

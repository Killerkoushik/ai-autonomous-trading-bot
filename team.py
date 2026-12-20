"""Deterministic rules shared between replay and the observation service."""
from datetime import UTC, datetime
from pathlib import Path
import math
import re
import tomllib

HOME = Path(__file__).resolve().parent
RULES = tomllib.loads((HOME / 'rules.toml').read_text())
A, S, R, T = (RULES[k] for k in ('account', 'safety', 'research', 'schedule'))
PAIRS = tuple(A['watchlist'])
REGIMES = ('calm', 'ranging', 'nervous', 'free fall')
CASH_REASON = 'USDT cash has 0% drawdown. A strictly smaller drawdown is impossible.'


def validate():
    if (not 1 <= len(PAIRS) <= 12 or len(set(PAIRS)) != len(PAIRS)
            or any(not re.fullmatch(r'[A-Z0-9]{2,16}USDT',p) for p in PAIRS)
            or not 0 < A['maximum_spread_percent'] <= 1):
        raise ValueError('Invalid Spot watchlist or spread limit')
    if (A['market'], A['pair'], A['minutes_per_candle'], A['benchmark'], A['leverage'],
            S['research_only'], S['require_permission_for_each_action'],
            S['require_smaller_drawdown_every_period'], S['require_better_return_every_period'],
            T['timezone'], T['channel'], R['funding_percent']) != (
            'Binance Spot', 'BTCUSDT', 1, 'USDT cash', 1, True, True, True, True, 'Asia/Kolkata', 'Telegram', 0):
        raise ValueError('Unsupported policy. Stop for review.')
    for k, ceiling in [('risk_per_trade_percent', 1), ('stop_for_day_percent', 3),
                       ('shutdown_drawdown_percent', 15), ('maximum_price_age_seconds', 90),
                       ('maximum_clock_error_seconds', 5)]:
        if not 0 < S[k] <= ceiling:
            raise ValueError(k)
    for val in [A['starting_usdt'], *R['stop_candidates_percent'],
                *(v for k, v in R.items() if k not in ('funding_percent','stop_candidates_percent'))]:
        if not math.isfinite(val) or val <= 0:
            raise ValueError('Invalid research setting')
    if not R['stop_candidates_percent'] or not 3 <= R['lookback_minutes'] <= 500:
        raise ValueError('Invalid search or window')
    for key in ('review_time','daily_message_time'):
        datetime.strptime(T[key], '%H:%M')


validate()
N = R['lookback_minutes']
FEE, SLIP, FUND = (R[k + '_percent'] / 100 for k in ('fee','slippage','funding'))
BUY = (1 + SLIP) * (1 + FEE + FUND)
SELL = (1 - SLIP) * (1 - FEE - FUND)
DAILY, LIMIT, RISK = (S[k] / 100 for k in ('stop_for_day_percent','shutdown_drawdown_percent','risk_per_trade_percent'))


def utc(t):
    return datetime.fromtimestamp(t, UTC).isoformat()


def candle(row):
    stamp = int(row[0])
    scale = 1000000 if stamp >= 10**15 else 1000
    t = stamp // scale
    o, h, l, c = map(float, row[1:5])
    if (stamp % (60 * scale) or int(row[6]) // scale != t + 59 or
            not all(map(math.isfinite, (o,h,l,c))) or not 0 < l <= min(o,c) <= max(o,c) <= h):
        raise ValueError('Bad candle')
    return (t, o, h, l, c)


def scout(close, first, high, low):
    if close <= high * (1 - R['free_fall_from_high_percent']/100):
        return 'free fall'
    if high >= low * (1 + R['nervous_range_percent']/100):
        return 'nervous'
    if close >= first * (1 + R['calm_uptrend_percent']/100):
        return 'calm'
    return 'ranging'


def strategist(regime, close, previous, high, low):
    if regime == 'calm' and close > high:
        return 'breakout'
    if (regime == 'ranging' and high >= low * (1 + R['minimum_range_percent']/100)
            and previous < low + (high-low)*R['range_rebound_fraction'] <= close):
        return 'rebound'
    return 'wait'


def quantity(cash, price, stop):
    if not (0 < stop < price and 0 < cash < math.inf and price < math.inf):
        return 0
    step = R['quantity_step_btc']
    units = min(cash/(price*BUY), cash*RISK/(price*BUY-stop*SELL))
    qty = math.floor(units/step)*step
    return qty if qty*stop >= R['minimum_order_usdt'] else 0


def passes(net, drawdown):
    cash_return, cash_drawdown = 0.0, 0.0
    if not math.isfinite(net) or not math.isfinite(drawdown) or drawdown < 0:
        return False
    return net > cash_return and drawdown < cash_drawdown


def shield(*, age, skew, regime, equity, day_open, peak, stop=None, price=None,
           size=None, approved=False, unsettled=False, missed=False):
    reasons = []
    if S['kill_switch'] or (HOME/'STOP').exists():
        reasons.append('Kill switch on')
    if not 0 <= age <= S['maximum_price_age_seconds']:
        reasons.append('Stale or future price')
    if not abs(skew) <= S['maximum_clock_error_seconds']:
        reasons.append('Clock disagreement')
    if regime not in ('calm','ranging'):
        reasons.append('Unsafe or unknown regime')
    if not (0 < equity <= peak and 0 < day_open <= peak < math.inf):
        reasons.append('Invalid balance')
    if equity <= day_open*(1-DAILY):
        reasons.append('Day stopped')
    if equity <= peak*(1-LIMIT):
        reasons.append('Shutdown')
    if missed:
        reasons.append('Stop missed')
    if unsettled:
        reasons.append('Unresolved order')
    if size is not None and not (price and stop and 0 < size <= quantity(equity,price,stop)):
        reasons.append('Size or stop invalid')
    if not approved:
        reasons.append('No specific permission')
    reasons.append(CASH_REASON)
    return tuple(reasons)

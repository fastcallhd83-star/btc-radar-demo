"""Demo-only server-side port of ORIGINAL_BTC_Radar_Adaptive_TP1.html.
Does not place exchange orders. Render Free sleeps when idle, and storage is ephemeral.
"""
from __future__ import annotations

import json
import os
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse

HOSTS = ('https://fapi.binance.com',)
BACKOFF_UNTIL = 0.0
BACKOFF_SECONDS = 300
HERE = Path(__file__).resolve().parent
INTERVAL = 10
LOCK = threading.RLock()
state = {
    'running': True, 'balance': 250.0, 'wins': 0, 'trades': 0,
    'position': None, 'last': 0.0, 'seen': None, 'day': '', 'base': 250.0,
    'scans': 0, 'last_scan_utc': None, 'status': 'Starting demo scanner',
    'signal': 'WAIT', 'long_score': 0, 'short_score': 0, 'score': 0,
    'reason': 'Waiting for scanner', 'indicators': '', 'metrics': [],
    'bars': [], 'activity': [], 'recent_trades': [], 'last_success_utc': None,
    'warning': 'Paper trading only. Render Free may sleep. State resets after restart.',
}


def utc_iso():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


def record(message):
    state['activity'].insert(0, f'{utc_iso()} {message}')
    state['activity'] = state['activity'][:100]


def ema(arr, n):
    v = arr[0]
    out = []
    weight = 2.0 / (n + 1)
    for x in arr:
        v = x * weight + v * (1 - weight)
        out.append(v)
    return out


def market(interval='5m'):
    global BACKOFF_UNTIL, BACKOFF_SECONDS
    if time.monotonic() < BACKOFF_UNTIL:
        raise RuntimeError('Binance cooldown: retry in %d seconds' % (BACKOFF_UNTIL-time.monotonic()))
    errors = []
    now_ms = time.time() * 1000
    stale_ms = {'1h': 3660000, '15m': 960000, '5m': 360000}[interval]
    for host in HOSTS:
        try:
            with urllib.request.urlopen(
                urllib.request.Request(
                    f'{host}/fapi/v1/klines?symbol=BTCUSDT&interval={interval}&limit=150',
                    headers={'User-Agent': 'BTC-Radar-Paper-Demo/1.0', 'Accept': 'application/json'},
                ), timeout=7,
            ) as res:
                arr = json.load(res)
            if not isinstance(arr, list) or len(arr) < 60 or now_ms - int(arr[-1][0]) > stale_ms:
                raise ValueError('Invalid or stale candles')
            return arr
        except (urllib.error.URLError, TimeoutError, ValueError, OSError, KeyError) as exc:
            if isinstance(exc, urllib.error.HTTPError) and exc.code in (418, 429):
                retry = exc.headers.get('Retry-After', '') if exc.headers else ''
                delay = max(BACKOFF_SECONDS, int(retry) if retry.isdigit() else 0, 900 if exc.code == 418 else 60)
                BACKOFF_UNTIL = time.monotonic() + delay
                BACKOFF_SECONDS = min(86400, max(delay * 2, BACKOFF_SECONDS))
                print(f'Binance HTTP {exc.code}: pausing requests for {delay}s', flush=True)
                raise RuntimeError(f'Binance HTTP {exc.code}: cooldown {delay}s') from exc
            detail = f'HTTP {exc.code}' if isinstance(exc, urllib.error.HTTPError) else type(exc).__name__
            errors.append(f'{host.split("//")[1]}: {detail}')
            print(f'Binance {interval}: {errors[-1]}', flush=True)
    raise RuntimeError('All Binance Futures hosts unavailable: ' + ' | '.join(errors))


def pnl(price):
    p = state['position']
    return p['side'] * p['qty'] * (price - p['entry']) - p['qty'] * price * 0.0005 if p else 0.0


def close(price, reason):
    p = state['position']
    if not p:
        return
    v = pnl(price)
    state['balance'] += v
    state['trades'] += 1
    if v - p['qty'] * p['entry'] * 0.0005 > 0:
        state['wins'] += 1
    net = v - p['qty'] * p['entry'] * 0.0005
    state['recent_trades'].insert(0, {
        'side': 'LONG' if p['side'] == 1 else 'SHORT',
        'entry': p['entry'], 'exit': price, 'qty': p['qty'],
        'net_pnl': net, 'reason': reason, 'closed_at_utc': utc_iso(),
    })
    state['recent_trades'] = state['recent_trades'][:50]
    record(f'{reason} ${v:.2f} (net including entry fee: ${net:.2f})')
    state['position'] = None


def trend(rows):
    prices = [float(k[4]) for k in rows if float(k[6]) < time.time() * 1000]
    if len(prices) < 50:
        return 0
    diff = ema(prices, 20)[-1] - ema(prices, 50)[-1]
    return (diff > 0) - (diff < 0)


def run_scan(a, h, q):
    """Preserve original JS indicator weights, filters, entry and exit thresholds."""
    now_ms = time.time() * 1000
    last = float(a[-1][4])
    b = [k for k in a if float(k[6]) < now_ms]
    if len(b) < 60:
        raise ValueError('Not enough closed 5m candles')
    v = [float(k[4]) for k in b]
    e = ema(v, 9)[-1]
    f = ema(v, 21)[-1]
    ema12, ema26 = ema(v, 12), ema(v, 26)
    m = [x-y for x, y in zip(ema12, ema26)]
    mac = m[-1] - ema(m, 9)[-1]
    diff = [v[i] - v[i-1] for i in range(len(v)-14, len(v))]
    up = sum(max(x, 0) for x in diff)
    dn = sum(max(-x, 0) for x in diff)
    rsi = 100 * up / (up + dn) if (up + dn) else 50
    vol_avg = sum(float(k[5]) for k in b[-21:-1]) / 20 or 1
    vol = float(b[-1][5]) / vol_avg
    breakout = (1 if v[-1] > max(float(k[2]) for k in b[-11:-1])
                else -1 if v[-1] < min(float(k[3]) for k in b[-11:-1]) else 0)
    hourly = trend(h)
    quarter = trend(q)
    atr = sum(max(float(k[2])-float(k[3]),
                  abs(float(k[2])-float(b[len(b)-15+i][4])),
                  abs(float(k[3])-float(b[len(b)-15+i][4])))
              for i, k in enumerate(b[-14:])) / 14 / v[-1]
    sg = lambda x: (x > 0) - (x < 0)
    votes = [hourly, quarter, sg(e-f), sg(mac),
             1 if 52 < rsi < 72 else -1 if 28 < rsi < 48 else 0,
             breakout, sg(v[-1] - v[-2]) if vol >= 1.15 else 0]
    weights = [25, 20, 15, 10, 10, 10, 10]
    L = sum(w for x, w in zip(votes, weights) if x == 1)
    S = sum(w for x, w in zip(votes, weights) if x == -1)
    score = max(L, S)
    candidate = 1 if L > S else -1
    vol_ok = 0.0005 <= atr <= 0.005
    side = candidate if score >= 80 and hourly == candidate and quarter == candidate and vol_ok else 0
    reason = ('Confirmed multi-timeframe setup' if side else
              'WAIT: volatility outside range' if not vol_ok else
              'WAIT: higher timeframes disagree' if hourly != quarter else
              'WAIT: score or trend confirmation insufficient')

    with LOCK:
        state['last'] = last
        state['long_score'] = L
        state['short_score'] = S
        state['score'] = score
        state['reason'] = reason
        state['metrics'] = [
            {'name': n, 'vote': 'LONG' if x == 1 else 'SHORT' if x == -1 else 'NEUTRAL'}
            for n, x in zip(['1H trend', '15m trend', '5m trend', 'Momentum', 'RSI', 'Breakout', 'Volume'], votes)
        ]
        state['indicators'] = f'RSI {rsi:.1f} | EMA9 {e:.1f} | EMA21 {f:.1f} | MACD hist {mac:.2f}'
        state['bars'] = [[float(k[i]) for i in (0, 1, 2, 3, 4)] for k in a[-50:]]
        state['scans'] += 1
        state['day'] = datetime.now(timezone.utc).strftime('%Y-%m-%d') if not state['day'] else state['day']
        today = datetime.now(timezone.utc).strftime('%Y-%m-%d')
        if state['day'] != today:
            state['day'] = today
            state['base'] = state['balance'] + pnl(last)
        if state['position']:
            p = state['position']
            move = p['side'] * (last / p['entry'] - 1)
            if move <= -0.005 or move >= 0.01 or state['balance'] + pnl(last) <= state['base'] * 0.97:
                close(last, 'EXIT')
        t = int(b[-1][0])
        if t != state['seen']:
            state['seen'] = t
            if not state['position'] and side and state['balance'] > 0 and state['balance'] > state['base'] * 0.97:
                qty = min(state['balance'] * 0.01 / 0.006, state['balance'] * 2) / last
                state['balance'] -= qty * last * 0.0005
                state['position'] = {'side': side, 'qty': qty, 'entry': last}
                record(f'{"LONG" if side == 1 else "SHORT"} @ {last:.2f}')
        state['signal'] = ('LONG ACTIVE' if state['position']['side'] == 1 else 'SHORT ACTIVE') if state['position'] else ('LONG' if side == 1 else 'SHORT' if side == -1 else 'WAIT')
        state['status'] = 'LIVE DATA'
        state['last_scan_utc'] = utc_iso()
        state['last_success_utc'] = state['last_scan_utc']


def scanner_loop():
    while True:
        started = time.monotonic()
        try:
            a = market('5m')
            h = market('1h')
            q = market('15m')
            run_scan(a, h, q)
            global BACKOFF_SECONDS
            BACKOFF_SECONDS = 300
        except Exception as exc:
            with LOCK:
                state['status'] = 'OFFLINE: ' + str(exc)[:190] + ' — no new trades'
                state['signal'] = 'OFFLINE'
                state['last_scan_utc'] = utc_iso()
        time.sleep(max(1, (30 if state['signal'] == 'OFFLINE' else INTERVAL) - (time.monotonic() - started)))


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        path = urlparse(self.path).path
        if path in ('/', '/index.html'):
            content = (HERE / 'index.html').read_bytes()
            mime = 'text/html; charset=utf-8'
        elif path == '/api/state':
            with LOCK:
                data = {**state, 'position': dict(state['position']) if state['position'] else None}
                data['equity'] = state['balance'] + pnl(state['last'])
            content = json.dumps(data, separators=(',', ':')).encode()
            mime = 'application/json; charset=utf-8'
        elif path == '/healthz':
            content = b'ok'
            mime = 'text/plain; charset=utf-8'
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header('Content-Type', mime)
        self.send_header('Content-Length', str(len(content)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(content)

    def log_message(self, fmt, *args):
        if self.path != '/api/state':
            super().log_message(fmt, *args)


if __name__ == '__main__':
    threading.Thread(target=scanner_loop, daemon=True).start()
    port = int(os.environ.get('PORT', '10000'))
    print(f'Starting paper-trading only BTC Radar on port {port}', flush=True)
    ThreadingHTTPServer(('0.0.0.0', port), Handler).serve_forever()

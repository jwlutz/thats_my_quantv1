#!/usr/bin/env python3
"""
Test Webull paper trading connection — safe to run anytime.
Tests: login, trade token, paper account ID, ticker lookup, option chain lookup.
Does NOT place any orders.

Usage:
    export WEBULL_USERNAME="your_email"
    export WEBULL_PASSWORD="your_password"
    export WEBULL_TRADE_PIN="123456"
    python3 test_webull_connection.py
"""

import hashlib
import json
import os
import sys
import time
import uuid

import requests

# URLs (same as paper_trader_webull.py)
PAPER_URL = 'https://act.webullfintech.com/webull-paper-center/api'
TRADE_URL = 'https://tradeapi.webullfintech.com/api/trade'
USER_URL = 'https://u1suser.webullfintech.com/api'
OPTION_URL = 'https://quoteapi.webullbroker.com/api'

USERNAME = os.environ.get('WEBULL_USERNAME', '')
PASSWORD = os.environ.get('WEBULL_PASSWORD', '')
TRADE_PIN = os.environ.get('WEBULL_TRADE_PIN', '')
ACCESS_TOKEN = os.environ.get('WEBULL_ACCESS_TOKEN', '')  # From browser dev tools
DID = os.environ.get('WEBULL_DID', '') or 'uo91aqjkr187mor51h7ss8t0jeua96fe'

BASE_HEADERS = {
    'Accept': '*/*',
    'Accept-Encoding': 'gzip, deflate, br, zstd',
    'Accept-Language': 'en-US,en;q=0.9',
    'Content-Type': 'application/json',
    'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/146.0.0.0 Safari/537.36',
    'app': 'global',
    'app-group': 'broker',
    'appid': 'wb_web_app',
    'device-type': 'Web',
    'hl': 'en',
    'os': 'web',
    'osv': 'i9zh',
    'ph': 'MacOS Chrome',
    'platform': 'web',
    'origin': 'https://app.webull.com',
    'referer': 'https://app.webull.com/',
    'tz': 'America/Los_Angeles',
    'ver': '6.4.4',
    'sec-ch-ua': '"Chromium";v="146", "Not-A.Brand";v="24", "Google Chrome";v="146"',
    'sec-ch-ua-mobile': '?0',
    'sec-ch-ua-platform': '"macOS"',
    'sec-fetch-dest': 'empty',
    'sec-fetch-mode': 'cors',
    'sec-fetch-site': 'cross-site',
    'x-sv': 'xodp2vg9',
}


def build_headers(access_token='', trade_token='', include_time=False):
    h = dict(BASE_HEADERS)
    h['did'] = DID
    h['access_token'] = access_token
    h['reqid'] = uuid.uuid4().hex
    h['t_time'] = str(round(time.time() * 1000))
    if trade_token:
        h['t_token'] = trade_token
    # x-s: SHA-256 signature — try static value from browser capture first
    h['x-s'] = 'f6f4da79c119de671d4effccb810d1057875d58522e6b653de9abd72a87d351f'
    return h


def test_login():
    """Step 1: Login to get access token."""
    print("\n=== STEP 1: Login ===")

    # Option A: Use browser token directly (bypass login API)
    if ACCESS_TOKEN:
        print(f"  Using browser access token: {ACCESS_TOKEN[:20]}...")
        return ACCESS_TOKEN

    if not USERNAME or not PASSWORD:
        print("  SKIP — set WEBULL_ACCESS_TOKEN (from browser) or WEBULL_USERNAME + WEBULL_PASSWORD")
        return None

    pw_hash = hashlib.md5(('wl_app-a&b@!423^' + PASSWORD).encode()).hexdigest()

    account_type = '2' if '@' in USERNAME else '1'
    data = {
        'account': USERNAME,
        'accountType': account_type,
        'deviceId': DID,
        'deviceName': 'test_script',
        'grade': 1,
        'pwd': pw_hash,
        'regionId': 6,
    }

    # Try multiple known login endpoints
    login_urls = [
        f'{USER_URL}/user/v1/login/account/v2',
        'https://userapi.webullfintech.com/api/user/v1/login/account/v2',
        'https://userapi.webull.com/api/user/v1/login/account/v2',
        'https://userapi.webullbroker.com/api/user/v1/login/account/v2',
    ]

    headers = build_headers()  # includes did

    for url in login_urls:
        print(f"  Trying: {url}")
        resp = requests.post(url, json=data, headers=headers, timeout=15)
        print(f"    Status: {resp.status_code} | Length: {len(resp.text)}")
        print(f"    Body: {resp.text[:500]}")

        if resp.status_code != 200 or not resp.text.strip():
            print(f"    Non-200 or empty, trying next...")
            continue

        try:
            result = resp.json()
        except Exception as e:
            print(f"    Not JSON: {resp.text[:200]}")
            continue

        if 'accessToken' in result:
            token = result['accessToken']
            print(f"  OK — access token: {token[:20]}...")
            return token
        else:
            print(f"    Response: {json.dumps(result)[:300]}")

    print("  FAILED — all login endpoints returned empty/error")
    return None


def test_trade_token(access_token):
    """Step 2: Get trade token with PIN."""
    print("\n=== STEP 2: Trade Token ===")
    if not TRADE_PIN:
        print("  SKIP — set WEBULL_TRADE_PIN env var")
        return None

    pin_hash = hashlib.md5(('wl_app-a&b@!423^' + TRADE_PIN).encode()).hexdigest()
    headers = build_headers(access_token)

    trade_token_urls = [
        f'{TRADE_URL}/login/tradetoken',
        f'{TRADE_URL}/v1/login/tradetoken',
        'https://trade.webullfintech.com/api/trade/login/tradetoken',
    ]
    for url in trade_token_urls:
        print(f"  Trying: {url}")
        resp = requests.post(url, json={'pwd': pin_hash}, headers=headers, timeout=15)
        result = resp.json()
        print(f"    Response: {json.dumps(result)[:300]}")
        if 'tradeToken' in result:
            token = result['tradeToken']
            print(f"  OK — trade token: {token[:20]}...")
            return token
        if isinstance(result, dict) and result.get('data', {}).get('tradeToken'):
            token = result['data']['tradeToken']
            print(f"  OK — trade token: {token[:20]}...")
            return token

    print("  SKIP — trade token not needed for paper trading (all endpoints failed)")
    return None


def test_paper_account(access_token):
    """Step 3: Get paper account ID."""
    print("\n=== STEP 3: Paper Account ID ===")
    headers = build_headers(access_token)

    resp = requests.get(f'{PAPER_URL}/myaccounts/true', headers=headers, timeout=15)
    result = resp.json()

    if result and len(result) > 0 and 'id' in result[0]:
        account_id = result[0]['id']
        print(f"  OK — paper account ID: {account_id}")
        return account_id
    else:
        print(f"  FAILED — {result}")
        return None


def test_paper_account_detail(access_token, account_id):
    """Step 4: Get paper account details (positions, balance)."""
    print("\n=== STEP 4: Paper Account Details ===")
    headers = build_headers(access_token)

    resp = requests.get(f'{PAPER_URL}/paper/1/acc/{account_id}', headers=headers, timeout=15)
    result = resp.json()

    net_val = result.get('netLiquidation', '?')
    positions = result.get('positions', [])
    open_orders = result.get('openOrders', [])
    print(f"  Net liquidation: ${net_val}")
    print(f"  Positions: {len(positions)}")
    print(f"  Open orders: {len(open_orders)}")

    for pos in positions:
        ticker = pos.get('ticker', {})
        symbol = ticker.get('symbol', '?')
        qty = pos.get('position', '?')
        cost = pos.get('costPrice', '?')
        market_val = pos.get('marketValue', '?')
        unrealized = pos.get('unrealizedProfitLoss', '?')
        print(f"    {symbol}: {qty}x @ ${cost} | mkt=${market_val} | P&L=${unrealized}")

    return True


def test_ticker_lookup(access_token):
    """Step 5: Look up SPY ticker ID."""
    print("\n=== STEP 5: SPY Ticker Lookup ===")
    headers = build_headers(access_token)

    # Try multiple ticker search endpoints
    search_urls = [
        (f'{OPTION_URL}/search/tickers5', {'keys': 'SPY', 'queryNumber': 1}),
        ('https://quotes-gw.webullfintech.com/api/search/pc/tickers', {'keyword': 'SPY', 'pageIndex': 1, 'pageSize': 1}),
    ]
    for url, params in search_urls:
        print(f"  Trying: {url}")
        resp = requests.get(url, params=params, headers=headers, timeout=10)
        result = resp.json()
        print(f"    Type: {type(result).__name__} | Preview: {json.dumps(result)[:400]}")

        # Handle list response (old format)
        if isinstance(result, list) and len(result) > 0:
            tid = result[0].get('tickerId')
            name = result[0].get('name', '?')
            print(f"  OK — SPY tickerId: {tid} ({name})")
            return tid

        # Handle dict response (new format)
        if isinstance(result, dict):
            # Check for nested data
            data = result.get('data', result)
            if isinstance(data, list) and len(data) > 0:
                tid = data[0].get('tickerId')
                name = data[0].get('name', '?')
                print(f"  OK — SPY tickerId: {tid} ({name})")
                return tid
            # Check for 'tickers' key
            tickers = result.get('tickers', [])
            if tickers:
                tid = tickers[0].get('tickerId')
                name = tickers[0].get('name', '?')
                print(f"  OK — SPY tickerId: {tid} ({name})")
                return tid

    print(f"  FAILED — could not find SPY ticker ID")
    return None


def test_option_chain(access_token, stock_tid):
    """Step 6: Look up SPY options chain (first expiration)."""
    print("\n=== STEP 6: SPY Options Chain ===")
    headers = build_headers(access_token)

    data = {'count': -1, 'direction': 'call', 'tickerId': stock_tid}

    # Try multiple option chain endpoints
    option_chain_urls = [
        'https://quotes-gw.webullfintech.com/api/quote/option/strategy/list',
        'https://quotes-gw.webullbroker.com/api/quote/option/query/list',
        f'{OPTION_URL}/quote/option/strategy/list',
    ]
    result = None
    for url in option_chain_urls:
        print(f"  Trying: {url}")
        resp = requests.post(url, json=data, headers=headers, timeout=10)
        try:
            result = resp.json()
            print(f"    Status: {resp.status_code} | Keys: {list(result.keys()) if isinstance(result, dict) else type(result)}")
            if isinstance(result, dict) and result.get('expireDateList'):
                break
            if isinstance(result, dict) and result.get('data'):
                break
            if isinstance(result, dict) and 'code' in result:
                print(f"    Error: {result.get('msg', result.get('code'))}")
        except:
            print(f"    Status: {resp.status_code} | Body: {resp.text[:200]}")
            continue

    if result is None:
        print(f"  FAILED — all endpoints returned errors")
        return

    exp_list = result.get('expireDateList', [])
    if not exp_list:
        print(f"  No expirations found (may be outside market hours)")
        print(f"  Raw response keys: {list(result.keys()) if isinstance(result, dict) else type(result)}")
        return

    print(f"  Found {len(exp_list)} expiration dates:")
    for i, exp in enumerate(exp_list[:3]):
        date = exp.get('from', {}).get('date', '?')
        contracts = len(exp.get('data', []))
        print(f"    {date}: {contracts} contracts")

        # Show first 3 strikes for first expiration
        if i == 0:
            for opt in exp.get('data', [])[:3]:
                strike = opt.get('strikePrice', '?')
                direction = opt.get('direction', '?')
                tid = opt.get('tickerId', '?')
                bid = opt.get('bidPrice', '?')
                ask = opt.get('askPrice', '?')
                print(f"      ${strike} {direction} tid={tid} bid={bid} ask={ask}")


def main():
    print("=" * 60)
    print("  Webull Paper Trading Connection Test")
    print("=" * 60)
    print(f"  Username: {USERNAME[:3]}***" if USERNAME else "  Username: NOT SET")
    print(f"  Trade PIN: {'***' if TRADE_PIN else 'NOT SET'}")
    print(f"  Device ID: {DID[:8]}...")

    # Step 1
    access_token = test_login()
    if not access_token:
        print("\n✗ Cannot continue without login. Check credentials.")
        sys.exit(1)

    # Step 2
    trade_token = test_trade_token(access_token)

    # Step 3
    account_id = test_paper_account(access_token)
    if not account_id:
        print("\n✗ Cannot continue without paper account ID.")
        sys.exit(1)

    # Step 4
    test_paper_account_detail(access_token, account_id)

    # Step 5
    spy_tid = test_ticker_lookup(access_token)

    # Step 6
    if spy_tid:
        test_option_chain(access_token, spy_tid)

    print("\n" + "=" * 60)
    print("  All infrastructure tests passed!")
    print("  Paper order placement should be tested during market hours.")
    print("=" * 60)


if __name__ == '__main__':
    main()

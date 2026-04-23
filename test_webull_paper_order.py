#!/usr/bin/env python3
"""
Test Webull paper trading order placement.
Places a single SPY option order (far OTM, will fill at pennies in paper).

Usage:
    export WEBULL_ACCESS_TOKEN="your_token"
    /usr/bin/python3 test_webull_paper_order.py
"""

import hashlib
import json
import os
import sys
import time
import uuid

import requests

ACCESS_TOKEN = os.environ.get('WEBULL_ACCESS_TOKEN', '')
DID = os.environ.get('WEBULL_DID', '') or 'uo91aqjkr187mor51h7ss8t0jeua96fe'

PAPER_URL = 'https://act.webullfintech.com/webull-paper-center/api'
QUOTE_URL = 'https://quotes-gw.webullfintech.com/api'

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
}


def build_headers():
    h = dict(BASE_HEADERS)
    h['did'] = DID
    h['access_token'] = ACCESS_TOKEN
    h['reqid'] = uuid.uuid4().hex
    h['t_time'] = str(round(time.time() * 1000))
    return h


def get_paper_account_id():
    print("\n=== Getting paper account ID ===")
    resp = requests.get(f'{PAPER_URL}/myaccounts/true', headers=build_headers(), timeout=15)
    result = resp.json()
    if result and len(result) > 0:
        acct_id = result[0]['id']
        print(f"  Paper account: {acct_id}")
        return acct_id
    print(f"  FAILED: {result}")
    return None


def get_spy_ticker_id():
    print("\n=== Looking up SPY ticker ID ===")
    resp = requests.get(f'{QUOTE_URL}/search/pc/tickers',
                        params={'keyword': 'SPY', 'pageIndex': 1, 'pageSize': 1},
                        headers=build_headers(), timeout=10)
    data = resp.json().get('data', [])
    if data:
        tid = data[0]['tickerId']
        print(f"  SPY tickerId: {tid}")
        return tid
    print(f"  FAILED")
    return None


def get_option_chain(spy_tid):
    """Get first few options from the chain to find a tradeable contract."""
    print("\n=== Getting options chain ===")
    data = {'count': -1, 'direction': 'call', 'tickerId': spy_tid}
    resp = requests.post(f'{QUOTE_URL}/quote/option/strategy/list',
                         json=data, headers=build_headers(), timeout=10)
    result = resp.json()

    exp_list = result.get('expireDateList', [])
    if not exp_list:
        print(f"  No expirations found")
        print(f"  Response: {json.dumps(result)[:500]}")
        return None

    # Use first expiration (0DTE), pick a near-ATM contract
    first_exp = exp_list[0]
    exp_date = first_exp.get('from', {}).get('date', '?')
    contracts = first_exp.get('data', [])
    print(f"  Expiration: {exp_date} ({len(contracts)} contracts)")

    # Find a contract with bid/ask
    for opt in contracts:
        strike = opt.get('strikePrice', '?')
        tid = opt.get('tickerId')
        bid = opt.get('bidPrice')
        ask = opt.get('askPrice')
        close = opt.get('close')
        direction = opt.get('direction', '?')
        print(f"    ${strike} {direction} tid={tid} bid={bid} ask={ask} close={close}")

    return first_exp


def test_place_order(account_id, option_data):
    """Try placing a paper order with different payload formats."""
    exp = option_data
    contracts = exp.get('data', [])
    exp_date = exp.get('from', {}).get('date', '?')

    # Pick a contract (first one with a tickerId)
    target = None
    for opt in contracts:
        if opt.get('tickerId'):
            target = opt
            break

    if not target:
        print("\n  No tradeable contract found")
        return

    tid = target['tickerId']
    strike = target['strikePrice']
    direction = target.get('direction', 'call')
    ask = float(target.get('askPrice', 0) or target.get('close', 1) or 1)

    print(f"\n=== Attempting paper order ===")
    print(f"  Contract: SPY ${strike} {direction} exp={exp_date} tid={tid}")
    print(f"  Limit price: ${ask}")

    headers = build_headers()

    # Format 1: The flat format from YouTube video
    payload_v1 = {
        'tickerId': int(tid),
        'shortSupport': True,
        'action': 'BUY',
        'orderType': 'LMT',
        'quantity': 1,
        'timeInForce': 'DAY',
        'outsideRegularTradingHour': False,
        'lmtPrice': str(ask),
        'comboType': 'NORMAL',
        'paperId': 1,
        'accountId': account_id,
        'serialId': uuid.uuid4().hex,
        'checkOrPlace': 'PLACE',
    }

    url_v1 = f'{PAPER_URL}/paper/v1/order/place'
    print(f"\n  --- Format 1: {url_v1} ---")
    print(f"  Payload: {json.dumps(payload_v1, indent=2)}")
    resp = requests.post(url_v1, json=payload_v1, headers=headers, timeout=15)
    print(f"  Status: {resp.status_code}")
    print(f"  Response: {resp.text[:500]}")

    if resp.status_code == 200 and resp.json().get('success', False):
        print(f"\n  ✓ Format 1 worked!")
        return

    # Format 2: Old orderop endpoint
    payload_v2 = dict(payload_v1)
    url_v2 = f'{PAPER_URL}/paper/1/acc/{account_id}/orderop/place/{tid}'
    print(f"\n  --- Format 2: {url_v2} ---")
    resp = requests.post(url_v2, json=payload_v2, headers=headers, timeout=15)
    print(f"  Status: {resp.status_code}")
    print(f"  Response: {resp.text[:500]}")

    if resp.status_code == 200:
        print(f"\n  ✓ Format 2 worked!")
        return

    # Format 3: Nested orders array (tedchou12 style)
    payload_v3 = {
        'orderType': 'LMT',
        'serialId': uuid.uuid4().hex,
        'timeInForce': 'DAY',
        'lmtPrice': str(ask),
        'orders': [{
            'quantity': 1,
            'action': 'BUY',
            'tickerId': int(tid),
            'tickerType': 'OPTION',
        }],
    }
    url_v3 = f'{PAPER_URL}/paper/1/acc/{account_id}/orderop/place/{tid}'
    print(f"\n  --- Format 3: {url_v3} ---")
    print(f"  Payload: {json.dumps(payload_v3, indent=2)}")
    resp = requests.post(url_v3, json=payload_v3, headers=headers, timeout=15)
    print(f"  Status: {resp.status_code}")
    print(f"  Response: {resp.text[:500]}")

    if resp.status_code == 200:
        print(f"\n  ✓ Format 3 worked!")
        return

    # Format 4: Use SPY stock tickerId in URL, option tickerId in body
    # Pick a near-ATM contract with a close price for a realistic limit
    print(f"\n  --- Format 4: SPY stock tid in URL, near-ATM option ---")
    spy_tid = get_spy_ticker_id()

    # Find a near-ATM contract with a known close price
    atm_contract = None
    for opt in contracts:
        close = opt.get('close')
        strike = float(opt.get('strikePrice', 0))
        if close and float(close) > 0.5 and float(close) < 20:
            atm_contract = opt
            break

    if atm_contract:
        atm_tid = atm_contract['tickerId']
        atm_strike = atm_contract['strikePrice']
        atm_close = float(atm_contract['close'])
        atm_lmt = str(round(atm_close * 1.05, 2))  # 5% above close

        print(f"  Using: SPY ${atm_strike} call, close=${atm_close}, limit=${atm_lmt}")
        print(f"  SPY stock tid={spy_tid}, option tid={atm_tid}")

        payload_v4 = {
            'tickerId': int(atm_tid),
            'shortSupport': True,
            'action': 'BUY',
            'orderType': 'LMT',
            'quantity': 1,
            'timeInForce': 'DAY',
            'outsideRegularTradingHour': False,
            'lmtPrice': atm_lmt,
            'comboType': 'NORMAL',
            'paperId': 1,
            'accountId': account_id,
            'serialId': uuid.uuid4().hex,
            'checkOrPlace': 'PLACE',
        }
        url_v4 = f'{PAPER_URL}/paper/1/acc/{account_id}/orderop/place/{spy_tid}'
        print(f"  URL: {url_v4}")
        print(f"  Payload: {json.dumps(payload_v4, indent=2)}")
        resp = requests.post(url_v4, json=payload_v4, headers=headers, timeout=15)
        print(f"  Status: {resp.status_code}")
        print(f"  Response: {resp.text[:500]}")

        if resp.status_code == 200:
            result = resp.json()
            if result.get('success', True) and 'code' not in result:
                print(f"\n  ✓ Format 4 WORKED!")
                return
            elif result.get('orderId') or result.get('data', {}).get('orderId'):
                print(f"\n  ✓ Format 4 WORKED! Order ID: {result.get('orderId') or result.get('data', {}).get('orderId')}")
                return
    else:
        print(f"  No near-ATM contract found with close price")

    print(f"\n  ✗ All formats failed")


def main():
    print("=" * 60)
    print("  Webull Paper Trading Order Test")
    print("=" * 60)

    if not ACCESS_TOKEN:
        print("\n✗ Set WEBULL_ACCESS_TOKEN env var")
        sys.exit(1)

    account_id = get_paper_account_id()
    if not account_id:
        sys.exit(1)

    spy_tid = get_spy_ticker_id()
    if not spy_tid:
        sys.exit(1)

    option_data = get_option_chain(spy_tid)
    if not option_data:
        sys.exit(1)

    test_place_order(account_id, option_data)

    # Check account after
    print(f"\n=== Account status after test ===")
    resp = requests.get(f'{PAPER_URL}/paper/1/acc/{account_id}',
                        headers=build_headers(), timeout=15)
    result = resp.json()
    print(f"  Net liquidation: ${result.get('netLiquidation', '?')}")
    print(f"  Positions: {len(result.get('positions', []))}")
    print(f"  Open orders: {len(result.get('openOrders', []))}")

    for pos in result.get('positions', []):
        ticker = pos.get('ticker', {})
        symbol = ticker.get('symbol', '?')
        qty = pos.get('position', '?')
        print(f"    {symbol}: {qty}x")

    for order in result.get('openOrders', []):
        print(f"    Order: {order.get('action')} {order.get('totalQuantity')}x "
              f"tid={order.get('ticker', {}).get('tickerId')} "
              f"status={order.get('status')}")


if __name__ == '__main__':
    main()

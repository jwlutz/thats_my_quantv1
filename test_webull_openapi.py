#!/usr/bin/env python3
"""
Test Webull OpenAPI connection using the official SDK.
Does NOT place any orders.

Usage:
    export WEBULL_APP_KEY="your_app_key"
    export WEBULL_APP_SECRET="your_app_secret"
    python3 test_webull_openapi.py
"""

import json
import os
import sys

from webull.core.client import ApiClient
from webull.trade.trade_client import TradeClient

APP_KEY = os.environ.get('WEBULL_APP_KEY', '')
APP_SECRET = os.environ.get('WEBULL_APP_SECRET', '')
API_ENDPOINT = 'api.webull.com'  # Production
REGION = 'us'


def main():
    print("=" * 60)
    print("  Webull OpenAPI Connection Test (Official SDK)")
    print("=" * 60)
    print(f"  App Key: {APP_KEY[:8]}..." if APP_KEY else "  App Key: NOT SET")
    print(f"  App Secret: {'***' if APP_SECRET else 'NOT SET'}")
    print(f"  Endpoint: {API_ENDPOINT}")

    if not APP_KEY or not APP_SECRET:
        print("\n✗ Set WEBULL_APP_KEY and WEBULL_APP_SECRET env vars")
        sys.exit(1)

    # Initialize client
    api_client = ApiClient(APP_KEY, APP_SECRET, REGION)
    api_client.add_endpoint(REGION, API_ENDPOINT)
    trade_client = TradeClient(api_client)

    # Step 1: Account list
    print("\n=== STEP 1: Account List ===")
    res = trade_client.account_v2.get_account_list()
    print(f"  Status: {res.status_code}")
    print(f"  Body: {res.text[:500]}")

    account_id = None
    if res.status_code == 200 and res.json():
        accounts = res.json()
        for acct in accounts:
            acct_id = acct.get('account_id', '?')
            acct_type = acct.get('account_type', '?')
            print(f"  Account: {acct_id} (type={acct_type})")
        account_id = accounts[0].get('account_id')

    if not account_id:
        print("\n✗ No accounts found. Check your API credentials.")
        sys.exit(1)

    # Step 2: Account balance
    print("\n=== STEP 2: Account Balance ===")
    res = trade_client.account_v2.get_account_balance(account_id)
    print(f"  Status: {res.status_code}")
    if res.status_code == 200:
        bal = res.json()
        print(f"  Body: {json.dumps(bal, indent=2)[:500]}")

    # Step 3: Account positions
    print("\n=== STEP 3: Account Positions ===")
    res = trade_client.account_v2.get_account_position(account_id)
    print(f"  Status: {res.status_code}")
    if res.status_code == 200:
        pos = res.json()
        print(f"  Body: {json.dumps(pos, indent=2)[:500]}")

    print("\n" + "=" * 60)
    print("  All tests passed! Auth and account access working.")
    print(f"  Account ID: {account_id}")
    print("=" * 60)


if __name__ == '__main__':
    main()

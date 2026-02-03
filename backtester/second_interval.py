from webull import webull, paper_webull

wb = webull()
wb.login('n8te.r.c@gmail.com', '')  # or use 2FA flow

# Real-time quote
quote = wb.get_quote('SPY')


# Historical 1-minute bars (last 5 days max)
bars = wb.get_bars('SPY', interval='m1', count=390*5)
print(bars)


wb = paper_webull()  # Use paper trading instance
wb.login('n8te.r.c@gmail.com', 'YOUR_PASSWORD')

# Get paper trading account ID
account_id = wb.get_account_id()

# Place a market order
order = wb.place_order(
    stock='SPY',
    price=0,  # 0 for market orders
    quant=1,
    action='BUY',  # or 'SELL'
    orderType='MKT',  # or 'LMT', 'STP', 'STPLMT'
    enforce='DAY',  # or 'GTC'
)
print(order)

# Check order status
orders = wb.get_current_orders()
print(orders)

# Cancel an order
wb.cancel_order(order_id='...')
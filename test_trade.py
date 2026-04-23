import time
import threading
from ibapi.client import EClient
from ibapi.wrapper import EWrapper
from ibapi.contract import Contract
from ibapi.order import Order

class TestApp(EWrapper, EClient):
    def __init__(self):
        EClient.__init__(self, self)
        self.error_received = False
        
    def error(self, reqId, errorCode, errorString, contract=None):
        print(f"\n>>> ERROR {errorCode}: {errorString} <<<\n")
        self.error_received = True

    def nextValidId(self, orderId: int):
        print("Connected! Sending test order...")
        contract = Contract()
        contract.symbol = "SPY"
        contract.secType = "STK"
        contract.exchange = "SMART"
        contract.currency = "USD"
        
        order = Order()
        order.action = "BUY"
        order.totalQuantity = 1
        order.orderType = "LMT"
        order.lmtPrice = 1.00
        
        self.placeOrder(orderId, contract, order)

app = TestApp()
try:
    app.connect("127.0.0.1", 4001, 123)
except Exception as e:
    print(f"Failed to connect: {e}")

api_thread = threading.Thread(target=app.run, daemon=True)
api_thread.start()

time.sleep(5)
app.disconnect()

from ibapi.client import EClient
from ibapi.wrapper import EWrapper
from ibapi.contract import Contract
from ibapi.order import Order
import threading
import time

class TestApp(EWrapper, EClient):
    def __init__(self):
        EClient.__init__(self, self)
        self.connected = False
        self.error_321_hit = False
        
    def nextValidId(self, orderId: int):
        print("Connected. Placing test order with ID:", orderId)
        self.connected = True
        
        contract = Contract()
        contract.symbol = "SPY"
        contract.secType = "STK"
        contract.exchange = "SMART"
        contract.currency = "USD"
        
        order = Order()
        order.action = "BUY"
        order.totalQuantity = 1
        order.orderType = "LMT"
        order.lmtPrice = 1.00 # Way below market, won't execute
        
        self.placeOrder(orderId, contract, order)
        
    def error(self, reqId, errorCode, errorString, advancedOrderRejectJson=""):
        print(f"Error {errorCode}: {errorString}")
        if errorCode == 321:
            self.error_321_hit = True

app = TestApp()
print("Attempting to connect to TWS on port 7497...")
app.connect("127.0.0.1", 7497, 999)

api_thread = threading.Thread(target=app.run, daemon=True)
api_thread.start()

time.sleep(4)
if app.error_321_hit:
    print("RESULT: ERROR 321 - READ ONLY MODE")
elif app.connected:
    print("RESULT: SUCCESS - NO READ ONLY ERROR")
else:
    print("RESULT: DID NOT CONNECT")
app.disconnect()

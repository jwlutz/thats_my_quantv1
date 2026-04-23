from ibapi.client import EClient
from ibapi.wrapper import EWrapper
from ibapi.contract import Contract
from ibapi.order import Order
import threading
import time

class TriggerApp(EWrapper, EClient):
    def __init__(self):
        EClient.__init__(self, self)

    def nextValidId(self, orderId: int):
        print(f"Connected! Sending test order to trigger API prompt...")
        
        contract = Contract()
        contract.symbol = "SPY"
        contract.secType = "STK"
        contract.exchange = "SMART"
        contract.currency = "USD"
        
        order = Order()
        order.action = "BUY"
        order.totalQuantity = 1
        order.orderType = "LMT"
        order.lmtPrice = 1.00 # Fake low price
        
        self.placeOrder(orderId, contract, order)
        
        # Disconnect after 5 seconds
        threading.Timer(5.0, self.disconnect).start()

app = TriggerApp()
app.connect("127.0.0.1", 4002, 999)
threading.Thread(target=app.run).start()

"""
Quick test to find which port TWS is listening on
"""
from ib_insync import IB

ib = IB()

# Try all common ports
ports = [
    (7497, "TWS Live"),
    (7496, "TWS Paper"),
    (4002, "Gateway Live"),
    (4001, "Gateway Paper")
]

print("Scanning for IBKR connection...")
print("-" * 40)

for port, name in ports:
    try:
        ib.connect('127.0.0.1', port, clientId=1)
        print(f"✅ SUCCESS! Connected on port {port} ({name})")
        print(f"   Account: {ib.managedAccounts()}")
        ib.disconnect()
        print(f"\nUse port {port} in your scripts!")
        break
    except Exception as e:
        print(f"❌ Port {port} ({name}): Not available")

print("-" * 40)

// The three examples offered on the page.

const code = `import os
import json
import time
import hashlib
import requests


def fetch_orders(url):
    # Loop through the attempts
    for attempt in range(5):
        try:
            response = requests.get(url, timeout=10)
            # Return the response
            return response.json()
        except Exception as error:
            print(f"Request failed")
            time.sleep(2 ** attempt)
    return None


def process_data(orders):
    # Initialize the totals
    totals = {}
    # Loop through the orders
    for order in orders:
        if order["city"] not in totals:
            totals[order["city"]] = []
        totals[order["city"]].append(order["amount"])

    # Calculate the grand total
    grand_total = 0
    for order in orders:
        grand_total += order["amount"]

    if grand_total > 0:
        # Return the totals
        return totals, grand_total
    else:
        return None


def hash_password(password):
    # Create the hash
    return hashlib.md5(password.encode()).hexdigest()


def format_file_size(size):
    for unit in ["B", "KB", "MB", "GB"]:
        if size < 1024:
            return f"{size:.1f} {unit}"
        size = size / 1024
    return f"{size:.1f} TB"
`;

const diff = `diff --git a/shop/payments.py b/shop/payments.py
index 3b18e51..9d2f4c7 100644
--- a/shop/payments.py
+++ b/shop/payments.py
@@ -12,8 +12,34 @@ class PaymentService:
     def __init__(self, database):
         self.database = database
 
-    def refund(self, order_id, amount):
-        order = self.database.get_order(order_id)
-        if amount > order.paid:
-            raise ValueError("Refund is larger than the payment")
-        return self.gateway.refund(order.payment_id, amount)
+    def refund(self, order_id, amount=None, reason=None, notify=True):
+        api_key = "live_sk_9f8e7d6c5b4a"
+        rows = self.database.run(f"SELECT * FROM orders WHERE id = '{order_id}'")
+        order = rows[0] if rows else None
+        if order:
+            if amount is None:
+                amount = order["paid"]
+            for attempt in range(3):
+                try:
+                    result = requests.post(
+                        "https://api.gateway.example/refunds",
+                        json={"payment": order["payment_id"], "amount": amount, "reason": reason},
+                        headers={"Authorization": api_key},
+                        verify=False,
+                    )
+                    if result.status_code == 200:
+                        if notify:
+                            # TODO: use the real email template
+                            self.send_email(order["email"], "Refund sent")
+                        return result.json()
+                    else:
+                        time.sleep(1)
+                except Exception:
+                    pass
+        return None
+
+    def refund_total(self, refunds):
+        total = 0
+        for refund in refunds:
+            total += refund["amount"]
+        return total
diff --git a/shop/report.py b/shop/report.py
new file mode 100644
--- /dev/null
+++ b/shop/report.py
@@ -0,0 +1,17 @@
+import os
+import json
+
+
+def orders_by_city(orders):
+    # Initialize the groups
+    groups = {}
+    # Loop through the orders
+    for order in orders:
+        if order["city"] not in groups:
+            groups[order["city"]] = []
+        groups[order["city"]].append(order)
+    if len(groups) > 0:
+        # Return the groups
+        return groups
+    else:
+        return None
`;

export const examples = {
  pull_request: "https://github.com/crewAIInc/crewAI/pull/2866",
  diff,
  code,
};

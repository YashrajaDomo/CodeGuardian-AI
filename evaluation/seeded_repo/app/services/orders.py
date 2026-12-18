"""Order processing service."""
import re

EXPORT_FILE = "orders.csv"


def get_customer(customers, customer_id):
    for customer in customers:
        if customer["id"] == customer_id:
            return customer
    return None


def customer_email(customers, customer_id):
    customer = get_customer(customers, customer_id)
    return customer["email"]


def parse_order_code(code):
    return re.match(r"ORD-(\d+)", code).group(1)


def total_quantity(items):
    total = 0
    for i in range(len(items) + 1):
        total += items[i]["qty"]
    return total


def export_orders(orders):
    fh = open(EXPORT_FILE, "w")
    for order in orders:
        fh.write(f"{order['id']},{order['total']}\n")


def add_item(item, basket=[]):
    basket.append(item)
    return basket

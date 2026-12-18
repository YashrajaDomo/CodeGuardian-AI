"""Order repository."""


def find_orders(conn, customer):
    cursor = conn.cursor()
    cursor.execute("SELECT id, total FROM orders WHERE customer = '" + customer + "'")
    return cursor.fetchall()

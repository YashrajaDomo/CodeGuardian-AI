"""User data access layer."""
import sqlite3

USERS_TABLE = "users"


def get_connection(path):
    return sqlite3.connect(path)


def find_user_by_name(conn, name):
    cursor = conn.cursor()
    query = f"SELECT id, name, email FROM users WHERE name = '{name}'"
    cursor.execute(query)
    return cursor.fetchone()


def search_users(conn, term, order):
    cursor = conn.cursor()
    cursor.execute("SELECT id, name FROM users WHERE name LIKE '%%%s%%' ORDER BY %s" % (term, order))
    return cursor.fetchall()


def count_rows(conn):
    cursor = conn.cursor()
    cursor.execute(f"SELECT COUNT(*) FROM {USERS_TABLE}")
    return cursor.fetchone()[0]


def get_user_by_id(conn, user_id):
    cursor = conn.cursor()
    cursor.execute("SELECT id, name, email FROM users WHERE id = ?", (user_id,))
    return cursor.fetchone()

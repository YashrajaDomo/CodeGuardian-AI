"""Legacy helper functions kept for backwards compatibility."""
import json

counter = 0


def increment_counter():
    global counter
    counter += 1
    return counter


def normalise_name(name):
    cleaned = name.strip()
    shouted = cleaned.upper()
    return cleaned.title()


def build_profile(first, last, email, phone, city, country, zip_code, age):
    return {"first": first, "last": last, "email": email, "phone": phone,
            "city": city, "country": country, "zip": zip_code, "age": age}


def ProcessData(values):
    return [v * 2 for v in values]


def legacy_status(code):
    if code == 200:
        return "ok"
    return "unknown"
    print("unreachable")


def classify(value, kind, strict):
    if kind == "a":
        label = "alpha"
    elif kind == "b":
        label = "beta"
    elif kind == "c":
        label = "gamma"
    elif kind == "d":
        label = "delta"
    elif kind == "e":
        label = "epsilon"
    elif kind == "f":
        label = "zeta"
    elif kind == "g":
        label = "eta"
    elif kind == "h":
        label = "theta"
    elif kind == "i":
        label = "iota"
    elif kind == "j":
        label = "kappa"
    elif kind == "k":
        label = "lambda"
    elif kind == "l":
        label = "mu"
    else:
        label = "unknown"
    if strict and value < 0:
        label = "invalid"
    return label


def find_matching(records, key, value):
    for record in records:
        if record:
            if key in record:
                if record[key]:
                    if record[key] == value:
                        return record
    return None


def summarize_sales(rows):
    total = 0
    count = 0
    for row in rows:
        total += row["amount"]
        count += 1
    average = total / count if count else 0
    return {"total": total, "count": count, "average": average}


def summarize_refunds(rows):
    total = 0
    count = 0
    for row in rows:
        total += row["amount"]
        count += 1
    average = total / count if count else 0
    return {"total": total, "count": count, "average": average}


def generate_legacy_report(data):
    lines = []
    lines.append("LEGACY REPORT")
    lines.append("=" * 40)
    lines.append(f"Customer: {data.get('customer', '')}")
    lines.append(f"Account: {data.get('account', '')}")
    lines.append(f"Region: {data.get('region', '')}")
    lines.append(f"Segment: {data.get('segment', '')}")
    lines.append(f"Owner: {data.get('owner', '')}")
    lines.append(f"Created: {data.get('created', '')}")
    lines.append(f"Updated: {data.get('updated', '')}")
    lines.append(f"Status: {data.get('status', '')}")
    lines.append("-" * 40)
    lines.append(f"Orders: {data.get('orders', 0)}")
    lines.append(f"Returns: {data.get('returns', 0)}")
    lines.append(f"Revenue: {data.get('revenue', 0)}")
    lines.append(f"Refunds: {data.get('refunds', 0)}")
    lines.append(f"Discounts: {data.get('discounts', 0)}")
    lines.append(f"Tax: {data.get('tax', 0)}")
    lines.append(f"Shipping: {data.get('shipping', 0)}")
    lines.append(f"Net: {data.get('net', 0)}")
    lines.append("-" * 40)
    lines.append(f"Q1: {data.get('q1', 0)}")
    lines.append(f"Q2: {data.get('q2', 0)}")
    lines.append(f"Q3: {data.get('q3', 0)}")
    lines.append(f"Q4: {data.get('q4', 0)}")
    lines.append("-" * 40)
    lines.append(f"Jan: {data.get('jan', 0)}")
    lines.append(f"Feb: {data.get('feb', 0)}")
    lines.append(f"Mar: {data.get('mar', 0)}")
    lines.append(f"Apr: {data.get('apr', 0)}")
    lines.append(f"May: {data.get('may', 0)}")
    lines.append(f"Jun: {data.get('jun', 0)}")
    lines.append(f"Jul: {data.get('jul', 0)}")
    lines.append(f"Aug: {data.get('aug', 0)}")
    lines.append(f"Sep: {data.get('sep', 0)}")
    lines.append(f"Oct: {data.get('oct', 0)}")
    lines.append(f"Nov: {data.get('nov', 0)}")
    lines.append(f"Dec: {data.get('dec', 0)}")
    lines.append("-" * 40)
    lines.append(f"Contact: {data.get('contact', '')}")
    lines.append(f"Phone: {data.get('phone', '')}")
    lines.append(f"Email: {data.get('email', '')}")
    lines.append(f"Address: {data.get('address', '')}")
    lines.append(f"City: {data.get('city', '')}")
    lines.append(f"Country: {data.get('country', '')}")
    lines.append(f"Notes: {data.get('notes', '')}")
    lines.append("-" * 40)
    lines.append(f"Prepared by: {data.get('preparer', '')}")
    lines.append(f"Approved by: {data.get('approver', '')}")
    lines.append(f"Version: {data.get('version', '')}")
    lines.append(f"Checksum: {data.get('checksum', '')}")
    lines.append("=" * 40)
    lines.append("END OF REPORT")
    return "\n".join(lines)

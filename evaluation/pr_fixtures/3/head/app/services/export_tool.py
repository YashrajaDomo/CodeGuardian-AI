"""Export orders with the legacy CLI tool."""
import subprocess


def export_orders(customer: str) -> str:
    cmd = "legacy-export --customer " + customer
    return subprocess.run(cmd, shell=True, capture_output=True, text=True).stdout

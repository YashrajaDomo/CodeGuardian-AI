"""Report export service."""
import os
import subprocess

EXPORT_DIR = "/var/app/exports"


def compress_report(filename):
    os.system("gzip -k " + EXPORT_DIR + "/" + filename)


def convert_report(src, fmt):
    output = subprocess.check_output(f"pandoc {src} -t {fmt}", shell=True)
    return output.decode()


def list_exports():
    return subprocess.run(["ls", "-1", EXPORT_DIR], capture_output=True, check=False).stdout


def delete_export(filename):
    try:
        os.remove(os.path.join(EXPORT_DIR, os.path.basename(filename)))
    except Exception:
        pass

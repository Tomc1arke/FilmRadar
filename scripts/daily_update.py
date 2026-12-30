import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
ATTEMPTS = 5
WAIT_SECONDS = 60  # gives the Wi-Fi time to connect after the Mac wakes up


def run(name):
    """Run one script, trying again if it fails."""
    for attempt in range(1, ATTEMPTS + 1):
        print(f"\n{name}, attempt {attempt}", flush=True)
        result = subprocess.run([sys.executable, str(SCRIPTS / name)])
        if result.returncode == 0:
            return
        if attempt < ATTEMPTS:
            time.sleep(WAIT_SECONDS)
    raise SystemExit(f"FAILED: {name} did not work after {ATTEMPTS} attempts")


print(f"\n=== Started {datetime.now():%Y-%m-%d %H:%M} ===", flush=True)
run("update_netflix.py")
run("update_details.py")
run("update_catalogue.py")
run("update_ratings.py")
print(f"\n=== Finished {datetime.now():%Y-%m-%d %H:%M} ===", flush=True)
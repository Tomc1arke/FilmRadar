import os
import plistlib
import subprocess
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LABEL = "com.filmradar.daily"
PLIST = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
LOG = ROOT / "data" / "daily_update.log"
HOUR = 10  # 24-hour clock, your Mac's local time

job = {
    "Label": LABEL,
    "ProgramArguments": [
        str(ROOT / ".venv" / "bin" / "python"),
        str(ROOT / "scripts" / "daily_update.py"),
    ],
    "WorkingDirectory": str(ROOT),
    "StartCalendarInterval": {"Hour": HOUR, "Minute": 0},
    "RunAtLoad": True,  # also run now, and each time you log in
    "StandardOutPath": str(LOG),
    "StandardErrorPath": str(LOG),
}

LOG.parent.mkdir(exist_ok=True)
PLIST.parent.mkdir(parents=True, exist_ok=True)
with PLIST.open("wb") as file:
    plistlib.dump(job, file)

# Remove the old version of the job, if there is one, then add this one
user = f"gui/{os.getuid()}"
subprocess.run(["launchctl", "bootout", f"{user}/{LABEL}"], capture_output=True)
time.sleep(2)
subprocess.run(["launchctl", "bootstrap", user, str(PLIST)], check=True)
print(f"Scheduled every day at {HOUR}:00. Log: {LOG.relative_to(ROOT)}")
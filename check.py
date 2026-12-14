"""Decide (without extra packages) whether this hourly run should post today's reel."""
import datetime
import json
import os
from pathlib import Path

IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
now = datetime.datetime.now(IST)
hour = int(os.environ.get("POST_HOUR_IST") or 18)
state_file = Path(__file__).with_name("posted.json")
state = json.loads(state_file.read_text(encoding="utf-8")) if state_file.exists() else {}
today = now.strftime("%Y-%m-%d")

if os.environ.get("FORCE") == "true":
    go, why = True, "manual run"
elif state.get("last_date") == today:
    go, why = False, f"already posted today ({today})"
elif now.hour < hour:
    go, why = False, f"too early: {now:%H:%M} IST, posting time is {hour}:00 IST"
else:
    go, why = True, f"time to post ({now:%H:%M} IST)"

print(("POST: " if go else "SKIP: ") + why)
with open(os.environ.get("GITHUB_OUTPUT", os.devnull), "a") as f:
    f.write(f"go={'yes' if go else 'no'}\n")

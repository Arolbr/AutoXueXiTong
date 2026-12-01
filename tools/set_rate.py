from pathlib import Path

p = Path("config.ini")
lines = p.read_text(encoding="utf-8").splitlines(keepends=True)
changed = 0
for i, ln in enumerate(lines):
    if ln.strip().startswith("playback_rate"):
        lines[i] = "playback_rate = 16\n"
        changed += 1
p.write_text("".join(lines), encoding="utf-8", newline="")
print("replaced", changed)

import sys

sys.path.insert(0, ".")
from superstar.config import load  # noqa: E402

print("effective playback_rate =", load().video.playback_rate)

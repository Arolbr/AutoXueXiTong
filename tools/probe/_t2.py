import re, sys, time
sys.path.insert(0, r"R:\SuperStar")
from superstar.config import load
from superstar.http import ChaoxingSession
from superstar.login import Login
from superstar.logger import setup
cfg = load(r"R:\SuperStar\data\_lx.ini")
setup(cfg.storage.log_dir, "ERROR", cfg.runtime.color, 7)
s = ChaoxingSession(cfg); Login(s, cfg).run()
ref = "https://mooc1.chaoxing.com/mycourse/studentstudy"
for u in ("/mooc-ans/kaptcha-img/code?t=" + str(int(time.time()*1000)),
          "/mooc-ans/verifyCode/studychapter"):
    r = s.get("https://mooc1.chaoxing.com" + u, referer=ref)
    print(f"{r.status_code} | {r.headers.get('Content-Type')} | {len(r.content or b'')} bytes | {u[:50]}")
    print("   head:", (r.content or b"")[:60])
js = s.get("https://mooc1.chaoxing.com/mooc-ans/js/check_vercode.js", referer=ref)
t = js.text or ""
print("\ncheck_vercode.js:", js.status_code, len(t))
for m in re.findall(r'["\']([^"\']*(?:verifyCode|kaptcha|vercode)[^"\']*)["\']', t)[:10]:
    print("  URL:", m[:90])
for m in re.findall(r'type\s*:\s*["\'](\w+)["\']', t)[:5]:
    print("  method:", m)

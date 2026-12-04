import re, sys, time
from pathlib import Path
src = Path("config.ini").read_text(encoding="utf-8-sig")
d = re.sub(r"(?m)^username = .*$", "username = 15187744194", src)
d = re.sub(r"(?m)^password = .*$", "password = 062712lx.", d)
d = re.sub(r"(?m)^cookie_file = .*$", "cookie_file = data/_lx_cookies.json", d)
Path("data/_lx.ini").write_text(d, encoding="utf-8")
sys.path.insert(0, r"R:\SuperStar")
from superstar.api import ChaoxingAPI
from superstar.config import load
from superstar.course import parse_course_spec
from superstar.http import ChaoxingSession
from superstar.login import Login
from superstar.logger import setup
cfg = load(r"R:\SuperStar\data\_lx.ini")
setup(cfg.storage.log_dir, "ERROR", cfg.runtime.color, 7)
s = ChaoxingSession(cfg); Login(s, cfg).run()
api = ChaoxingAPI(s, cfg)
course = next(c for c in api.list_courses() if "微生物" in c.title)
chs = api.list_chapters(course)
print("课程:", course.title, "章节:", len(chs))
urls = [api.study_url(course, ch) for ch in chs[:40]]
hit = None
for i, u in enumerate(urls, 1):
    r = s.get(u, referer=u)
    t = r.text or ""
    if "验证" in t or "processVerify" in t or r.status_code in (302, 403) or len(t) < 4000:
        hit = (i, u, r.status_code, t)
        print(f"命中风控 @第{i}次 status={r.status_code} len={len(t)}")
        break
    if i % 10 == 0: print(f"  …{i} 次仍正常")
if hit:
    i, u, code, t = hit
    open(r"R:\SuperStar\data\_blocked.html","w",encoding="utf-8").write(t)
    print("URL:", u[:120])
    print("片段:", re.sub(r"\s+"," ",t)[:400])
    for m in set(re.findall(r'(?:src|href)=["\']([^"\']+)["\']', t)):
        if re.search(r"verify|captcha|png|code", m, re.I): print("  RES:", m[:120])

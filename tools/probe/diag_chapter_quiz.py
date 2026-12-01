"""诊断章节测验（work 任务点）的页面结构：题目、选项、提交按钮。"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import requests
import websocket

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from superstar.api import ChaoxingAPI  # noqa: E402
from superstar.config import load  # noqa: E402
from superstar.course import parse_course_spec  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.logger import setup  # noqa: E402
from superstar.login import Login  # noqa: E402

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PROFILE = ROOT / "data" / "chrome-profile-diag"
PORT = 9380

cfg = load()
setup(cfg.storage.log_dir, "WARNING", cfg.runtime.color, 7)
s = ChaoxingSession(cfg)
Login(s, cfg).run()
api = ChaoxingAPI(s, cfg)

course = parse_course_spec("265655217:156224686")
for c in api.list_courses():
    if c.key == course.key:
        course = c
chapters = api.list_chapters(course)
target = None
for ch in chapters:
    jobs = api.get_jobs(course, ch)
    quiz = next((j for j in jobs if j.kind == "quiz"), None)
    if quiz:
        target = (ch, quiz)
        break
if not target:
    print("没有测验任务点")
    sys.exit(1)

ch, quiz = target
url = api.study_url(course, ch)
print(f"章节 {ch.num} {ch.title} | 测验 jobid={quiz.job_id} | {quiz.title}")
cookies = {c.name: c.value for c in s.s.cookies}


def wait_devtools(timeout=25) -> bool:
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            if requests.get(f"http://127.0.0.1:{PORT}/json/version", timeout=2).ok:
                return True
        except requests.RequestException:
            pass
        time.sleep(0.4)
    return False


PROFILE.mkdir(parents=True, exist_ok=True)
args = [CHROME, "--headless=new", f"--remote-debugging-port={PORT}", "--remote-allow-origins=*",
        f"--user-data-dir={PROFILE}", "--no-first-run", "--no-default-browser-check",
        "--autoplay-policy=no-user-gesture-required", "--mute-audio",
        "--disable-blink-features=AutomationControlled", "about:blank"]

proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
mid = 0


def send(ws, method, params=None) -> int:
    global mid
    mid += 1
    ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
    return mid


def call(ws, method, params=None, budget=15.0) -> dict:
    i = send(ws, method, params)
    t0 = time.time()
    while time.time() - t0 < budget:
        try:
            ws.settimeout(1)
            raw = ws.recv()
        except Exception:  # noqa: BLE001
            continue
        if not raw:
            continue
        try:
            m = json.loads(raw)
        except ValueError:
            continue
        if m.get("id") == i:
            return m
    return {}


try:
    if not wait_devtools():
        raise SystemExit("devtools not ready")
    tab = requests.put(f"http://127.0.0.1:{PORT}/json/new?about:blank", timeout=5).json()
    ws = websocket.create_connection(tab["webSocketDebuggerUrl"], timeout=30, suppress_origin=True)
    call(ws, "Network.enable")
    call(ws, "Page.enable")
    call(ws, "Runtime.enable")
    for k, v in cookies.items():
        send(ws, "Network.setCookie", {"name": k, "value": v, "domain": ".chaoxing.com", "path": "/"})
    time.sleep(2)
    call(ws, "Page.navigate", {"url": url}, 5)
    time.sleep(16)

    # 切到测验卡片
    call(ws, "Runtime.evaluate", {
        "expression": """(()=>{
          const tabs=[...document.querySelectorAll('.tabtags span,.posCatalog_select')];
          tabs.forEach((e,i)=>{ if(i<3) e.click(); });
          return tabs.length;
        })()""", "returnByValue": True}, 8)
    time.sleep(8)

    r = call(ws, "Runtime.evaluate", {
        "expression": """(()=>{
          const out={
            url:location.href, title:document.title,
            timu:document.querySelectorAll('.TiMu').length,
            qli:document.querySelectorAll('.questionLi').length,
            iframes:[...document.querySelectorAll('iframe')].map(f=>(f.src||'').slice(0,90)),
            btns:[...document.querySelectorAll('a,button,input[type=button]')]
              .map(b=>({t:(b.innerText||b.value||'').trim().slice(0,10),c:(b.className||'').toString().slice(0,40)}))
              .filter(x=>/提交|保存|确定|交卷/.test(x.t)).slice(0,8),
            body:(document.body?document.body.innerText:'').replace(/\\s+/g,' ').slice(0,300)
          };
          return JSON.stringify(out);
        })()""", "returnByValue": True}, 15)
    print((r.get("result", {}).get("result", {}).get("value") or "")[:1500])
finally:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass

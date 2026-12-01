"""抓提交作业时的真实网络请求与响应。"""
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
from superstar.homework import homework_url, list_homeworks  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.logger import setup  # noqa: E402
from superstar.login import Login  # noqa: E402

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PROFILE = ROOT / "data" / "chrome-profile-diag"
PORT = 9402
WID = sys.argv[1] if len(sys.argv) > 1 else "56790885"

cfg = load()
setup(cfg.storage.log_dir, "WARNING", cfg.runtime.color, 7)
s = ChaoxingSession(cfg)
Login(s, cfg).run()
api = ChaoxingAPI(s, cfg)
course = parse_course_spec("265649749:156224647")
for c in api.list_courses():
    if c.key == course.key:
        course = c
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
events: list[dict] = []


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
        if m.get("method"):
            events.append(m)
        if m.get("id") == i:
            return m
    return {}


def drain(ws, seconds: float) -> None:
    t0 = time.time()
    while time.time() - t0 < seconds:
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
        if m.get("method"):
            events.append(m)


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

    # 直接打开作业页
    item_url = (
        f"https://mooc1.chaoxing.com/mooc-ans/mooc2/work/task?courseId={course.course_id}"
        f"&classId={course.clazz_id}&cpi={course.cpi or course.person_id}&workId={WID}"
    )
    call(ws, "Page.navigate", {"url": item_url}, 5)
    time.sleep(14)
    drain(ws, 1)

    # 填一道题 + 点提交 + 点弹窗提交
    for js in (
        "(function(){const b=document.querySelector('.answerBg');if(b)b.click();return 1})()",
        """(function(){const b=[...document.querySelectorAll('a,button')].find(x=>/^提交$/.test((x.innerText||'').trim()));if(b)b.click();return 1})()""",
    ):
        call(ws, "Runtime.evaluate", {"expression": js, "returnByValue": True}, 8)
        time.sleep(1.5)

    drain(ws, 2)
    # 弹窗里的提交
    call(ws, "Runtime.evaluate", {
        "expression": """(function(){
          const pops=[...document.querySelectorAll('[class*=pop],[class*=layer]')].filter(e=>e.offsetParent!==null && /确认提交|未做完/.test(e.innerText||''));
          for(const p of pops){
            const b=[...p.querySelectorAll('a,button')].find(x=>/^提交$/.test((x.innerText||'').trim()));
            if(b){ b.click(); return 'pop-submit'; }
          }
          return 'no-pop';
        })()""", "returnByValue": True}, 10)
    drain(ws, 6)

    print("=== 提交相关请求 ===")
    seen = set()
    for e in events:
        if e.get("method") != "Network.requestWillBeSent":
            continue
        req = e["params"]["request"]
        u = req.get("url", "")
        if not any(k in u for k in ("work", "submi", "addStudent", "save")):
            continue
        key = u.split("?")[0]
        if key in seen:
            continue
        seen.add(key)
        print(f"\n{req.get('method')} {u[:200]}")
        pd = req.get("postData")
        if pd:
            print("  POST:", pd[:400])

    print("\n=== 响应 ===")
    for e in events:
        if e.get("method") != "Network.responseReceived":
            continue
        r = e["params"]["response"]
        u = r.get("url", "")
        if any(k in u for k in ("submi", "addStudent", "saveWork", "work/submit")):
            print(f"  {r.get('status')} {u[:180]}")
finally:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass

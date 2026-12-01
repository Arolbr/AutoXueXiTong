"""dump 提交确认弹窗里的按钮及其 onclick，找出真正触发提交的函数。"""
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
PORT = 9403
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


def ev(ws, expr, budget=12) -> str:
    r = call(ws, "Runtime.evaluate", {"expression": expr, "returnByValue": True}, budget)
    return str(r.get("result", {}).get("result", {}).get("value") or "")


try:
    if not wait_devtools():
        raise SystemExit("devtools not ready")
    tab = requests.put(f"http://127.0.0.1:{PORT}/json/new?about:blank", timeout=5).json()
    ws = websocket.create_connection(tab["webSocketDebuggerUrl"], timeout=30, suppress_origin=True)
    call(ws, "Page.enable")
    call(ws, "Runtime.enable")
    for k, v in cookies.items():
        send(ws, "Network.setCookie", {"name": k, "value": v, "domain": ".chaoxing.com", "path": "/"})
    time.sleep(2)
    url = (
        f"https://mooc1.chaoxing.com/mooc-ans/mooc2/work/task?courseId={course.course_id}"
        f"&classId={course.clazz_id}&cpi={course.cpi or course.person_id}&workId={WID}"
    )
    call(ws, "Page.navigate", {"url": url}, 5)
    time.sleep(14)

    print("当前 URL:", ev(ws, "location.href")[:160])
    print("页面文本:", ev(ws, "(document.body?document.body.innerText:'').replace(/\\s+/g,' ').slice(0,260)"))
    print("按钮数:", ev(ws, "document.querySelectorAll('a,button').length"))
    print()

    print("主提交按钮:")
    print(ev(ws, """(function(){
      const b=[...document.querySelectorAll('a,button')].find(x=>/^提交$/.test((x.innerText||'').trim()));
      if(!b) return 'none';
      return JSON.stringify({text:b.innerText.trim(), onclick:b.getAttribute('onclick'), cls:b.className});
    })()"""))

    ev(ws, "(function(){const b=document.querySelector('.answerBg');if(b)b.click();return 1})()")
    time.sleep(1)
    ev(ws, """(function(){const b=[...document.querySelectorAll('a,button')].find(x=>/^提交$/.test((x.innerText||'').trim()));if(b)b.click();return 1})()""")
    time.sleep(3)

    print("\n弹窗 HTML:")
    print(ev(ws, """(function(){
      const pops=[...document.querySelectorAll('[class*=pop],[class*=layer],[class*=dialog]')]
        .filter(e=>e.offsetParent!==null && /确认提交|未做完/.test(e.innerText||''));
      if(!pops.length) return 'no-pop';
      return pops[0].outerHTML.slice(0,1200);
    })()""", 15)[:1300])

    print("\n弹窗内所有可点元素:")
    print(ev(ws, """(function(){
      const pops=[...document.querySelectorAll('[class*=pop],[class*=layer],[class*=dialog]')]
        .filter(e=>e.offsetParent!==null && /确认提交|未做完/.test(e.innerText||''));
      if(!pops.length) return 'no-pop';
      const out=[];
      pops[0].querySelectorAll('a,button,input,div,span').forEach(e=>{
        const t=(e.innerText||e.value||'').trim();
        const oc=e.getAttribute('onclick');
        if(oc || (t && t.length<8)) out.push({tag:e.tagName, t:t.slice(0,12), oc:(oc||'').slice(0,60), cls:(e.className||'').toString().slice(0,30)});
      });
      return JSON.stringify(out.slice(0,12));
    })()""", 15)[:900])

    # 尝试直接调可能的提交函数，看有没有请求发出
    print("\n页面上的相关函数:")
    print(ev(ws, """(function(){
      const names=['submitWork','saveWork','btnBlueSubmit','submitCheckTimes','workSubmit','submitHandler'];
      const out={};
      names.forEach(n=>{ out[n]= typeof window[n]; });
      return JSON.stringify(out);
    })()"""))
finally:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass

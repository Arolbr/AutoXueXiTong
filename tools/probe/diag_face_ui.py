"""看大学英语章节页的人脸采集 UI 与相关接口。"""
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
PORT = 9406

cfg = load()
setup(cfg.storage.log_dir, "WARNING", cfg.runtime.color, 7)
s = ChaoxingSession(cfg)
Login(s, cfg).run()
api = ChaoxingAPI(s, cfg)
course = parse_course_spec("265654978:155650185")
for c in api.list_courses():
    if c.key == course.key:
        course = c
ch = api.list_chapters(course)[1]
url = api.study_url(course, ch)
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
        "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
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


def ev(ws, expr, budget=12) -> str:
    r = call(ws, "Runtime.evaluate", {"expression": expr, "returnByValue": True}, budget)
    return str(r.get("result", {}).get("result", {}).get("value") or "")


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

    print("页面文本:", ev(ws, "(document.body?document.body.innerText:'').replace(/\\s+/g,' ').slice(0,300)"))
    print("\niframe:", ev(ws, """(function(){
      return JSON.stringify([...document.querySelectorAll('iframe')].map(f=>({id:f.id,src:(f.src||'').slice(0,110)})));
    })()""")[:600])

    print("\n脸相关 DOM（不过滤可见性）:", ev(ws, """(function(){
      const out=[];
      document.querySelectorAll('[class*=face],[id*=face],[class*=Face],[id*=Face]').forEach(e=>{
        out.push({tag:e.tagName, id:e.id, cls:(e.className||'').toString().slice(0,60),
                  vis:e.offsetParent!==null, txt:(e.innerText||'').replace(/\\s+/g,' ').slice(0,40)});
      });
      return JSON.stringify(out.slice(0,12));
    })()""")[:900])

    print("\n视频元素（含 iframe）:", ev(ws, """(function(){
      let n=0, info=[];
      function walk(doc,d){ if(d>5) return;
        try{
          doc.querySelectorAll('video').forEach(v=>{ n++; info.push({t:Math.round(v.currentTime),d:Math.round(v.duration||0),rs:v.readyState}); });
          doc.querySelectorAll('iframe').forEach(f=>{try{f.contentDocument&&walk(f.contentDocument,d+1)}catch(e){}});
        }catch(e){}
      }
      walk(document,0);
      return JSON.stringify({count:n, info:info.slice(0,3)});
    })()""")[:300])

    print("\n=== face 相关请求 ===")
    seen = set()
    for e in events:
        if e.get("method") != "Network.requestWillBeSent":
            continue
        u = e["params"]["request"].get("url", "")
        if any(k in u.lower() for k in ("face", "collect", "capture")):
            key = u.split("?")[0]
            if key in seen:
                continue
            seen.add(key)
            print("  ", u[:190])
finally:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass

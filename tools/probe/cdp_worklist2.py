"""从课程主页点「作业」进入作业板块，抓真实 URL 和列表 DOM。"""
from __future__ import annotations

import json
import subprocess
import sys
import time
from pathlib import Path

import requests
import websocket

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from superstar.config import load  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.login import Login  # noqa: E402

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PROFILE = ROOT / "data" / "chrome-profile"
PORT = 9354
CID, CLZ, CPI = "244776863", "145334073", "485338477"
ENC = "2d483923ddb278dba6329e20e5db06e2"
ENTRY = (f"https://mooc1.chaoxing.com/visit/stucoursemiddle?courseid={CID}"
         f"&clazzid={CLZ}&cpi={CPI}&ismooc2=1&v=2")

cfg = load()
s = ChaoxingSession(cfg)
Login(s, cfg).run()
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


def read_eval(ws, expr, budget=10.0) -> str:
    i = send(ws, "Runtime.evaluate", {"expression": expr, "returnByValue": True})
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
            return str(m.get("result", {}).get("result", {}).get("value"))
    return ""


try:
    if not wait_devtools():
        raise SystemExit("devtools not ready")
    tab = requests.put(f"http://127.0.0.1:{PORT}/json/new?about:blank", timeout=5).json()
    ws = websocket.create_connection(tab["webSocketDebuggerUrl"], timeout=30, suppress_origin=True)
    send(ws, "Network.enable")
    send(ws, "Page.enable")
    send(ws, "Runtime.enable")
    for k, v in cookies.items():
        send(ws, "Network.setCookie", {"name": k, "value": v, "domain": ".chaoxing.com", "path": "/"})
    time.sleep(2)
    send(ws, "Page.navigate", {"url": ENTRY})
    time.sleep(14)
    print("entry page:", read_eval(ws, "document.title + ' | ' + location.href", 6)[:200])

    # 找作业入口并读出它的 data-url / onclick
    link = read_eval(ws, """(()=>{
      const a=[...document.querySelectorAll('li,a')].filter(e=>/作业/.test((e.innerText||'').slice(0,10)));
      return JSON.stringify(a.slice(0,4).map(e=>({tag:e.tagName, cls:(e.className||'').slice(0,60),
        url:e.getAttribute('data-url')||'', oc:(e.getAttribute('onclick')||'').slice(0,200),
        txt:(e.innerText||'').slice(0,40)})));
    })()""", 8)
    print("作业入口:", link[:800])

    # 点进去
    read_eval(ws, """(()=>{
      const a=[...document.querySelectorAll('li,a')].filter(e=>/作业/.test((e.innerText||'').slice(0,10)));
      if(a[0]) a[0].click();
      return a.length;
    })()""", 6)
    time.sleep(8)
    print("after click:", read_eval(ws, "location.href + ' || ' + document.title", 8)[:300])
    print("text:", read_eval(ws, "(document.body?document.body.innerText:'').replace(/\\s+/g,' ').slice(0,900)", 8)[:900])

    # 所有 tab 的目标 URL
    try:
        targets = requests.get(f"http://127.0.0.1:{PORT}/json/list", timeout=5).json()
        for t in targets:
            if t.get("type") == "page":
                print("  tab:", t.get("url", "")[:200])
    except Exception as exc:  # noqa: BLE001
        print("list err", exc)
finally:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass

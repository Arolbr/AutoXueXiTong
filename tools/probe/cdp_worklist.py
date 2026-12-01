"""用浏览器打开作业板块，抓真实 URL 与列表 DOM。"""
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
PORT = 9353
CID, CLZ, CPI = "244776863", "145334073", "485338477"
ENC = "2d483923ddb278dba6329e20e5db06e2"
TARGET = (f"https://mooc1.chaoxing.com/mooc2/work/list?courseId={CID}"
          f"&classId={CLZ}&cpi={CPI}&enc={ENC}&ut=s")

DUMP = """(()=>{
  const t=document.body?document.body.innerText:'';
  return JSON.stringify({url:location.href, title:document.title, len:t.length, text:t.slice(0,1200)});
})()"""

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
    send(ws, "Page.navigate", {"url": TARGET})
    time.sleep(12)
    info = read_eval(ws, DUMP)
    print("PAGE:", info[:1500])
    (ROOT / "data" / "dump" / "worklist_page.json").write_text(info or "", encoding="utf-8", errors="ignore")

    # 抓一下页面里的作业条目结构
    js = """(()=>{
      const out={rows:[], cls:[]};
      document.querySelectorAll('[workid],[data-workid],.workItem,.work-list li,tr').forEach(e=>{
        const wid=e.getAttribute('workid')||e.getAttribute('data-workid')||'';
        if(wid) out.rows.push({wid, txt:(e.innerText||'').replace(/\\s+/g,' ').slice(0,160)});
      });
      document.querySelectorAll('li,div').forEach(e=>{
        if(/作业|未交|已交|截止/.test((e.innerText||'').slice(0,40)) && e.children.length<6)
          out.cls.push(((e.className||'')+'').slice(0,60));
      });
      out.cls=[...new Set(out.cls)].slice(0,20);
      return JSON.stringify(out);
    })()"""
    print("\nROWS:", read_eval(ws, js, 12)[:2000])
finally:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass

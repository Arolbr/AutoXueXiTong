"""倍速诊断：设定 playbackRate 后，每 5 秒打印 currentTime / rate / paused / readyState。

用法: python cdp_rate.py <rate> [seconds]
"""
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
PORT = 9350
CID, CLZ = "244776863", "145334073"
CHAPTERS = [
    ("881714753", "1.2 遗传学的发展简史"),
    ("881714749", "2.1 染色体的形态结构及分类"),
]
ENC = "2d483923ddb278dba6329e20e5db06e2"
CPI = "485338477"

RATE = float(sys.argv[1]) if len(sys.argv) > 1 else 2.0
SECS = int(sys.argv[2]) if len(sys.argv) > 2 else 90
CH = int(sys.argv[3]) if len(sys.argv) > 3 else 0
KID = CHAPTERS[CH][0]

STUDY = (f"https://mooc1.chaoxing.com/mycourse/studentstudy?chapterId={KID}"
         f"&courseId={CID}&clazzid={CLZ}&enc={ENC}&cpi={CPI}&ut=s")

JS = """(()=>{
  const rate=__RATE__; const out=[];
  function walk(doc, p, d){
    if(d>5) return;
    try{
      doc.querySelectorAll('video').forEach(v=>{
        try{
          v.muted=true; v.volume=0;
          v.playbackRate=rate;
          if(v.paused){const q=v.play(); if(q&&q.catch)q.catch(()=>{})}
          out.push({t:Math.round(v.currentTime*10)/10, d:Math.round((v.duration||0)*10)/10,
                    rate:v.playbackRate, paused:v.paused, r:v.readyState, n:v.networkState});
        }catch(e){}
      });
      doc.querySelectorAll('iframe').forEach(f=>{try{f.contentDocument&&walk(f.contentDocument,p+'/'+d,d+1)}catch(e){}});
    }catch(e){}
  }
  walk(document,'root',0);
  return JSON.stringify(out);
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


def read_eval(ws, expr, budget=8.0) -> str:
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
    send(ws, "Page.navigate", {"url": STUDY})
    print(f"章节: {CHAPTERS[CH][1]} | 目标倍速 {RATE}")
    time.sleep(14)

    t0 = time.time()
    first_t = None
    while time.time() - t0 < SECS:
        state = read_eval(ws, JS.replace("__RATE__", str(RATE)), 10)
        try:
            vids = json.loads(state) if state else []
        except ValueError:
            vids = []
        el = time.time() - t0
        if vids:
            v = vids[0]
            if first_t is None:
                first_t = v["t"]
            speed = (v["t"] - first_t) / max(1.0, el)
            print(f"  {el:5.1f}s  t={v['t']:7.1f}/{v['d']:6.0f}  rate={v['rate']}  "
                  f"paused={v['paused']} ready={v['r']} net={v['n']}  实测x{speed:.2f}")
        else:
            print(f"  {el:5.1f}s  无 video")
        time.sleep(5)
finally:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass

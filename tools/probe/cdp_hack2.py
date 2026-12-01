"""实验 A2：边驱动播放边拦截改写进度上报。"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

import requests
import websocket

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from superstar.config import load  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.login import Login  # noqa: E402

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PROFILE = ROOT / "data" / "chrome-profile"
PORT = 9347
CID, CLZ, KID = "244776863", "145334073", "881714753"   # 1.2 节
ENC = "2d483923ddb278dba6329e20e5db06e2"
CPI = "485338477"
STUDY = (f"https://mooc1.chaoxing.com/mycourse/studentstudy?chapterId={KID}"
         f"&courseId={CID}&clazzid={CLZ}&enc={ENC}&cpi={CPI}&ut=s")

WALK = """(()=>{
  const rate=__RATE__;
  let n=0;
  function walk(doc, depth){
    if(depth>5) return;
    try{
      doc.querySelectorAll('video').forEach(v=>{
        try{ v.muted=true; v.volume=0;
             if(Math.abs((v.playbackRate||1)-rate)>0.01) v.playbackRate=rate;
             if(v.paused){const p=v.play(); if(p&&p.catch)p.catch(()=>{})}
             n++; }catch(e){}
      });
      doc.querySelectorAll('iframe').forEach(f=>{try{f.contentDocument&&walk(f.contentDocument,depth+1)}catch(e){}});
    }catch(e){}
  }
  walk(document,0);
  return n;
})()"""

RATE = float(sys.argv[1]) if len(sys.argv) > 1 else 1.0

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


def send(ws, method: str, params: dict | None = None) -> int:
    global mid
    mid += 1
    ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
    return mid


try:
    if not wait_devtools():
        raise SystemExit("devtools 未就绪")
    tab = requests.put(f"http://127.0.0.1:{PORT}/json/new?about:blank", timeout=5).json()
    ws = websocket.create_connection(tab["webSocketDebuggerUrl"], timeout=30, suppress_origin=True)

    send(ws, "Network.enable")
    send(ws, "Page.enable")
    send(ws, "Runtime.enable")
    send(ws, "Fetch.enable", {"patterns": [{"urlPattern": "*multimedia/log*"}]})
    for k, v in cookies.items():
        send(ws, "Network.setCookie", {"name": k, "value": v, "domain": ".chaoxing.com", "path": "/"})
    time.sleep(2)
    send(ws, "Page.navigate", {"url": STUDY})

    started = time.time()
    last_drive = 0.0
    intercepted = rewrote = 0
    while time.time() - started < 100:
        try:
            ws.settimeout(1.5)
            raw = ws.recv()
        except Exception:  # noqa: BLE001
            raw = ""
        if raw:
            try:
                msg = json.loads(raw)
            except ValueError:
                msg = {}
            m = msg.get("method")
            if m == "Fetch.requestPaused":
                rid = msg["params"]["requestId"]
                url = msg["params"]["request"]["url"]
                intercepted += 1
                u = urlparse(url)
                q = parse_qs(u.query)
                try:
                    dur = int(float((q.get("duration") or ["0"])[0]))
                except ValueError:
                    dur = 0
                old = (q.get("playingTime") or ["?"])[0]
                if dur > 0:
                    q["playingTime"] = [str(max(1, dur - 1))]
                    newurl = urlunparse((u.scheme, u.netloc, u.path, u.params, urlencode(q, doseq=True), u.fragment))
                    send(ws, "Fetch.continueRequest", {"requestId": rid, "url": newurl})
                    rewrote += 1
                    print(f"[改写] playingTime {old} -> {dur - 1}")
                else:
                    send(ws, "Fetch.continueRequest", {"requestId": rid})
            elif m == "Network.responseReceived":
                u = msg["params"]["response"]["url"]
                if "multimedia/log" in u:
                    print(f"[响应] HTTP {msg['params']['response']['status']}")

        if time.time() - last_drive > 5:
            last_drive = time.time()
            send(ws, "Runtime.evaluate", {
                "expression": WALK.replace("__RATE__", str(RATE)), "returnByValue": True})

    print(f"\n拦截 {intercepted} 次，改写 {rewrote} 次，倍速 {RATE}")
finally:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass

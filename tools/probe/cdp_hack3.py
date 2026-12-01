"""实验 A3b：拦截策略对照（含 raw 字符串替换，避免编码破坏参数）。

  pass      : 原样放行（对照）
  burst_raw : 只把 playingTime 的数字 +60，其余字节不动
  top_raw   : playingTime 直接改成 duration-1，其余字节不动
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import requests
import websocket

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from superstar.config import load  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.login import Login  # noqa: E402

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PROFILE = ROOT / "data" / "chrome-profile"
PORT = 9349
CID, CLZ, KID = "244776863", "145334073", "881714753"
ENC = "2d483923ddb278dba6329e20e5db06e2"
CPI = "485338477"
STUDY = (f"https://mooc1.chaoxing.com/mycourse/studentstudy?chapterId={KID}"
         f"&courseId={CID}&clazzid={CLZ}&enc={ENC}&cpi={CPI}&ut=s")

WALK = """(()=>{
  const rate=__RATE__; let n=0;
  function walk(doc, depth){
    if(depth>5) return;
    try{
      doc.querySelectorAll('video').forEach(v=>{try{v.muted=true;v.volume=0;
        if(Math.abs((v.playbackRate||1)-rate)>0.01)v.playbackRate=rate;
        if(v.paused){const p=v.play();if(p&&p.catch)p.catch(()=>{})}n++;}catch(e){}});
      doc.querySelectorAll('iframe').forEach(f=>{try{f.contentDocument&&walk(f.contentDocument,depth+1)}catch(e){}});
    }catch(e){}
  }
  walk(document,0); return n;
})()"""

MODE = sys.argv[1] if len(sys.argv) > 1 else "pass"
RATE = float(sys.argv[2]) if len(sys.argv) > 2 else 1.0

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
        raise SystemExit("devtools not ready")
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

    t0 = time.time()
    last_drive = 0.0
    while time.time() - t0 < 80:
        try:
            ws.settimeout(1.2)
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
                q = parse_qs(urlparse(url).query)
                try:
                    dur = int(float((q.get("duration") or ["0"])[0]))
                    pt = int(float((q.get("playingTime") or ["0"])[0]))
                except ValueError:
                    dur, pt = 0, 0

                if MODE == "pass" or dur <= 0:
                    send(ws, "Fetch.continueRequest", {"requestId": rid})
                    print(f"[pass] playingTime={pt}")
                else:
                    new = min(dur - 1, pt + 60) if MODE == "burst_raw" else max(1, dur - 1)
                    newurl = re.sub(r"(?<=playingTime=)\d+", str(new), url, count=1)
                    send(ws, "Fetch.continueRequest", {"requestId": rid, "url": newurl})
                    print(f"[{MODE}] {pt} -> {new}")
            elif m == "Network.responseReceived":
                u = msg["params"]["response"]["url"]
                if "multimedia/log" in u:
                    print(f"  -> HTTP {msg['params']['response']['status']}")

        if time.time() - last_drive > 4:
            last_drive = time.time()
            send(ws, "Runtime.evaluate", {
                "expression": WALK.replace("__RATE__", str(RATE)), "returnByValue": True})

    print(f"\nmode={MODE} rate={RATE}")
finally:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass

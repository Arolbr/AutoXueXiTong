"""绕过播放器倍速限制：对外报告 1x，底层实际 4x。

播放器检测 v.playbackRate 来决定是否限流，所以我们用 defineProperty
把 getter 固定成 1，setter 仍写真实倍速。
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
PORT = 9351
CID, CLZ, KID = "244776863", "145334073", "881714749"   # 2.1 节，全新
ENC = "2d483923ddb278dba6329e20e5db06e2"
CPI = "485338477"
STUDY = (f"https://mooc1.chaoxing.com/mycourse/studentstudy?chapterId={KID}"
         f"&courseId={CID}&clazzid={CLZ}&enc={ENC}&cpi={CPI}&ut=s")

RATE = float(sys.argv[1]) if len(sys.argv) > 1 else 4.0
SECS = int(sys.argv[2]) if len(sys.argv) > 2 else 70

HOOK = """(()=>{
  const REAL=__RATE__;
  const d=Object.getOwnPropertyDescriptor(HTMLMediaElement.prototype,'playbackRate');
  function hook(v){
    if(v.__hooked) return;
    v.__hooked=true;
    try{
      Object.defineProperty(v,'playbackRate',{
        configurable:true,
        get(){ return 1; },
        set(x){ try{ d.set.call(v, REAL); }catch(e){} }
      });
      d.set.call(v, REAL);
    }catch(e){}
  }
  let n=0;
  function walk(doc,depth){
    if(depth>5) return;
    try{
      doc.querySelectorAll('video').forEach(v=>{hook(v);n++});
      doc.querySelectorAll('iframe').forEach(f=>{try{f.contentDocument&&walk(f.contentDocument,depth+1)}catch(e){}});
    }catch(e){}
  }
  walk(document,0);
  return n;
})()"""

DIAG = """(()=>{
  const out=[];
  function walk(doc,depth){
    if(depth>5) return;
    try{
      doc.querySelectorAll('video').forEach(v=>{
        try{
          v.muted=true; v.volume=0;
          if(v.paused){const q=v.play(); if(q&&q.catch)q.catch(()=>{})}
          const real=(()=>{try{
            const d=Object.getOwnPropertyDescriptor(HTMLMediaElement.prototype,'playbackRate');
            return d.get.call(v)}catch(e){return v.playbackRate}})();
          out.push({t:Math.round(v.currentTime*10)/10, d:Math.round((v.duration||0)*10)/10,
                    fake:v.playbackRate, real:real, paused:v.paused, r:v.readyState,
                    hooked: !!v.__hooked});
        }catch(e){}
      });
      doc.querySelectorAll('iframe').forEach(f=>{try{f.contentDocument&&walk(f.contentDocument,depth+1)}catch(e){}});
    }catch(e){}
  }
  walk(document,0);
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
    print(f"2.1 节 | 伪装倍速 {RATE}x")
    time.sleep(14)

    t0 = time.time()
    first_t = None
    while time.time() - t0 < SECS:
        print("  hook:", read_eval(ws, HOOK.replace("__RATE__", str(RATE)), 8), end="")
        state = read_eval(ws, DIAG, 10)
        try:
            vids = json.loads(state) if state else []
        except ValueError:
            vids = []
        el = time.time() - t0
        if vids:
            v = vids[0]
            if first_t is None:
                first_t = v["t"]
            sp = (v["t"] - first_t) / max(1.0, el)
            print(f"  {el:5.1f}s t={v['t']:7.1f}/{v['d']:6.0f} fake={v['fake']} real={v['real']} "
                  f"paused={v['paused']} ready={v['r']} 实测x{sp:.2f}")
        else:
            print(f"  {el:5.1f}s no video")
        time.sleep(5)
finally:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass

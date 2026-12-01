"""用伪装倍速把 2.1 节视频播完，观察上报响应，最后查任务点是否减少。"""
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
PORT = 9352
CHAPTERS = {
    "1.2": "881714753",
    "2.1": "881714749",
    "2.2": "881714750",
    "2.3": "881714751",
    "2.4": "881714764",
}
CHAPTER_KEY = sys.argv[3] if len(sys.argv) > 3 else "2.1"
CID, CLZ = "244776863", "145334073"
KID = CHAPTERS.get(CHAPTER_KEY, "881714749")
ENC = "2d483923ddb278dba6329e20e5db06e2"
CPI = "485338477"
STUDY = (f"https://mooc1.chaoxing.com/mycourse/studentstudy?chapterId={KID}"
         f"&courseId={CID}&clazzid={CLZ}&enc={ENC}&cpi={CPI}&ut=s")

RATE = float(sys.argv[1]) if len(sys.argv) > 1 else 4.0
MAX_SECS = int(sys.argv[2]) if len(sys.argv) > 2 else 600

HOOK = """(()=>{
  const REAL=__RATE__;
  const d=Object.getOwnPropertyDescriptor(HTMLMediaElement.prototype,'playbackRate');
  function hook(v){
    if(!v.__hooked){ v.__hooked=true;
      try{
        Object.defineProperty(v,'playbackRate',{configurable:true,
          get(){return 1}, set(x){try{d.set.call(v,REAL)}catch(e){}}});
      }catch(e){}
    }
    try{ d.set.call(v,REAL); }catch(e){}
    return 1;
  }
  const st=[];
  function walk(doc,depth){
    if(depth>5) return;
    try{
      doc.querySelectorAll('video').forEach(v=>{
        try{
          hook(v); v.muted=true; v.volume=0;
          if(v.paused){const q=v.play(); if(q&&q.catch)q.catch(()=>{})}
          st.push({t:Math.round(v.currentTime*10)/10,d:Math.round((v.duration||0)*10)/10,
                   paused:v.paused,r:v.readyState});
        }catch(e){}
      });
      doc.querySelectorAll('iframe').forEach(f=>{try{f.contentDocument&&walk(f.contentDocument,depth+1)}catch(e){}});
    }catch(e){}
  }
  walk(document,0);
  return JSON.stringify(st);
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
    print(f"2.1 节 | 伪装 {RATE}x | 最多等 {MAX_SECS}s")
    time.sleep(12)

    t0 = time.time()
    last = 0.0
    done = False
    while time.time() - t0 < MAX_SECS and not done:
        try:
            ws.settimeout(1.0)
            raw = ws.recv()
        except Exception:  # noqa: BLE001
            raw = ""
        if raw:
            try:
                msg = json.loads(raw)
            except ValueError:
                msg = {}
            if msg.get("method") == "Network.responseReceived":
                u = msg["params"]["response"]["url"]
                if "multimedia/log" in u:
                    st = msg["params"]["response"]["status"]
                    print(f"  [上报] HTTP {st}")
        if time.time() - last > 5:
            last = time.time()
            send(ws, "Runtime.evaluate", {
                "expression": HOOK.replace("__RATE__", str(RATE)), "returnByValue": True})
        el = time.time() - t0
        if int(el) % 20 < 1:
            pass
    # 最终读取一次状态
    send(ws, "Runtime.evaluate", {"expression": HOOK.replace("__RATE__", str(RATE)), "returnByValue": True})
finally:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass

# 用 requests 侧确认任务点
from superstar.api import ChaoxingAPI  # noqa: E402
from superstar.course import parse_course_spec  # noqa: E402

s2 = ChaoxingSession(cfg)
Login(s2, cfg).run()
api = ChaoxingAPI(s2, cfg)
course = parse_course_spec("244776863:145334073")
for c in api.list_courses():
    if c.key == course.key:
        course = c
        break
chapters = api.list_chapters(course)
for ch in chapters[:4]:
    mark = "<-- 2.1" if ch.knowledge_id == KID else ""
    print(f"  {ch.num:>5} {ch.title[:24]:26s} 剩余任务点={ch.job_count} {mark}")

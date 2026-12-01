"""实验：把 video.src 换成标清 sd.mp4，看进度与上报是否正常、带宽是否降。"""
from __future__ import annotations

import json
import re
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
PROFILE = ROOT / "data" / "chrome-profile"
PORT = 9366
RATE = float(sys.argv[1]) if len(sys.argv) > 1 else 16.0

cfg = load()
setup(cfg.storage.log_dir, "INFO", cfg.runtime.color, 7)
s = ChaoxingSession(cfg)
Login(s, cfg).run()
api = ChaoxingAPI(s, cfg)

course = parse_course_spec("265649749:156224647")
for c in api.list_courses():
    if c.key == course.key:
        course = c
        break
chapters = api.list_chapters(course)
ch = chapters[5]
url = api.study_url(course, ch)
print(f"章节: {ch.title}")

# 拿 status 的标清地址
r = s.get("https://mooc1.chaoxing.com/mooc-ans/knowledge/cards",
          params={"clazzid": course.clazz_id, "courseid": course.course_id, "knowledgeid": ch.knowledge_id,
                  "ut": "s", "cpi": course.cpi, "v": "2025-0424-1038-3", "mooc2": 1},
          referer=url)
m = re.findall(r"mArg=\{(.*?)\};", (r.text or "").replace(" ", ""))
a = json.loads("{" + m[0] + "}")["attachments"][0]
obj = a["objectId"]
st = s.get(f"https://mooc1.chaoxing.com/ananas/status/{obj}",
           params={"k": api.school_id, "flag": "normal", "ro": "0"},
           referer="https://mooc1.chaoxing.com/ananas/modules/video/index.html?v=2025-0725-1842").json()
sd_url = st.get("http", "")
print(f"标清地址: {sd_url[:110]}")
print(f"时长: {st.get('duration')}s")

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


JS = """(()=>{
  const rate=__RATE__;
  const D=Object.getOwnPropertyDescriptor(HTMLMediaElement.prototype,'playbackRate');
  const out={videos:[]};
  function walk(doc, depth){
    if(depth>5) return;
    try{
      doc.querySelectorAll('video').forEach(v=>{
        try{
          if(!v.__hooked){ v.__hooked=true;
            try{Object.defineProperty(v,'playbackRate',{configurable:true,
              get(){return 1}, set(x){try{D.set.call(v,rate)}catch(e){}}})}catch(e){}
          }
          try{D.set.call(v,rate)}catch(e){}
          v.muted=true;
          if(v.paused){const p=v.play(); if(p&&p.catch)p.catch(()=>{})}
          out.videos.push({t:Math.round(v.currentTime), d:Math.round(v.duration||0),
                           paused:v.paused, ready:v.readyState, net:v.networkState,
                           src:(v.currentSrc||v.src||'').slice(-60)});
        }catch(e){}
      });
      doc.querySelectorAll('iframe').forEach(f=>{try{f.contentDocument&&walk(f.contentDocument,depth+1)}catch(e){}});
    }catch(e){}
  }
  walk(document,0);
  return JSON.stringify(out);
})()"""

SWAP = """(()=>{
  const target=__URL__;
  let n=0;
  function walk(doc, depth){
    if(depth>5) return;
    try{
      doc.querySelectorAll('video').forEach(v=>{
        try{
          if(!(v.currentSrc||v.src||'').includes('sd.mp4')){
            v.src = target;
            v.load();
            const p=v.play(); if(p&&p.catch)p.catch(()=>{});
            n++;
          }
        }catch(e){}
      });
      doc.querySelectorAll('iframe').forEach(f=>{try{f.contentDocument&&walk(f.contentDocument,depth+1)}catch(e){}});
    }catch(e){}
  }
  walk(document,0);
  return n;
})()"""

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


def read_eval(ws, expr, budget=12.0) -> str:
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
            msg = json.loads(raw)
        except ValueError:
            continue
        if msg.get("id") == i:
            return str(msg.get("result", {}).get("result", {}).get("value"))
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
    send(ws, "Page.navigate", {"url": url})
    time.sleep(14)

    print("切标清:", read_eval(ws, SWAP.replace("__URL__", json.dumps(sd_url)), 10))
    logs = 0
    t0 = time.time()
    while time.time() - t0 < 60:
        raw = read_eval(ws, JS.replace("__RATE__", str(RATE)))
        try:
            d = json.loads(raw) if raw else {}
        except ValueError:
            d = {}
        vids = d.get("videos") or []
        if vids:
            v = vids[0]
            print(f"  {time.time() - t0:4.0f}s t={v['t']:4d}/{v['d']:4d} ready={v['ready']} "
                  f"net={v['net']} paused={v['paused']} src=…{v['src'][-30:]}")
        try:
            ws.settimeout(0.5)
            raw2 = ws.recv()
            if raw2 and "multimedia/log" in raw2:
                logs += 1
        except Exception:  # noqa: BLE001
            pass
        time.sleep(6)
    print(f"\n上报请求 {logs} 条")
finally:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass

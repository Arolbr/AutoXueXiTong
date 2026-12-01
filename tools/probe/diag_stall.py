"""诊断：视频卡住时页面上到底发生了什么（弹题？限速？网络？）。"""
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
PROFILE = ROOT / "data" / "chrome-profile"
PORT = 9365
RATE = float(sys.argv[1]) if len(sys.argv) > 1 else 8.0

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
ch = chapters[1]  # 第 2 个：1.1 上
print(f"课程: {course.title} | 章节: {ch.title} | enc={ch.enc}")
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


JS = """(()=>{
  const rate=__RATE__;
  const D=Object.getOwnPropertyDescriptor(HTMLMediaElement.prototype,'playbackRate');
  const out={videos:[], popups:[], overlays:[]};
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
                           err:v.error?v.error.code:0, rate:D.get.call(v)});
        }catch(e){}
      });
      // 找可能的弹题 / 遮罩
      doc.querySelectorAll('[class*=pop],[class*=mask],[class*=dialog],[class*=TiMu],[class*=question],[class*=tips],[class*=alert]').forEach(e=>{
        try{
          const r=e.getBoundingClientRect();
          const txt=(e.innerText||'').replace(/\\s+/g,' ').trim();
          if(r.width>60 && r.height>30 && txt.length>4 && r.top < 900){
            out.popups.push({cls:(e.className||'').toString().slice(0,60),
                             w:Math.round(r.width), h:Math.round(r.height), txt:txt.slice(0,120)});
          }
        }catch(e){}
      });
      out.popups=out.popups.slice(0,6);
      doc.querySelectorAll('iframe').forEach(f=>{try{f.contentDocument&&walk(f.contentDocument,depth+1)}catch(e){}});
    }catch(e){}
  }
  walk(document,0);
  return JSON.stringify(out);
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
    send(ws, "Page.navigate", {"url": url})
    print(f"打开页面，倍速 {RATE}x，最多观察 150 秒\n")
    time.sleep(14)

    t0 = time.time()
    last_t = -1
    stall = 0
    while time.time() - t0 < 150:
        raw = read_eval(ws, JS.replace("__RATE__", str(RATE)))
        try:
            d = json.loads(raw) if raw else {}
        except ValueError:
            d = {}
        vids = d.get("videos") or []
        el = time.time() - t0
        if vids:
            v = vids[0]
            flag = ""
            if v["t"] <= last_t:
                stall += 1
                flag = f" 停滞x{stall}"
            else:
                stall = 0
            last_t = v["t"]
            print(f"{el:5.0f}s t={v['t']:4d}/{v['d']:4d} rate={v['rate']} paused={v['paused']} "
                  f"ready={v['ready']} net={v['net']} err={v['err']}{flag}")
            if stall >= 3:
                print("\n>>> 卡住了，页面上的可疑元素：")
                for p in (d.get("popups") or []):
                    print(f"    [{p['cls']}] {p['w']}x{p['h']}  {p['txt']}")
                if not d.get("popups"):
                    print("    （没有任何弹窗/遮罩元素）")
                # 抓一次整页截图
                shot = read_eval(ws, "1")  # 占位
                break
        else:
            print(f"{el:5.0f}s 无 video")
        time.sleep(6)
finally:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass

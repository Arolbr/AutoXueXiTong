"""实际播放大学英语的视频，观察是否触发人脸采集（摄像头/弹窗/网络请求）。"""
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
PORT = 9405
PLAY_SECONDS = int(sys.argv[1]) if len(sys.argv) > 1 else 45

cfg = load()
setup(cfg.storage.log_dir, "WARNING", cfg.runtime.color, 7)
s = ChaoxingSession(cfg)
Login(s, cfg).run()
api = ChaoxingAPI(s, cfg)
course = parse_course_spec("265654978:155650185")
for c in api.list_courses():
    if c.key == course.key:
        course = c
chapters = api.list_chapters(course)
ch = chapters[1]
url = api.study_url(course, ch)
print(f"章节 {ch.num} {ch.title}")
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


def drain(ws, seconds: float) -> None:
    t0 = time.time()
    while time.time() - t0 < seconds:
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


def ev(ws, expr, budget=12) -> str:
    r = call(ws, "Runtime.evaluate", {"expression": expr, "returnByValue": True}, budget)
    return str(r.get("result", {}).get("result", {}).get("value") or "")


JS_FACE_PROBE = """(function(){
  const out={videos:0, faceEls:[], mediaDevicesUsed:false};
  function walk(doc,d){
    if(d>5) return;
    try{
      out.videos += doc.querySelectorAll('video').length;
      doc.querySelectorAll('[class*=face],[id*=face],[class*=capture],[id*=capture],[class*=camera]').forEach(e=>{
        if(e.offsetParent!==null) out.faceEls.push({id:e.id, cls:(e.className||'').toString().slice(0,50), txt:(e.innerText||'').replace(/\\s+/g,' ').slice(0,40)});
      });
      doc.querySelectorAll('iframe').forEach(f=>{try{f.contentDocument&&walk(f.contentDocument,d+1)}catch(e){}});
    }catch(e){}
  }
  walk(document,0);
  out.faceEls = out.faceEls.slice(0,6);
  return JSON.stringify(out);
})()"""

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
    time.sleep(14)

    # 让它播
    ev(ws, """(function(){
      const D=Object.getOwnPropertyDescriptor(HTMLMediaElement.prototype,'playbackRate');
      function walk(doc,d){ if(d>5) return;
        try{
          doc.querySelectorAll('video').forEach(v=>{
            try{Object.defineProperty(v,'playbackRate',{configurable:true,get(){return 1},set(x){D.set.call(v,4)}})}catch(e){}
            try{D.set.call(v,4)}catch(e){}
            v.muted=true;
            const p=v.play(); if(p&&p.catch)p.catch(()=>{});
          });
          doc.querySelectorAll('iframe').forEach(f=>{try{f.contentDocument&&walk(f.contentDocument,d+1)}catch(e){}});
        }catch(e){}
      }
      walk(document,0);
      return 1;
    })()""", 10)

    print(f"\n观察 {PLAY_SECONDS}s ...")
    for i in range(PLAY_SECONDS // 5):
        drain(ws, 5)
        probe = ev(ws, JS_FACE_PROBE)
        t = ev(ws, """(function(){
          let tt=0;
          function walk(doc,d){ if(d>5) return;
            try{ doc.querySelectorAll('video').forEach(v=>{ if(v.currentTime>tt) tt=v.currentTime; });
              doc.querySelectorAll('iframe').forEach(f=>{try{f.contentDocument&&walk(f.contentDocument,d+1)}catch(e){}});
            }catch(e){}
          }
          walk(document,0);
          return Math.round(tt);
        })()""")
        print(f"  {(i+1)*5:3d}s 进度={t}s  {probe[:150]}")

    print("\n=== 人脸/camera 相关请求 ===")
    seen = set()
    for e in events:
        if e.get("method") != "Network.requestWillBeSent":
            continue
        u = e["params"]["request"].get("url", "")
        if any(k in u.lower() for k in ("face", "camera", "capture", "media")):
            key = u.split("?")[0]
            if key in seen:
                continue
            seen.add(key)
            print("  ", u[:180])

    print("\n=== 媒体/权限类 CDP 事件 ===")
    for e in events:
        m = e.get("method", "")
        if "Permission" in m or "Media" in m or "Camera" in m:
            print("  ", m, json.dumps(e.get("params", {}), ensure_ascii=False)[:150])
finally:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass

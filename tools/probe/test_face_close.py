"""尝试关掉人脸采集弹窗，看视频是否解锁。"""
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
PORT = 9407

cfg = load()
setup(cfg.storage.log_dir, "WARNING", cfg.runtime.color, 7)
s = ChaoxingSession(cfg)
Login(s, cfg).run()
api = ChaoxingAPI(s, cfg)
course = parse_course_spec("265654978:155650185")
for c in api.list_courses():
    if c.key == course.key:
        course = c
ch = api.list_chapters(course)[1]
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


PROFILE.mkdir(parents=True, exist_ok=True)
args = [CHROME, "--headless=new", f"--remote-debugging-port={PORT}", "--remote-allow-origins=*",
        f"--user-data-dir={PROFILE}", "--no-first-run", "--no-default-browser-check",
        "--autoplay-policy=no-user-gesture-required", "--mute-audio",
        "--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream", "about:blank"]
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


def ev(ws, expr, budget=12) -> str:
    r = call(ws, "Runtime.evaluate", {"expression": expr, "returnByValue": True}, budget)
    return str(r.get("result", {}).get("result", {}).get("value") or "")


JS_CLOSE = """(function(){
  let n=0;
  // 点关闭
  document.querySelectorAll('.closeFaceCollect,.popClose,[class*=closeFace]').forEach(b=>{
    try{ b.click(); n++; }catch(e){}
  });
  // 隐藏遮罩和弹窗
  document.querySelectorAll('.maskDiv,[class*=faceCollectQrPop],[class*=face-div],[class*=faceCheckFailPop]').forEach(e=>{
    try{ e.style.display='none'; e.style.visibility='hidden'; n++; }catch(e){}
  });
  // 解除可能存在的阻塞标记
  const blk=document.getElementById('faceBlockEnter');
  if(blk){ blk.value='0'; n++; }
  // 兜底：清掉 body 的锁定样式
  try{ document.body.style.overflow='auto'; document.documentElement.style.overflow='auto'; }catch(e){}
  return n;
})()"""

JS_VIDEO = """(function(){
  let n=0, info=[];
  function walk(doc,d){ if(d>5) return;
    try{
      doc.querySelectorAll('video').forEach(v=>{ n++; info.push({t:Math.round(v.currentTime),dur:Math.round(v.duration||0),rs:v.readyState}); });
      doc.querySelectorAll('iframe').forEach(f=>{try{f.contentDocument&&walk(f.contentDocument,d+1)}catch(e){}});
    }catch(e){}
  }
  walk(document,0);
  return JSON.stringify({count:n, info:info.slice(0,3)});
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
    time.sleep(15)

    print("关前页面:", ev(ws, "(document.body?document.body.innerText:'').replace(/\\s+/g,' ').slice(0,100)"))
    print("关前 video:", ev(ws, JS_VIDEO))
    print("\n关闭弹窗, 处理元素数:", ev(ws, JS_CLOSE))
    time.sleep(2)
    print("关后 video:", ev(ws, JS_VIDEO))
    print("关后页面:", ev(ws, "(document.body?document.body.innerText:'').replace(/\\s+/g,' ').slice(0,140)"))

    # 点视频卡片让播放器加载
    print("\n点章节卡片:", ev(ws, """(function(){
      let n=0;
      document.querySelectorAll('.posCatalog_select,.tabtags span,[class*=catalog] li').forEach((e,i)=>{ if(i<4){try{e.click();n++;}catch(x){}} });
      return n;
    })()"""))
    time.sleep(6)
    print("点后 video:", ev(ws, JS_VIDEO))

    # 播放 25 秒看进度
    ev(ws, """(function(){
      const D=Object.getOwnPropertyDescriptor(HTMLMediaElement.prototype,'playbackRate');
      function walk(doc,d){ if(d>5) return;
        try{
          doc.querySelectorAll('video').forEach(v=>{
            try{Object.defineProperty(v,'playbackRate',{configurable:true,get(){return 1},set(x){D.set.call(v,4)}})}catch(e){}
            try{D.set.call(v,4)}catch(e){}
            v.muted=true; const p=v.play(); if(p&&p.catch)p.catch(()=>{});
          });
          doc.querySelectorAll('iframe').forEach(f=>{try{f.contentDocument&&walk(f.contentDocument,d+1)}catch(e){}});
        }catch(e){}
      }
      walk(document,0); return 1;
    })()""")
    for i in range(5):
        time.sleep(5)
        print(f"  {(i+1)*5:2d}s: {ev(ws, JS_VIDEO)[:120]}")

    print("\n=== 视频/上报请求 ===")
    seen = set()
    for e in events:
        if e.get("method") != "Network.requestWillBeSent":
            continue
        u = e["params"]["request"].get("url", "")
        if any(k in u for k in ("multimedia/log", "ananas/status", "knowledge/cards")):
            key = u.split("?")[0]
            if key in seen:
                continue
            seen.add(key)
            print("  ", u[:150])
finally:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass

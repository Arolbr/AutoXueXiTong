"""诊断作业页：题目选项 DOM、提交按钮、确认弹窗。"""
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

from superstar.config import load  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.login import Login  # noqa: E402
from superstar.logger import setup  # noqa: E402

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PROFILE = ROOT / "data" / "chrome-profile-diag"
PORT = 9373
TARGET = (
    "https://mooc1.chaoxing.com/mooc-ans/mooc2/work/task?courseId=265649749"
    "&classId=156224647&cpi=582703109&workId=56791306"
    "&answerId=56312017&enc=653ccbeb7ddf7896974eed70571dc1a4"
)

cfg = load()
setup(cfg.storage.log_dir, "WARNING", cfg.runtime.color, 7)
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
        if m.get("id") == i:
            return m
    return {}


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
    call(ws, "Page.navigate", {"url": TARGET}, 5)
    time.sleep(16)

    # 第 1 道单选题的完整 HTML
    r = call(ws, "Runtime.evaluate", {
        "expression": """(()=>{
          const q=document.querySelectorAll('.questionLi');
          if(!q.length) return JSON.stringify({n:0});
          const el=q[0];
          return JSON.stringify({
            n:q.length,
            cls:el.className,
            attrs:[...el.attributes].map(a=>a.name+'='+a.value.slice(0,50)),
            html:el.outerHTML.slice(0,2200)
          });
        })()""",
        "returnByValue": True}, 15)
    val = r.get("result", {}).get("result", {}).get("value") or ""
    try:
        d = json.loads(val)
    except ValueError:
        d = {}
    print("题目数:", d.get("n"))
    print("class:", d.get("cls"))
    print("属性:", d.get("attrs"))
    print("\n=== 第 1 题 HTML ===")
    print(d.get("html", "")[:2200])

    # 选项容器候选
    r2 = call(ws, "Runtime.evaluate", {
        "expression": """(()=>{
          const out={};
          ['ul.mark_letter','ul li','.answerBg','[class*=answer]','[class*=option]','.Zy_ulXx'].forEach(s=>{
            try{out[s]=document.querySelectorAll(s).length}catch(e){}
          });
          const first=document.querySelectorAll('.questionLi')[0];
          const opts=[];
          if(first){
            first.querySelectorAll('li,a,div').forEach((e,i)=>{
              if(i>14) return;
              const t=(e.innerText||'').replace(/\\s+/g,' ').trim();
              if(t && t.length<40) opts.push({tag:e.tagName, cls:(e.className||'').toString().slice(0,40), txt:t});
            });
          }
          return JSON.stringify({counts:out, firstOptions:opts.slice(0,10)});
        })()""",
        "returnByValue": True}, 15)
    print("\n=== 选项候选 ===")
    print((r2.get("result", {}).get("result", {}).get("value") or "")[:1200])
finally:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass

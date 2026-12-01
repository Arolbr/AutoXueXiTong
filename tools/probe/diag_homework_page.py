"""诊断作业作答页结构：题目在哪、提交按钮在哪。"""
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
PORT = 9371
TARGET = ("https://mooc1.chaoxing.com/mooc-ans/mooc2/work/task"
          "?courseId=265649749&classId=156224647&cpi=582703109"
          "&workId=56791306&answerId=56312017&enc=653ccbeb7ddf7896974eed70571dc1a4")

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


def call(ws, method, params=None, budget=12.0) -> dict:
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
    time.sleep(18)

    r = call(ws, "Runtime.evaluate", {
        "expression": """(()=>{
          const info={url:location.href, title:document.title,
            timu:document.querySelectorAll('.TiMu').length,
            iframes:[...document.querySelectorAll('iframe')].map(f=>({id:f.id,src:(f.src||'').slice(0,150),cls:(f.className||'').slice(0,40)})),
            bodyLen:(document.body?document.body.innerText:'').length,
            head:(document.body?document.body.innerText:'').replace(/\\s+/g,' ').slice(0,500)
          };
          return JSON.stringify(info);
        })()""",
        "returnByValue": True}, 15)
    print("页面信息:", (r.get("result", {}).get("result", {}).get("value") or "")[:1200])

    # 找题目容器
    r2 = call(ws, "Runtime.evaluate", {
        "expression": """(()=>{
          const out={};
          const sels=['.TiMu','.questionLi','[class*=question]','[class*=timu]','[class*=TiMu]','.mark_name','.Zy_TItle','.ans-insertvideo'];
          sels.forEach(s=>{try{out[s]=document.querySelectorAll(s).length}catch(e){}});
          const btns=[...document.querySelectorAll('a,button,input[type=button]')]
            .map(b=>({t:(b.innerText||b.value||'').trim().slice(0,12),c:(b.className||'').toString().slice(0,40)}))
            .filter(x=>/提交|保存|暂存|确定/.test(x.t)).slice(0,8);
          return JSON.stringify({counts:out, buttons:btns});
        })()""",
        "returnByValue": True}, 15)
    print("\n元素统计:", (r2.get("result", {}).get("result", {}).get("value") or "")[:900])
finally:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass

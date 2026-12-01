"""用真实 Chrome（CDP）请求 changefaceid，带完整浏览器指纹绕 WAF。"""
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

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PROFILE = ROOT / "data" / "chrome-profile-diag"
PORT = 9410
OID = sys.argv[1] if len(sys.argv) > 1 else "3f2e616894df22b91b946c396d066c25"

cfg = load()
s = ChaoxingSession(cfg)
Login(s, cfg).run()
uid = s.uid
cookies = {c.name: c.value for c in s.s.cookies}
print(f"uid={uid} objectId={OID}")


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
        "--autoplay-policy=no-user-gesture-required", "--mute-audio", "about:blank"]
proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
mid = 0


def send(ws, method, params=None) -> int:
    global mid
    mid += 1
    ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
    return mid


def call(ws, method, params=None, budget=20.0) -> dict:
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


def ev(ws, expr, budget=25) -> str:
    r = call(ws, "Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True}, budget)
    return str(r.get("result", {}).get("result", {}).get("value") or "")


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

    # 先访问 passport2 建立同站上下文
    call(ws, "Page.navigate", {"url": "https://passport2.chaoxing.com/"}, 5)
    time.sleep(6)
    print("passport2 页面:", ev(ws, "document.title + ' | ' + location.href")[:120])

    # 用页面内 fetch 请求（同源）
    expr = """(async()=>{
      const oid=__OID__;
      const uid=__UID__;
      const urls=[
        '/api/changefaceid?objectid='+oid+'&uid='+uid+'&fid=1390',
        '/api/changefaceid?objectid='+oid+'&uid='+uid
      ];
      const out=[];
      for(const u of urls){
        try{
          const r=await fetch(u,{method:'GET',credentials:'include',
            headers:{'Accept':'application/json, text/plain, */*','X-Requested-With':'XMLHttpRequest'}});
          const t=await r.text();
          out.push({url:u, status:r.status, body:t.slice(0,200)});
        }catch(e){ out.push({url:u, err:String(e)}); }
      }
      return JSON.stringify(out);
    })()"""
    expr = expr.replace("__OID__", json.dumps(OID)).replace("__UID__", json.dumps(uid))
    print("\n浏览器内 fetch 结果:")
    print(ev(ws, expr, 40)[:900])
finally:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass

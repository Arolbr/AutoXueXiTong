"""在课程页上下文里 fetch 作业列表，绕过页面级权限校验。"""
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
PORT = 9356
CID, CLZ, CPI = "244776863", "145334073", "485338477"
ENTRY = (f"https://mooc1.chaoxing.com/visit/stucoursemiddle?courseid={CID}"
         f"&clazzid={CLZ}&cpi={CPI}&ismooc2=1&v=2")

TARGETS = [
    f"https://mooc1.chaoxing.com/mooc2/work/list?courseId={CID}&classId={CLZ}&cpi={CPI}",
    f"https://mooc1.chaoxing.com/mooc2/work/list?courseId={CID}&classId={CLZ}&cpi={CPI}&ut=s&mooc2=1",
    f"https://mooc1.chaoxing.com/mooc-ans/work/getAllWork?classId={CLZ}&courseId={CID}&isdisplaytable=2&mooc=1&ut=s",
]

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


def read_eval(ws, expr, budget=20.0) -> str:
    i = send(ws, "Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True})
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
    send(ws, "Page.navigate", {"url": ENTRY})
    time.sleep(13)

    for i, t in enumerate(TARGETS):
        expr = (f"fetch({json.dumps(t)}, {{credentials:'include', headers:{{'Accept':'text/html'}}}})"
                ".then(r=>r.text()).then(x=>x.slice(0,4000))")
        out = read_eval(ws, expr, 20)
        ok = "作业" in out or "workId" in out
        print(f"\n[{i}] {t[:110]}\n    len={len(out)} hasWork={ok}  {out[:180]}")
        if ok:
            (ROOT / "data" / "dump" / f"work_list_{i}.html").write_text(out, encoding="utf-8", errors="ignore")
            break
finally:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass

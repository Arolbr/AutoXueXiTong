"""在浏览器页面上下文里 fetch 接口，绕过服务端的会话校验。"""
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
PROFILE = ROOT / "data" / "chrome-profile"
PORT = 9342
CID, CLZ, KID = "244776863", "145334073", "881714752"
ENC = "2d483923ddb278dba6329e20e5db06e2"
CPI = "485338477"
WID = "d27a1a6ebe8c4c59a4db7b380e7c65f9"
STUDY = (f"https://mooc1.chaoxing.com/mycourse/studentstudy?chapterId={KID}"
         f"&courseId={CID}&clazzid={CLZ}&enc={ENC}&cpi={CPI}&ut=s")
API_WORK = (f"https://mooc1.chaoxing.com/mooc-ans/api/work?api=1&workId={WID}"
            f"&jobid=work-{WID}&originJobId=work-{WID}&needRedirect=true&skipHeader=true&knowledgeid={KID}")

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
        time.sleep(0.5)
    return False


PROFILE.mkdir(parents=True, exist_ok=True)
args = [CHROME, "--headless=new", f"--remote-debugging-port={PORT}", "--remote-allow-origins=*",
        f"--user-data-dir={PROFILE}", "--no-first-run", "--no-default-browser-check",
        "--autoplay-policy=no-user-gesture-required", "--mute-audio",
        "--disable-blink-features=AutomationControlled", "about:blank"]

proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    if not wait_devtools():
        raise SystemExit("devtools 未就绪")
    tab = requests.put(f"http://127.0.0.1:{PORT}/json/new?about:blank", timeout=5).json()
    ws = websocket.create_connection(tab["webSocketDebuggerUrl"], timeout=30, suppress_origin=True)
    mid = 0

    def send(method: str, params: dict | None = None) -> int:
        global mid
        mid += 1
        ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        return mid

    def evaluate(expr: str, budget: float = 25.0) -> str:
        i = send("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True})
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
                res = m.get("result", {})
                if res.get("exceptionDetails"):
                    return "EXC:" + json.dumps(res["exceptionDetails"], ensure_ascii=False)[:300]
                return str(res.get("result", {}).get("value"))
        return ""

    send("Network.enable")
    send("Page.enable")
    send("Runtime.enable")
    for k, v in cookies.items():
        send("Network.setCookie", {"name": k, "value": v, "domain": ".chaoxing.com", "path": "/"})
    time.sleep(2)
    send("Page.navigate", {"url": STUDY})
    time.sleep(12)
    print("page:", evaluate("document.title + ' | ' + location.pathname", 6)[:120])

    expr = (
        "fetch(" + json.dumps(API_WORK) + ", {credentials:'include', headers:{'Accept':'application/json'}})"
        ".then(r=>r.text()).then(t=>t.slice(0,3000))"
    )
    out = evaluate(expr)
    print("\napi/work in-page:", out[:1200])
    (ROOT / "data" / "dump" / "apiwork_inpage.json").write_text(out, encoding="utf-8", errors="ignore")
finally:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass

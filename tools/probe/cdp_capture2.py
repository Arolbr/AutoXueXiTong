"""CDP 抓包 v2：先确认页面真的加载了，再抓上报请求。"""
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
PORT = 9334
HEADFUL = "--headful" in sys.argv

OBJ = "fad31d108eaf3857d4c47551dac127d7"
CID, CLZ, KID = "244776863", "145334073", "881714752"
ENC = "2d483923ddb278dba6329e20e5db06e2"
CPI = "485338477"
TARGET = (
    "https://mooc1.chaoxing.com/ananas/modules/video/index.html"
    f"?objectid={OBJ}&courseid={CID}&clazzid={CLZ}&knowledgeid={KID}"
    f"&num=0&ut=s&cpi={CPI}&v=20160407-1&edit=false&enc={ENC}&jobid=1572166572028801"
)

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
args = [
    CHROME, f"--remote-debugging-port={PORT}", "--remote-allow-origins=*",
    f"--user-data-dir={PROFILE}", "--no-first-run", "--no-default-browser-check",
    "--autoplay-policy=no-user-gesture-required", "--mute-audio", "--disable-gpu",
    "--disable-blink-features=AutomationControlled", "about:blank",
]
if not HEADFUL:
    args.insert(1, "--headless=new")

proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    if not wait_devtools():
        raise SystemExit("devtools 未就绪")
    tab = requests.put(f"http://127.0.0.1:{PORT}/json/new?about:blank", timeout=5).json()
    ws = websocket.create_connection(tab["webSocketDebuggerUrl"], timeout=25, suppress_origin=True)

    mid = 0
    results: dict[int, dict] = {}

    def call(method: str, params: dict | None = None, wait: float = 0.0) -> dict:
        global mid
        mid += 1
        i = mid
        ws.send(json.dumps({"id": i, "method": method, "params": params or {}}))
        if wait:
            t0 = time.time()
            while time.time() - t0 < wait:
                try:
                    ws.settimeout(1)
                    m = json.loads(ws.recv())
                except Exception:  # noqa: BLE001
                    continue
                if m.get("id") == i:
                    results[i] = m
                    return m
        return {}

    call("Network.enable")
    call("Page.enable")
    call("Runtime.enable")

    errs = 0
    for k, v in cookies.items():
        r = call("Network.setCookie", {"name": k, "value": v, "domain": ".chaoxing.com", "path": "/"}, wait=1.0)
        if r.get("error"):
            errs += 1
    print(f"cookie 注入失败 {errs}/{len(cookies)}")
    time.sleep(1)

    call("Page.navigate", {"url": TARGET})
    time.sleep(8)

    for expr in ("document.title", "location.href", "document.body ? document.body.innerText.slice(0,200) : 'no body'"):
        r = call("Runtime.evaluate", {"expression": expr, "returnByValue": True}, wait=1.5)
        val = r.get("result", {}).get("result", {}).get("value")
        print(f"{expr[:26]:28s} -> {str(val)[:160]}")

    # 页面里的 video 元素 / iframe
    r = call("Runtime.evaluate", {
        "expression": "JSON.stringify({videos: document.querySelectorAll('video').length, iframes: [...document.querySelectorAll('iframe')].map(f=>f.src).slice(0,5)})",
        "returnByValue": True}, wait=2)
    print("dom:", str(r.get("result", {}).get("result", {}).get("value"))[:400])

    # 尝试播放
    call("Runtime.evaluate", {
        "expression": "(()=>{const v=document.querySelector('video'); if(v){v.muted=true; v.play().catch(()=>{}); return 'played'} return 'no video'})()",
        "returnByValue": True}, wait=1.5)

    allreq: list[str] = []
    hits: list[dict] = []
    t0 = time.time()
    while time.time() - t0 < 40:
        try:
            ws.settimeout(2)
            raw = ws.recv()
        except Exception:  # noqa: BLE001
            continue
        try:
            msg = json.loads(raw)
        except ValueError:
            continue
        if msg.get("method") != "Network.requestWillBeSent":
            continue
        req = msg["params"]["request"]
        u = req.get("url", "")
        allreq.append(u)
        if "multimedia/log" in u or "log/a/" in u or "/ananas/status" in u:
            hits.append({"url": u, "method": req.get("method"), "headers": req.get("headers"),
                         "postData": req.get("postData")})
            print("\n[HIT]", req.get("method"), u[:280])

    print(f"\n总请求 {len(allreq)} 条，命中 {len(hits)} 条")
    from collections import Counter
    for host, n in Counter(u.split("/")[2] if "://" in u else "?" for u in allreq).most_common(8):
        print(f"   {n:4d} {host}")
    (ROOT / "data" / "dump" / "cdp_hits.json").write_text(
        json.dumps({"hits": hits, "all": allreq[-200:]}, ensure_ascii=False, indent=2), encoding="utf-8")
finally:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass

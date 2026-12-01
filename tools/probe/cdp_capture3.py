"""CDP 抓包 v3：带 mid 参数 + 有头模式 + console 日志。"""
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
PORT = 9335
HEADFUL = "--headful" in sys.argv

OBJ = "fad31d108eaf3857d4c47551dac127d7"
MID = "15527952662231572166571744"
CID, CLZ, KID = "244776863", "145334073", "881714752"
ENC = "2d483923ddb278dba6329e20e5db06e2"
CPI = "485338477"
TARGET = (
    "https://mooc1.chaoxing.com/ananas/modules/video/index.html"
    f"?objectid={OBJ}&courseid={CID}&clazzid={CLZ}&knowledgeid={KID}&mid={MID}"
    f"&num=0&ut=s&cpi={CPI}&v=20160407-1&edit=false&enc={ENC}&jobid=1572166572028801"
    "&isJob=true&isPhone=false&api=1"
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
    "--autoplay-policy=no-user-gesture-required", "--mute-audio",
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

    def send(method: str, params: dict | None = None) -> None:
        global mid
        mid += 1
        ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))

    send("Network.enable")
    send("Page.enable")
    send("Runtime.enable")
    send("Log.enable")
    for k, v in cookies.items():
        send("Network.setCookie", {"name": k, "value": v, "domain": ".chaoxing.com", "path": "/"})
    time.sleep(2)
    send("Page.navigate", {"url": TARGET})

    hits: list[dict] = []
    allreq: list[str] = []
    logs: list[str] = []
    t0 = time.time()
    clicked = False
    while time.time() - t0 < 50:
        try:
            ws.settimeout(2)
            raw = ws.recv()
        except Exception:  # noqa: BLE001
            raw = ""
        if raw:
            try:
                msg = json.loads(raw)
            except ValueError:
                msg = {}
            m = msg.get("method")
            if m == "Network.requestWillBeSent":
                req = msg["params"]["request"]
                u = req.get("url", "")
                allreq.append(u)
                if "multimedia/log" in u or "log/a/" in u or "/ananas/status" in u:
                    hits.append({"url": u, "method": req.get("method"),
                                 "headers": req.get("headers"), "postData": req.get("postData")})
                    print("\n[HIT]", req.get("method"), u[:280])
            elif m in ("Log.entryAdded",):
                e = msg["params"]["entry"]
                logs.append(f"{e.get('level')}: {e.get('text')[:200]}")
            elif m == "Runtime.consoleAPICalled":
                logs.append("console:" + str(msg["params"].get("args", [{}])[0].get("value"))[:200])

        if not clicked and time.time() - t0 > 12:
            clicked = True
            send("Runtime.evaluate", {"expression": "(()=>{const v=document.querySelector('video');if(v){v.muted=true;v.play()};const b=document.querySelector('.vjs-big-play-button');if(b)b.click();return 1})()", "returnByValue": True})

    print(f"\n请求 {len(allreq)} 条，命中 {len(hits)} 条")
    for l in logs[:10]:
        print("  log:", l[:160])
    from collections import Counter
    for host, n in Counter(u.split("/")[2] if "://" in u else "?" for u in allreq).most_common(6):
        print(f"   {n:4d} {host}")
    (ROOT / "data" / "dump" / "cdp_hits3.json").write_text(
        json.dumps({"hits": hits, "all": allreq[-150:], "logs": logs[:80]}, ensure_ascii=False, indent=2),
        encoding="utf-8")
finally:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass

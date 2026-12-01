"""CDP 抓包 v4：直接打开 studentstudy 页，让学习通自己加载任务点 iframe。"""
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
PORT = 9336
HEADFUL = "--headful" in sys.argv

CID, CLZ, KID = "244776863", "145334073", "881714752"
ENC = "2d483923ddb278dba6329e20e5db06e2"
CPI = "485338477"
TARGET = (
    "https://mooc1.chaoxing.com/mycourse/studentstudy"
    f"?chapterId={KID}&courseId={CID}&clazzid={CLZ}&enc={ENC}&cpi={CPI}&ut=s"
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
    for k, v in cookies.items():
        send("Network.setCookie", {"name": k, "value": v, "domain": ".chaoxing.com", "path": "/"})
    time.sleep(2)
    send("Page.navigate", {"url": TARGET})

    hits: list[dict] = []
    allreq: list[str] = []
    t0 = time.time()
    acted = 0
    while time.time() - t0 < 70:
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
            if msg.get("method") == "Network.requestWillBeSent":
                req = msg["params"]["request"]
                u = req.get("url", "")
                allreq.append(u)
                if any(k in u for k in ("multimedia/log", "log/a/", "/ananas/status", "/ananas/job")):
                    hits.append({"url": u, "method": req.get("method"),
                                 "headers": req.get("headers"), "postData": req.get("postData")})
                    print("\n[HIT]", req.get("method"), u[:300])

        elapsed = time.time() - t0
        if acted == 0 and elapsed > 10:
            acted = 1
            send("Runtime.evaluate", {
                "expression": """(()=>{
                  document.querySelectorAll('.tabtags span,.posCatalog_select,#prev_next a').forEach(e=>e.click());
                  document.querySelectorAll('iframe').forEach(f=>{try{f.contentDocument&&f.contentDocument.querySelectorAll('.vjs-big-play-button').forEach(b=>b.click())}catch(e){}});
                  document.querySelectorAll('video').forEach(v=>{try{v.muted=true;v.play()}catch(e){}});
                  return document.querySelectorAll('iframe').length;
                })()""", "returnByValue": True})
        if acted == 1 and elapsed > 25:
            acted = 2
            send("Runtime.evaluate", {
                "expression": """(()=>{
                  let c=0;
                  document.querySelectorAll('iframe').forEach(f=>{try{const d=f.contentDocument;if(d){d.querySelectorAll('video').forEach(v=>{v.muted=true;v.play();c++});
                  const b=d.querySelector('.vjs-big-play-button');if(b){b.click();c++}}}catch(e){}});
                  return c;
                })()""", "returnByValue": True})

    print(f"\n请求 {len(allreq)} 条，命中 {len(hits)} 条")
    from collections import Counter
    for host, n in Counter(u.split("/")[2] if "://" in u else "?" for u in allreq).most_common(8):
        print(f"   {n:4d} {host}")
    (ROOT / "data" / "dump" / "cdp_hits4.json").write_text(
        json.dumps({"hits": hits, "all": allreq[-250:]}, ensure_ascii=False, indent=2), encoding="utf-8")
    for h in hits[:6]:
        print("\n---", h["method"], h["url"][:300])
        if h.get("postData"):
            print("   post:", h["postData"][:400])
finally:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass

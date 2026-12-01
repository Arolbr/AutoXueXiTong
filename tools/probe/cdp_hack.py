"""实验 A：用 CDP Fetch 拦截，改写播放器发出的进度上报请求。

思路：请求仍然由网页播放器发出（会话合法），只在放行前把 playingTime
改写成接近 duration，看服务端认不认。
"""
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
PORT = 9346
CID, CLZ, KID = "244776863", "145334073", "881714753"   # 1.2 节，全新未做
ENC = "2d483923ddb278dba6329e20e5db06e2"
CPI = "485338477"
STUDY = (f"https://mooc1.chaoxing.com/mycourse/studentstudy?chapterId={KID}"
         f"&courseId={CID}&clazzid={CLZ}&enc={ENC}&cpi={CPI}&ut=s")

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


def send(ws, method: str, params: dict | None = None) -> int:
    global mid
    mid += 1
    ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
    return mid


try:
    if not wait_devtools():
        raise SystemExit("devtools 未就绪")
    tab = requests.put(f"http://127.0.0.1:{PORT}/json/new?about:blank", timeout=5).json()
    ws = websocket.create_connection(tab["webSocketDebuggerUrl"], timeout=30, suppress_origin=True)

    send(ws, "Network.enable")
    send(ws, "Page.enable")
    send(ws, "Runtime.enable")
    # 只拦截进度上报
    send(ws, "Fetch.enable", {"patterns": [{"urlPattern": "*multimedia/log*"}]})
    for k, v in cookies.items():
        send(ws, "Network.setCookie", {"name": k, "value": v, "domain": ".chaoxing.com", "path": "/"})
    time.sleep(2)
    send(ws, "Page.navigate", {"url": STUDY})

    started = time.time()
    intercepted = 0
    rewrote = 0
    while time.time() - started < 120:
        try:
            ws.settimeout(2)
            raw = ws.recv()
        except Exception:  # noqa: BLE001
            continue
        if not raw:
            continue
        try:
            msg = json.loads(raw)
        except ValueError:
            continue
        m = msg.get("method")

        if m == "Fetch.requestPaused":
            rid = msg["params"]["requestId"]
            url = msg["params"]["request"]["url"]
            intercepted += 1
            # 解析 duration，把 playingTime 改成 duration-1
            import re
            from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

            u = urlparse(url)
            q = parse_qs(u.query)
            dur = 0
            try:
                dur = int(float((q.get("duration") or ["0"])[0]))
            except ValueError:
                dur = 0
            old_pt = (q.get("playingTime") or ["?"])[0]
            if dur > 0:
                q["playingTime"] = [str(max(1, dur - 1))]
                newurl = urlunparse((u.scheme, u.netloc, u.path, u.params, urlencode(q, doseq=True), u.fragment))
                send(ws, "Fetch.continueRequest", {"requestId": rid, "url": newurl})
                rewrote += 1
                print(f"[改写] playingTime {old_pt} -> {dur - 1}  (duration={dur})")
            else:
                send(ws, "Fetch.continueRequest", {"requestId": rid})
            continue

        if m == "Network.responseReceived":
            u = msg["params"]["response"]["url"]
            if "multimedia/log" in u:
                print(f"[响应] {msg['params']['response']['status']} {u[:140]}")

        if m == "Runtime.consoleAPICalled":
            pass

    print(f"\n拦截 {intercepted} 次，改写 {rewrote} 次")
finally:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass

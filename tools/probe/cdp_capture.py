"""用本机 Chrome + CDP 抓视频播放页的真实进度上报请求。

headless 下播放器可能不自动播放，所以同时注入 autoplay 参数并在页面里点播放。
用法:
    python tools/cdp_capture.py            # headless
    python tools/cdp_capture.py --headful  # 弹窗（更真，反 headless 检测时用）
"""
from __future__ import annotations

import json
import os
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
PORT = 9333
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
print(f"注入 {len(cookies)} 个 cookie")


def wait_devtools(timeout=25) -> bool:
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            r = requests.get(f"http://127.0.0.1:{PORT}/json/version", timeout=2)
            if r.status_code == 200:
                return True
        except requests.RequestException:
            pass
        time.sleep(0.5)
    return False


PROFILE.mkdir(parents=True, exist_ok=True)
args = [
    CHROME,
    f"--remote-debugging-port={PORT}",
    "--remote-allow-origins=*",
    f"--user-data-dir={PROFILE}",
    "--no-first-run",
    "--no-default-browser-check",
    "--autoplay-policy=no-user-gesture-required",
    "--mute-audio",
    "--disable-features=Translate,MediaRouter",
    "--disable-gpu",
    "about:blank",
]
if not HEADFUL:
    args.insert(1, "--headless=new")

proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    if not wait_devtools():
        print("DevTools 未就绪")
        raise SystemExit(1)

    tab = requests.put(f"http://127.0.0.1:{PORT}/json/new?about:blank", timeout=5).json()
    ws_url = tab["webSocketDebuggerUrl"]
    ws = websocket.create_connection(ws_url, timeout=20, suppress_origin=True)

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
    time.sleep(1.5)
    send("Page.navigate", {"url": TARGET})

    hits: list[dict] = []
    t0 = time.time()
    while time.time() - t0 < 45:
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
        if msg.get("method") == "Network.requestWillBeSent":
            req = msg["params"]["request"]
            u = req.get("url", "")
            if any(k in u for k in ("multimedia/log", "/ananas/status", "/ananas/job", "log/a/", "video/log")):
                hits.append(
                    {
                        "url": u,
                        "method": req.get("method"),
                        "headers": req.get("headers"),
                        "postData": req.get("postData"),
                    }
                )
                print("\n[HIT]", req.get("method"), u[:300])

    print(f"\n共抓到 {len(hits)} 条目标请求")
    (ROOT / "data" / "dump" / "cdp_hits.json").write_text(
        json.dumps(hits, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    for h in hits[:8]:
        print("\n---", h["method"], h["url"][:280])
        if h.get("postData"):
            print("   post:", h["postData"][:300])
finally:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass

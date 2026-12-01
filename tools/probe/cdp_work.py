"""CDP 抓 work / document 卡片的真实请求。"""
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
PORT = 9341
CID, CLZ, KID = "244776863", "145334073", "881714752"
ENC = "2d483923ddb278dba6329e20e5db06e2"
CPI = "485338477"
TARGET = (f"https://mooc1.chaoxing.com/mycourse/studentstudy?chapterId={KID}"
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
    ws = websocket.create_connection(tab["webSocketDebuggerUrl"], timeout=25, suppress_origin=True)
    mid = 0

    def send(method: str, params: dict | None = None) -> int:
        global mid
        mid += 1
        ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        return mid

    def evaluate(expr: str, budget: float = 8.0) -> str:
        i = send("Runtime.evaluate", {"expression": expr, "returnByValue": True})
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

    send("Network.enable")
    send("Page.enable")
    send("Runtime.enable")
    for k, v in cookies.items():
        send("Network.setCookie", {"name": k, "value": v, "domain": ".chaoxing.com", "path": "/"})
    time.sleep(2)
    send("Page.navigate", {"url": TARGET})

    urls: list[str] = []
    t0 = time.time()
    acted = 0
    while time.time() - t0 < 75:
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
                u = msg["params"]["request"].get("url", "")
                urls.append(u)
                if any(k in u for k in ("/work/", "job/document", "job/read", "ananas/job", "answer", "dowork")):
                    print("[HIT]", u[:260])
        el = time.time() - t0
        if acted == 0 and el > 12:
            acted = 1
            print("iframes:", evaluate(
                "JSON.stringify([...document.querySelectorAll('iframe')].map(f=>f.src.slice(0,180)))")[:800])
        if acted == 1 and el > 25:
            acted = 2
            # 点开关卡标签 / 滚动
            print("click:", evaluate("""(()=>{
              let n=0;
              document.querySelectorAll('.tabtags span,.posCatalog_select,.ans-module').forEach(e=>{try{e.click();n++}catch(x){}});
              function w(d,depth){ if(depth>4)return; try{ d.querySelectorAll('.tabtags span').forEach(e=>{try{e.click()}catch(x){}});
                d.querySelectorAll('iframe').forEach(f=>{try{f.contentDocument&&w(f.contentDocument,depth+1)}catch(x){}});}catch(e){} }
              w(document,0);
              return n;
            })()""")[:200])

    print(f"\n总请求 {len(urls)}")
    work = sorted({u for u in urls if any(k in u for k in ("/work", "ananas/job", "/knowledge/", "dowork"))})
    print("相关请求:")
    for u in work[:25]:
        print("  ", u[:240])
    (ROOT / "data" / "dump" / "cdp_work.json").write_text(
        json.dumps({"all": urls[-300:], "work": work[:100]}, ensure_ascii=False, indent=2), encoding="utf-8")
finally:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass

"""CDP v6：递归进入 iframe 找 video 元素并驱动播放。"""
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
PORT = 9338
CID, CLZ, KID = "244776863", "145334073", "881714752"
ENC = "2d483923ddb278dba6329e20e5db06e2"
CPI = "485338477"
TARGET = (f"https://mooc1.chaoxing.com/mycourse/studentstudy?chapterId={KID}"
          f"&courseId={CID}&clazzid={CLZ}&enc={ENC}&cpi={CPI}&ut=s")

WALK = """(()=>{
  const out=[];
  function walk(doc, path, depth){
    if(depth>5) return;
    try{
      const vs=doc.querySelectorAll('video');
      vs.forEach(v=>{
        v.muted=true; v.volume=0;
        try{ if(v.paused){ const p=v.play(); if(p&&p.catch) p.catch(()=>{}); } }catch(e){}
        const b=doc.querySelector('.vjs-big-play-button'); if(b){try{b.click()}catch(e){}}
      });
      if(vs.length) out.push({path, n:vs.length, t:Math.round(vs[0].currentTime), ready:vs[0].readyState, paused:vs[0].paused, dur:Math.round(vs[0].duration||0)});
      const fs=doc.querySelectorAll('iframe');
      fs.forEach((f,i)=>{
        try{ if(f.contentDocument) walk(f.contentDocument, path+'/'+i, depth+1); }catch(e){}
      });
    }catch(e){}
  }
  walk(document,'root',0);
  return JSON.stringify(out);
})()"""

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
args = [CHROME, f"--remote-debugging-port={PORT}", "--remote-allow-origins=*",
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
                return str(m.get("result", {}).get("result", {}).get("value"))
        return ""

    send("Network.enable")
    send("Page.enable")
    send("Runtime.enable")
    for k, v in cookies.items():
        send("Network.setCookie", {"name": k, "value": v, "domain": ".chaoxing.com", "path": "/"})
    time.sleep(2)
    send("Page.navigate", {"url": TARGET})
    time.sleep(15)

    print("videos:", evaluate(WALK)[:500])

    hits: list[dict] = []
    allreq: list[str] = []
    t0 = time.time()
    last = 0.0
    while time.time() - t0 < 90:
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
                allreq.append(u)
                if any(k in u for k in ("multimedia/log", "log/a/", "/ananas/job", "video/log")):
                    req = msg["params"]["request"]
                    hits.append({"url": u, "method": req.get("method"),
                                 "headers": req.get("headers"), "postData": req.get("postData")})
                    print("\n[HIT]", req.get("method"), u[:320])
        el = time.time() - t0
        if el - last > 20:
            last = el
            print("state:", evaluate(WALK)[:380])

    print(f"\n请求 {len(allreq)}，命中 {len(hits)}")
    (ROOT / "data" / "dump" / "cdp_hits6.json").write_text(
        json.dumps({"hits": hits, "all": allreq[-200:]}, ensure_ascii=False, indent=2), encoding="utf-8")
    for h in hits[:5]:
        print("\n---", h["method"], h["url"][:340])
        if h.get("postData"):
            print("   post:", h["postData"][:400])
finally:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass

"""打开文档卡片：抓文档 iframe 的真实 src 与自动上报请求。"""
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
PORT = 9345
CID, CLZ, KID = "244776863", "145334073", "881714752"
ENC = "2d483923ddb278dba6329e20e5db06e2"
CPI = "485338477"
STUDY = (f"https://mooc1.chaoxing.com/mycourse/studentstudy?chapterId={KID}"
         f"&courseId={CID}&clazzid={CLZ}&enc={ENC}&cpi={CPI}&ut=s")

LIST_FRAMES = """(()=>{
  const out=[];
  function walk(doc, path, depth){
    if(depth>5) return;
    doc.querySelectorAll('iframe').forEach((f,i)=>{
      out.push({p:path+'/'+i, src:(f.src||'').slice(0,220), id:f.id||'', cls:(f.className||'').slice(0,80)});
      try{ if(f.contentDocument) walk(f.contentDocument, path+'/'+i, depth+1); }catch(e){}
    });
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

    def evaluate(expr: str, budget: float = 20.0) -> str:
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
    send("Page.navigate", {"url": STUDY})
    time.sleep(16)

    print("切换卡片…")
    evaluate("""(()=>{const t=document.querySelectorAll('.tabtags span'); t.forEach((e,i)=>{ if(/文档|PDF|学习|课件/.test(e.innerText||'')) e.click(); }); t.forEach((e,i)=>{ if(i>0&&i<4) e.click(); }); return t.length})()""", 6)
    time.sleep(6)

    frames = evaluate(LIST_FRAMES)
    (ROOT / "data" / "dump" / "frames.json").write_text(frames or "", encoding="utf-8", errors="ignore")
    try:
        for f in json.loads(frames)[:20]:
            print(f"  {f['p']:10s} {f['src'][:170]}")
    except ValueError:
        print(frames[:600])

    print("\n等待 40 秒观察上报请求…")
    t0 = time.time()
    while time.time() - t0 < 40:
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
            u = msg["params"]["request"].get("url", "")
            if any(k in u for k in ("ananas/job", "job/document", "readv2", "doc/log", "multimedia/log")):
                print("[HIT]", u[:260])
finally:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass

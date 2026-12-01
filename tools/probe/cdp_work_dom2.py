"""抓取 work 页面里 .TiMu 题目的 outerHTML + 提交按钮。"""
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
PORT = 9344
CID, CLZ, KID = "244776863", "145334073", "881714752"
ENC = "2d483923ddb278dba6329e20e5db06e2"
CPI = "485338477"
STUDY = (f"https://mooc1.chaoxing.com/mycourse/studentstudy?chapterId={KID}"
         f"&courseId={CID}&clazzid={CLZ}&enc={ENC}&cpi={CPI}&ut=s")

JS = """(()=>{
  let best=null, bestN=0;
  function walk(doc, depth){
    if(depth>5) return;
    try{
      const t=doc.querySelectorAll('.TiMu');
      if(t.length>bestN){ bestN=t.length; best=doc; }
      doc.querySelectorAll('iframe').forEach(f=>{try{f.contentDocument&&walk(f.contentDocument,depth+1)}catch(e){}});
    }catch(e){}
  }
  walk(document,0);
  if(!best) return JSON.stringify({n:0});
  const out={n:bestN, items:[], submit:[], title:(best.querySelector('.Zy_TItle')||{}).innerText||''};
  [...best.querySelectorAll('.TiMu')].slice(0,3).forEach(e=>out.items.push(e.outerHTML.slice(0,4000)));
  [...best.querySelectorAll('a,button,input[type=button],input[type=submit]')].forEach(e=>{
    const t=(e.innerText||e.value||'').trim();
    if(/提交|保存|确定/.test(t)) out.submit.push({tag:e.tagName, cls:e.className, text:t, id:e.id});
  });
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

    def evaluate(expr: str, budget: float = 30.0) -> str:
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
    time.sleep(20)

    got = evaluate(JS)
    (ROOT / "data" / "dump" / "work_dom2.json").write_text(got or "", encoding="utf-8", errors="ignore")
    try:
        d = json.loads(got)
        print("题目数:", d.get("n"), "| 标题:", str(d.get("title"))[:60])
        print("提交按钮:", d.get("submit")[:5])
        for i, item in enumerate(d.get("items", [])[:2], 1):
            print(f"\n===== 题目 {i} =====")
            print(item[:1800])
    except ValueError:
        print("解析失败:", (got or "")[:500])
finally:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass

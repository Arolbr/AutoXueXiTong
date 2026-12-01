"""打开 study 页，进入 work 卡片 iframe，dump 题目 DOM 结构。"""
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
PORT = 9343
CID, CLZ, KID = "244776863", "145334073", "881714752"
ENC = "2d483923ddb278dba6329e20e5db06e2"
CPI = "485338477"
STUDY = (f"https://mooc1.chaoxing.com/mycourse/studentstudy?chapterId={KID}"
         f"&courseId={CID}&clazzid={CLZ}&enc={ENC}&cpi={CPI}&ut=s")

DUMP = """(()=>{
  const out=[];
  function walk(doc, path, depth){
    if(depth>5) return;
    try{
      const html=doc.body?doc.body.innerHTML:'';
      out.push({path, len:html.length,
                hasWork: /questionLi|TiMu|mark_name|作答|提交/.test(html),
                head: html.slice(0,300)});
      doc.querySelectorAll('iframe').forEach((f,i)=>{
        try{ if(f.contentDocument) walk(f.contentDocument, path+'/'+i, depth+1); }catch(e){}
      });
    }catch(e){}
  }
  walk(document,'root',0);
  return JSON.stringify(out.map(o=>({p:o.path,l:o.len,w:o.hasWork})));
})()"""

PICK = """(()=>{
  let best=null, bestLen=0, bestPath='';
  function walk(doc, path, depth){
    if(depth>5) return;
    try{
      const html=doc.body?doc.body.innerHTML:'';
      if(/questionLi|TiMu|mark_name/.test(html) && html.length>bestLen){ best=html; bestLen=html.length; bestPath=path; }
      doc.querySelectorAll('iframe').forEach((f,i)=>{
        try{ if(f.contentDocument) walk(f.contentDocument, path+'/'+i, depth+1); }catch(e){}
      });
    }catch(e){}
  }
  walk(document,'root',0);
  return JSON.stringify({path:bestPath, len:bestLen, html:best?best.slice(0,9000):''});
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
                return str(m.get("result", {}).get("result", {}).get("value"))
        return ""

    send("Network.enable")
    send("Page.enable")
    send("Runtime.enable")
    for k, v in cookies.items():
        send("Network.setCookie", {"name": k, "value": v, "domain": ".chaoxing.com", "path": "/"})
    time.sleep(2)
    send("Page.navigate", {"url": STUDY})
    time.sleep(18)

    print("frames:", evaluate(DUMP)[:900])
    # 切换 tab 让 work 卡片激活
    evaluate("""(()=>{document.querySelectorAll('.tabtags span').forEach((e,i)=>{ if(i<3) e.click(); }); return 1})()""", 6)
    time.sleep(5)
    got = evaluate(PICK)
    (ROOT / "data" / "dump" / "work_dom.json").write_text(got, encoding="utf-8", errors="ignore")
    try:
        data = json.loads(got)
        print("\npath:", data.get("path"), "len:", data.get("len"))
        print("\nHTML 片段:\n", (data.get("html") or "")[:3000])
    except ValueError:
        print(got[:2000])
finally:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass

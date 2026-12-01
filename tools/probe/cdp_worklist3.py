"""点「作业」后，递归找含作业列表的 iframe，提取条目。"""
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
PORT = 9355
CID, CLZ, CPI = "244776863", "145334073", "485338477"
ENC = "df526996d06a568681f21fbbb6ee2e52"
ENTRY = (f"https://mooc1.chaoxing.com/visit/stucoursemiddle?courseid={CID}"
         f"&clazzid={CLZ}&cpi={CPI}&ismooc2=1&v=2")

FRAMES = """(()=>{
  const out=[];
  function walk(doc, path, depth){
    if(depth>5) return;
    try{
      const t=(doc.body?doc.body.innerText:'').replace(/\\s+/g,' ');
      out.push({p:path, len:t.length, hasWork:/作业|未交|已交|截止/.test(t), head:t.slice(0,120)});
      doc.querySelectorAll('iframe').forEach((f,i)=>{
        try{ if(f.contentDocument) walk(f.contentDocument, path+'/'+i, depth+1); }catch(e){}
      });
    }catch(e){}
  }
  walk(document,'root',0);
  return JSON.stringify(out);
})()"""

PICK = """(()=>{
  let best=null, score=0;
  function walk(doc, depth){
    if(depth>5) return;
    try{
      const t=(doc.body?doc.body.innerText:'');
      const s=(t.match(/作业/g)||[]).length + (t.match(/未交|已交/g)||[]).length*3;
      if(s>score && t.length>200){ score=s; best=doc; }
      doc.querySelectorAll('iframe').forEach(f=>{try{f.contentDocument&&walk(f.contentDocument,depth+1)}catch(e){}});
    }catch(e){}
  }
  walk(document,0);
  if(!best) return JSON.stringify({n:0});
  const rows=[];
  best.querySelectorAll('li,tr,div').forEach(e=>{
    const t=(e.innerText||'').replace(/\\s+/g,' ').trim();
    if(t && t.length<120 && /作业|未交|已交|截止|待做/.test(t) && e.children.length<=4){
      rows.push({cls:(e.className||'').slice(0,50), txt:t.slice(0,110)});
    }
  });
  return JSON.stringify({score, url: location.href, rows: rows.slice(0,12),
                         text: (best.body?best.body.innerText:'').replace(/\\s+/g,' ').slice(0,900)});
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
        time.sleep(0.4)
    return False


PROFILE.mkdir(parents=True, exist_ok=True)
args = [CHROME, "--headless=new", f"--remote-debugging-port={PORT}", "--remote-allow-origins=*",
        f"--user-data-dir={PROFILE}", "--no-first-run", "--no-default-browser-check",
        "--autoplay-policy=no-user-gesture-required", "--mute-audio",
        "--disable-blink-features=AutomationControlled", "about:blank"]

proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
mid = 0


def send(ws, method, params=None) -> int:
    global mid
    mid += 1
    ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
    return mid


def read_eval(ws, expr, budget=12.0) -> str:
    i = send(ws, "Runtime.evaluate", {"expression": expr, "returnByValue": True})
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


try:
    if not wait_devtools():
        raise SystemExit("devtools not ready")
    tab = requests.put(f"http://127.0.0.1:{PORT}/json/new?about:blank", timeout=5).json()
    ws = websocket.create_connection(tab["webSocketDebuggerUrl"], timeout=30, suppress_origin=True)
    send(ws, "Network.enable")
    send(ws, "Page.enable")
    send(ws, "Runtime.enable")
    for k, v in cookies.items():
        send(ws, "Network.setCookie", {"name": k, "value": v, "domain": ".chaoxing.com", "path": "/"})
    time.sleep(2)
    send(ws, "Page.navigate", {"url": ENTRY})
    time.sleep(14)
    read_eval(ws, """(()=>{const a=[...document.querySelectorAll('li,a')].filter(e=>/^作业$/.test((e.innerText||'').trim()));if(a[0])a[0].click();return a.length})()""", 6)
    time.sleep(10)
    print("frames:", read_eval(ws, FRAMES, 12)[:1200])
    print("\nPICK:", read_eval(ws, PICK, 15)[:2200])

    urls = []
    t0 = time.time()
    while time.time() - t0 < 20:
        try:
            ws.settimeout(1.5)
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
            if "work" in u and "work/list" in u:
                urls.append(u)
    for u in dict.fromkeys(urls):
        print("  LIST URL:", u[:260])
finally:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass

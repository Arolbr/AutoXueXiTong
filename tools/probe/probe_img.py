"""探测测验题里的图片：每道题有几张图、图在哪、多大。"""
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
PORT = 9360
CID, CLZ, CPI = "244776863", "145334073", "485338477"
ENC = "2d483923ddb278dba6329e20e5db06e2"
CHAPTERS = {
    "1.1": "881714752",
    "1.2": "881714753",
    "2.1": "881714749",
    "3.1": "881714745",
    "3.2": "881714746",
}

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
  const out=[];
  [...best.querySelectorAll('.TiMu')].forEach((el,i)=>{
    const imgs=[...el.querySelectorAll('img')].map(im=>({
      src:(im.currentSrc||im.src||'').slice(0,90),
      w:im.naturalWidth, h:im.naturalHeight,
      cls:(im.className||'').slice(0,30)
    }));
    const raw=(el.querySelector('.Zy_TItle')?el.querySelector('.Zy_TItle').innerText:'').replace(/\\s+/g,' ').trim();
    const m=raw.match(/【(.{1,8})】/);
    out.push({i:i+1, type:m?m[1]:'', imgs:imgs, stem:raw.slice(0,60)});
  });
  return JSON.stringify({n:bestN, items:out});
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


def read_eval(ws, expr, budget=15.0) -> str:
    i = send(ws, "Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True})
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

    for name, kid in CHAPTERS.items():
        url = (f"https://mooc1.chaoxing.com/mycourse/studentstudy?chapterId={kid}"
               f"&courseId={CID}&clazzid={CLZ}&enc={ENC}&cpi={CPI}&ut=s")
        send(ws, "Page.navigate", {"url": url})
        time.sleep(15)
        read_eval(ws, "(()=>{document.querySelectorAll('.tabtags span').forEach((e,i)=>{if(i<3)e.click()});return 1})()", 5)
        time.sleep(4)
        raw = read_eval(ws, JS)
        try:
            d = json.loads(raw) if raw else {"n": 0}
        except ValueError:
            d = {"n": 0}
        items = d.get("items") or []
        total_img = sum(len(x.get("imgs") or []) for x in items)
        print(f"\n=== {name} === 题数={d.get('n')} 图片总数={total_img}")
        for it in items[:6]:
            imgs = it.get("imgs") or []
            flag = f"  [{len(imgs)} 图]" if imgs else ""
            print(f"  {it['i']}. [{it['type']}]{flag} {it['stem'][:48]}")
            for im in imgs[:2]:
                print(f"      img {im['w']}x{im['h']} {im['src'][:70]}")
finally:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass

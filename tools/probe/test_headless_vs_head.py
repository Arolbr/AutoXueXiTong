"""对比 headless / 有头 两种模式打开 study 页，看哪个不被风控。"""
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

from superstar.api import ChaoxingAPI  # noqa: E402
from superstar.config import load  # noqa: E402
from superstar.course import parse_course_spec  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.logger import setup  # noqa: E402
from superstar.login import Login  # noqa: E402

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
cfg = load()
setup(cfg.storage.log_dir, "WARNING", cfg.runtime.color, 7)
s = ChaoxingSession(cfg)
Login(s, cfg).run()
api = ChaoxingAPI(s, cfg)
course = parse_course_spec("265649836:156224629")
for c in api.list_courses():
    if c.key == course.key:
        course = c
ch = api.list_chapters(course)[13]
url = api.study_url(course, ch)
cookies = {c.name: c.value for c in s.s.cookies}


def run(headless: bool, port: int, label: str) -> None:
    profile = ROOT / "data" / f"chrome-profile-diag-{port}"
    profile.mkdir(parents=True, exist_ok=True)
    args = [CHROME]
    if headless:
        args.append("--headless=new")
    args += [
        f"--remote-debugging-port={port}", "--remote-allow-origins=*",
        f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check",
        "--autoplay-policy=no-user-gesture-required", "--mute-audio",
        "--disable-blink-features=AutomationControlled",
        "--window-size=1280,800", "about:blank",
    ]
    proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    mid = 0

    def send(ws, method, params=None):
        nonlocal mid
        mid += 1
        ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        return mid

    def call(ws, method, params=None, budget=15):
        i = send(ws, method, params)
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
                return m
        return {}

    try:
        ok = False
        for _ in range(40):
            try:
                if requests.get(f"http://127.0.0.1:{port}/json/version", timeout=1).ok:
                    ok = True
                    break
            except requests.RequestException:
                time.sleep(0.4)
        if not ok:
            print(f"{label}: devtools 未就绪")
            return
        tab = requests.put(f"http://127.0.0.1:{port}/json/new?about:blank", timeout=5).json()
        ws = websocket.create_connection(tab["webSocketDebuggerUrl"], timeout=30, suppress_origin=True)
        call(ws, "Page.enable")
        call(ws, "Runtime.enable")
        for k, v in cookies.items():
            send(ws, "Network.setCookie", {"name": k, "value": v, "domain": ".chaoxing.com", "path": "/"})
        time.sleep(2)
        call(ws, "Page.navigate", {"url": url}, 5)
        time.sleep(14)
        r = call(ws, "Runtime.evaluate", {
            "expression": """(()=>{
              let n=0;
              function walk(doc,d){ if(d>5) return;
                try{ doc.querySelectorAll('video').forEach(()=>n++);
                     doc.querySelectorAll('iframe').forEach(f=>{try{f.contentDocument&&walk(f.contentDocument,d+1)}catch(e){}});
                }catch(e){} }
              walk(document,0);
              const t=(document.body?document.body.innerText:'').replace(/\\s+/g,' ').slice(0,80);
              return JSON.stringify({url:location.href.slice(0,90), videos:n, text:t});
            })()""", "returnByValue": True}, 15)
        print(f"{label}: {r.get('result',{}).get('result',{}).get('value')}")
    finally:
        try:
            proc.terminate()
            proc.wait(timeout=5)
        except Exception:  # noqa: BLE001
            pass


run(True, 9420, "headless")
run(False, 9421, "有头  ")

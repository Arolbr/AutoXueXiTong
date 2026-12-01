"""用 CDP frame 树进入跨域 iframe，读取作业区内容。"""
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
PORT = 9357
CID, CLZ, CPI = "244776863", "145334073", "485338477"
ENTRY = (f"https://mooc1.chaoxing.com/visit/stucoursemiddle?courseid={CID}"
         f"&clazzid={CLZ}&cpi={CPI}&ismooc2=1&v=2")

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
events: list[dict] = []


def send(ws, method, params=None) -> int:
    global mid
    mid += 1
    ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
    return mid


def call(ws, method, params=None, budget=12.0) -> dict:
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
        if m.get("method"):
            events.append(m)
        if m.get("id") == i:
            return m
    return {}


try:
    if not wait_devtools():
        raise SystemExit("devtools not ready")
    tab = requests.put(f"http://127.0.0.1:{PORT}/json/new?about:blank", timeout=5).json()
    ws = websocket.create_connection(tab["webSocketDebuggerUrl"], timeout=30, suppress_origin=True)
    call(ws, "Network.enable")
    call(ws, "Page.enable")
    call(ws, "Runtime.enable")
    for k, v in cookies.items():
        send(ws, "Network.setCookie", {"name": k, "value": v, "domain": ".chaoxing.com", "path": "/"})
    time.sleep(2)
    call(ws, "Page.navigate", {"url": ENTRY}, 5)
    time.sleep(15)

    # 点作业
    call(ws, "Runtime.evaluate", {
        "expression": """(()=>{const a=[...document.querySelectorAll('li,a')].filter(e=>/^作业$/.test((e.innerText||'').trim()));if(a[0])a[0].click();return a.length})()""",
        "returnByValue": True}, 6)
    time.sleep(15)

    tree = call(ws, "Page.getFrameTree", {}, 8).get("result", {}).get("frameTree", {})

    def walk(tree_node, depth=0):
        fr = tree_node.get("frame", {})
        print(f"{'  ' * depth}- frame {fr.get('id', '')[:12]} url={fr.get('url', '')[:150]}")
        for ch in tree_node.get("childFrames", []) or []:
            walk(ch, depth + 1)

    walk(tree)

    # 对每个 frame 建 isolated world 读文本
    def frames(node, acc):
        acc.append(node.get("frame", {}))
        for ch in node.get("childFrames", []) or []:
            frames(ch, acc)
        return acc

    all_frames = frames(tree, [])
    for fr in all_frames:
        fid = fr.get("id")
        ctx = call(ws, "Page.createIsolatedWorld", {"frameId": fid, "grantUniveralAccess": True}, 8)
        ctx_id = ctx.get("result", {}).get("executionContextId")
        if not ctx_id:
            continue
        r = call(ws, "Runtime.evaluate", {
            "contextId": ctx_id,
            "expression": "(document.body?document.body.innerText:'').replace(/\\s+/g,' ').slice(0,600)",
            "returnByValue": True}, 10)
        txt = r.get("result", {}).get("result", {}).get("value") or ""
        if txt.strip():
            print(f"\n[frame] {fr.get('url','')[:120]}\n  {txt[:400]}")
finally:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass

"""诊断：作业列表页里 workId 到底藏在哪。"""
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
from superstar.homework import course_entry_url  # noqa: E402

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PROFILE = ROOT / "data" / "chrome-profile"
PORT = 9370

cfg = load()
setup(cfg.storage.log_dir, "WARNING", cfg.runtime.color, 7)
s = ChaoxingSession(cfg)
Login(s, cfg).run()
api = ChaoxingAPI(s, cfg)

course = parse_course_spec("265649749:156224647")
for c in api.list_courses():
    if c.key == course.key:
        course = c
        break
entry = course_entry_url(course)
print("课程:", course.title)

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
    call(ws, "Page.navigate", {"url": entry}, 5)
    time.sleep(14)

    # 点作业
    call(ws, "Runtime.evaluate", {
        "expression": """(()=>{const a=[...document.querySelectorAll('li,a')].filter(e=>/^作业$/.test((e.innerText||'').trim()));if(a[0])a[0].click();return a.length})()""",
        "returnByValue": True}, 6)
    time.sleep(12)

    # 找 work/list frame
    tree = call(ws, "Page.getFrameTree", {}, 8).get("result", {}).get("frameTree", {})
    frames = []

    def collect(node):
        frames.append(node.get("frame", {}))
        for ch in node.get("childFrames", []) or []:
            collect(ch)

    if tree:
        collect(tree)

    for fr in frames:
        if "work/list" not in (fr.get("url") or ""):
            continue
        fid = fr["id"]
        print("\n找到 work/list frame:", fr["url"][:120])
        ctx = call(ws, "Page.createIsolatedWorld", {"frameId": fid, "grantUniveralAccess": True}, 8)
        cid = ctx.get("result", {}).get("executionContextId")
        if not cid:
            continue
        # dump 前 3 个候选条目的完整 outerHTML
        r = call(ws, "Runtime.evaluate", {
            "contextId": cid,
            "expression": """(()=>{
              const out=[];
              const cands=[...document.querySelectorAll('li,tr,div')].filter(e=>{
                const t=(e.innerText||'').replace(/\\s+/g,' ').trim();
                return t && t.length<250 && /作业|未交|已交|截止|待做|提交/.test(t) && e.children.length<=6;
              });
              cands.slice(0,3).forEach(e=>out.push({
                cls:(e.className||'').toString().slice(0,60),
                attrs:[...e.attributes].map(a=>a.name+'='+a.value.slice(0,60)),
                html:e.outerHTML.slice(0,700)
              }));
              return JSON.stringify({n:cands.length, items:out});
            })()""",
            "returnByValue": True}, 15)
        val = r.get("result", {}).get("result", {}).get("value")
        try:
            d = json.loads(val) if val else {}
        except ValueError:
            d = {}
        print("候选条目数:", d.get("n"))
        for i, it in enumerate(d.get("items") or [], 1):
            print(f"\n--- 条目 {i} ---")
            print("  class:", it.get("cls"))
            print("  属性:", it.get("attrs"))
            print("  html:", (it.get("html") or "")[:500])
        break
finally:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass

"""点作业列表里 answerId=0 的条目，看服务端会不会自动创建答题记录。"""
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
from superstar.homework import course_entry_url  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.logger import setup  # noqa: E402
from superstar.login import Login  # noqa: E402

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PROFILE = ROOT / "data" / "chrome-profile-diag"
PORT = 9390
TARGET_WORK = "56791140"  # 项目七，answerId=0

cfg = load()
setup(cfg.storage.log_dir, "WARNING", cfg.runtime.color, 7)
s = ChaoxingSession(cfg)
Login(s, cfg).run()
api = ChaoxingAPI(s, cfg)

course = parse_course_spec("265649749:156224647")
for c in api.list_courses():
    if c.key == course.key:
        course = c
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


def call(ws, method, params=None, budget=15.0) -> dict:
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


def frames_of(ws) -> list[dict]:
    tree = call(ws, "Page.getFrameTree", {}, 8).get("result", {}).get("frameTree", {})
    out: list[dict] = []

    def collect(node):
        out.append(node.get("frame", {}))
        for ch in node.get("childFrames", []) or []:
            collect(ch)

    if tree:
        collect(tree)
    return out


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

    # 切到作业
    call(ws, "Runtime.evaluate", {
        "expression": """(()=>{const a=[...document.querySelectorAll('li,a')].filter(e=>/^作业$/.test((e.innerText||'').trim()));if(a[0])a[0].click();return a.length})()""",
        "returnByValue": True}, 6)
    time.sleep(10)

    # 在 work/list frame 里找目标条目并点击
    lst = next((f for f in frames_of(ws) if "work/list" in (f.get("url") or "")), None)
    if not lst:
        print("没找到 work/list frame")
        sys.exit(1)
    ctx = call(ws, "Page.createIsolatedWorld",
               {"frameId": lst["id"], "grantUniveralAccess": True}, 8).get("result", {}).get("executionContextId")
    print("work/list ctx:", ctx)

    before = call(ws, "Runtime.evaluate", {
        "contextId": ctx,
        "expression": """(()=>{
          const out=[];
          document.querySelectorAll('li[data]').forEach(li=>{
            const d=(li.getAttribute('data')||'').replace(/&amp;/g,'&');
            const m=d.match(/workId=(\\d+)/); const a=d.match(/answerId=(\\d+)/);
            if(m) out.push({workId:m[1], answerId:a?a[1]:'', url:d});
          });
          return JSON.stringify(out);
        })()""", "returnByValue": True}, 12)
    print("列表条目:", str(before.get("result", {}).get("result", {}).get("value"))[:700])

    # 点目标条目
    r = call(ws, "Runtime.evaluate", {
        "contextId": ctx,
        "expression": """(()=>{
          const target=__WID__;
          let hit=null;
          document.querySelectorAll('li[data]').forEach(li=>{
            const d=(li.getAttribute('data')||'').replace(/&amp;/g,'&');
            if(d.indexOf('workId='+target)>=0) hit=li;
          });
          if(!hit) return 'not-found';
          hit.click();
          return 'clicked:'+((hit.getAttribute('data')||'').slice(0,120));
        })()""".replace("__WID__", json.dumps(TARGET_WORK)), "returnByValue": True}, 12)
    print("点击结果:", r.get("result", {}).get("result", {}).get("value"))

    time.sleep(8)
    print("\n点击后的 frame:")
    for fr in frames_of(ws):
        u = fr.get("url") or ""
        if "work" in u or "dowork" in u:
            print("  ", u[:170])
finally:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass

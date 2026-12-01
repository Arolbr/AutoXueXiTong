"""本地验证：fill_text_answers 能不能把文本写进模拟的 UEditor。"""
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

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PROFILE = ROOT / "data" / "chrome-profile-diag"
PORT = 9377

HTML = """<!doctype html><html><head><meta charset="utf-8"><title>t</title></head><body>
<div class="TiMu" data="q1">
  <div class="Zy_TItle">【填空题】植物细胞特有的结构是（ ）、（ ）</div>
  <ul class="Zy_ulTk">
    <span>第一空：</span>
    <div class="edui-editor" id="edui9001"><div class="edui-editor-iframeholder"><iframe id="f9001"></iframe></div></div>
    <span>第二空：</span>
    <div class="edui-editor" id="edui9002"><div class="edui-editor-iframeholder"><iframe id="f9002"></iframe></div></div>
  </ul>
</div>
<div class="TiMu" data="q2">
  <div class="Zy_TItle">【简答题】简述光合作用的意义。</div>
  <ul class="Zy_ulTk">
    <div class="edui-editor" id="edui9003"><div class="edui-editor-iframeholder"><iframe id="f9003"></iframe></div></div>
  </ul>
</div>
</body></html>"""

path = ROOT / "data" / "test_ueditor.html"
path.write_text(HTML, encoding="utf-8")
print("测试页:", path)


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
        "--disable-blink-features=AutomationControlled", "--allow-file-access-from-files",
        "about:blank"]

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


try:
    if not wait_devtools():
        raise SystemExit("devtools not ready")
    tab = requests.put(f"http://127.0.0.1:{PORT}/json/new?about:blank", timeout=5).json()
    ws = websocket.create_connection(tab["webSocketDebuggerUrl"], timeout=30, suppress_origin=True)
    call(ws, "Page.enable")
    call(ws, "Runtime.enable")
    url = path.as_uri()
    call(ws, "Page.navigate", {"url": url}, 5)
    time.sleep(3)

    # 复用项目里真实的 fill_text_answers 实现
    from superstar.config import load
    from superstar.browser import VideoPlayer

    cfg = load()
    player = VideoPlayer(cfg, {}, port=PORT + 100, profile_dir=PROFILE, label="t")
    # 复用现有 ws（不重新启动浏览器）
    player.ws = ws
    player._port = PORT

    res = player.fill_text_answers([
        {"qid": "q1", "values": ["细胞壁", "叶绿体"]},
        {"qid": "q2", "values": ["把光能转化为化学能，为生命活动提供物质和能量"]},
    ])
    print("填写结果:", json.dumps(res, ensure_ascii=False))

    time.sleep(1)
    r = call(ws, "Runtime.evaluate", {
        "expression": """(()=>{
          const out={};
          ['f9001','f9002','f9003'].forEach(id=>{
            const f=document.getElementById(id);
            out[id]= f && f.contentDocument && f.contentDocument.body ? f.contentDocument.body.innerHTML : '(空)';
          });
          return JSON.stringify(out);
        })()""",
        "returnByValue": True}, 12)
    print("iframe 内容:", (r.get("result", {}).get("result", {}).get("value") or "")[:600])
finally:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass

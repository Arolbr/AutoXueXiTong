"""诊断 UEditor：填空题/简答题的输入框怎么写入。"""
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
PROFILE = ROOT / "data" / "chrome-profile-diag"
PORT = 9376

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
chapters = api.list_chapters(course)
# 找一个还没做完的章节测验
target = None
for ch in chapters:
    if ch.finished:
        continue
    try:
        jobs = api.get_jobs(course, ch)
    except Exception:  # noqa: BLE001
        continue
    quiz = next((j for j in jobs if j.kind == "quiz"), None)
    if quiz:
        target = (ch, quiz)
        break

if not target:
    print("没找到测验章节")
    sys.exit(1)

ch, quiz = target
url = api.study_url(course, ch)
print(f"章节 {ch.num} {ch.title} | workId={quiz.job_id}")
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
    call(ws, "Page.navigate", {"url": url}, 5)
    time.sleep(16)
    # 切到测验卡
    call(ws, "Runtime.evaluate", {
        "expression": """(()=>{document.querySelectorAll('.tabtags span,.posCatalog_select').forEach((e,i)=>{if(i<3)e.click()});return 1})()""",
        "returnByValue": True}, 6)
    time.sleep(6)

    r = call(ws, "Runtime.evaluate", {
        "expression": """(()=>{
          const out={};
          out.hasUE = typeof window.UE !== 'undefined';
          out.hasInstances = Array.isArray(window.UEDITOR_INSTANCES) ? window.UEDITOR_INSTANCES.length : (window.UEDITOR_INSTANCES?1:0);
          out.eduiEditors = document.querySelectorAll('.edui-editor').length;
          out.iframesInEditors = document.querySelectorAll('.edui-editor iframe').length;
          out.textareas = document.querySelectorAll('textarea').length;
          const ids=[];
          document.querySelectorAll('.edui-editor').forEach((e,i)=>{ if(i<6) ids.push(e.id); });
          out.editorIds = ids;
          // 找第一个空题
          const timu=document.querySelectorAll('.TiMu');
          out.timuCount=timu.length;
          if(timu.length){
            const first=timu[0];
            out.firstType=(first.querySelector('.Zy_TItle')||{}).innerText ? first.querySelector('.Zy_TItle').innerText.slice(0,40) : '';
            out.firstHasEditor = !!first.querySelector('.edui-editor');
            out.firstEditorId = first.querySelector('.edui-editor') ? first.querySelector('.edui-editor').id : '';
            out.firstHtml = first.outerHTML.slice(0,600);
          }
          return JSON.stringify(out);
        })()""",
        "returnByValue": True}, 15)
    print((r.get("result", {}).get("result", {}).get("value") or "")[:2000])
finally:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass

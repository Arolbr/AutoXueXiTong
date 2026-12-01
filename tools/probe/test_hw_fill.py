"""验证：按 AI 答案点击选项，检查 input 值是否更新（不提交）。"""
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

from superstar.ai import AIAnswerer, Question  # noqa: E402
from superstar.config import load  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.login import Login  # noqa: E402
from superstar.logger import setup  # noqa: E402
from superstar.quiz import _OPT_SPLIT, detect_type, ocr_questions  # noqa: E402
from superstar.tasks import close_player, get_player  # noqa: E402
from superstar.api import ChaoxingAPI  # noqa: E402
from superstar.course import parse_course_spec  # noqa: E402

CHROME = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
PROFILE = ROOT / "data" / "chrome-profile-diag"
PORT = 9374
TARGET = (
    "https://mooc1.chaoxing.com/mooc-ans/mooc2/work/task?courseId=265649749"
    "&classId=156224647&cpi=582703109&workId=56791306"
    "&answerId=56312017&enc=653ccbeb7ddf7896974eed70571dc1a4"
)

cfg = load()
setup(cfg.storage.log_dir, "INFO", cfg.runtime.color, 7)
s = ChaoxingSession(cfg)
Login(s, cfg).run()
api = ChaoxingAPI(s, cfg)
course = parse_course_spec("265649749:156224647")
for c in api.list_courses():
    if c.key == course.key:
        course = c
        break
cookies = {c.name: c.value for c in s.s.cookies}

# 1) 用项目自己的提取逻辑拿题目
player = get_player(cfg, api)
data = player.extract_work(TARGET)
items = data.get("items") or []
print(f"提取 {len(items)} 题")
questions = []
for i, it in enumerate(items, 1):
    stem = str(it.get("stem") or "")
    opts = []
    for j, o in enumerate(it.get("opts") or []):
        m = _OPT_SPLIT.match(str(o).strip())
        opts.append((m.group(1).upper(), m.group(2).strip()) if m else (chr(65 + j), str(o).strip()))
    questions.append(Question(
        qid=str(it.get("id") or i),
        qtype=detect_type(str(it.get("type") or "") + stem, len(opts)),
        stem=stem, options=opts,
        images=list(it.get("imgs") or []), rect=it.get("rect"),
    ))

shots = ocr_questions(questions, player, cfg)
answerer = AIAnswerer(cfg)
answers = []
for q in questions:
    ans = answerer.answer(q, image_b64=shots.get(len(answers), ""))
    answers.append(ans)
    print(f"  {q.qid} [{q.qtype}] -> {ans.value or '(空)'} {ans.confidence:.2f}")

# 2) 打开同一个页面（独立 tab），按答案点击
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
    call(ws, "Page.navigate", {"url": TARGET}, 5)
    time.sleep(16)

    # 逐题点击
    for ans in answers:
        if not ans.accepted or not ans.value:
            print(f"  跳过 {ans.question.qid}（未达标）")
            continue
        qid = ans.question.qid
        letters = list(ans.value) if ans.question.qtype in ("single", "multiple") else []
        js = """(()=>{
          const qid=__QID__;
          const letters=__LETTERS__;
          const q=document.getElementById('question'+qid)
                 || document.querySelector('.questionLi[data="'+qid+'"]')
                 || document.querySelector('[id="question'+qid+'"]');
          if(!q) return JSON.stringify({ok:false, reason:'题目节点没找到'});
          let clicked=0;
          q.querySelectorAll('.answerBg').forEach(bg=>{
            const sp=bg.querySelector('span[data]');
            const letter=sp?(sp.getAttribute('data')||'').trim().toUpperCase():'';
            if(letters.includes(letter)){ try{bg.click(); clicked++;}catch(e){} }
          });
          const inp=document.getElementById('answer'+qid);
          return JSON.stringify({ok:clicked>0, clicked:clicked,
                                 inputValue: inp?inp.value:null});
        })()"""
        js = js.replace("__QID__", json.dumps(str(qid))).replace("__LETTERS__", json.dumps(letters))
        r = call(ws, "Runtime.evaluate", {"expression": js, "returnByValue": True}, 12)
        out = r.get("result", {}).get("result", {}).get("value") or ""
        print(f"  填 {qid} -> {letters}: {out}")

    # 汇总所有 input 值
    r = call(ws, "Runtime.evaluate", {
        "expression": """(()=>{
          const out={};
          document.querySelectorAll('input[id^=answer]').forEach(i=>{
            if(i.id!=='answertype' && !i.id.startsWith('answertype')) out[i.id]=i.value;
          });
          return JSON.stringify(out);
        })()""",
        "returnByValue": True}, 12)
    print("\n所有答案 input:", (r.get("result", {}).get("result", {}).get("value") or "")[:600])
finally:
    try:
        proc.terminate()
        proc.wait(timeout=5)
    except Exception:  # noqa: BLE001
        pass
    close_player()

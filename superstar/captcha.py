"""学习通 9010 图片验证码：自动识别 + 重试 + 人工兜底。

流程：
  1. 抓图 -> ddddocr 识别 -> 提交，最多自动重试 MAX_AUTO 次（每次都是新图）
  2. 全部失败 -> 把图存盘并打开，控制台提示用户手动输入
  3. 用户输入后再提交；仍失败则再给一次机会，最后才放弃

手动输入这一段历史上踩过三个坑（都已修）：
  * 图片永远写到同一个 captcha_manual.png：Windows 看图程序不会刷新，
    用户看到的是上一张图，照着输必然错 -> 现在每次用带毫秒的唯一文件名；
  * 只看 HTTP 状态码判断成功：服务端「验证码错误」也是 200，
    于是日志说「验证码通过」，紧接着接口仍被拦 -> 现在会读响应体里的失败字样；
  * 抓不到新图就回退到旧图：服务端已经换了图，用户照着旧图输 -> 现在只重试抓图，
    不再拿旧图凑数。
"""
from __future__ import annotations

import os
import re
import sys
import time
from pathlib import Path
from typing import Any

from .logger import get

log = get("captcha")

BASE = "https://mooc1.chaoxing.com"

# 外部（Web 桥）可以挂一个钩子接管人工输入：
#   PROMPT_HOOK(image_bytes, attempt, timeout) -> (code, timed_out)
# 不挂就退回控制台 input()，命令行行为完全不变。
PROMPT_HOOK = None


def set_prompt_hook(fn) -> None:
    global PROMPT_HOOK
    PROMPT_HOOK = fn

# 站点 2026-12 改版：老的 /processVerifyPng.ac 已经 404，
# 新的验证码走 kaptcha-img（图片）+ ajaxValidate（校验）。
NEW_IMG_PATHS = (
    "/mooc-ans/kaptcha-img/code",
    "/mooc-ans/verifyCode/studychapter",
)
NEW_VALIDATE_PATHS = (
    "/mooc-ans/kaptcha-img/ajaxValidate",
    "/mooc-ans/kaptcha-img/ajaxValidate2",
)
ROOT = Path(__file__).resolve().parents[1]
CAPTCHA_DIR = ROOT / "data" / "captcha"

MAX_AUTO = 8          # 自动重试上限（用户要求 5~8 次）
MAX_MANUAL = 2        # 手动输错几次就放弃（输错才算，超时/过期不算）
MANUAL_TIMEOUT = 180.0  # 手动输入等待秒数；超时就换一张新图，避免拿过期图去提交
MAX_PROMPTS = 5       # 手动阶段最多换几张图
MIN_CODE, MAX_CODE = 3, 6   # 手动输入接受的字符数（图上是 4 位，放宽一点防手误）

_ocr: Any = None

# 服务端「验证码错误」页面的特征词：命中就说明这次没过，别看状态码
# 只认明确的失败特征。不要放 "error"/"fail" 这种泛词：
# 成功页里出现一个 error 字样就会被误判成失败，白白多走一轮人工输入。
_FAIL_HINTS = ("验证码错误", "验证码不正确", "验证码有误", "已失效", "已过期",
               "\"status\":false", "\"success\":false")


_rapid: Any = None
_rapid_broken = False


def warmup() -> str:
    """启动时预热：优先 RapidOCR，其次 ddddocr。返回实际可用的引擎名。"""
    if _rapid_engine(30) is not None:
        return "rapidocr"
    if _engine(20) is not None:
        return "ddddocr"
    return ""


def _rapid_engine(timeout: float = 30.0):
    """优先用 RapidOCR（对线程环境更稳），没装就返回 None。"""
    global _rapid, _rapid_broken
    if _rapid is not None:
        return _rapid
    if _rapid_broken:
        return None
    try:
        from rapidocr_onnxruntime import RapidOCR
    except Exception as exc:  # noqa: BLE001
        _rapid_broken = True
        log.info("RapidOCR 未安装（%s），改用 ddddocr", exc)
        return None

    import threading as _th

    box: dict = {}
    done = _th.Event()

    def _init() -> None:
        try:
            box["eng"] = RapidOCR()
        except Exception as exc:  # noqa: BLE001
            box["err"] = exc
        finally:
            done.set()

    _th.Thread(target=_init, daemon=True).start()
    if not done.wait(timeout):
        _rapid_broken = True
        log.info("RapidOCR 初始化超时（>%ds），改用 ddddocr", int(timeout))
        return None
    if "err" in box:
        _rapid_broken = True
        log.info("RapidOCR 初始化失败（%s），改用 ddddocr", box["err"])
        return None
    _rapid = box["eng"]
    log.info("验证码: RapidOCR 已就绪")
    return _rapid


_ocr_broken = False


def _engine(timeout: float = 20.0):
    """加载 ddddocr。首次初始化可能很慢甚至卡死，这里加超时保护。"""
    global _ocr, _ocr_broken
    if _ocr is not None:
        return _ocr
    if _ocr_broken:
        return None

    import threading as _th

    # 主线程里 onnxruntime 初始化很稳（实测 0.1s）；子线程里偶发死锁，所以主线程直连
    if _th.current_thread() is _th.main_thread():
        try:
            import ddddocr

            _ocr = ddddocr.DdddOcr(show_ad=False)
            log.info("验证码: ddddocr 已就绪（主线程直连）")
            return _ocr
        except Exception as exc:  # noqa: BLE001
            _ocr_broken = True
            log.error("ddddocr 初始化失败: %s", exc)
            return None

    box: dict = {}
    done = _th.Event()

    def _init() -> None:
        try:
            import ddddocr

            box["eng"] = ddddocr.DdddOcr(show_ad=False)
        except Exception as exc:  # noqa: BLE001
            box["err"] = exc
        finally:
            done.set()

    log.info("验证码: 正在加载 ddddocr（最多等 %d 秒）…", int(timeout))
    _t = _th.Thread(target=_init, daemon=True)
    _t.start()
    if not done.wait(timeout):
        _ocr_broken = True
        log.error("ddddocr 初始化超时（>%ds），本次改为纯人工输入", int(timeout))
        return None
    if "err" in box:
        _ocr_broken = True
        log.error("ddddocr 初始化失败: %s", box["err"])
        return None
    _ocr = box["eng"]
    log.info("验证码: ddddocr 已就绪")
    return _ocr


def _normalize_code(raw: Any) -> str:
    """把识别结果洗成纯字母数字（验证码只认这四/五位）。"""
    if not raw:
        return ""
    txt = "".join(ch for ch in str(raw) if ch.isalnum())
    return txt.lower()[:6]   # 学习通验证码最长 6 位


def recognize(img_bytes: bytes, tries: int = 2, timeout: float = 20.0) -> str:
    """识别验证码：RapidOCR 优先，失败再退 ddddocr。"""
    rap = _rapid_engine()
    if rap is not None:
        try:
            res = rap(img_bytes)
            items = res[0] if isinstance(res, tuple) else res
            texts = "".join(str(it[1]) for it in (items or []) if len(it) > 1)
            code = _normalize_code(texts)
            if len(code) >= 4:
                return code
            log.debug("RapidOCR 结果不足: %r", texts)
        except Exception as exc:  # noqa: BLE001
            log.debug("RapidOCR 识别异常: %s", exc)

    eng = _engine()
    if eng is None:
        return ""

    import threading as _th

    for i in range(tries):
        box: dict = {}
        done = _th.Event()

        def _run() -> None:
            try:
                box["txt"] = eng.classification(img_bytes) or ""
            except Exception as exc:  # noqa: BLE001
                box["err"] = exc
            finally:
                done.set()

        _th.Thread(target=_run, daemon=True).start()
        if not done.wait(timeout):
            log.warning("验证码识别超时（>%ds）", int(timeout))
            return ""
        if "err" in box:
            log.debug("ddddocr 异常: %s", box["err"])
        txt = box.get("txt", "")
        clean = _normalize_code(txt)
        if len(clean) >= 4:
            return clean
        log.debug("第 %d 次识别不足 4 位: %r", i + 1, txt)
    return ""


def _fetch_image(session: Any, referer: str, tries: int = 3) -> bytes:
    """抓一张新的验证码图。抓不到就重试，绝不返回旧图。"""
    for i in range(tries):
        urls = [f"{BASE}/processVerifyPng.ac?t={int(time.time() * 1000)}"]
        urls += [f"{BASE}{p}?t={int(time.time() * 1000)}" for p in NEW_IMG_PATHS]
        for u in urls:
            try:
                ir = session.get(u, referer=referer or BASE)
            except Exception as exc:  # noqa: BLE001
                log.debug("取验证码图失败(%d/%d) %s: %s", i + 1, tries, u[-30:], exc)
                continue
            ctype = (ir.headers.get("Content-Type") or "").lower()
            if ir.status_code == 200 and "image" in ctype and len(ir.content or b"") >= 200:
                if "processVerifyPng" not in u:
                    log.debug("验证码新接口生效: %s", u[-40:])
                return ir.content
        time.sleep(0.6)
        continue
        log.debug("验证码图异常(%d/%d): %s %s bytes",
                  i + 1, tries, ir.status_code, len(ir.content or b""))
        time.sleep(0.6)
    return b""



# ---------------------------------------------------------------- 页面路径 ----
# 站点改版后 /processVerifyPng.ac 已经 404（2026-12-04 实测），
# 所以不再猜地址：直接从风控页 DOM 里找验证码图片 / 提交框。
JS_FIND_CAPTCHA = r"""(()=>{
  const urls=[];
  function walk(doc, depth){
    if(depth>3) return;
    try{
      doc.querySelectorAll('img').forEach(im=>{
        const s=im.src||'';
        if(/verify|captcha|processVerify|\.png/i.test(s)) urls.push(s);
      });
      doc.querySelectorAll('iframe,frame').forEach(f=>{
        try{ if(f.contentDocument) walk(f.contentDocument, depth+1); }catch(e){}
      });
    }catch(e){}
  }
  walk(document,0);
  return JSON.stringify([...new Set(urls)].slice(0,8));
})()"""

JS_FETCH_B64 = r"""(async(u)=>{
  try{
    const r=await fetch(u,{credentials:'include'});
    const b=await r.arrayBuffer(); const a=new Uint8Array(b);
    let s=''; for(let i=0;i<a.length;i++) s+=String.fromCharCode(a[i]);
    return JSON.stringify({ok:true, len:a.length, b64:btoa(s)});
  }catch(e){ return JSON.stringify({ok:false, err:String(e)}); }
})"""

JS_SUBMIT_CAPTCHA = r"""((code)=>{
  function walk(doc, depth){
    if(depth>3) return false;
    try{
      const inp=doc.querySelector('input[name*=code],input[id*=code],input[placeholder*=验证码],input[placeholder*=图片]');
      if(inp){
        inp.value=code;
        inp.dispatchEvent(new Event('input',{bubbles:true}));
        inp.dispatchEvent(new Event('change',{bubbles:true}));
        const btn=doc.querySelector('button[type=submit],input[type=submit],.submit,a.submit,.btn-submit');
        if(btn){ btn.click(); return true; }
        const form=inp.closest('form');
        if(form){ form.submit(); return true; }
      }
      for(const f of doc.querySelectorAll('iframe,frame')){
        try{ if(f.contentDocument && walk(f.contentDocument, depth+1)) return true; }catch(e){}
      }
    }catch(e){}
    return false;
  }
  return walk(document,0);
})"""


def _page_image(player: Any) -> bytes:
    """从风控页 DOM 里找验证码图并下载（自带 cookie）。"""
    if player is None:
        return b""
    try:
        raw = player._eval(JS_FIND_CAPTCHA, 15)
        urls = json.loads(raw) if raw else []
    except Exception:  # noqa: BLE001
        urls = []
    for u in urls or []:
        try:
            js = f"({JS_FETCH_B64})({json.dumps(u)})"
            out = player._eval(f"(async()=>{js})()", 25)
            data = json.loads(out) if out else {}
            if data.get("ok") and data.get("b64"):
                img = base64.b64decode(data["b64"])
                if len(img) >= 200:
                    log.info("从页面拿到验证码图（%d 字节）", len(img))
                    return img
        except Exception:  # noqa: BLE001
            continue
    return b""


def _page_submit(player: Any, code: str) -> bool:
    if player is None:
        return False
    try:
        return bool(player._eval(f"({JS_SUBMIT_CAPTCHA})({json.dumps(code)})", 15))
    except Exception:  # noqa: BLE001
        return False


def _grab(session: Any, referer: str, player: Any = None, tries: int = 1) -> bytes:
    """先走接口，接口没了（404）就走页面。"""
    img = _fetch_image(session, referer, tries=tries)
    if img:
        return img
    return _page_image(player)


def _post_code(session: Any, referer: str, code: str) -> tuple[bool, str]:
    """提交验证码，返回 (是否通过, 状态)。

    状态：
      ok        服务端接受
      rejected  码不对（200/302 里带「验证码错误」这类字样）
      expired   404/410 —— 这张图/这个会话已经失效（比如隔了几小时才输入）
      error     其它网络或服务端异常

    为什么区分 expired：自动阶段同一个接口是 302 通过，手动阶段却返回 404，
    实机日志里就是这么出现的——提示挂了三小时，验证码上下文早没了。
    这种情况再重试同一个码毫无意义，必须换新图。
    """
    try:
        vr = session.post(f"{BASE}/html/processVerify.ac",
                          data={"app": "0", "ucode": code},
                          referer=referer or BASE, allow_redirects=False)
    except Exception as exc:  # noqa: BLE001
        log.debug("提交验证码失败: %s", exc)
        return False, "error"
    body = (vr.text or "")[:500]
    status = vr.status_code
    if status in (404, 410):
        log.warning("验证码 %s 提交 -> %s（这张图/会话已过期）", code, status)
        return False, "expired"
    if status in (200, 302, 303):
        low = body.lower()
        if any(k in body or k in low for k in _FAIL_HINTS):
            log.warning("验证码 %s 被服务端拒绝: %s", code, body.strip()[:120] or "(空响应)")
            return False, "rejected"
        log.info("验证码 %s 提交 -> %s", code, status)
        return True, "ok"
    log.warning("验证码 %s 提交返回 %s: %s", code, status, body.strip()[:120])
    return False, "error"


def _post_code_new(session: Any, referer: str, code: str) -> tuple[bool, str]:
    """新版校验接口（/mooc-ans/kaptcha-img/ajaxValidate）。"""
    for path in NEW_VALIDATE_PATHS:
        try:
            r = session.post(f"{BASE}{path}", data={"code": code, "validate": code},
                             referer=referer or BASE)
            body = (r.text or "").strip()
            if r.status_code == 200 and body:
                try:
                    data = json.loads(body)
                except Exception:  # noqa: BLE001
                    data = {}
                if isinstance(data, dict):
                    if data.get("status") is True or data.get("success") is True or data.get("result") is True:
                        return True, "ok"
                    if data.get("status") is False:
                        return False, "rejected"
                if body.lower() in ("true", "ok", "1"):
                    return True, "ok"
        except Exception as exc:  # noqa: BLE001
            log.debug("新校验接口失败 %s: %s", path[-20:], exc)
    return False, ""


def _submit(session: Any, referer: str, code: str) -> bool:
    """兼容旧签名：只要是否通过。"""
    ok, _status = _post_code(session, referer, code)
    if not ok:
        ok2, st2 = _post_code_new(session, referer, code)
        ok, _status = (ok2, st2) if ok2 or st2 else (ok, _status)
    return ok


def _save_and_open(img: bytes) -> Path:
    """把验证码存盘并用系统看图程序打开。

    文件名带毫秒：同一个路径反复覆盖时，看图程序（尤其 Windows 照片/画图）
    经常不刷新，用户看到的是上一张，照着输必然错——这是「手动输入总是被拒」的主因。
    """
    out_dir = CAPTCHA_DIR
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except Exception:  # noqa: BLE001
        out_dir = Path.cwd()
    stamp = f"{time.strftime('%Y%m%d-%H%M%S')}-{int(time.time() * 1000) % 1000:03d}"
    p = out_dir / f"manual-{stamp}.png"
    try:
        p.write_bytes(img)
    except Exception as exc:  # noqa: BLE001
        log.warning("验证码图片保存失败: %s", exc)
        return p
    try:
        if sys.platform.startswith("win"):
            os.startfile(str(p))  # noqa: S606
        elif sys.platform == "darwin":
            os.system(f'open "{p}"')  # noqa: S605
        else:
            os.system(f'xdg-open "{p}" >/dev/null 2>&1')  # noqa: S605
    except Exception as exc:  # noqa: BLE001
        log.debug("自动打开图片失败（不影响手动输入）: %s", exc)
    return p


def _input_with_timeout(prompt: str, timeout: float) -> tuple[str, bool]:
    """带超时的 input()。返回 (输入内容, 是否超时)。

    为什么要这个：实机日志里提示在 13:49 挂起，用户 16:46 才回来输入，
    验证码会话早失效，提交直接 404。挂一个普通 input() 就等于让会话过期。
    Windows 用 msvcrt 轮询，其它平台用 select。
    """
    print(prompt, end="", flush=True)
    if sys.platform.startswith("win"):
        try:
            import msvcrt
        except Exception:  # noqa: BLE001
            return (input() or ""), False
        buf = ""
        t0 = time.time()
        while time.time() - t0 < timeout:
            if msvcrt.kbhit():
                ch = msvcrt.getwch()
                if ch in ("\r", "\n"):
                    print()
                    return buf, False
                if ch in ("\x08", "\x7f"):
                    if buf:
                        buf = buf[:-1]
                        print("\b \b", end="", flush=True)
                    continue
                if ch == "\x03":
                    raise KeyboardInterrupt
                if ch.isprintable():
                    buf += ch
                    print(ch, end="", flush=True)
            time.sleep(0.05)
        print()
        return buf, True

    try:
        import select

        ready, _, _ = select.select([sys.stdin], [], [], timeout)
        if not ready:
            return "", True
        return (sys.stdin.readline() or "").rstrip("\r\n"), False
    except Exception:  # noqa: BLE001
        return (input() or ""), False


def _prompt_manual(p: Path, attempt: int = 1, timeout: float = MANUAL_TIMEOUT) -> tuple[str, bool]:
    """控制台让用户手动输入验证码，返回 (输入, 是否超时)。"""
    print()
    print("=" * 72)
    print("学习通风控要求输入验证码。程序已自动识别多次都不对，现在需要你手动输入。")
    print(f"验证码图片（第 {attempt} 张，每次都会刷新成新图）: {p}")
    print(f"提示：图上是 4 位字母数字；{timeout:.0f} 秒内不输入会自动换一张，"
          "因为验证码会过期，拿旧图去提交一定失败。")
    print("=" * 72, flush=True)
    try:
        return _input_with_timeout(f"请输入验证码（第 {attempt} 张，超时自动换图）: ", timeout)
    except (EOFError, KeyboardInterrupt):
        return "", False


def solve(session: Any, referer: str = "", max_auto: int = MAX_AUTO,
          allow_manual: bool = True, player: Any = None) -> bool:
    """抓图 -> 识别 -> 提交。自动重试 max_auto 次，全失败转人工。

    返回 True 表示服务端接受了这次验证码（调用方仍需复查接口是否真的放行）。
    """
    # ---------- 阶段一：自动识别重试 ----------
    fetch_fail = 0
    for rnd in range(1, max_auto + 1):
        log.info("验证码[%d/%d] 取图…", rnd, max_auto)
        img = _grab(session, referer, player, tries=1)
        if not img:
            fetch_fail += 1
            # 连图都拿不到，说明这个会话已经被挡在验证码接口外面了：
            # 继续撞只会把风控评分刷得更高，直接停。
            if fetch_fail >= 3:
                log.error(
                    "连续 %d 次没拿到验证码图（旧接口已 404，页面里也没找到图片）；"
                    "若是站点又改版，请把风控页 URL 反馈给作者",
                    fetch_fail,
                )
                return False
            time.sleep(2.0)
            continue
        fetch_fail = 0
        log.info("验证码[%d/%d] 识别中（图 %d KB）…", rnd, max_auto, max(1, len(img) // 1024))
        code = recognize(img)
        if code:
            log.info("验证码识别结果: %s", code)
        elif _ocr_broken:
            log.warning("OCR 不可用，跳过自动识别，直接转人工输入")
            break
        else:
            log.info("验证码识别失败（第 %d/%d 次）", rnd, max_auto)
        if not code:
            log.warning("验证码识别失败（第 %d/%d 次）", rnd, max_auto)
            time.sleep(0.8)
            continue
        if _submit(session, referer, code) or _page_submit(player, code):
            log.info("验证码通过（第 %d/%d 次）", rnd, max_auto)
            return True
        log.warning("验证码 %s 被拒（第 %d/%d 次），换图重试", code, rnd, max_auto)
        time.sleep(1.0)

    if not allow_manual:
        log.error("自动识别 %d 次均失败，已放弃", max_auto)
        return False

    # 非交互环境（IDE / 计划任务 / 管道）里 input() 会立刻 EOF，
    # 与其静默失败，不如把原因说清楚。
    try:
        interactive = bool(sys.stdin) and sys.stdin.isatty()
    except Exception:  # noqa: BLE001
        interactive = False
    hook = PROMPT_HOOK
    if not interactive and hook is None:
        log.error("当前不是交互式终端，无法手动输入验证码；请在命令行窗口里直接运行 run.bat")
        return False

    # ---------- 阶段二：人工兜底 ----------
    # 输错才算一次；「超时没输入」「图过期(404)」都不计入错误次数，只换新图。
    wrong = 0
    prompts = 0
    timeouts = 0
    while wrong < MAX_MANUAL and prompts < MAX_PROMPTS:
        prompts += 1
        img = _grab(session, referer, player)
        if not img:
            log.warning("第 %d 张验证码图没抓到（接口不给图）", prompts)
            if prompts >= 3:
                log.error("验证码图接口持续不可用，已停止（休息一会儿再重跑）")
                return False
            time.sleep(2.0)
            continue
        if PROMPT_HOOK is not None:
            try:
                code, timed_out = PROMPT_HOOK(img, prompts, MANUAL_TIMEOUT)
            except Exception as exc:  # noqa: BLE001
                log.warning("外部验证码钩子异常，退回控制台: %s", exc)
                p = _save_and_open(img)
                code, timed_out = _prompt_manual(p, prompts, MANUAL_TIMEOUT)
        else:
            p = _save_and_open(img)
            code, timed_out = _prompt_manual(p, prompts, MANUAL_TIMEOUT)
        if timed_out and not code:
            timeouts += 1
            if timeouts >= 2:
                # 人不在电脑前，换图也是白换：直接停，别让会话在后台空转
                log.error("连续 %.0f 秒没有输入验证码，已停止（人在电脑前时重跑即可）", MANUAL_TIMEOUT)
                return False
            log.warning("等了 %.0f 秒没输入，换一张新图（旧图已经过期了）", MANUAL_TIMEOUT)
            continue
        timeouts = 0
        if not code:
            log.warning("没有输入，换一张新图")
            continue
        clean = _normalize_code(code)
        if not (MIN_CODE <= len(clean) <= MAX_CODE):
            log.warning("输入的不是 %d~%d 位字母数字：%r", MIN_CODE, MAX_CODE, code)
            continue
        ok, status = _post_code(session, referer, clean)
        if not ok and _page_submit(player, clean):
            ok, status = True, "ok"
        if ok:
            log.info("手动验证码通过")
            return True
        if status == "expired":
            log.warning("这张验证码已过期（服务端 404），换新图重来（不计入错误次数）")
            continue
        wrong += 1
        log.warning("手动验证码 %s 被拒（错误 %d/%d）", clean, wrong, MAX_MANUAL)
        time.sleep(1.0)

    log.error("人工输入也未通过，放弃本次验证（可刷新页面后重试）")
    return False

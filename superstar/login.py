"""登录模块。

策略（按 login_mode 选择，auto 时依次尝试）：
  1. fanyalogin  —— 网页版标准表单登录（手机号 / 学号 + 密码）
  2. api_login   —— passport2 的 JSON 接口登录（部分老账号可用）
  3. 复用 cookie —— data/cookies.json 里还有效就不登录

验证码：接口返回「验证码错误」时，拉 /num/code 图片存盘，
captcha_mode=manual 时在控制台让你手输。
"""
from __future__ import annotations

import base64
import random
import sys
import time
from pathlib import Path
from typing import Any

from . import endpoints as ep
from .config import Config
from .crypto import aes_encrypt
from .http import ChaoxingSession
from .logger import console, get

log = get("login")


class LoginError(RuntimeError):
    pass


class Login:
    def __init__(self, session: ChaoxingSession, cfg: Config):
        self.s = session
        self.cfg = cfg
        self.result: dict[str, Any] = {}
        self._captcha_rounds = 0   # 验证码最多折腾 2 轮，避免无限递归
        # 学习通自己给出的失败原因（msg 等），或会话校验失败的具体原因。
        # 抛错时优先用它，别只丢一句「未拿到有效会话」让用户猜。
        self.last_reason = ""

    # ------------------------------------------------------------------ 主流程 ----
    def _t(self, name: str, t0: float) -> None:
        log.info("  登录·%s 完成（%.1fs）", name, time.time() - t0)

    def run(self, force: bool = False) -> dict[str, Any]:
        force = force or self.cfg.account.force_relogin

        # ① 配置里给了 cookie —— 直接用，跳过密码登录
        if self.cfg.account.cookie:
            log.info("使用 config.ini 中的 cookie 登录")
            if self.import_cookie(self.cfg.account.cookie) and self._verify():
                self.s.save_cookies()
                return self.result
            log.warning("配置里的 cookie 已失效")

        if not force and self.s.logged_in:
            log.info("检测到本地 cookie（_uid=%s），校验中…", self.s.uid)
            if self._verify():
                return self.result
            log.warning("cookie 已失效，重新登录")
            self.s.clear_cookies()

        self._prime()
        mode = self.cfg.account.login_mode
        strategies = {
            "phone": [self._fanyalogin],
            "uid": [self._fanyalogin],
            "auto": [self._fanyalogin, self._api_login],
        }.get(mode, [self._fanyalogin, self._api_login])

        log.info("登录流程开始（force=%s，模式=%s）", force, self.cfg.account.captcha_mode)
        last_err: Exception | None = None
        fails: list[str] = []
        for fn in strategies:
            try:
                _t1 = time.time()
                log.info("尝试登录方式: %s", fn.__name__)
                if fn():
                    log.info("  %s 返回 True（%.1fs）", fn.__name__, time.time() - _t1)
                    _t2 = time.time()
                    if self._verify():
                        log.info("  会话校验通过（%.1fs）", time.time() - _t2)
                        self.s.save_cookies()
                        return self.result
                    hint = self._result_text() or self.last_reason
                    # 兜底：密码已通过、cookie 也拿到了，只是校验页没解析成功 → 按成功处理
                    try:
                        ck = getattr(self.s, "s", None)
                        names = set(ck.cookies.keys()) if ck is not None else set()
                        if "_uid" in names:
                            self.s.save_cookies()
                            log.warning("校验页异常，但已拿到登录 cookie（_uid=%s），按成功处理",
                                        ck.cookies.get("_uid"))
                            return self.result
                    except Exception:  # noqa: BLE001
                        pass
                    fails.append(f"{fn.__name__} 未拿到有效会话" + (f"（{hint}）" if hint else ""))
                    log.warning("%s 未拿到有效会话（%s）", fn.__name__, hint or "学习通无返回内容")
                else:
                    fails.append(self.last_reason or f"{fn.__name__} 返回失败（学习通未给原因）")
            except LoginError as exc:
                last_err = exc
                fails.append(str(exc) or f"{fn.__name__} 登录失败")
                log.warning("%s 失败: %s", fn.__name__, exc)
            except Exception as exc:  # noqa: BLE001
                last_err = exc
                fails.append(str(exc) or f"{fn.__name__} 异常")
                log.warning("%s 异常: %s", fn.__name__, exc)
            time.sleep(random.uniform(1.0, 2.5))

        # 把每种登录方式的真实原因都带出来（学习通的原话优先），
        # 别再只给一句「未拿到有效会话」让用户猜是密码错还是被风控。
        seen: list[str] = []
        for f in fails:
            if f and f not in seen:
                seen.append(f)
        reason = "；".join(seen) or (str(last_err) if last_err else "") or \
            "账号或密码不正确（学习通未返回原因）"
        raise LoginError(f"登录失败: {reason}")

    # ------------------------------------------------------------------ 预请求 ----
    def _prime(self) -> None:
        _t0 = time.time()
        """先访问登录页与首页，拿到 passport 的初始 cookie。"""
        try:
            self.s.get(ep.LOGIN_PAGE, referer=ep.ICHAOXING + "/")
        except Exception as exc:  # noqa: BLE001
            log.debug("登录页预请求失败(可忽略): %s", exc)

    # ------------------------------------------------------------------ 方式1 ----
    def _fanyalogin(self, captcha: str = "") -> bool:
        """手机号/学号 + 密码登录。uname 与 password 都要 AES 加密后提交。"""
        data = {
            "fid": self.cfg.account.school_id or "-1",
            "uname": aes_encrypt(self.cfg.account.username),
            "password": aes_encrypt(self.cfg.account.password),
            "refer": "https://i.chaoxing.com",
            "t": "true",
            "forbidotherlogin": "0",
            "validate": "",
            "doubleFactorLogin": "0",
            "independentId": "0",
            "independentNameId": "0",
        }
        if captcha:
            data["numcode"] = captcha.lower()
        r = self.s.post(
            ep.LOGIN_FANYA,
            data=data,
            referer=ep.LOGIN_PAGE,
            headers={
                "Accept": "application/json, text/javascript, */*; q=0.01",
                "X-Requested-With": "XMLHttpRequest",
                "Origin": ep.PASSPORT,
                "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            },
        )
        try:
            js = r.json()
        except ValueError:
            log.debug("fanyalogin 非 JSON: %s", (r.text or "")[:200])
            self.last_reason = f"fanyalogin 返回非 JSON（HTTP {r.status_code}）"
            return False

        self.result = js if isinstance(js, dict) else {}
        status = bool(self.result.get("status"))
        msg = str(self.result.get("msg") or self.result.get("msg2") or self.result.get("message") or "")

        if status:
            log.info("fanyalogin 通过: %s", msg or "验证通过")
            return True
        if "验证码" in msg:
            if self._captcha_rounds >= 2:
                log.warning("验证码已试了 2 轮仍不通过，放弃本次登录")
                self.last_reason = "验证码连续 2 轮未通过"
                return False
            self._captcha_rounds += 1
            # 第一轮先让机器识别，第二轮直接让人输入
            code = self._solve_captcha(required=True, manual_only=self._captcha_rounds >= 2)
            if code:
                return self._fanyalogin(captcha=code)
        log.warning("fanyalogin 返回失败: %s", msg or self.result)
        self.last_reason = msg or self._result_text() or "fanyalogin 返回失败（学习通未给 msg）"
        return False

    # ------------------------------------------------------------------ 方式2 ----
    def _api_login(self) -> bool:
        params = {
            "name": self.cfg.account.username,
            "pwd": self.cfg.account.password,
            "schoolid": self.cfg.account.school_id or "-1",
            "verify": "0",
            "t": str(int(time.time() * 1000)),
        }
        r = self.s.get(ep.LOGIN_API, params=params, referer=ep.LOGIN_PAGE)
        try:
            js = r.json()
        except ValueError:
            self.last_reason = f"api_login 返回非 JSON（HTTP {r.status_code}）"
            return False
        self.result = js if isinstance(js, dict) else {}
        ok = bool(self.result.get("result") or self.result.get("status"))
        if ok:
            log.info("api_login 通过")
            return True
        msg = str(self.result.get("msg") or self.result.get("msg2") or self.result.get("message") or self.result)
        if "验证码" in msg:
            code = self._solve_captcha(required=True)
            if code:
                params["numcode"] = code
                js = self.s.get(ep.LOGIN_API, params=params, referer=ep.LOGIN_PAGE).json()
                if isinstance(js, dict) and (js.get("result") or js.get("status")):
                    return True
        log.warning("api_login 返回失败: %s", msg)
        self.last_reason = msg or self._result_text() or "api_login 返回失败（学习通未给 msg）"
        return False

    def _result_text(self, limit: int = 160) -> str:
        """把学习通返回里最有信息量的那一截抠出来，给用户看。"""
        if not self.result:
            return ""
        for key in ("msg", "msg2", "msg1", "message", "errmsg", "error", "msgText"):
            v = self.result.get(key)
            if v:
                return str(v)[:limit]
        bits = [f"{k}={self.result[k]}" for k in ("status", "result", "code") if k in self.result]
        if bits:
            return "，".join(bits)[:limit]
        import json as _json

        return _json.dumps(self.result, ensure_ascii=False)[:limit]

    # ------------------------------------------------------------------ cookie 导入 ----
    def import_cookie(self, raw: str) -> bool:
        """接受三种格式：'a=b; c=d'  /  'a=b\\nc=d'  /  JSON 对象。"""
        import json as _json

        raw = (raw or "").strip()
        if not raw:
            return False
        pairs: dict[str, str] = {}
        if raw.startswith("{"):
            try:
                obj = _json.loads(raw)
                if isinstance(obj, dict):
                    pairs = {str(k): str(v) for k, v in obj.items()}
            except ValueError:
                pass
        if not pairs:
            for line in raw.replace("\r", "").split("\n"):
                for part in line.split(";"):
                    part = part.strip()
                    if not part or "=" not in part:
                        continue
                    k, v = part.split("=", 1)
                    pairs[k.strip()] = v.strip()
        if not pairs:
            log.warning("cookie 格式无法识别")
            return False
        for k, v in pairs.items():
            self.s.s.cookies.set(k, v, domain=".chaoxing.com")
            self.s.s.cookies.set(k, v, domain="passport2.chaoxing.com")
        log.info("已导入 %d 个 cookie: %s", len(pairs), ", ".join(sorted(pairs)[:8]))
        return True

    # ------------------------------------------------------------------ 验证 ----
    def _verify(self) -> bool:
        if not self.s.uid:
            self.last_reason = self.last_reason or "登录接口返回成功，但没有拿到 _uid（会话未建立）"
            return False
        try:
            r = self.s.get(ep.HOME, referer=ep.ICHAOXING + "/", allow_redirects=True)
            if "passport2.chaoxing.com/login" in (r.url or ""):
                self.last_reason = self.last_reason or "访问首页被跳回登录页（会话无效）"
                return False
            info = self._fetch_userinfo()
            if info:
                self.result.update(info)
                name = info.get("name") or info.get("nick") or info.get("uname") or "未知"
                self.s.user_name = str(name)
                console().print(f"[green]✔ 已登录[/green]  用户: [bold]{name}[/bold]  (uid={self.s.uid})")
            else:
                console().print(f"[green]✔ 已登录[/green]  uid={self.s.uid}")
            return True
        except Exception as exc:  # noqa: BLE001
            log.debug("会话校验异常: %s", exc)
            self.last_reason = self.last_reason or f"会话校验异常: {exc}"
            return False

    def _fetch_userinfo(self) -> dict[str, Any]:
        try:
            r = self.s.get(
                f"{ep.MOOC1}/visit/interaction",
                params={"t": int(time.time() * 1000)},
                referer=ep.ICHAOXING + "/",
            )
            js = r.json()
            if isinstance(js, dict):
                return js
        except Exception:  # noqa: BLE001
            pass
        # 兜底：从 i.chaoxing.com 页面里抠名字
        try:
            html = self.s.get_text(ep.HOME, referer=ep.ICHAOXING + "/")
            import re

            m = re.search(r'class="user-name"[^>]*>([^<]{1,30})<', html)
            if m:
                return {"name": m.group(1).strip()}
        except Exception:  # noqa: BLE001
            pass
        return {}

    # ------------------------------------------------------------------ 验证码 ----
    def _solve_captcha(self, required: bool = False, manual_only: bool = False) -> str:
        """拿登录验证码：先本地 OCR，识别不出来再让人输（都带重试）。"""
        if self.cfg.account.captcha_mode == "none":
            if required:
                raise LoginError("需要图形验证码，但 captcha_mode=none")
            return ""

        for attempt in range(1, 3):
            try:
                r = self.s.get(
                    ep.LOGIN_CAPTCHA,
                    params={"t": int(time.time() * 1000) + attempt},
                    referer=ep.LOGIN_PAGE,
                )
            except Exception as exc:  # noqa: BLE001
                log.warning("登录验证码取图失败(%d/2): %s", attempt, exc)
                time.sleep(1.0)
                continue
            if r.status_code != 200 or not (r.content or b""):
                log.warning("登录验证码图片异常(%d/2): %s", attempt, r.status_code)
                time.sleep(1.0)
                continue

            # 1) 自动识别（和 9010 验证码共用 ddddocr）
            if not manual_only:
                code = ""
                try:
                    from .captcha import _engine, _normalize_code

                    txt = _engine().classification(r.content) or ""
                    code = _normalize_code(txt)
                except Exception as exc:  # noqa: BLE001
                    log.debug("登录验证码自动识别失败: %s", exc)
                if len(code) >= 3:
                    log.info("登录验证码自动识别: %s（第 %d 次）", code, attempt)
                    return code
                log.warning("登录验证码自动识别未成功，转人工（第 %d 次）", attempt)

            # 2) 人工输入（120 秒超时，不会挂死）
            try:
                from .captcha import PROMPT_HOOK, _normalize_code, _prompt_manual, _save_and_open

                if not (sys.stdin and sys.stdin.isatty()):
                    log.error("当前不是交互式终端，无法手动输入登录验证码；请在命令行窗口里运行")
                    return ""
                p = _save_and_open(r.content)
                raw, timed_out = _prompt_manual(p, attempt, 120)
            except Exception as exc:  # noqa: BLE001
                log.warning("登录验证码人工输入失败: %s", exc)
                return ""
            if timed_out and not raw:
                # 人不在就别再换图了，直接放弃本次登录（重跑即可）
                log.error("120 秒没有输入登录验证码，已停止")
                return ""
            clean = _normalize_code(raw)
            if len(clean) >= 3:
                return clean
            log.warning("输入的不是验证码（%r），换一张重来", raw)

        return ""


def ensure_login(session: ChaoxingSession, cfg: Config, force: bool = False) -> dict[str, Any]:
    return Login(session, cfg).run(force=force)


def b64(raw: str) -> str:
    return base64.b64encode(raw.encode()).decode()

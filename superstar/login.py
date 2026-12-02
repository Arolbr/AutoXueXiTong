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

    # ------------------------------------------------------------------ 主流程 ----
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

        last_err: Exception | None = None
        for fn in strategies:
            try:
                log.info("尝试登录方式: %s", fn.__name__)
                if fn():
                    if self._verify():
                        self.s.save_cookies()
                        return self.result
                    log.warning("%s 未拿到有效会话", fn.__name__)
            except LoginError as exc:
                last_err = exc
                log.warning("%s 失败: %s", fn.__name__, exc)
            except Exception as exc:  # noqa: BLE001
                last_err = exc
                log.warning("%s 异常: %s", fn.__name__, exc)
            time.sleep(random.uniform(1.0, 2.5))

        raise LoginError(f"登录失败: {last_err}")

    # ------------------------------------------------------------------ 预请求 ----
    def _prime(self) -> None:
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
            return False

        self.result = js if isinstance(js, dict) else {}
        status = bool(self.result.get("status"))
        msg = str(self.result.get("msg") or self.result.get("message") or "")

        if status:
            log.info("fanyalogin 通过: %s", msg or "验证通过")
            return True
        if "验证码" in msg:
            code = self._solve_captcha(required=True)
            if code:
                return self._fanyalogin(captcha=code)
        log.warning("fanyalogin 返回失败: %s", msg or self.result)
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
            return False
        self.result = js if isinstance(js, dict) else {}
        ok = bool(self.result.get("result") or self.result.get("status"))
        if ok:
            log.info("api_login 通过")
            return True
        msg = str(self.result.get("msg") or self.result.get("message") or self.result)
        if "验证码" in msg:
            code = self._solve_captcha(required=True)
            if code:
                params["numcode"] = code
                js = self.s.get(ep.LOGIN_API, params=params, referer=ep.LOGIN_PAGE).json()
                if isinstance(js, dict) and (js.get("result") or js.get("status")):
                    return True
        log.warning("api_login 返回失败: %s", msg)
        return False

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
            return False
        try:
            r = self.s.get(ep.HOME, referer=ep.ICHAOXING + "/", allow_redirects=True)
            if "passport2.chaoxing.com/login" in (r.url or ""):
                return False
            info = self._fetch_userinfo()
            if info:
                self.result.update(info)
                name = info.get("name") or info.get("nick") or info.get("uname") or "未知"
                console().print(f"[green]✔ 已登录[/green]  用户: [bold]{name}[/bold]  (uid={self.s.uid})")
            else:
                console().print(f"[green]✔ 已登录[/green]  uid={self.s.uid}")
            return True
        except Exception as exc:  # noqa: BLE001
            log.debug("会话校验异常: %s", exc)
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
    def _solve_captcha(self, required: bool = False) -> str:
        if self.cfg.account.captcha_mode == "none":
            if required:
                raise LoginError("需要图形验证码，但 captcha_mode=none")
            return ""
        try:
            r = self.s.get(
                ep.LOGIN_CAPTCHA,
                params={"t": int(time.time() * 1000)},
                referer=ep.LOGIN_PAGE,
            )
            if r.status_code != 200 or not r.content:
                return ""
            d = self.cfg.account.captcha_dir
            d.mkdir(parents=True, exist_ok=True)
            # 文件名带毫秒：同名文件被反复覆盖时，看图程序不会刷新，
            # 用户看到的还是上一张图，输进去必然错
            stamp = f"{time.strftime('%Y%m%d-%H%M%S')}-{int(time.time() * 1000) % 1000:03d}"
            path = d / f"login-{stamp}.png"
            path.write_bytes(r.content)
            console().print(f"[yellow]需要验证码，图片已保存:[/yellow] {path}")
            try:
                import os
                import subprocess
                import sys

                if sys.platform == "win32":
                    os.startfile(str(path))  # noqa: S606
                else:
                    subprocess.Popen(["xdg-open", str(path)])  # noqa: S603,S607
            except Exception:  # noqa: BLE001
                pass
            if not (sys.stdin and sys.stdin.isatty()):
                log.error("当前不是交互式终端，无法手动输入登录验证码；请在命令行窗口里运行")
                return ""
            return input("请输入图上的验证码（回车跳过）: ").strip()
        except Exception as exc:  # noqa: BLE001
            log.warning("验证码获取失败: %s", exc)
            return ""


def ensure_login(session: ChaoxingSession, cfg: Config, force: bool = False) -> dict[str, Any]:
    return Login(session, cfg).run(force=force)


def b64(raw: str) -> str:
    return base64.b64encode(raw.encode()).decode()

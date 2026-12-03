"""HTTP 会话层：cookie 持久化、重试、全局限速、代理、统一 Referer。

学习通所有业务请求都必须带正确的 Referer + UA，否则 302 到登录页。
"""
from __future__ import annotations

import json
import random
import threading
import time
from pathlib import Path
from typing import Any, Mapping

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

from . import endpoints as ep
from .config import Config
from .logger import get

log = get("http")


class RedirectionToLogin(Exception):
    """响应被踢回登录页 —— cookie 失效。"""


class ChaoxingSession:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.user_name = ""      # 登录后填入（界面标题用）
        self.s = requests.Session()
        self.s.headers.update(
            {
                "User-Agent": cfg.network.user_agent,
                "Accept": "*/*",
                "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
                "Connection": "keep-alive",
                "DNT": "1",
            }
        )
        if cfg.network.proxies:
            self.s.proxies.update(cfg.network.proxies)

        retry = Retry(
            total=max(1, cfg.network.retries),
            backoff_factor=0.6,
            status_forcelist=(429, 500, 502, 503, 504),
            allowed_methods=frozenset({"GET", "POST"}),
        )
        adapter = HTTPAdapter(max_retries=retry, pool_connections=8, pool_maxsize=8)
        self.s.mount("https://", adapter)
        self.s.mount("http://", adapter)
        self._lock = threading.Lock()
        self._last = 0.0
        self._load_cookies()

    # ------------------------------------------------------------ cookie ----
    def _cookie_path(self) -> Path:
        return self.cfg.storage.cookie_file

    def _load_cookies(self) -> None:
        p = self._cookie_path()
        if not p.exists():
            return
        try:
            raw = json.loads(p.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            log.warning("cookie 读取失败: %s", exc)
            return

        # 新格式：{"_username": "...", "cookies": {...}}
        if isinstance(raw, dict) and isinstance(raw.get("cookies"), dict):
            owner = str(raw.get("_username") or "")
            current = self.cfg.account.username
            if owner and current and owner != current:
                log.warning(
                    "本地 cookie 属于账号 %s，当前配置是 %s，已丢弃并重新登录",
                    owner, current,
                )
                self.s.cookies.clear()
                try:
                    p.unlink()
                except OSError:
                    pass
                return
            cookies = raw["cookies"]
        else:
            # 旧格式（纯 cookie，没记录属于谁）：无法判断，保守丢弃
            log.info("本地 cookie 未绑定账号（旧格式），为避免用错账号，本次忽略并重新登录")
            self.s.cookies.clear()
            try:
                p.unlink()
            except OSError:
                pass
            return

        for k, v in cookies.items():
            self.s.cookies.set(k, v, domain=".chaoxing.com")
        log.debug("已载入 %d 个 cookie（账号 %s）", len(cookies), self.cfg.account.username or "未知")

    def save_cookies(self) -> None:
        p = self._cookie_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "_username": self.cfg.account.username,
            "cookies": {c.name: c.value for c in self.s.cookies},
        }
        p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

    def clear_cookies(self) -> None:
        self.s.cookies.clear()
        p = self._cookie_path()
        if p.exists():
            p.unlink()

    @property
    def uid(self) -> str:
        return self.s.cookies.get("_uid") or self.s.cookies.get("UID") or ""

    @property
    def logged_in(self) -> bool:
        return bool(self.uid)

    # ------------------------------------------------------------ request ----
    def _throttle(self) -> None:
        gap = max(0.0, self.cfg.network.rate_limit)
        if gap <= 0:
            return
        with self._lock:
            wait = self._last + gap - time.time()
            if wait > 0:
                time.sleep(wait)
            self._last = time.time()

    def request(
        self,
        method: str,
        url: str,
        *,
        referer: str | None = None,
        timeout: int | None = None,
        allow_redirects: bool = True,
        **kwargs: Any,
    ) -> requests.Response:
        self._throttle()
        headers = dict(kwargs.pop("headers", {}) or {})
        headers.setdefault("Referer", referer or "https://mooc1.chaoxing.com/")
        if method.upper() == "POST":
            headers.setdefault("Origin", "https://mooc1.chaoxing.com")
            headers.setdefault("X-Requested-With", "XMLHttpRequest")
        try:
            resp = self.s.request(
                method,
                url,
                headers=headers,
                timeout=timeout or self.cfg.network.timeout,
                allow_redirects=allow_redirects,
                **kwargs,
            )
        except requests.RequestException as exc:
            log.error("请求异常 %s %s -> %s", method, url, exc)
            raise
        log.debug("%s %s -> %s (%d bytes)", method, url, resp.status_code, len(resp.content or b""))
        return resp

    # ------------------------------------------------------------ helpers ----
    def get(self, url: str, **kw: Any) -> requests.Response:
        return self.request("GET", url, **kw)

    def post(self, url: str, **kw: Any) -> requests.Response:
        return self.request("POST", url, **kw)

    def get_text(self, url: str, *, encoding: str = "utf-8", **kw: Any) -> str:
        r = self.get(url, **kw)
        r.encoding = encoding
        return r.text

    def get_json(self, url: str, **kw: Any) -> Any:
        r = self.get(url, **kw)
        try:
            return r.json()
        except ValueError:
            log.warning("非 JSON 响应 %s: %s", url, (r.text or "")[:200])
            return None

    def post_json(self, url: str, **kw: Any) -> Any:
        r = self.post(url, **kw)
        try:
            return r.json()
        except ValueError:
            log.warning("非 JSON 响应 %s: %s", url, (r.text or "")[:200])
            return None

    def check_login_redirect(self, resp: requests.Response) -> None:
        """响应体/URL 命中登录页时抛异常。"""
        text = (resp.text or "")
        loc = resp.headers.get("Location", "")
        if "passport2.chaoxing.com" in loc or "passport2.chaoxing.com/login" in text[:4000]:
            raise RedirectionToLogin("会话失效，被踢回登录页")
        if resp.status_code in (401, 403):
            raise RedirectionToLogin(f"HTTP {resp.status_code}")

    def human_sleep(self, lo: float | None = None, hi: float | None = None) -> None:
        lo = self.cfg.task.delay_min if lo is None else lo
        hi = self.cfg.task.delay_max if hi is None else hi
        if hi < lo:
            lo, hi = hi, lo
        time.sleep(random.uniform(max(0.0, lo), max(0.01, hi)))

    def whoami(self) -> dict[str, Any]:
        """拿当前登录用户信息（姓名 / 学校 / personId）。"""
        data = self.get_json(ep.USER_INFO, params={"t": int(time.time() * 1000)})
        if isinstance(data, dict):
            return data
        return {}

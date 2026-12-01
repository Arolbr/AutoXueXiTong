"""学习通 9010 图片验证码：自动识别 + 重试 + 人工兜底。

流程：
  1. 抓图 -> ddddocr 识别 -> 提交，最多自动重试 MAX_AUTO 次（每次都是新图）
  2. 全部失败 -> 把图存盘并打开，控制台提示用户手动输入
  3. 用户输入后再提交；仍失败则再给一次机会，最后才放弃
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
MAX_AUTO = 8          # 自动重试上限（用户要求 5~8 次）
MAX_MANUAL = 2        # 人工输入机会

_ocr: Any = None
_last_img: bytes = b""


def _engine():
    global _ocr
    if _ocr is None:
        import ddddocr

        _ocr = ddddocr.DdddOcr(show_ad=False)
        log.info("ddddocr 已加载")
    return _ocr


def recognize(img_bytes: bytes, tries: int = 2) -> str:
    """识别 4 位验证码，失败返回空串。"""
    eng = _engine()
    for i in range(tries):
        try:
            txt = eng.classification(img_bytes) or ""
        except Exception as exc:  # noqa: BLE001
            log.debug("ddddocr 异常: %s", exc)
            txt = ""
        clean = re.sub(r"[^0-9a-zA-Z]", "", txt)
        if len(clean) >= 4:
            return clean[:4].strip()
        log.debug("第 %d 次识别不足 4 位: %r", i + 1, txt)
    return ""


def _fetch_image(session: Any, referer: str) -> bytes:
    global _last_img
    try:
        ir = session.get(f"{BASE}/processVerifyPng.ac?t={int(time.time() * 1000)}",
                         referer=referer or BASE)
    except Exception as exc:  # noqa: BLE001
        log.debug("取验证码图失败: %s", exc)
        return b""
    if ir.status_code != 200 or len(ir.content) < 200:
        log.debug("验证码图异常: %s %s bytes", ir.status_code, len(ir.content))
        return b""
    _last_img = ir.content
    return ir.content


def _submit(session: Any, referer: str, code: str) -> bool:
    try:
        vr = session.post(f"{BASE}/html/processVerify.ac",
                          data={"app": "0", "ucode": code},
                          referer=referer or BASE, allow_redirects=False)
    except Exception as exc:  # noqa: BLE001
        log.debug("提交验证码失败: %s", exc)
        return False
    log.info("验证码 %s 提交 -> %s", code, vr.status_code)
    return vr.status_code in (200, 302)


def _save_and_open(img: bytes) -> Path:
    """把验证码存盘，并尝试用系统看图程序打开。"""
    out_dir = Path("data")
    try:
        out_dir.mkdir(parents=True, exist_ok=True)
    except Exception:  # noqa: BLE001
        out_dir = Path.cwd()
    p = out_dir / "captcha_manual.png"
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


def _prompt_manual(p: Path) -> str:
    """控制台让用户手动输入验证码。"""
    print()
    print("=" * 72)
    print("触发学习通风控需要进行验证码输入验证确认，程序已自动尝试多次输入验证码均不正确，"
          "现在请您自行手动输入：")
    print(f"验证码图片: {p}")
    print("=" * 72)
    try:
        return (input("请输入 4 位验证码（回车跳过）: ") or "").strip()
    except (EOFError, KeyboardInterrupt):
        return ""


def solve(session: Any, referer: str = "", max_auto: int = MAX_AUTO,
          allow_manual: bool = True) -> bool:
    """抓图 -> 识别 -> 提交。自动重试 max_auto 次，全失败转人工。

    返回 True 表示验证码已成功提交（调用方仍需复查接口是否真的放行）。
    """
    # ---------- 阶段一：自动识别重试 ----------
    for rnd in range(1, max_auto + 1):
        img = _fetch_image(session, referer)
        if not img:
            time.sleep(1.5)
            continue
        code = recognize(img)
        if not code:
            log.warning("验证码识别失败（第 %d/%d 次）", rnd, max_auto)
            time.sleep(0.8)
            continue
        if _submit(session, referer, code):
            log.info("验证码通过（第 %d/%d 次）", rnd, max_auto)
            return True
        log.warning("验证码 %s 被拒（第 %d/%d 次），换图重试", code, rnd, max_auto)
        time.sleep(1.0)

    if not allow_manual:
        log.error("自动识别 %d 次均失败，已放弃", max_auto)
        return False

    # ---------- 阶段二：人工兜底 ----------
    for attempt in range(1, MAX_MANUAL + 1):
        img = _fetch_image(session, referer)
        if not img:
            img = _last_img
        if not img:
            log.error("拿不到验证码图片，无法人工输入")
            return False
        p = _save_and_open(img)
        code = _prompt_manual(p)
        if not code:
            log.warning("未输入验证码，跳过本次")
            return False
        clean = re.sub(r"[^0-9a-zA-Z]", "", code)
        if len(clean) != 4:
            log.warning("输入的不是 4 位字母数字：%r", code)
            continue
        if _submit(session, referer, clean):
            log.info("手动验证码通过")
            return True
        log.warning("手动验证码 %s 被拒（第 %d/%d 次）", clean, attempt, MAX_MANUAL)
        time.sleep(1.0)

    log.error("人工输入也未通过，放弃本次验证")
    return False

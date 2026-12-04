"""统一异常体系。

为什么要有：以前各模块各抛各的（`Exception`、`RuntimeError`、字符串），
调用方只能靠 `except Exception` 兜，既分不清"该重试"还是"该停"，日志里也没有稳定错误码。

约定
----
* 每个异常带一个稳定的 `code`（E + 4 位），日志与报告都打这个码，便于检索；
* `retryable` 表示调用方可以安全重试；`fatal` 表示必须停整轮；
* 所有异常都继承 `SuperStarError`，最外层只处理这一族。
"""
from __future__ import annotations

from typing import Any


class SuperStarError(Exception):
    """所有业务异常的基类。"""

    code = "E0000"
    retryable = False
    fatal = False

    def __init__(self, message: str = "", *, task_id: str = "", detail: Any = None):
        self.message = message or self.__class__.__name__
        self.task_id = task_id
        self.detail = detail
        super().__init__(self.message)

    def __str__(self) -> str:  # noqa: D105
        tag = f"[{self.code}]"
        tid = f" task={self.task_id}" if self.task_id else ""
        return f"{tag}{tid} {self.message}"


# ---------------------------------------------------------------- 配置 / 环境 ----
class ConfigError(SuperStarError):
    """配置缺失或非法。"""

    code = "E1001"
    fatal = True


class AuthExpired(SuperStarError):
    """登录态失效，需要重新登录。"""

    code = "E1002"


class CaptchaBlocked(SuperStarError):
    """风控验证码无法通过：必须停整轮，继续跑只会加深风控。"""

    code = "E1003"
    fatal = True


# ---------------------------------------------------------------- 网络 / 解析 ----
class NetworkError(SuperStarError):
    """请求失败（超时、连接重置、5xx）。"""

    code = "E2001"
    retryable = True


class ParseError(SuperStarError):
    """页面/接口结构变了，解析不出来。"""

    code = "E3001"
    retryable = True


# ---------------------------------------------------------------- 任务 / 数据 ----
class TaskFailed(SuperStarError):
    """任务点本身失败（视频没过、测验提交失败等）。"""

    code = "E4001"
    retryable = True


class DataError(SuperStarError):
    """本地数据（题库、状态文件、草稿）读写异常。"""

    code = "E5001"


CODES: dict[str, str] = {
    "E0000": "未分类错误",
    "E1001": "配置错误",
    "E1002": "登录态失效",
    "E1003": "风控验证码未通过",
    "E2001": "网络错误",
    "E3001": "解析错误",
    "E4001": "任务点失败",
    "E5001": "本地数据错误",
}


def describe(code: str) -> str:
    return CODES.get(code, "未知错误码")

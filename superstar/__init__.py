"""SuperStar —— 学习通课程 / 知识点 / 任务点自动化。"""

# 版本号规则（运维口径）：主版本.次版本，次版本到 36 进位。
#   1.1 → 1.2 → … → 1.36 → 2.1 → … → 2.36 → 3.1
# 每次改代码都要 +1，界面标题末尾显示 "Kanade-{版本} version"。
VERSION = "2.11"

__version__ = VERSION
__all__ = ["config", "api", "login", "runner", "version_label"]


def version_label() -> str:
    return f"Kanade-{VERSION} version"

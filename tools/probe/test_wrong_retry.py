"""用项目三的错题验证新 prompt + 新阈值的效果。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from superstar.ai import AIAnswerer, Question  # noqa: E402
from superstar.config import load  # noqa: E402
from superstar.logger import setup  # noqa: E402

cfg = load()
setup(cfg.storage.log_dir, "WARNING", cfg.runtime.color, 7)
ans = AIAnswerer(cfg)

CASES = [
    # (题干, 选项, 正确答案)
    (
        "二手资料的审核内容包括",
        [("A", "逻辑性审核"), ("B", "准确性审核"), ("C", "适用性审核"),
         ("D", "完整性审核"), ("E", "时效性审核")],
        "BCDE",
    ),
    (
        "下列属于品质分组类型的有",
        [("A", "人口按年龄分组"), ("B", "职工按文化程度分组"),
         ("C", "学生按性别分组"), ("D", "企业按所有制分组"), ("E", "居民按收入分组")],
        "BCDE",
    ),
    (
        "统计图的结构和内容包括",
        [("A", "标题"), ("B", "绘图区"), ("C", "图例"), ("D", "文字说明"), ("E", "数据来源")],
        "ABCD",
    ),
    (
        "对不同统计表上重复出现的同一指标数值是否一致进行检查属于统计资料的（ ）审核。",
        [("A", "逻辑"), ("B", "表表"), ("C", "表实"), ("D", "对照")],
        "B",
    ),
]

print(f"{'题号':4s} {'我的答案':10s} {'正确答案':10s} {'置信度':8s} {'结果'}")
print("-" * 60)
hit = 0
for i, (stem, opts, right) in enumerate(CASES, 1):
    q = Question(qid=str(i), qtype="multiple" if len(right) > 1 else "single",
                 stem=stem, options=opts)
    a = ans.answer(q, allow_db=False)
    ok = (a.value or "").upper() == right
    hit += 1 if ok else 0
    print(f"{i:<4d} {(a.value or '(空)'):10s} {right:10s} {a.confidence:<8.2f} {'✅' if ok else '❌'}")
print(f"\n命中 {hit}/{len(CASES)}")

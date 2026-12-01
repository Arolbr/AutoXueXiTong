"""用真实题库里提取到的题目（含字体混淆）测 AI 答题效果。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from superstar.ai import AIAnswerer, Question  # noqa: E402
from superstar.config import load  # noqa: E402
from superstar.logger import setup  # noqa: E402
from superstar.quiz import detect_type  # noqa: E402

cfg = load()
setup(cfg.storage.log_dir, "INFO", cfg.runtime.color, 7)

drafts = sorted((ROOT / "data" / "quiz_drafts").glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True)
if not drafts:
    print("没有草稿，先跑一次测验提取")
    sys.exit(1)

data = json.loads(drafts[0].read_text(encoding="utf-8"))
print("题库:", drafts[0].name, "| 课程:", data.get("chapter"), "| 题数:", len(data["questions"]))
print("AI:", cfg.ai.model, "| 准确率阈值:", cfg.ai.accuracy, "| key 可用:", cfg.ai.usable)
print()

answerer = AIAnswerer(cfg)
for q in data["questions"][:4]:
    opts = [tuple(o) for o in q.get("options") or []]
    question = Question(
        qid=str(q["qid"]),
        qtype=detect_type(q.get("type", "") + q["stem"], len(opts)),
        stem=q["stem"],
        options=opts,
    )
    ans = answerer.answer(question)
    print(f"【{question.qtype}】{question.stem[:70]}")
    for k, v in question.options:
        print(f"    {k}. {v[:60]}")
    print(f"  → AI: {ans.value or '(跳过)'}  置信度 {ans.confidence:.2f}  {ans.source}  {'可提交' if ans.accepted else '不提交'}")
    if ans.reason:
        print(f"    理由: {ans.reason[:100]}")
    print()

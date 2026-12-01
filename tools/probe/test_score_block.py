"""验证空题扣分拦截逻辑（不依赖真实作业）。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from superstar.ai import Answer, Question  # noqa: E402


def calc(questions: list[Question], answers: list[Answer], threshold: float = 0.8):
    total = sum(q.score for q in questions)
    blank = [a for a in answers if not (a.accepted and a.value)]
    blank_score = sum(a.question.score for a in blank)
    expected = total - blank_score
    ratio = (expected / total) if total > 0 else 1.0
    blocked = total > 0 and ratio < threshold
    return total, blank_score, expected, ratio, blocked, len(blank)


def show(label: str, qs, ans, threshold=0.8):
    total, blank_s, exp, ratio, blocked, n = calc(qs, ans, threshold)
    print(
        f"{label:32s} 总分={total:5.0f} 空题={n}道/{blank_s:4.0f}分 "
        f"预估={exp:5.0f} ({ratio:5.1%}) -> {'🚫 不提交' if blocked else '✅ 可提交'}"
    )


# 场景 1：5 题各 20 分，全答对
qs1 = [Question(qid=str(i), qtype="single", score=20) for i in range(5)]
ans1 = [Answer(question=q, value="A", accepted=True) for q in qs1]
show("全答对 5x20", qs1, ans1)

# 场景 2：5 题各 20 分，1 题空（80% 正好达标）
ans2 = [Answer(question=q, value="A", accepted=True) for q in qs1]
ans2[2] = Answer(question=qs1[2], value="", accepted=False)
show("空1题 5x20 (刚好80%)", qs1, ans2)

# 场景 3：5 题各 20 分，2 题空（60% 不达标）
ans3 = [Answer(question=q, value="A", accepted=True) for q in qs1]
ans3[1] = Answer(question=qs1[1], value="", accepted=False)
ans3[3] = Answer(question=qs1[3], value="", accepted=False)
show("空2题 5x20 (60%)", qs1, ans3)

# 场景 4：项目三那种，6 题 16 分，空 1 题
qs4 = [Question(qid=str(i), qtype="multiple", score=16) for i in range(6)]
ans4 = [Answer(question=q, value="AB", accepted=True) for q in qs4]
ans4[3] = Answer(question=qs4[3], value="", accepted=False)
show("空1题 6x16", qs4, ans4)

# 场景 5：选择题答了但置信度低（accepted=False），等同于空
ans5 = [Answer(question=q, value="A", accepted=True) for q in qs1]
ans5[0] = Answer(question=qs1[0], value="A", accepted=False)   # 有值但未达标
show("未达标1题(有值但accepted=F)", qs1, ans5)

# 场景 6：题目没解析出分数（score 全 0），不该误判
qs6 = [Question(qid=str(i), qtype="single", score=0) for i in range(5)]
ans6 = [Answer(question=q, value="", accepted=False) for q in qs6]
show("分数全未知(score=0)", qs6, ans6)

# 场景 7：阈值改成 0.6 时，60% 也能过
show("同上场景3 但阈值0.6", qs1, ans3, 0.6)

print("\n结论：")
print("  80% 边界：正好 80% 放行，低于拦截")
print("  accepted=False 等同于空题")
print("  分数未知(全0)时不拦截，避免误伤")

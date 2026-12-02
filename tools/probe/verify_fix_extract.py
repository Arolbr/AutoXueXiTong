"""实测本轮修复：题干抽取 / 选项抽取 / 判断题填充（只填 DOM，不提交）。

做的事：
    1. 用本地 cookie 登录，列出一门课的作业；
    2. 打开指定作业（默认第一份未提交的），抓题干 + 选项 + 分值；
    3. AI 作答，然后把答案点/写进页面；
    4. 全程不点提交 —— 这里只验证「抽得对、填得进」。

用法:
    python tools/probe/verify_fix_extract.py                    # 默认 大数据统计基础
    python tools/probe/verify_fix_extract.py <workId>           # 指定作业
    python tools/probe/verify_fix_extract.py <workId> --no-ai   # 只抽题不答题
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from superstar.ai import AIAnswerer  # noqa: E402
from superstar.api import ChaoxingAPI  # noqa: E402
from superstar.config import load  # noqa: E402
from superstar.course import parse_course_spec  # noqa: E402
from superstar.homework import homework_url, list_homeworks  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.logger import setup  # noqa: E402
from superstar.login import Login  # noqa: E402
from superstar.quiz import answer_questions, ocr_questions, questions_from_items  # noqa: E402
from superstar.tasks import close_player, get_player  # noqa: E402
from superstar.vision import VisionAnswerer  # noqa: E402

COURSE = "265649749:156224647"   # 大数据统计基础


def main() -> int:
    work_id = next((a for a in sys.argv[1:] if a.isdigit()), "")
    course_key = next((a for a in sys.argv[1:] if ":" in a and a.replace(":", "").isdigit()), COURSE)
    no_ai = "--no-ai" in sys.argv

    cfg = load()
    setup(cfg.storage.log_dir, "WARNING", cfg.runtime.color, 7)
    s = ChaoxingSession(cfg)
    Login(s, cfg).run()
    api = ChaoxingAPI(s, cfg)

    course = parse_course_spec(course_key)
    for c in api.list_courses():
        if c.key == course.key:
            course = c
            break
    print(f"课程: {course.title} [{course.key}]")

    try:
        player = get_player(cfg, api)
        items = list_homeworks(player, cfg, course)
        print(f"\n作业 {len(items)} 条:")
        for it in items:
            print(f"  workId={it.work_id:<10} 剩余={it.remaining_hours or '-':>6}  {it.text[:60]}")

        target = next((i for i in items if i.work_id == work_id), None)
        if target is None:
            target = next(
                (i for i in items if not any(k in i.text for k in ("待批阅", "已批阅", "已交"))),
                items[0] if items else None,
            )
        if target is None:
            print("没有可测的作业")
            return 1
        print(f"\n=== 目标作业 workId={target.work_id} {target.title} ===")

        player._navigate(homework_url(course, target))
        time.sleep(11)
        page = player.page_text(300)
        print("页面片段:", page[:150])

        data = player.extract_work(homework_url(course, target))
        raw_items = data.get("items") or []
        print(f"\n抓取: {data.get('n')} 题，丢弃 {data.get('dropped')} 个节点")

        questions = questions_from_items(raw_items)
        print(f"有效题目 {len(questions)} 道\n" + "-" * 78)
        for i, q in enumerate(questions, 1):
            print(f"[{i}] ({q.qtype}, {q.score:g}分) {q.stem[:60]}")
            for k, v in q.options:
                print(f"      {k}. {v[:56]}")
            if q.images:
                print(f"      [图] {len(q.images)} 张")

        if no_ai or not questions:
            return 0

        print("-" * 78)
        answerer = AIAnswerer(cfg)
        shots = ocr_questions(questions, player, cfg)
        answers = answer_questions(questions, answerer, cfg, player=player, shots=shots,
                                   vision=VisionAnswerer(cfg))

        pairs, text_pairs = [], []
        for a in answers:
            if not (a.accepted and a.value):
                continue
            q = a.question
            if q.qtype in ("single", "multiple"):
                pairs.append({"qid": q.qid, "letters": list(a.value)})
            elif q.qtype == "judge":
                pairs.append({"qid": q.qid, "letters": [], "match": a.value})
            elif q.qtype == "fill":
                text_pairs.append({"qid": q.qid, "values": [v for v in a.value.split("|||") if v]})
            elif q.qtype == "short":
                text_pairs.append({"qid": q.qid, "values": [a.value]})

        if text_pairs:
            player.open_text_editors([p["qid"] for p in text_pairs])
            time.sleep(1.5)

        filled = player.fill_answers(pairs) if pairs else {"filled": 0, "details": []}
        filled_text = player.fill_text_answers(text_pairs) if text_pairs else {"filled": 0, "details": []}

        print("-" * 78)
        print(f"选择/判断填充: {filled.get('filled')}/{len(pairs)}")
        for d in filled.get("details") or []:
            print("   ", d)
        print(f"填空/简答填充: {filled_text.get('filled')}/{len(text_pairs)}")
        for d in filled_text.get("details") or []:
            print("   ", d)
        print("\n【未提交】只验证抽取与填充，页面保持原样。")
        return 0
    finally:
        close_player()


if __name__ == "__main__":
    raise SystemExit(main())

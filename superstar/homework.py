"""作业模块：独立作业板块（老师布置）+ 章节里的 work 任务点。

新版学习通的作业区是跨域 iframe（mooc2/work/list?…&stuenc=…），
requests 直接请求一律返回「无权限的操作！」，所以列表和题目都走浏览器。
"""
from __future__ import annotations

import json
import re
import time
from dataclasses import dataclass
from typing import Any

from . import endpoints as ep
from .ai import AIAnswerer
from .api import ChaoxingAPI, Course
from .config import Config
from .logger import get
from .quiz import (
    QuizResult,
    answer_questions,
    questions_from_items,
)

log = get("homework")

_SUBJECTIVE = re.compile(r"简答|论述|问答|名词解释|计算|分析|案例|讨论|填空")

# 剩余时间：列表条目里形如「剩余276小时47分钟」「剩余3天2小时」
_DEADLINE_RE = re.compile(
    r"剩余\s*(\d+)\s*天\s*(\d+)\s*小时"
    r"|剩余\s*(\d+)\s*小时\s*(\d+)\s*分钟"
    r"|剩余\s*(\d+)\s*分钟"
)
_EXPIRED_HINTS = ("已截止", "已过期", "已结束", "已超时")
# 已经交过的条目（这些是「待批阅 / 已批阅」，不用看剩余时间）
_SUBMITTED_HINTS = ("待批阅", "已批阅", "已交", "已完成", "已提交")


def parse_remaining_hours(text: str) -> float | None:
    """从作业列表文案里解析「还剩多少小时」；没写就返回 None。"""
    t = text or ""
    if any(k in t for k in _EXPIRED_HINTS):
        return 0.0
    m = _DEADLINE_RE.search(t)
    if not m:
        return None
    if m.group(1) is not None:
        return int(m.group(1)) * 24 + int(m.group(2))
    if m.group(3) is not None:
        return int(m.group(3)) + int(m.group(4)) / 60.0
    return int(m.group(5)) / 60.0


@dataclass
class HomeworkItem:
    work_id: str
    title: str
    text: str = ""
    answer_id: str = ""
    url: str = ""
    remaining_hours: float | None = None

    def __str__(self) -> str:
        return f"{self.title} (workId={self.work_id})" if self.work_id else self.title


def course_entry_url(course: Course) -> str:
    cpi = course.cpi or course.person_id
    return (
        f"{ep.COURSE_MIDDLE}?courseid={course.course_id}&clazzid={course.clazz_id}"
        f"&cpi={cpi}&ismooc2=1&v=2"
    )


def list_homeworks(player, cfg: Config, course: Course) -> list[HomeworkItem]:
    """从课程主页的「作业」区拿独立作业列表。"""
    try:
        raw_items = player.list_homeworks(course_entry_url(course))
    except Exception as exc:  # noqa: BLE001
        log.warning("作业列表获取失败: %s", exc)
        return []

    out: list[HomeworkItem] = []
    for it in raw_items:
        text = str(it.get("text") or "").strip()
        wid = str(it.get("work_id") or "")
        if not wid:
            continue
        title = re.split(r"\s{2,}|;|截止|未交|已交|待做|已完成", text)[0].strip()[:60]
        if cfg.homework.homework_ids and int(wid) not in set(cfg.homework.homework_ids):
            continue
        # 剩余时间低于下限就不做（已交过的不受这条限制，交给后面的「已提交」判断）
        hours = parse_remaining_hours(text)
        if (
            hours is not None
            and hours < cfg.homework.min_remaining_hours
            and not any(k in text for k in _SUBMITTED_HINTS)
        ):
            log.info(
                "作业《%s》剩余 %.1f 小时 < min_remaining_hours=%.1f，跳过",
                title or wid, hours, cfg.homework.min_remaining_hours,
            )
            continue
        out.append(
            HomeworkItem(
                work_id=wid,
                title=title or text[:40] or f"作业{wid}",
                text=text,
                answer_id=str(it.get("answer_id") or ""),
                url=str(it.get("url") or ""),
                remaining_hours=hours,
            )
        )
    log.info("课程《%s》独立作业 %d 条", course.title, len(out))
    return out


def homework_url(course: Course, item: HomeworkItem) -> str:
    """优先用列表里带 answerId/enc 的原始地址，它才是真正的作答入口。"""
    if item.url and "workId=" in item.url:
        return item.url
    cpi = course.cpi or course.person_id
    return (
        f"{ep.MOOC1}/mooc-ans/mooc2/work/task?courseId={course.course_id}"
        f"&classId={course.clazz_id}&cpi={cpi}&workId={item.work_id}"
        f"&answerId={item.answer_id}"
    )


def run_homework_browser(player, answerer: AIAnswerer, cfg: Config, course: Course, item: HomeworkItem,
                         reviewer: Any = None) -> QuizResult:
    """打开作业页 -> 提取题目 -> AI 作答 -> 存草稿。"""
    res = QuizResult()
    if not item.work_id:
        res.message = "没有 workId，跳过"
        log.warning(res.message)
        return res
    # 注意：answerId=0 不代表做不了。列表里那条带 answerId=0 的 URL 直接打开，
    # 学习通会在进页面的瞬间自动建好答题记录（实测 workId=56791085 -> 56314908）。

    log.info("作业《%s》 workId=%s", item.title, item.work_id)
    try:
        data = player.extract_work(homework_url(course, item))
    except Exception as exc:  # noqa: BLE001
        res.message = f"作业页提取失败: {exc}"
        log.warning(res.message)
        return res

    # 已提交的作业打开的是「作业详情（成绩）」页，不是作答页：
    # 那里没有可点选项，硬填会 0 题甚至误判，直接跳过。
    page_now = player.page_text(400)
    if any(k in page_now for k in ("提交时间", "查看详情", "作业详情", "已批阅", "待批阅")):
        res.already = True
        res.message = f"作业《{item.title}》已提交过（{page_now[:40]}），跳过"
        log.info(res.message)
        return res

    items = data.get("items") or []
    dropped = int(data.get("dropped") or 0)
    if dropped:
        log.warning("作业《%s》有 %d 个节点没提到题干（卷头/容器），已跳过", item.title, dropped)
    # 详情页的顶部成绩栏会被 .questionLi 误抓进来，按题干特征再筛一遍
    junk = ("题量:", "题量：", "满分:", "满分：", "作答时间", "智能分析", "作业详情")
    items = [
        it for it in items
        if not any(k in str(it.get("stem") or "") for k in junk)
    ]
    res.total = len(items)
    if not items:
        res.message = "作业页没有找到题目节点"
        log.warning(res.message)
        return res

    questions = questions_from_items(items)
    res.total = len(questions)
    if not questions:
        res.message = "作业页的题目节点都在，但题干全为空"
        log.warning(res.message)
        return res

    if cfg.homework.skip_subjective and all(_SUBJECTIVE.search(q.qtype + q.stem) for q in questions):
        res.message = "全部是主观题且 skip_subjective=true，跳过"
        log.info(res.message)
        return res

    from .quiz import ocr_questions
    from .vision import VisionAnswerer

    shots = ocr_questions(questions, player, cfg)
    answers = answer_questions(questions, answerer, cfg, player=player, shots=shots, reviewer=reviewer,
                               vision=VisionAnswerer(cfg))
    res.answers = answers
    res.answered = sum(1 for a in answers if a.value)
    res.accepted = sum(1 for a in answers if a.accepted and a.value)
    res.skipped = res.total - res.accepted

    # ---- 自动填答案：选择题点选项，填空/简答写富文本 ----
    pairs: list[dict[str, Any]] = []
    text_pairs: list[dict[str, Any]] = []
    for a in answers:
        if not (a.accepted and a.value):
            continue
        q = a.question
        if q.qtype in ("single", "multiple"):
            pairs.append({"qid": q.qid, "letters": list(a.value)})
        elif q.qtype == "judge":
            pairs.append({"qid": q.qid, "letters": [], "match": a.value})
        elif q.qtype == "fill":
            # 多空用 ||| 分隔，按顺序填进每个富文本框
            text_pairs.append({"qid": q.qid, "values": [v for v in a.value.split("|||") if v != ""]})
        elif q.qtype == "short":
            text_pairs.append({"qid": q.qid, "values": [a.value]})

    # 填空/简答要先点开作答框，UEditor 和隐藏 input#answer{qid} 才会被创建出来，
    # 否则 fill_text_answers 找不到富文本框，一个字都写不进去。
    if text_pairs:
        player.open_text_editors([p["qid"] for p in text_pairs])
        time.sleep(1.5)

    filled = player.fill_answers(pairs) if pairs else {"filled": 0, "details": []}
    filled_text = player.fill_text_answers(text_pairs) if text_pairs else {"filled": 0, "details": []}
    total_filled = filled.get("filled", 0) + filled_text.get("filled", 0)

    # ---- 空题扣分预估：答不出来的题按分值扣掉，低于阈值就不交 ----
    total_score = sum(q.score for q in questions)
    blank = [a for a in answers if not (a.accepted and a.value)]
    blank_score = sum(a.question.score for a in blank)
    expected_score = total_score - blank_score
    ratio = (expected_score / total_score) if total_score > 0 else 1.0
    score_blocked = False

    # 消息按段落拼，最后一次性输出——旧代码最后一行直接把前面的
    # 「提交=True / 已阻止提交 / 已存草稿」全冲掉，等于什么都没告诉用户。
    head = (
        f"作业 {res.total} 题，AI 作答 {res.answered}（达标 {res.accepted}）；"
        f"已填选择 {filled.get('filled', 0)} 题、填空/简答 {filled_text.get('filled', 0)} 题"
    )
    tail: list[str] = []
    if total_score > 0:
        tail.append(f"预估 {expected_score:.0f}/{total_score:.0f} 分（{ratio:.0%}）")

    if total_score > 0 and ratio < cfg.homework.min_score_ratio:
        score_blocked = True
        res.blocked = True
        tail.append(
            f"⚠ 空题 {len(blank)} 道共 {blank_score:.0f} 分，预估得分率 {ratio:.0%} "
            f"< {cfg.homework.min_score_ratio:.0%}，已阻止提交"
        )
        log.warning(
            "作业《%s》空题 %d 道（%s），预估 %d/%d 分（%.0f%%）低于阈值 %.0f%%，不提交",
            item.title, len(blank),
            "、".join(f"{a.question.qid}({a.question.score:g}分)" for a in blank[:6]),
            expected_score, total_score, ratio * 100,
            cfg.homework.min_score_ratio * 100,
        )

    # ---- 自动提交 ----
    if cfg.runtime.dry_run:
        tail.append("演练模式，未提交")
    elif score_blocked:
        # 分数不达标时一律不交，只存草稿方便复核
        if total_filled > 0:
            saved = player.save_draft_page()
            res.saved = bool(saved.get("saved"))
            tail.append(f"已存草稿={res.saved}")
        else:
            tail.append("分数不达标且没有可填的题，未保存")
    elif not cfg.homework.auto_submit:
        # 只填 DOM 不点保存，服务端不会有任何记录（页面一关就没了）。
        # 所以这里至少点「暂时保存」，把答案存成草稿。
        if total_filled > 0:
            saved = player.save_draft_page()
            res.saved = bool(saved.get("saved"))
            tail.append(f"已存草稿={res.saved}（auto_submit=false，未正式提交）")
        else:
            tail.append("没有可填的题，未保存")
    elif total_filled == 0:
        tail.append("没有可填的题，不提交")
    else:
        sub = player.submit_page(confirm=True)
        time.sleep(2)
        page_now = player.page_text(200)
        res.submitted = bool(sub.get("confirmed")) or ("已提交" in page_now) or ("提交成功" in page_now)
        tail.append(f"提交={res.submitted}；页面={page_now[:40]}")

    draft_dir = cfg.storage.data_dir / "homework_drafts"
    draft_dir.mkdir(parents=True, exist_ok=True)
    draft_path = draft_dir / f"{item.work_id or 'unknown'}.json"
    draft_path.write_text(
        json.dumps(
            {
                "work_id": item.work_id,
                "course": course.key,
                "title": item.title,
                "submitted": res.submitted,
                "saved": res.saved,
                "blocked": res.blocked,
                "questions": [
                    {"qid": q.qid, "type": q.qtype, "stem": q.stem, "options": q.options,
                     "score": q.score}
                    for q in questions
                ],
                "answers": [
                    {"qid": a.question.qid, "answer": a.value, "confidence": a.confidence,
                     "source": a.source, "accepted": a.accepted}
                    for a in answers
                ],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    tail.append(f"草稿 {draft_path.as_posix()}")
    res.message = "；".join([head] + tail)
    log.info(res.message)
    return res

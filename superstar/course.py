"""课程选择与遍历。"""
from __future__ import annotations

from .api import ChaoxingAPI, Course
from .config import Config
from .logger import get

log = get("course")


def parse_course_spec(spec: str, person_id: str = "") -> Course | None:
    """支持 courseId:clazzId 或 courseId/clazzId 或裸 courseId。"""
    raw = spec.strip()
    if not raw:
        return None
    for sep in (":", "/", "_", "|"):
        if sep in raw:
            a, b = raw.split(sep, 1)
            if a.strip().isdigit() and b.strip().isdigit():
                return Course(course_id=a.strip(), clazz_id=b.strip(), title=f"课程{a.strip()}", person_id=person_id)
    if raw.isdigit():
        return Course(course_id=raw, clazz_id="", title=f"课程{raw}", person_id=person_id)
    return None


def select_courses(api: ChaoxingAPI, cfg: Config) -> list[Course]:
    all_courses = api.list_courses()

    wanted: list[Course] = []
    if cfg.course.course_ids:
        by_key = {c.key: c for c in all_courses}
        by_cid: dict[str, Course] = {}
        for c in all_courses:
            by_cid.setdefault(c.course_id, c)

        for spec in cfg.course.course_ids:
            spec_course = parse_course_spec(spec, api.person_id)
            if not spec_course:
                log.warning("课程写法无法解析，跳过: %s", spec)
                continue
            if spec_course.clazz_id:
                hit = by_key.get(spec_course.key)
            else:
                hit = by_cid.get(spec_course.course_id)
            if hit:
                wanted.append(hit)
            else:
                log.warning(
                    "账号 %s 下没有这个课程（%s），已跳过。"
                    "先运行 `python -m superstar courses` 看实际 ID",
                    cfg.account.username, spec,
                )
    else:
        wanted = list(all_courses)

    wanted = [c for c in wanted if cfg.course.wants_course(c.title)]
    if cfg.course.max_courses > 0:
        wanted = wanted[: cfg.course.max_courses]
    log.info("本次要刷 %d 门课程", len(wanted))
    for c in wanted:
        log.info("  - %s", c)
    return wanted

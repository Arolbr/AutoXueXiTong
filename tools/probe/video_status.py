"""只读巡检：哪些视频任务点「服务端记了满进度却仍不通过」。

为什么需要它：
    视频不通过分两种，处置方式完全不同：
      1) playTime 没到结尾  → 没播完，程序重播有意义；
      2) playTime 已等于时长，isPassed 还是 false → 服务端在别处卡着
         （人脸核验 / 异常标记 / 教师端手动确认），再怎么重播也没用，
         反复重播反而更容易触发风控。
    这个脚本把第 2 类挑出来，方便人工去网页/APP 上看一眼。

用法:
    python tools/probe/video_status.py                      # 默认读 config.ini 的 course_ids
    python tools/probe/video_status.py 215212547:156636820  # 指定课程
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from superstar.api import ChaoxingAPI  # noqa: E402
from superstar.config import load  # noqa: E402
from superstar.course import parse_course_spec  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.logger import setup  # noqa: E402
from superstar.login import Login  # noqa: E402


def main() -> int:
    key = sys.argv[1] if len(sys.argv) > 1 else ""
    cfg = load()
    setup(cfg.storage.log_dir, "ERROR", cfg.runtime.color, 7)
    s = ChaoxingSession(cfg)
    Login(s, cfg).run()
    api = ChaoxingAPI(s, cfg)

    if not key:
        key = (cfg.course.course_ids or [""])[0]
    course = parse_course_spec(key)
    if not course:
        print("课程写法应为 courseId:clazzId")
        return 1
    for c in api.list_courses():
        if c.key == course.key:
            course = c
            break
    print(f"课程: {course.title} [{course.key}]")

    chapters = api.list_chapters(course)
    print(f"章节: {len(chapters)}\n")

    passed = full_but_failed = unfinished = 0
    rows: list[str] = []
    for ch in chapters:
        try:
            data = api.load_marg(course, ch)
        except Exception as exc:  # noqa: BLE001
            print(f"  ! 《{ch.title}》读取失败: {exc}")
            continue
        for a in data.get("attachments") or []:
            if str(a.get("type")) != "video":
                continue
            prop = a.get("property") or {}
            name = str(prop.get("name") or a.get("objectId") or "?")
            dur = a.get("attDuration") or 0
            play = int(a.get("playTime") or 0) / 1000.0
            ok = a.get("isPassed")
            if ok:
                passed += 1
                continue
            if dur and play >= dur - 2:
                full_but_failed += 1
                rows.append(
                    f"  ⚠ 满进度未通过  [{ch.title[:20]}] {name[:26]:28} {play:.0f}/{dur}s"
                )
            else:
                unfinished += 1
                if play > 0:
                    rows.append(
                        f"    未播完        [{ch.title[:20]}] {name[:26]:28} {play:.0f}/{dur}s"
                    )

    print(f"视频任务点：已通过 {passed}，满进度未通过 {full_but_failed}，未播完 {unfinished}\n")
    if rows:
        print("\n".join(rows))
    if full_but_failed:
        print(
            "\n提示：带 ⚠ 的这些服务端已经记满时长却不认，重播没有意义；"
            "去网页/APP 手动看一遍或完成人脸核验，必要时联系老师。"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

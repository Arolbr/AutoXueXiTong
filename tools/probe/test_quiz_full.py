"""测试章节测验完整流程：取题 -> AI -> 填 UEditor -> 提交。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from superstar.ai import AIAnswerer  # noqa: E402
from superstar.api import ChaoxingAPI  # noqa: E402
from superstar.config import load  # noqa: E402
from superstar.course import parse_course_spec  # noqa: E402
from superstar.http import ChaoxingSession  # noqa: E402
from superstar.logger import setup  # noqa: E402
from superstar.login import Login  # noqa: E402
from superstar.quiz import run_quiz_browser  # noqa: E402
from superstar.tasks import close_player, get_player  # noqa: E402

cfg = load()
setup(cfg.storage.log_dir, "INFO", cfg.runtime.color, 7)
s = ChaoxingSession(cfg)
Login(s, cfg).run()
api = ChaoxingAPI(s, cfg)

spec = sys.argv[1] if len(sys.argv) > 1 else "265655217:156224686"
idx = int(sys.argv[2]) if len(sys.argv) > 2 else 1
course = parse_course_spec(spec)
for c in api.list_courses():
    if c.key == course.key:
        course = c
ch = api.list_chapters(course)[idx]
jobs = api.get_jobs(course, ch)
quiz = next((j for j in jobs if j.kind == "quiz"), None)
if not quiz:
    print("这章没有测验任务点")
    sys.exit(1)

print(f"章节 {ch.num} {ch.title} | quiz.auto_submit={cfg.quiz.auto_submit}")
try:
    player = get_player(cfg, api)
    res = run_quiz_browser(player, api, AIAnswerer(cfg), cfg, course, ch, quiz.job_id, quiz.title)
    print("\n=== 结果 ===")
    print(f"  题数={res.total} 作答={res.answered} 达标={res.accepted} 已提交={res.submitted}")
    print(f"  {res.message}")
    for a in res.answers[:5]:
        print(f"    {a.question.qid} [{a.question.qtype}] -> {(a.value or '')[:40]} {a.confidence:.2f}")
finally:
    close_player()

ch2 = next((c for c in api.list_chapters(course) if c.num == ch.num), None)
if ch2:
    print(f"\n服务端: 剩余任务点={ch2.job_count} finished={ch2.finished}")

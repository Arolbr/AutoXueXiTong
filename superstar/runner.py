"""运行编排：登录 -> 选课 -> 逐章刷任务点 -> 作业 -> 汇总报告。"""
from __future__ import annotations

import json
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

from rich.table import Table

from . import homework as hw_mod
from .ai import AIAnswerer
from .api import ChaoxingAPI, Chapter, Course
from .config import Config
from .course import select_courses
from .api import CaptchaBlocked  # 风控要停整轮
from .http import ChaoxingSession, RedirectionToLogin
from .logger import console, get
from .login import ensure_login
from .tasks import ChapterResult, close_player, run_chapter

log = get("runner")


@dataclass
class CourseReport:
    title: str = ""
    key: str = ""
    chapters_total: int = 0
    chapters_done: int = 0
    video_done: int = 0
    doc_done: int = 0
    book_done: int = 0
    audio_done: int = 0
    quiz_done: int = 0
    quiz_submitted: int = 0
    homework_total: int = 0
    homework_submitted: int = 0
    homework_saved: int = 0
    failed: list[str] = field(default_factory=list)
    elapsed: float = 0.0

    def merge(self, res: ChapterResult) -> None:
        for st in res.stats:
            if st.ok and not st.skipped:
                if st.kind == "video":
                    self.video_done += 1
                elif st.kind == "document":
                    self.doc_done += 1
                elif st.kind == "audio":
                    self.audio_done += 1
                elif st.kind == "book":
                    self.book_done += 1
                elif st.kind == "quiz":
                    self.quiz_done += 1
            # 只认结构化字段。旧实现靠 note 里有没有「提交成功」四个字，
            # 浏览器链路的 note 写的是「提交=True」，所以永远统计成 0。
            if st.kind == "quiz" and st.submitted:
                self.quiz_submitted += 1
            if not st.ok and not st.skipped:
                self.failed.append(f"{res.chapter.title} / {st.title}: {st.note}")


@dataclass
class RunReport:
    started_at: str = ""
    finished_at: str = ""
    username: str = ""
    dry_run: bool = False
    courses: list[CourseReport] = field(default_factory=list)

    def total(self, attr: str) -> int:
        return sum(getattr(c, attr) for c in self.courses)


def _proxy_alive(proxy: str, timeout: float = 1.5) -> bool:
    """配置了代理但代理没开（比如 Clash 关了）时，直接返回 False，避免所有请求卡住。"""
    try:
        from urllib.parse import urlparse

        u = urlparse(proxy if "://" in proxy else f"http://{proxy}")
        host, port = u.hostname, u.port or (443 if u.scheme == "https" else 80)
        if not host:
            return False
        import socket

        with socket.create_connection((host, port), timeout=timeout):
            return True
    except Exception:  # noqa: BLE001
        return False


class Runner:
    def __init__(self, cfg: Config, only: set[str] | None = None, course_filter: str | None = None):
        self.cfg = cfg
        self.only = only or set()
        self.course_filter = course_filter
        self.session = ChaoxingSession(cfg)
        self.api = ChaoxingAPI(self.session, cfg)
        self.ai = AIAnswerer(cfg)
        self.report = RunReport(dry_run=cfg.runtime.dry_run)

    # ------------------------------------------------------------------ 入口 ----
    def run(self) -> RunReport:
        # 代理探活：Clash 关了就自动直连，避免所有请求挂到超时
        _proxy = (getattr(self.cfg.network, "proxy", "") or "").strip()
        if _proxy:
            if _proxy_alive(_proxy):
                log.info("代理可用：%s", _proxy)
            else:
                log.warning("代理 %s 连不上（可能已关闭），本次改为直连", _proxy)
                self.cfg.network.proxy = ""
        try:
            return self._run()
        except KeyboardInterrupt:
            log.warning("收到中断，正在关闭浏览器…")
            try:
                close_player()
            except Exception:  # noqa: BLE001
                pass
            raise

    def _run(self) -> RunReport:
        self.report.started_at = datetime.now().strftime("%F %T")
        self.report.username = self.cfg.account.username

        banner = [
            f"账号: {self.cfg.account.username}",
            f"AI: {self.cfg.ai.model if self.cfg.ai.usable else '未启用'}  准确率阈值: {self.cfg.ai.accuracy}",
            f"模式: {'演练(不提交)' if self.cfg.runtime.dry_run else '真实执行'}  并发: {self.cfg.network.concurrency}",
        ]
        console().print()
        from . import version_label

        console().rule(f"[bold cyan]SuperStar 学习通自动化[/bold cyan]  {version_label()}")
        for b in banner:
            console().print(f"  {b}")
        console().rule()

        ensure_login(self.session, self.cfg)
        self.api.person_id = self.session.s.cookies.get("personId", "") or self.api.person_id

        courses = select_courses(self.api, self.cfg)
        if self.course_filter:
            courses = [c for c in courses if self.course_filter in c.course_id or self.course_filter in c.title]
        if not courses:
            log.warning("没有可执行的课程，检查 config.ini 的 [course] 段")
            return self.finish()

        for idx, course in enumerate(courses, 1):
            console().print()
            console().rule(f"[bold]课程 {idx}/{len(courses)}：{course.title}[/bold]  {version_label()}")
            try:
                self.run_course(course)
            except CaptchaBlocked as exc:
                log.error("⛔ 账号被风控：%s", exc)
                log.error("   已停止本次运行（继续跑只会把风控评分刷得更高）")
                log.error("   建议：休息 30~60 分钟、或换网络/换设备后再跑；也可先在网页上手动过一次验证码")
                break
            except RedirectionToLogin:
                log.warning("cookie 失效，重新登录后重试本课程")
                ensure_login(self.session, self.cfg, force=True)
                try:
                    self.run_course(course)
                except Exception as exc:  # noqa: BLE001
                    log.error("课程重试仍失败: %s", exc)
                    if not self.cfg.runtime.continue_on_error:
                        raise
            except Exception as exc:  # noqa: BLE001
                log.error("课程《%s》执行失败: %s", course.title, exc)
                if not self.cfg.runtime.continue_on_error:
                    raise

        return self.finish()

    # ------------------------------------------------------------------ 单课 ----
    def run_course(self, course: Course) -> CourseReport:
        t0 = time.time()
        rep = CourseReport(title=course.title, key=course.key)

        chapters = self.api.list_chapters(course)
        rep.chapters_total = len(chapters)
        if not chapters:
            self.report.courses.append(rep)
            return rep

        if self.cfg.course.chapter_order == "backward":
            chapters = list(reversed(chapters))
        if self.cfg.course.max_chapters > 0:
            chapters = chapters[: self.cfg.course.max_chapters]

        deadline = None
        if self.cfg.runtime.max_minutes_per_course > 0:
            deadline = t0 + self.cfg.runtime.max_minutes_per_course * 60

        parallel = bool(getattr(self.cfg.runtime, "parallel", False))
        n = max(1, min(6, self.cfg.video.concurrency))
        pending = [
            ch for ch in chapters
            if not (self.cfg.task.skip_finished and ch.finished)
        ]
        skipped = len(chapters) - len(pending)
        if skipped:
            log.info("跳过 %d 个已完成章节", skipped)

        if parallel:
            engine = (self.cfg.video.engine or "").strip().lower()
            if n > 1:
                if engine in ("api", "http", "auto"):
                    log.info("视频并发：%d 路（接口模式，不占浏览器）", n)
                else:
                    log.info("浏览器真播模式下视频固定 1 路（[video] concurrency 不生效）")
            from .parallel import LaneRunner

            LaneRunner(self.api, self.ai, self.cfg, self.only).run(course, pending, rep, deadline)
        elif n <= 1 or len(pending) <= 1:
            for chapter in pending:
                if deadline and time.time() > deadline:
                    log.warning("达到单课时间上限 %d 分钟，停止本课", self.cfg.runtime.max_minutes_per_course)
                    rep.failed.append(f"时间上限中断于《{chapter.title}》")
                    break
                self._one_chapter(course, chapter, rep, 0)
                self.session.human_sleep(
                    self.cfg.task.course_delay_min / 3, self.cfg.task.course_delay_max / 3
                )
        else:
            from concurrent.futures import ThreadPoolExecutor, as_completed

            log.info("并发播放：%d 路同时进行", n)
            with ThreadPoolExecutor(max_workers=n) as ex:
                futs = {}
                for i, ch in enumerate(pending):
                    if deadline and time.time() > deadline:
                        rep.failed.append(f"时间上限中断于《{ch.title}》")
                        break
                    futs[ex.submit(self._chapter_worker, course, ch)] = ch
                for fut in as_completed(futs):
                    chapter = futs[fut]
                    try:
                        res = fut.result()
                    except (RedirectionToLogin, CaptchaBlocked):
                        raise
                    except Exception as exc:  # noqa: BLE001
                        log.error("章节《%s》失败: %s", chapter.title, exc)
                        rep.failed.append(f"{chapter.title}: {exc}")
                        continue
                    rep.merge(res)
                    if res.done > 0:
                        rep.chapters_done += 1

        # 作业（并行模式下由作业泳道在课程开始时就去跑）
        if (not parallel) and self.cfg.task.do_homework and (not self.only or "homework" in self.only):
            try:
                self.run_homeworks(course, rep)
            except (RedirectionToLogin, CaptchaBlocked):
                raise
            except Exception as exc:  # noqa: BLE001
                log.warning("作业处理失败: %s", exc)
                rep.failed.append(f"作业: {exc}")

        rep.elapsed = round(time.time() - t0, 1)
        self.report.courses.append(rep)
        console().print(
            f"[green]课程完成[/green] {course.title}  章节 {rep.chapters_done}/{rep.chapters_total}  "
            f"视频 {rep.video_done} 文档 {rep.doc_done} 图书 {rep.book_done} 测验 {rep.quiz_done}  用时 {rep.elapsed}s"
        )
        return rep

    # ------------------------------------------------------------------ 单章 ----
    def _one_chapter(self, course: Course, chapter: Chapter, rep: CourseReport, slot: int) -> None:
        if self.cfg.task.skip_finished and chapter.finished:
            log.info("章节《%s》标记已完成，跳过", chapter.title)
            return
        try:
            res = run_chapter(self.api, self.ai, self.cfg, course, chapter)
            rep.merge(res)
            if res.done > 0:
                rep.chapters_done += 1
        except (RedirectionToLogin, CaptchaBlocked):
            raise
        except Exception as exc:  # noqa: BLE001
            log.error("章节《%s》失败: %s", chapter.title, exc)
            rep.failed.append(f"{chapter.title}: {exc}")
            if not self.cfg.runtime.continue_on_error:
                raise

    # 并发时按「线程」固定浏览器通道，而不是按任务序号：
    # 线程池不保证任务与线程绑定，按序号分配会出现两个线程抢同一个 player、
    # 共用一条 CDP 连接，导致读不到 video 状态。
    _slot_lock = threading.Lock()
    _thread_slots: dict[int, int] = {}

    def _slot_for_current_thread(self) -> int:
        tid = threading.get_ident()
        with Runner._slot_lock:
            if tid not in Runner._thread_slots:
                Runner._thread_slots[tid] = len(Runner._thread_slots) % max(1, self.cfg.video.concurrency)
            return Runner._thread_slots[tid]

    def _chapter_worker(self, course: Course, chapter: Chapter) -> ChapterResult:
        from .tasks import set_slot

        set_slot(self._slot_for_current_thread())
        return run_chapter(self.api, self.ai, self.cfg, course, chapter)

    # ------------------------------------------------------------------ 作业 ----
    def run_homeworks(self, course: Course, rep: CourseReport) -> None:
        from .tasks import get_player

        player = get_player(self.cfg, self.api)
        items = hw_mod.list_homeworks(player, self.cfg, course)
        if not items:
            log.info("课程《%s》没有独立作业", course.title)
            return
        rep.homework_total += len(items)
        for item in items:
            try:
                res = hw_mod.run_homework_browser(player, self.ai, self.cfg, course, item)
                if res.submitted:
                    rep.homework_submitted += 1
                elif res.saved:
                    rep.homework_saved += 1
                if res.already:
                    log.info("作业《%s》之前已提交，未计入本次提交数", item.title)
            except (RedirectionToLogin, CaptchaBlocked):
                raise
            except Exception as exc:  # noqa: BLE001
                log.warning("作业《%s》异常: %s", item.title, exc)
                rep.failed.append(f"作业 {item.title}: {exc}")
            self.session.human_sleep()

    # ------------------------------------------------------------------ 收尾 ----
    def finish(self) -> RunReport:
        self.report.finished_at = datetime.now().strftime("%F %T")
        try:
            close_player()
        except Exception:  # noqa: BLE001
            pass
        try:
            self.session.save_cookies()
        except Exception:  # noqa: BLE001
            pass
        self._save_report()
        if self.cfg.runtime.print_report:
            self._print_report()
        return self.report

    def _save_report(self) -> None:
        p = self.cfg.storage.report_file
        p.parent.mkdir(parents=True, exist_ok=True)
        data: dict[str, Any] = {
            "started_at": self.report.started_at,
            "finished_at": self.report.finished_at,
            "username": self.report.username,
            "dry_run": self.report.dry_run,
            "totals": {
                "chapters_total": self.report.total("chapters_total"),
                "chapters_done": self.report.total("chapters_done"),
                "video_done": self.report.total("video_done"),
                "doc_done": self.report.total("doc_done"),
                "audio_done": self.report.total("audio_done"),
                "quiz_done": self.report.total("quiz_done"),
                "quiz_submitted": self.report.total("quiz_submitted"),
                "homework_total": self.report.total("homework_total"),
                "homework_submitted": self.report.total("homework_submitted"),
                "homework_saved": self.report.total("homework_saved"),
                "failed": sum(len(c.failed) for c in self.report.courses),
            },
            "courses": [asdict(c) for c in self.report.courses],
        }
        p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        log.info("报告已写入 %s", p)

    def _print_report(self) -> None:
        console().print()
        table = Table(title="运行汇总", show_lines=False)
        table.add_column("课程", style="cyan", max_width=24)
        table.add_column("章节", justify="right")
        table.add_column("视频", justify="right")
        table.add_column("文档", justify="right")
        table.add_column("测验", justify="right")
        table.add_column("测验提交", justify="right")
        table.add_column("作业提交", justify="right")
        table.add_column("作业草稿", justify="right")
        table.add_column("失败", justify="right", style="red")
        table.add_column("用时", justify="right")
        for c in self.report.courses:
            table.add_row(
                c.title[:24],
                f"{c.chapters_done}/{c.chapters_total}",
                str(c.video_done),
                str(c.doc_done),
                str(c.quiz_done),
                str(c.quiz_submitted),
                f"{c.homework_submitted}/{c.homework_total}" if c.homework_total else "-",
                str(c.homework_saved),
                str(len(c.failed)),
                f"{c.elapsed:.0f}s",
            )
        console().print(table)
        if self.report.dry_run:
            console().print("[yellow]本次为演练模式，没有任何数据被提交。[/yellow]")

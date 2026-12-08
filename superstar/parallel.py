"""多泳道并行：视频 / 文档+音频 / 章节测验 / 作业 各占一条线程。

关键取舍（12-02 实测得出）：
    * 「一个 Chrome + 多个标签页」：视频切到后台标签页会继续播放、服务端也正常记 playTime；
      但**后台标签页不能开始一个新任务**（play() 后 currentTime 一直是 0，evaluate 还会超时），
      所以每个任务开始前先 Page.bringToFront 把它切到前台。
    * 「多个 Chrome 实例」：实测同账号下并行开 4 个浏览器，视频任务点会连续
      「video 元素消失（重试 20 次仍无）」；改用单浏览器多标签后恢复正常。
      -> 所以这里统一用 TabPool，一个浏览器进程，每条泳道一个标签页。

分工：
    * 视频     -> 主线程，串行一条泳道
    * 文档音频 -> 线程 lane-doc（可以跑到视频前面，处理 1.3/1.4…）
    * 章节测验 -> 线程 lane-quiz（mArg 里的 quiz + 第二页卡片里的章测）
    * 作业     -> 线程 lane-hw（课程一开始就并行去刷，不再等所有章节跑完）

同步点：
    * 任务点清单由主线程用 requests 扫（便宜），塞进各条队列；
    * 泳道只负责执行，结果按章节汇总；
    * 全部收工后再统一查一次「服务端剩余任务点」，避免把没做完的记成完成。
"""
from __future__ import annotations

import queue
import re
import threading
import time
from pathlib import Path
from typing import Any

import requests
import websocket

from .control import CONTROL

from .api import CaptchaBlocked, ChaoxingAPI, Chapter, Course
from .browser import VideoPlayer
from .config import Config
from .logger import get
from .tasks import (
    ChapterResult,
    TaskStat,
    play_audio,
    play_video,
    read_book,
    read_document,
)

log = get("lane")


class TabPool:
    """一个 Chrome，多条泳道各一个标签页。"""

    def __init__(self, cfg: Config, api: ChaoxingAPI):
        self.cfg = cfg
        self.api = api
        # 注意：tab() 会在持锁状态下调 host()，必须用可重入锁，否则第一次建标签页就死锁
        self._lock = threading.RLock()
        # 启动焦点锁：同一时刻只允许一条泳道“开始新任务”
        self.focus = threading.Lock()
        # 视频正在播放时置位：其它泳道不要 activate，否则视频被切到后台会被限速甚至丢元素
        self.video_busy = threading.Event()
        self._host: VideoPlayer | None = None
        self._tabs: dict[str, VideoPlayer] = {}

    def _cookies(self) -> dict[str, str]:
        return {c.name: c.value for c in self.api.s.s.cookies}

    def host(self) -> VideoPlayer:
        with self._lock:
            if self._host is None:
                p = VideoPlayer(self.cfg, self._cookies(), label="host")
                p.start()
                self._host = p
            return self._host

    def tab(self, name: str) -> VideoPlayer:
        with self._lock:
            if name in self._tabs:
                return self._tabs[name]
            host = self.host()
            tab = requests.put(
                f"http://127.0.0.1:{host._port}/json/new?about:blank", timeout=8
            ).json()
            p = VideoPlayer(self.cfg, {}, port=host._port, target_id=tab["id"], label=name)
            p.start()
            self._tabs[name] = p
            log.debug("泳道 %s 使用标签页 %s", name, tab["id"][:10])
            if name != "video":
                self.activate_video()   # 新建标签页会抢焦点，立刻还给视频
            return p

    def maybe_activate(self, player) -> None:
        """非视频泳道要不要切前台。

        实测结论：
        · 文档/章测/作业是 CDP 驱动的（导航 + JS 点击 + 滚动），**后台标签页也能跑**；
        · 只有"开始播放视频"必须在前台（后台调 play() 时 currentTime 一直是 0）；
        · 视频在播时切走会限速甚至丢元素，所以视频播放期间一律不许抢前台。
        """
        if not getattr(self.cfg.runtime, "lanes_foreground", True):
            return                      # 用户选了"全部后台跑"
        if self.video_busy.is_set():
            return
        try:
            player.activate()
        except Exception:  # noqa: BLE001
            pass

    def activate_video(self) -> None:
        """把前台还给视频标签页。

        实测：视频标签页被切到后台会被限速（18 秒只前进 25 秒内容，2x 应该 36 秒），
        长期在后台还会丢元素。所以其它泳道只在“开始任务”那一瞬间借前台，
        做完立刻还回来。
        """
        v = self._tabs.get("video")
        if v is not None:
            try:
                v.activate()
            except Exception:  # noqa: BLE001
                pass

    def close(self) -> None:
        with self._lock:
            for p in self._tabs.values():
                try:
                    p.close()
                except Exception:  # noqa: BLE001
                    pass
            self._tabs.clear()
            if self._host is not None:
                try:
                    self._host.close()
                except Exception:  # noqa: BLE001
                    pass
                self._host = None


class LaneRunner:
    """一门课内的四泳道调度。"""

    def __init__(self, api: ChaoxingAPI, ai: Any, cfg: Config, only: set[str] | None = None):
        self.api = api
        self.ai = ai
        self.cfg = cfg
        self.only = only or set()
        self.pool = TabPool(cfg, api)

        self.q_video: queue.Queue = queue.Queue()
        self.q_doc: queue.Queue = queue.Queue()          # 扫描器 → 分发器
        self.q_doc_work: queue.Queue = queue.Queue()      # 分发器 → 两个文档线程
        self.q_quiz: queue.Queue = queue.Queue()
        self.q_hw: queue.Queue = queue.Queue()

        self.stop = threading.Event()
        self.block_msg = ""
        self.lock = threading.Lock()
        self.video_workers = 1          # 接口模式下会 >1（见 run()）
        self.stats: dict[str, list[TaskStat]] = {}
        self.chapters: dict[str, Chapter] = {}
        from .review import ReviewService

        self.reviewer = ReviewService(ai, max_rounds=getattr(cfg.ai, "review_max_rounds", 10))
        self.hw_total = 0
        self.hw_submitted = 0
        self.hw_saved = 0

    # ------------------------------------------------------------------ 记录 ----
    def _record(self, chapter: Chapter, st: TaskStat) -> None:
        with self.lock:
            key = str(chapter.knowledge_id)
            self.chapters[key] = chapter
            self.stats.setdefault(key, []).append(st)

    def _block(self, msg: str) -> None:
        with self.lock:
            if not self.block_msg:
                self.block_msg = msg
        self.stop.set()
        log.error("⛔ %s", msg)

    # ------------------------------------------------------------------ 作业 ----
    def _homework_lane(self) -> None:
        from . import homework as hw_mod

        while not self.stop.is_set():
            if CONTROL.is_denied("hw"):
                log.warning("作业板块已被管理员禁用，本泳道停止")
                return
            course = self.q_hw.get()
            if course is None:
                return
            try:
                from . import ui

                ui.task_start("hw", course.title)
                player = self.pool.tab("hw")
                with self.pool.focus:
                    items = hw_mod.list_homeworks(player, self.cfg, course)
                with self.lock:
                    self.hw_total += len(items)
                try:
                    from . import ui

                    ui.set_pending("hw", len(items))
                except Exception:  # noqa: BLE001
                    pass
                for idx, item in enumerate(items):
                    if self.stop.is_set() or CONTROL.is_denied("hw"):
                        return
                    try:
                        from . import ui

                        ui.set_pending("hw", len(items) - idx)
                    except Exception:  # noqa: BLE001
                        pass
                    try:
                        with self.pool.focus:
                            res = hw_mod.run_homework_browser(player, self.ai, self.cfg, course, item,
                                                              reviewer=self.reviewer)
                    except CaptchaBlocked as exc:
                        self._block(f"作业《{item.title}》触发风控: {exc}")
                        return
                    except Exception as exc:  # noqa: BLE001
                        log.warning("作业《%s》异常: %s", item.title, exc)
                        continue
                    with self.lock:
                        if res.submitted:
                            self.hw_submitted += 1
                        elif res.saved:
                            self.hw_saved += 1
                    self.api.s.human_sleep()
            except CaptchaBlocked as exc:
                self._block(f"作业板块触发风控: {exc}")
                return
            except Exception as exc:  # noqa: BLE001
                log.warning("作业板块失败: %s", exc)
            try:
                from . import ui

                ui.task_done("hw", True, f"已交 {self.hw_submitted} / 草稿 {self.hw_saved}")
            except Exception:  # noqa: BLE001
                pass
            self.pool.activate_video()

    # ------------------------------------------------------------------ 视频 ----
    def _video_worker(self, slot: int) -> None:
        """接口模式下的额外视频泳道：只做 HTTP 上报，不碰浏览器。"""
        while not self.stop.is_set():
            item = self.q_video.get()
            if item is None:
                return
            if CONTROL.is_denied("video"):
                time.sleep(0.2)
                continue
            course, ch, job = item
            try:
                from . import ui

                ui.task_start("video", job.title)
                ui.set_pending("video", self.q_video.qsize() + 1)
            except Exception:  # noqa: BLE001
                pass
            try:
                st = play_video(self.api, self.cfg, course, ch, job,
                                player=None, focus_lock=None)
            except CaptchaBlocked as exc:
                self._block(f"视频任务点触发风控: {exc}")
                return
            except Exception as exc:  # noqa: BLE001
                st = TaskStat(kind="video", title=job.title, note=f"异常: {exc}")
                log.warning("视频《%s》异常: %s", job.title[:24], exc)
            self._record(ch, st)
            try:
                from . import ui

                ui.task_done("video", st.ok, st.note)
            except Exception:  # noqa: BLE001
                pass
            self.api.s.human_sleep()

    # ------------------------------------------------------------------ 文档 ----
    def _doc_dispatcher(self) -> None:
        """只负责分派：从扫描器队列取到一条就丢给空闲的文档线程（不下载、不阅读）。"""
        while not self.stop.is_set():
            if CONTROL.is_denied("doc"):
                for _ in range(2):
                    self.q_doc_work.put(None)
                return
            item = self.q_doc.get()
            if item is None:
                for _ in range(2):
                    self.q_doc_work.put(None)
                return
            self.q_doc_work.put(item)

    def _document_lane(self, slot: int = 1) -> None:
        while not self.stop.is_set():
            if CONTROL.is_denied("doc"):
                log.warning("文档板块已被管理员禁用，本泳道停止")
                return
            item = self.q_doc_work.get()
            if item is None:
                return
            course, ch, job = item
            try:
                from . import ui

                ui.task_start("doc", job.title)
                ui.set_pending("doc", self.q_doc_work.qsize() + 1)   # 任务点级别，和 done 同单位
                if job.kind == "book":
                    # 图书任务点走接口上报（README §20），不需要开浏览器
                    st = read_book(self.api, self.cfg, course, ch, job)
                elif job.kind == "audio":
                    # 音频=听力任务点：接口模式直接上报，旧路径也不用浏览器。
                    # 以前这里会先 tab() 开一个标签页再调用，等于白占一个 Chrome 页。
                    st = play_audio(self.api, self.cfg, course, ch, job)
                else:
                    player = self.pool.tab(f"doc{slot}")
                    self.pool.maybe_activate(player)
                    if job.kind == "document":
                        st = read_document(self.api, self.cfg, course, ch, job, player=player,
                                           focus_lock=self.pool.focus)
                    else:
                        st = play_audio(self.api, self.cfg, course, ch, job)
            except CaptchaBlocked as exc:
                self._block(f"文档任务点触发风控: {exc}")
                return
            except Exception as exc:  # noqa: BLE001
                st = TaskStat(kind=job.kind, title=job.title, note=f"异常: {exc}")
                log.warning("文档《%s》异常: %s", job.title[:24], exc)
            self._record(ch, st)
            try:
                from . import ui

                ui.task_done("doc", st.ok, st.note)
            except Exception:  # noqa: BLE001
                pass
            try:
                from . import ui

                ui.set_pending("doc", self.q_doc_work.qsize())
            except Exception:  # noqa: BLE001
                pass
            self.pool.activate_video()
            self.api.s.human_sleep()

    # ------------------------------------------------------------------ 章测 ----
    def _quiz_work(self, player, course, ch, quiz_jobs) -> None:
        """一条章节里的全部测验：mArg 给的 + 第二页卡片里的。"""
        from .quiz import run_quiz_browser

        done: set[str] = set()
        for job in quiz_jobs:
            if self.stop.is_set() or CONTROL.is_denied("quiz"):
                return
            wid = job.job_id or str((job.extra.get("card") or {}).get("workid", ""))
            if not wid:
                continue
            res = run_quiz_browser(player, self.api, self.ai, self.cfg, course, ch, wid,
                                   title=job.title, reviewer=self.reviewer)
            done.add(wid)
            self._record(ch, TaskStat(
                kind="quiz", title=job.title,
                ok=res.accepted > 0 and res.submitted,
                skipped=res.accepted == 0 or res.already,
                note=res.message, submitted=res.submitted,
                saved=res.saved, blocked=res.blocked, score=res.score,
            ))
            self.api.s.human_sleep()

        if self.cfg.quiz.engine == "browser":
            url = player.find_quiz_url(self.api.study_url(course, ch))
            if url:
                m = re.search(r"workId=(\d+)", url)
                wid = m.group(1) if m else ""
                if wid and wid not in done:
                    log.info("章节《%s》发现章测 %s，作答中", ch.title[:16], wid)
                    res = run_quiz_browser(player, self.api, self.ai, self.cfg, course, ch, wid,
                                           title=f"章节测验 {wid}", quiz_url=url, reviewer=self.reviewer)
                    self._record(ch, TaskStat(
                        kind="quiz", title=f"章节测验 {wid}",
                        ok=res.accepted > 0 and res.submitted,
                        skipped=res.accepted == 0 or res.already,
                        note=res.message, submitted=res.submitted,
                        saved=res.saved, blocked=res.blocked, score=res.score,
                    ))

    def _quiz_lane(self) -> None:
        while not self.stop.is_set():
            if CONTROL.is_denied("quiz"):
                log.warning("章节测验板块已被管理员禁用，本泳道停止")
                return
            item = self.q_quiz.get()
            if item is None:
                return
            course, ch, quiz_jobs = item
            try:
                from . import ui

                ui.task_start("quiz", ch.title)
                ui.set_pending("quiz", self.q_quiz.qsize() + 1)
                player = self.pool.tab("quiz")
                with self.pool.focus:
                    self.pool.maybe_activate(player)
                    # 看门狗：单章测验最多跑 N 分钟，卡住就判失败，别让整轮任务挂着
                    import concurrent.futures as _fut

                    limit = getattr(self.cfg.runtime, "quiz_timeout", 600) or 600
                    with _fut.ThreadPoolExecutor(max_workers=1) as pool:
                        fut = pool.submit(self._quiz_work, player, course, ch, quiz_jobs)
                        try:
                            fut.result(timeout=limit)
                        except _fut.TimeoutError:
                            self._record(ch, TaskStat(
                                kind="quiz", title=f"章节测验 {ch.title[:12]}", ok=False,
                                note=f"超时（>{limit}s）未完成，已跳过"))
                            log.warning("章节《%s》测验超时（>%d 秒），已跳过",
                                        ch.title[:20], limit)
                            pool.shutdown(wait=False)
                            raise TimeoutError("quiz timeout")
            except CaptchaBlocked as exc:
                self._block(f"章节测验触发风控: {exc}")
                return
            except Exception as exc:  # noqa: BLE001
                import traceback

                detail = (str(exc) or type(exc).__name__)
                tail = traceback.format_exc().strip().splitlines()[-3:]
                self._record(ch, TaskStat(kind="quiz", title=f"章节测验 {ch.title[:12]}",
                                          ok=False, note=f"异常: {detail}"))
                log.warning("章节《%s》测验异常: %s: %s", ch.title[:20],
                            type(exc).__name__, detail)
                for line in tail:
                    log.warning("    %s", line.strip())
            try:
                from . import ui

                ui.task_done("quiz", False, ch.title)   # 异常 = 失败，别报"完成"
            except Exception:  # noqa: BLE001
                pass
            try:
                from . import ui

                ui.set_pending("quiz", self.q_quiz.qsize())
            except Exception:  # noqa: BLE001
                pass
            self.pool.activate_video()
            self.api.s.human_sleep()

    # ------------------------------------------------------------------ 扫描 ----
    def _scanner(self, course: Course, pending: list[Chapter], rep: Any,
                 deadline: float | None) -> None:
        """独立扫描线程：多路并发把所有章节的任务点铺进各自队列。

        原来串行扫描，96 章要 3~4 分钟，视频泳道要等到扫到第一个视频才启动。
        现在 3 路并发，并且按"先视频、后文档/测验"的顺序入队。
        """
        import concurrent.futures as _cf

        def scan_one(ch: Chapter) -> None:
            if self.stop.is_set():
                return
            if deadline and time.time() > deadline:
                with self.lock:
                    rep.failed.append(f"时间上限中断于《{ch.title}》")
                self.stop.set()
                return
            try:
                jobs = self.api.get_jobs(course, ch)
            except CaptchaBlocked as exc:
                self._block(f"任务点扫描触发风控: {exc}")
                return
            except Exception as exc:  # noqa: BLE001
                with self.lock:
                    rep.failed.append(f"{ch.title}: 任务点拉取失败 {exc}")
                log.warning("章节《%s》任务点拉取失败: %s", ch.title[:20], exc)
                return

            # 视频优先入队：让视频泳道尽早开工
            if self.cfg.task.do_video and ((not self.only) or "video" in self.only):
                for job in jobs:
                    if job.kind != "video":
                        continue
                    if self.cfg.task.skip_finished and job.finished:
                        self._record(ch, TaskStat(kind="video", title=job.title, ok=True,
                                                  skipped=True, note="已完成，跳过"))
                        continue
                    self.q_video.put((course, ch, job))

            doc_ok = (not self.only) or bool(self.only & {"document", "audio", "doc"})
            if doc_ok and (self.cfg.task.do_document or self.cfg.task.do_audio):
                for job in jobs:
                    if job.kind == "document" and self.cfg.task.do_document:
                        self.q_doc.put((course, ch, job))
                    elif job.kind == "audio" and self.cfg.task.do_audio:
                        self.q_doc.put((course, ch, job))
                    elif job.kind == "book":
                        self.q_doc.put((course, ch, job))

            if self.cfg.task.do_quiz and ((not self.only) or "quiz" in self.only):
                quiz_jobs = [j for j in jobs if j.kind == "quiz"]
                if quiz_jobs:
                    self.q_quiz.put((course, ch, quiz_jobs))

            if self.cfg.task.do_homework and (not self.only or "homework" in self.only):
                pass   # 作业走独立扫描

            scanned = getattr(self, "_scanned", 0) + 1
            self._scanned = scanned
            if scanned % 10 == 0:
                log.info("扫描进度 %d/%d 章", scanned, len(pending))

        try:
            with _cf.ThreadPoolExecutor(max_workers=3) as pool:
                list(pool.map(scan_one, pending))
        finally:
            # 有几个视频消费者就发几个结束信号（接口模式下 >1）
            for _ in range(max(1, int(getattr(self, "video_workers", 1)))):
                self.q_video.put(None)

    # ------------------------------------------------------------------ 主流程 ----
    def run(self, course: Course, pending: list[Chapter], rep: Any, deadline: float | None = None) -> None:
        dash = None
        if getattr(self.cfg.runtime, "color", True):
            try:
                from . import ui
                from .logger import use_dashboard

                ui.set_course(f"{course.title}  [{course.key}]",
                              user=str(getattr(self.api.s, "user_name", "") or ""))
                use_dashboard()
                dash = ui.Dashboard()
                dash.start()
            except Exception as exc:  # noqa: BLE001
                log.debug("仪表盘启动失败，退回普通输出: %s", exc)
                dash = None

        try:
            from . import ui

            ui.bind_queues(video=self.q_video, doc=self.q_doc, quiz=self.q_quiz, hw=self.q_hw)
            ui.set_chapters(0, len(pending))
        except Exception:  # noqa: BLE001
            pass

        threads = [
            threading.Thread(target=self._scanner, args=(course, pending, rep, deadline),
                             name="lane-scan", daemon=True),
            threading.Thread(target=self._doc_dispatcher, name="lane-doc-dispatch", daemon=True),
            threading.Thread(target=self._document_lane, args=(1,), name="lane-doc-1", daemon=True),
            threading.Thread(target=self._document_lane, args=(2,), name="lane-doc-2", daemon=True),
            threading.Thread(target=self._quiz_lane, name="lane-quiz", daemon=True),
            threading.Thread(target=self._homework_lane, name="lane-hw", daemon=True),
        ]
        # 接口模式（engine=api/auto）没有浏览器，视频可以真正并行：
        # 主线程 + (concurrency-1) 个视频线程，各自从 q_video 取活。
        engine = (self.cfg.video.engine or "").strip().lower()
        if engine in ("api", "http", "auto"):
            self.video_workers = max(1, min(6, int(getattr(self.cfg.video, "concurrency", 1) or 1)))
        else:
            self.video_workers = 1
        self.api_mode_video = engine in ("api", "http", "auto")
        self.video_threads = []
        for slot in range(1, self.video_workers):
            vt = threading.Thread(target=self._video_worker, args=(slot,),
                                  name=f"lane-video-{slot}", daemon=True)
            self.video_threads.append(vt)
            threads.append(vt)
        self.reviewer.start()
        for t in threads:
            t.start()
        log.info("并行泳道已启动：视频×%d / 文档×2+分发 / 章测+复查 / 作业+复查",
                 self.video_workers)

        if self.cfg.task.do_homework and (not self.only or "homework" in self.only):
            self.q_hw.put(course)

        # 主线程 = 视频泳道：只从队列取活，扫描由 lane-scan 负责
        try:
            while not self.stop.is_set():
                item = self.q_video.get()
                if item is None:
                    break
                if CONTROL.is_denied("video"):
                    # 视频被禁用：把排进来的活丢掉，但本线程继续待着——
                    # 不能 break，否则会触发 finally 的整轮收工，其它泳道也跟着停。
                    time.sleep(0.2)
                    continue
                if deadline and time.time() > deadline:
                    log.warning("达到单课时间上限 %d 分钟，停止本课", self.cfg.runtime.max_minutes_per_course)
                    self.stop.set()
                    break
                _, ch, job = item
                try:
                    from . import ui

                    ui.task_start("video", job.title)
                    ui.set_pending("video", self.q_video.qsize() + 1)
                except Exception:  # noqa: BLE001
                    pass
                try:
                    if getattr(self, "api_mode_video", False):
                        # 接口模式：不占浏览器、不抢前台，纯 HTTP 上报
                        st = play_video(self.api, self.cfg, course, ch, job,
                                        player=None, focus_lock=None)
                    else:
                        player = self.pool.tab("video")
                        self.pool.video_busy.set()      # 播放期间独占前台
                        try:
                            player.activate()
                            st = play_video(self.api, self.cfg, course, ch, job, player=player,
                                            focus_lock=self.pool.focus)
                        finally:
                            self.pool.video_busy.clear()
                except CaptchaBlocked as exc:
                    self._block(f"视频任务点触发风控: {exc}")
                    break
                except Exception as exc:  # noqa: BLE001
                    st = TaskStat(kind="video", title=job.title, note=f"异常: {exc}")
                    log.warning("视频《%s》异常: %s", job.title[:24], exc)
                self._record(ch, st)
                try:
                    from . import ui

                    ui.task_done("video", st.ok, st.note)
                except Exception:  # noqa: BLE001
                    pass
                self.api.s.human_sleep()
        except KeyboardInterrupt:
            # Ctrl+C：先停调度，让队列立刻收尾；工作线程是 daemon，最多等 3 秒就放弃
            self.stop.set()
            log.warning("收到 Ctrl+C，正在停止并行泳道…")
            raise
        finally:
            # 先把仪表盘关掉：否则终端还停在备用屏幕上，Ctrl+C 后什么都看不到
            if dash is not None:
                dash.stop()
                try:
                    from .logger import restore_console

                    restore_console()
                except Exception:  # noqa: BLE001
                    pass
            for q in (self.q_video, self.q_doc, self.q_quiz, self.q_hw):
                q.put(None)
            for t in threads:
                t.join(timeout=3)      # 工作线程是 daemon，最多等 3 秒
            # 接口模式的视频线程可能还在跑一个上百秒的任务：给它收尾的时间，
            # 否则最后几路会被直接掐掉，服务端只留下半截进度。
            if self.api_mode_video:
                for t in getattr(self, "video_threads", []):
                    if t.is_alive():
                        t.join(timeout=300)
            self.reviewer.stop()
            self.pool.close()
            log.info("并行泳道已收工（复查 %d 题 / %d 轮，改判 %d 题，争议 %d 题）",
                     self.reviewer.checked, self.reviewer.rounds,
                     self.reviewer.changed, self.reviewer.disputed)

        # ---- 汇总到课程报告 ----
        for key, stats in list(self.stats.items()):
            ch = self.chapters[key]
            cr = ChapterResult(chapter=ch)
            cr.stats = stats
            rep.merge(cr)
            if cr.done > 0:
                rep.chapters_done += 1
        rep.homework_total += self.hw_total
        rep.homework_submitted += self.hw_submitted
        rep.homework_saved += self.hw_saved

        if self.block_msg:
            raise CaptchaBlocked(self.block_msg)

        # ---- 统一复查：服务端剩余任务点 ----
        for ch in pending:
            try:
                page = self.api.s.get(self.api.study_url(course, ch),
                                      referer=self.api.study_url(course, ch))
                for c in (self.api._parse_chapters(page.text or "") if page.text else []):
                    if str(c.knowledge_id) == str(ch.knowledge_id):
                        ch.job_count = c.job_count
                        ch.finished = c.finished
                        if c.job_count > 0:
                            log.warning("章节《%s》仍有 %d 个任务点未完成", ch.title[:22], c.job_count)
                        break
            except Exception as exc:  # noqa: BLE001
                log.debug("复查章节失败: %s", exc)

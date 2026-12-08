"""任务点执行：视频 / 文档 / 音频 / 章节测验。

设计要点：
- 视频按「片段上报」推进，sleep 时间 = 片段 / speed，模拟真实观看节奏；
- 每步都有 dry_run 分支，演练模式只打印不提交；
- 任何单点失败都不影响本章其它任务点。
"""
from __future__ import annotations

import json
import random
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any

from .ai import AIAnswerer
from .api import CaptchaBlocked, ChaoxingAPI, Chapter, Course, Job
from .browser import VideoPlayer
from .config import Config
from .engine import Task, dispatch, handler_for, register
from .logger import get

log = get("task")

from . import faceapi   # noqa: E402


def _jpg_from_y4m(y4m: str) -> str:
    """没有原图时，从 y4m 第一帧还原一张 jpg（接口提交人脸用）。"""
    try:
        from pathlib import Path as _P

        from PIL import Image

        p = _P(y4m)
        if not p.exists():
            return ""
        with p.open("rb") as f:
            header = f.readline().decode("ascii", "ignore")
            if not header.startswith("YUV4MPEG2"):
                return ""
            w = h = 0
            for tok in header.split():
                if tok.startswith("W"):
                    w = int(tok[1:])
                elif tok.startswith("H"):
                    h = int(tok[1:])
            if not (w and h):
                return ""
            if not f.readline().startswith(b"FRAME"):
                return ""
            y_plane = f.read(w * h)
            if len(y_plane) < w * h:
                return ""
        Image.frombytes("L", (w, h), y_plane).convert("RGB").save(
            p.with_suffix(".jpg"), format="JPEG", quality=92)
        return str(p.with_suffix(".jpg"))
    except Exception:  # noqa: BLE001
        return ""

_API_BLOCKED: set[str] = set()   # 接口上报被拒的课程，后续直接浏览器真播

VIDEO_CHUNK = 15          # requests 引擎每次上报推进的秒数
MAX_VIDEO_STEPS = 20000

# 多路并发时，每条线路一个浏览器实例；线程用 thread-local 记住自己占哪一路
_PLAYERS: dict[int, VideoPlayer] = {}
_PLAYERS_LOCK = threading.Lock()
_slot_local = threading.local()


def set_slot(idx: int) -> None:
    _slot_local.idx = idx


def current_slot() -> int:
    return getattr(_slot_local, "idx", 0)


def get_player(cfg: Config, api: ChaoxingAPI) -> VideoPlayer:
    """按当前线程的 slot 拿浏览器实例；整轮任务里同一个 slot 只启动一次。"""
    slot = current_slot()
    with _PLAYERS_LOCK:
        if slot not in _PLAYERS:
            cookies = {c.name: c.value for c in api.s.s.cookies}
            port = cfg.video.port + slot
            profile = cfg.video.profile_dir if slot == 0 else cfg.video.profile_dir.parent / f"{cfg.video.profile_dir.name}-{slot}"
            player = VideoPlayer(cfg, cookies, port=port, profile_dir=profile, label=f"L{slot + 1}")
            player.start()
            _PLAYERS[slot] = player
        return _PLAYERS[slot]


def close_player() -> None:
    with _PLAYERS_LOCK:
        for p in _PLAYERS.values():
            try:
                p.close()
            except Exception:  # noqa: BLE001
                pass
        _PLAYERS.clear()


@dataclass
class TaskStat:
    kind: str
    title: str
    ok: bool = False
    skipped: bool = False
    note: str = ""
    # 结构化结果：报告统计只认这几个字段，不再靠 note 里有没有「提交成功」四个字
    submitted: bool = False
    saved: bool = False
    blocked: bool = False
    score: str = ""


@dataclass
class ChapterResult:
    chapter: Chapter
    stats: list[TaskStat] = field(default_factory=list)
    ok: bool = True
    note: str = ""

    @property
    def done(self) -> int:
        return sum(1 for s in self.stats if s.ok)

    @property
    def total(self) -> int:
        return len(self.stats)


# ====================================================================== 视频 ====

# 两种模式都没过、需要用户自己动手的视频。任务结束时由 bridge 一次性推给前端弹窗。
MANUAL_QUEUE: list[dict[str, str]] = []


def _record_manual(course: Any, chapter: Any, job: Any, reason: str = "") -> None:
    try:
        MANUAL_QUEUE.append({
            "course": str(getattr(course, "title", "") or ""),
            "chapter": str(getattr(chapter, "title", "") or ""),
            "title": str(getattr(job, "title", "") or ""),
            "reason": reason,
        })
    except Exception:  # noqa: BLE001
        pass

def _solve_captcha(api: ChaoxingAPI, referer: str, player: Any = None) -> bool:
    """过学习通 9010 验证码（ddddocr 自动识别 + 人工兜底）。返回是否已通过。"""
    try:
        from .captcha import solve as _solve

        if _solve(api.s, referer, player=player):
            log.info("验证码已通过")
            return True
        log.warning("验证码未通过")
    except Exception as exc:  # noqa: BLE001
        log.debug("验证码处理异常: %s", exc)
    return False


@register("video")
def play_video(api: ChaoxingAPI, cfg: Config, course: Course, chapter: Chapter, job: Job,
               player: VideoPlayer | None = None, focus_lock: Any = None) -> TaskStat:
    st = TaskStat(kind="video", title=job.title)

    # 1) 时长与 dtoken（ananas/status，k 必须是学校 id）
    total = job.duration or 0
    if total <= 0 and job.object_id:
        info = api.get_video_status(job.object_id, course.school_id)
        if info.get("dtoken"):
            job.dtoken = str(info["dtoken"])
        try:
            total = int(float(info.get("duration") or 0))
        except (TypeError, ValueError):
            total = 0
    if total <= 0:
        total = 600

    if cfg.runtime.dry_run:
        st.ok = True
        st.note = f"[演练] 视频 {total}s，浏览器引擎以 {cfg.video.playback_rate}x 播放约 {total / max(1.0, cfg.video.playback_rate) / 60:.1f} 分钟"
        log.info(st.note)
        return st

    # 2) 接口模式（可选）：不播视频，直接按时间轴上报
    #    降级顺序：接口 1 轮 → 接口第 2 轮 → 浏览器 1.0x → 记入"请手动播放"清单
    engine = (cfg.video.engine or "").strip().lower()
    if course.key in _API_BLOCKED and engine == "auto":
        log.info("该课程接口上报被平台拒绝，直接浏览器真播: %s", job.title[:26])
        engine = "browser"
    if engine in ("api", "http", "auto"):
        from .videoapi import play_video_api

        api_stat = None
        rounds = 2 if engine == "auto" else 1
        for attempt in range(1, rounds + 1):
            try:
                api_stat = play_video_api(api, cfg, course, chapter, job)
            except CaptchaBlocked:
                raise
            except Exception as exc:  # noqa: BLE001
                msg = str(exc)
                api_stat = TaskStat(kind="video", title=job.title, note=f"接口模式异常: {exc}")
                # 403/风控拒绝接口上报：这类任务点只能真播，别浪费第二轮
                if "403" in msg or "E1003" in msg:
                    _API_BLOCKED.add(course.key)     # 本课程后续都别再试接口
                    log.warning("接口上报被拒（403），改用浏览器真播：%s", job.title[:26])
                    break
                log.warning("接口模式异常（第 %d 轮）: %s", attempt, exc)
            if api_stat is not None and api_stat.ok:
                return api_stat
            if attempt < rounds:
                log.info("接口模式第 %d 轮未通过（%s），再试一轮",
                         attempt, api_stat.note if api_stat else "未知原因")
        if engine != "auto":
            log.warning("接口模式未通过：%s", (api_stat.note if api_stat else ""))
            return api_stat or st
        log.info("接口两轮都没通过，改用浏览器 1.0x 播放：%s", job.title[:26])

    # 3) 浏览器真实播放（推荐）：16x 不行就逐级降速，直到服务端确认
    if cfg.video.engine == "browser" or engine == "auto":
        try:
            player = player or get_player(cfg, api)
            if player is not None and getattr(player, "face_hook", None) is None:
                def _face_hook(_api=api, _course=course, _chapter=chapter, _job=job):
                    import os as _os
                    from pathlib import Path as _P
                    jpg = _os.environ.get("SUPERSTAR_FACE_JPG", "") or (getattr(cfg.face, "jpg", "") or "")
                    if not jpg or not _P(jpg).exists():
                        # 没有原图：从 y4m 还原一张
                        y4m = _os.environ.get("SUPERSTAR_FACE_Y4M", "") or ""
                        jpg = _jpg_from_y4m(y4m) if y4m else ""
                    if not jpg or not _P(jpg).exists():
                        return False
                    return faceapi.submit(_api, jpg, {
                        "courseId": _course.course_id,
                        "clazzId": _course.clazz_id,
                        "cpi": getattr(_course, "cpi", ""),
                        "chapterId": _chapter.knowledge_id,
                        "objectId": _job.object_id,
                    })
                player.face_hook = _face_hook
            url = api.study_url(course, chapter)
            # 预检：study 页可能被风控 302 到 antispiderShowVerify.ac。
            # 不先查这个，浏览器会在验证页上干等 45 秒然后报「没找到 video」。
            try:
                pre = api.s.get(url, referer="https://mooc1.chaoxing.com/mycourse/studentcourse",
                                allow_redirects=False)
                loc = pre.headers.get("Location") or ""
                if pre.status_code in (301, 302) and "antispider" in loc:
                    log.warning("study 页被风控拦截（antispider），先解验证码: %s", job.title[:24])
                    if not _solve_captcha(api, url, player):
                        raise CaptchaBlocked(
                            "验证码未通过（验证码图接口可能已不给图），账号疑似被风控"
                        )
                    time.sleep(1.5)
                    log.info("验证码已过，重新加载 study 页")
            except Exception as exc:  # noqa: BLE001
                log.debug("study 页预检失败（忽略）: %s", exc)

            base_rate = max(1.0, float(cfg.video.playback_rate))
            if engine == "auto":
                # 从接口模式回落过来的，一律 1.0x 真播：倍速反而更容易被服务端判异常
                base_rate = 1.0
            if cfg.video.concurrency > 1:
                # 并发时带宽和 GPU 解码都要对半分，单路倍速必须相应下调，
                # 否则两路互相拖到 1.25x，总吞吐反而远低于单路。
                cap = 2.0 if cfg.video.concurrency == 2 else 1.5
                if base_rate > cap:
                    log.info(
                        "并发 %d 路，单路倍速从 %sx 调整为 %sx（避免互抢带宽）",
                        cfg.video.concurrency, base_rate, cap,
                    )
                    base_rate = cap
            ladder: list[float] = []
            r = base_rate
            while r >= 1.5:
                ladder.append(round(r, 1))
                r = r / 2
            if not ladder:
                ladder = [1.0]
            ladder.append(1.0)

            def _play_once(rate: float, start_over: bool = False):
                return player.play(
                    url,
                    total,
                    job.title,
                    tab=f"L{current_slot() + 1}" if cfg.video.concurrency > 1 else None,
                    show_progress=cfg.video.show_progress and cfg.video.concurrency <= 1,
                    rate_override=rate,
                    # 同一页面可能挂多个视频，按 objectId 精确定位目标
                    object_id=str(job.object_id or ""),
                    # 降速重试必须从 0 真播：播放器会用服务端记住的位置续播，
                    # 不拉回 0 的话「1.0x 重播」几十秒就报完成，服务端什么都没收到。
                    start_over=start_over,
                    focus_lock=focus_lock,
                )

            last_res = None
            blocked_retried = False
            stop_reason = ""
            for idx, rate in enumerate(ladder):
                if idx:
                    # 并发时两路会同时收到服务端限流，加随机错峰
                    backoff = random.uniform(2.0, 5.0) + idx * 2
                    log.warning("服务端没认，%.0f 秒后降到 %sx 重播: %s", backoff, rate, job.title[:28])
                    time.sleep(backoff)
                passed_before, played_before = api.video_state(course, chapter, job)
                res = _play_once(rate, start_over=idx > 0)
                # 播放页本身也可能落在风控验证页上（requests 预检看不出来），
                # 先把验证码过了再重播一次，别直接记成「没找到 video」。
                if not res.ok and not blocked_retried and any(
                    k in (res.note or "") for k in ("风控", "验证码")
                ):
                    blocked_retried = True
                    log.warning("播放页命中风控，先解验证码再重播: %s", job.title[:24])
                    if not _solve_captcha(api, url, player):
                        raise CaptchaBlocked(
                            "播放页命中风控且验证码未通过，账号疑似被风控"
                        )
                    time.sleep(2)
                    res = _play_once(rate, start_over=True)
                    # 解完验证码还是被拦 → 账号已被风控，整轮停下，别在阶梯里空转
                    try:
                        if not res.ok and player is not None and player.page_blocked():
                            raise CaptchaBlocked(
                                "验证码已处理但播放页仍在风控页，账号被限制，本轮停止"
                            )
                    except CaptchaBlocked:
                        raise
                    except Exception:  # noqa: BLE001
                        pass
                last_res = res
                passed_now, played_now = api.video_state(course, chapter, job)
                if not passed_now:
                    # 服务端判定是异步的，刚播完立刻查经常还没落库
                    for wait in (4, 8, 15):
                        log.info("服务端还没确认，等 %d 秒复查: %s", wait, job.title[:24])
                        time.sleep(wait)
                        passed_now, played_now = api.video_state(course, chapter, job)
                        if passed_now:
                            break
                if passed_now:
                    res.note = (res.note or "") + "；服务端已确认"
                    st.ok = True
                    st.note = res.note
                    return st

                # 服务端已经记满 100% 却还不认。
                # 实测（1.8）这种情况用「1x 从 0 真播一遍」是能过的，
                # 所以先让阶梯继续降到 1x 再试一次；已经用 1x 真播过还不认才停手。
                dur_ms = int(round((total or 0) * 1000))
                if dur_ms and played_now >= dur_ms - 2000:
                    if rate > 1.0:
                        log.info(
                            "服务端已记满 %d/%ds 但未通过，降到 1x 从 0 真播一次: %s",
                            played_now // 1000, total, job.title[:24],
                        )
                        continue
                    # 满进度/零进度都可能只是风控把播放页顶掉了：先确认页面上是什么
                    try:
                        if player is not None and player.page_blocked():
                            raise CaptchaBlocked("播放页被风控拦住，播放会话作废")
                    except NameError:
                        pass

                    stop_reason = (
                        f"服务端已记录 {played_now / 1000:.0f}/{total:.0f}s（满进度）、"
                        "且已用 1x 真播仍未通过，疑似人脸核验/异常标记，已停止"
                    )
                    log.warning("视频任务点 %s：%s", job.title[:30], stop_reason)
                    break
                # 播了一遍服务端一点新进度都没记 → 多半是风控把播放页顶掉了。
                # 先确认页面状态：被拦就抛 CaptchaBlocked（整轮停），别在这儿假装"判无效"。
                if played_now <= played_before:
                    try:
                        if player is not None and player.page_blocked():
                            raise CaptchaBlocked(
                                "视频播放期间被风控拦截（页面已跳验证页），本次播放作废"
                            )
                    except CaptchaBlocked:
                        raise
                    except Exception:  # noqa: BLE001
                        pass
                    if res.note and "元素消失" in res.note:
                        log.warning(
                            "视频 %s 播放期间 DOM 里的 <video> 消失，通常是播放页被跳转或播放器重建；"
                            "建议降低并发/减少同账号窗口数后重试", job.title[:26],
                        )
                    stop_reason = (
                        f"服务端没有记录到新进度（仍为 {played_now / 1000:.0f}s），"
                        "播放会话可能被判无效，已停止重播"
                    )
                    log.warning("视频任务点 %s：%s", job.title[:30], stop_reason)
                    break

                if not res.ok and idx == 0:
                    log.warning("首次播放未成功（%s），换低倍速重试", res.note)
                time.sleep(1.5)

            st.ok = False
            st.note = (last_res.note if last_res else "") + "；" + (stop_reason or "所有倍速都未获服务端确认")
            log.warning("视频任务点 %s 未通过：%s", job.title[:30], st.note)
            if engine == "auto":
                # api 两轮 + browser 1.0x 都没过，交给用户自己播
                _record_manual(course, chapter, job, st.note)
                log.warning("《%s》双模式均未通过，已记入「请手动播放」清单", job.title[:26])
            return st
        except Exception as exc:  # noqa: BLE001
            log.warning("浏览器播放失败，回退 requests 上报: %s", exc)
            st.note = f"浏览器引擎异常: {exc}"

    # 3) requests 直连上报（新版接口通常 403，仅作兜底）
    speed = max(0.5, min(64.0, cfg.task.speed))
    sleep_s = max(0.4, VIDEO_CHUNK / speed)
    played = 0
    steps = 0
    while played < total and steps < MAX_VIDEO_STEPS:
        steps += 1
        played = min(total, played + VIDEO_CHUNK)
        try:
            js = api.report_video(course, chapter, job, playing_time=played, duration=total, is_drag=0)
        except Exception as exc:  # noqa: BLE001
            st.note = f"上报异常: {exc}"
            time.sleep(1.0)
            continue
        if js.get("isPassed") in (True, "true", 1):
            st.ok = True
            st.note = f"已通过 ({played}/{total}s)"
            break
        if steps % 4 == 0:
            log.info("  视频《%s》进度 %d/%d s", job.title[:24], played, total)
        time.sleep(sleep_s)

    if not st.ok:
        st.ok = played >= total
        st.note = f"进度 {played}/{total}s" + ("" if st.ok else "（未确认通过）")
    if not st.ok and engine in ("api", "http", "auto"):
        _record_manual(course, chapter, job, st.note)
    log.info("视频任务点 %s: %s", job.title[:30], st.note)
    return st


# ====================================================================== 文档 ====
@register("book")
def read_book(api: ChaoxingAPI, cfg: Config, course: Course, chapter: Chapter, job: Job) -> TaskStat:
    """图书任务点。

    innerbook 阅读器是图片/canvas 渲染的，DOM 里没有可点击的翻页控件（只有一个 fullscreen）。
    但从阅读器 JS 里能看清它的完成条件：

        window.onchangepage = function(p) {
            if (jobid && p && end && p == end) {          // 翻到最后一页
                Ext.Ajax.request({url: "/mooc-ans/job/book?jobid=..&knowledgeid=.."})  // -> greenligth()
            }
        }

    也就是「翻到 end 页时报一次 /mooc-ans/job/book」。这里直接按同样的语义上报，
    参数全部取自 mArg 的附件（jobid / jtoken / end），完成后由章节剩余任务点复查确认。
    """
    st = TaskStat(kind="book", title=job.title)
    if cfg.runtime.dry_run:
        st.skipped = True
        st.note = "[演练] 跳过图书任务点"
        return st

    jobid = str(job.job_id or "")
    jtoken = str(job.extra.get("jtoken") or "")
    end = str(job.extra.get("end") or "")
    if not (jobid and jtoken):
        st.note = "图书任务点缺少 jobid/jtoken，无法上报"
        log.warning("图书任务点《%s》: %s", job.title[:26], st.note)
        return st

    url = (
        f"https://mooc1.chaoxing.com/mooc-ans/job/book?jobid={jobid}"
        f"&knowledgeid={chapter.knowledge_id}&courseid={course.course_id}"
        f"&clazzid={course.clazz_id}&jtoken={jtoken}"
        f"&checkMicroTopic=true&microTopicId="
    )
    try:
        r = api.s.get(url, referer=api.study_url(course, chapter))
        body = (r.text or "").strip()
        ok = False
        try:
            ok = bool(json.loads(body).get("status"))
        except Exception:  # noqa: BLE001
            ok = '"status":true' in body.replace(" ", "")
    except Exception as exc:  # noqa: BLE001
        st.note = f"图书上报异常: {exc}"
        log.warning("图书任务点《%s》异常: %s", job.title[:26], exc)
        return st

    st.ok = ok
    st.note = (f"图书任务点已上报完成（共 {end or '?'} 页）" if ok
               else f"图书上报未通过: {body[:60]}")
    (log.info if ok else log.warning)("图书任务点《%s》: %s", job.title[:26], st.note)
    return st


@register("document")
def read_document(api: ChaoxingAPI, cfg: Config, course: Course, chapter: Chapter, job: Job,
                  player: VideoPlayer | None = None, focus_lock: Any = None) -> TaskStat:
    st = TaskStat(kind="document", title=job.title)
    wait = max(1, cfg.task.doc_read_seconds)

    if cfg.runtime.dry_run:
        st.ok = True
        st.note = f"[演练] 文档停留 {wait}s 后由网页自行上报"
        log.info(st.note)
        return st

    if cfg.video.engine == "browser":
        try:
            player = player or get_player(cfg, api)
            res = player.read_document(api.study_url(course, chapter), wait, job.title,
                                       card_name=job.title, object_id=str(job.object_id or ""),
                                       focus_lock=focus_lock)
            st.ok = res.ok
            st.note = res.note
            return st
        except Exception as exc:  # noqa: BLE001
            log.warning("浏览器阅读失败，回退 requests 上报: %s", exc)

    time.sleep(wait)
    ok = api.finish_document(course, chapter, job)
    st.ok = ok
    st.note = "已上报完成" if ok else "上报未确认（接口需要浏览器上下文）"
    log.info("文档任务点 %s: %s", job.title[:30], st.note)
    return st


# ====================================================================== 音频 ====
@register("audio")
def play_audio(api: ChaoxingAPI, cfg: Config, course: Course, chapter: Chapter, job: Job) -> TaskStat:
    st = TaskStat(kind="audio", title=job.title)
    wait = max(1, cfg.task.doc_read_seconds)
    if cfg.runtime.dry_run:
        st.ok = True
        st.note = f"[演练] 音频上报 {wait}s"
        log.info(st.note)
        return st

    # 接口模式：音频和视频走同一个多媒体上报接口，只是 dtype=Audio + 音频页 Referer
    engine = (cfg.video.engine or "").strip().lower()
    if engine in ("api", "http", "auto") and job.object_id:
        from .videoapi import play_video_api

        api_stat = None
        try:
            api_stat = play_video_api(api, cfg, course, chapter, job, audio=True)
        except CaptchaBlocked:
            raise
        except Exception as exc:  # noqa: BLE001
            log.warning("音频接口模式异常: %s", exc)
            api_stat = TaskStat(kind="audio", title=job.title, note=f"接口模式异常: {exc}")
        if api_stat is not None and api_stat.ok:
            return api_stat
        if engine != "auto":
            log.warning("音频接口模式未通过：%s", (api_stat.note if api_stat else ""))
            return api_stat or st
        log.info("音频接口模式未通过（%s），回落到原有上报", (api_stat.note if api_stat else ""))

    time.sleep(wait)
    ok = api.finish_audio(course, chapter, job, seconds=wait)
    st.ok = ok
    st.note = "已上报" if ok else "上报未确认"
    log.info("音频任务点 %s: %s", job.title[:30], st.note)
    return st


# ====================================================================== 分发 ====
def handle_job(
    api: ChaoxingAPI,
    ai: AIAnswerer,
    cfg: Config,
    course: Course,
    chapter: Chapter,
    job: Job,
) -> TaskStat:
    # isPassed 只对视频可信；课件/测验的完成度由章节任务点剩余数决定，
    # 所以这里只对视频做「已完成跳过」，其余交给章节级判断。
    if cfg.task.skip_finished and job.kind == "video" and job.finished:
        st = TaskStat(kind=job.kind, title=job.title, ok=True, skipped=True, note="已完成，跳过")
        log.info("跳过已完成任务点《%s》", job.title[:30])
        return st

    if job.kind == "video":
        if not cfg.task.do_video:
            return TaskStat(kind="video", title=job.title, skipped=True, note="do_video=false")
        return play_video(api, cfg, course, chapter, job)

    if job.kind == "document":
        if not cfg.task.do_document:
            return TaskStat(kind="document", title=job.title, skipped=True, note="do_document=false")
        return read_document(api, cfg, course, chapter, job)

    if job.kind == "audio":
        if not cfg.task.do_audio:
            return TaskStat(kind="audio", title=job.title, skipped=True, note="do_audio=false")
        return play_audio(api, cfg, course, chapter, job)

    fn = handler_for(job.kind)
    if fn is not None:
        try:
            return dispatch(Task(kind=job.kind, course=course, chapter=chapter, job=job),
                            api, cfg, course, chapter, job)
        except Exception as exc:  # noqa: BLE001
            if getattr(exc, "fatal", False):
                raise
            log.warning("任务点 %s 执行异常: %s", job.kind, exc)
            return TaskStat(kind=job.kind, title=job.title, note=f"异常: {exc}")

    if job.kind == "book":
        return read_book(api, cfg, course, chapter, job)

    if job.kind == "quiz":
        if not cfg.task.do_quiz:
            return TaskStat(kind="quiz", title=job.title, skipped=True, note="do_quiz=false")
        # 考试单独一道闸：默认关（有监考/限时），别拿测验的胆子做考试
        if job.extra.get("is_exam") and not cfg.task.do_exam:
            return TaskStat(kind="quiz", title=job.title, skipped=True,
                            note="疑似考试/限时测验，do_exam=false 跳过")
        from .quiz import run_quiz, run_quiz_browser

        job_id = job.job_id or str(job.extra.get("card", {}).get("workid", ""))
        if not job_id:
            return TaskStat(kind="quiz", title=job.title, skipped=True, note="无 workid")

        # 走哪条通道由 [quiz] engine 决定，与视频倍速引擎解耦
        if cfg.quiz.engine == "browser":
            try:
                player = get_player(cfg, api)
                res = run_quiz_browser(player, api, ai, cfg, course, chapter, job_id, title=job.title)
                return TaskStat(
                    kind="quiz",
                    title=job.title,
                    ok=res.accepted > 0 and res.submitted,
                    skipped=res.accepted == 0 or res.already,
                    note=res.message,
                    submitted=res.submitted,
                    saved=res.saved,
                    blocked=res.blocked,
                    score=res.score,
                )
            except Exception as exc:  # noqa: BLE001
                log.warning("浏览器答题失败，回退接口方式: %s", exc)

        res = run_quiz(api, ai, cfg, course, chapter, job_id, title=job.title)
        return TaskStat(
            kind="quiz",
            title=job.title,
            ok=res.submitted or (cfg.runtime.dry_run and res.accepted > 0),
            skipped=not res.submitted and res.accepted == 0,
            note=res.message,
            submitted=res.submitted,
            saved=res.saved,
            blocked=res.blocked,
            score=res.score,
        )

    return TaskStat(kind=job.kind or "unknown", title=job.title, skipped=True, note="未识别的任务点类型")


# ====================================================================== 章节 ====
def run_chapter(api: ChaoxingAPI, ai: AIAnswerer, cfg: Config, course: Course, chapter: Chapter) -> ChapterResult:
    res = ChapterResult(chapter=chapter)
    log.info("")
    log.info("▶ 章节 %d: %s", chapter.index + 1, chapter.title)

    try:
        jobs = api.get_jobs(course, chapter)
    except CaptchaBlocked as exc:
        res.ok = False
        res.note = str(exc)
        log.error("⛔ %s", exc)
        log.error("   程序已停止本课：继续跑只会把未完成章节误记成「没有任务点」。")
        raise
    except Exception as exc:  # noqa: BLE001
        res.ok = False
        res.note = f"任务点拉取失败: {exc}"
        log.warning(res.note)
        return res

    if not jobs:
        res.note = "本章没有任务点"
        log.info(res.note)
        return res

    for job in jobs:
        try:
            st = handle_job(api, ai, cfg, course, chapter, job)
        except CaptchaBlocked:
            raise            # 风控要往上抛，让整轮停下来，而不是当成单点失败继续撞
        except Exception as exc:  # noqa: BLE001
            st = TaskStat(kind=job.kind, title=job.title, note=f"异常: {exc}")
            log.warning("任务点《%s》异常: %s", job.title[:30], exc)
        res.stats.append(st)
        api.s.human_sleep()

    def _read_remaining() -> int | None:
        """读服务端「本章还剩几个任务点」。None = 查不到。"""
        try:
            page = api.s.get(api.study_url(course, chapter), referer=api.study_url(course, chapter))
            chapters = api._parse_chapters(page.text or "") if page.text else []
            for c in chapters:
                if str(c.knowledge_id) == str(chapter.knowledge_id):
                    chapter.job_count = c.job_count
                    chapter.finished = c.finished
                    return c.job_count
        except Exception as exc:  # noqa: BLE001
            log.debug("复查章节任务点失败: %s", exc)
        return None

    # 章节是否真的完成，以服务端「剩余任务点数量」为准（isPassed 只看视频）
    remaining = _read_remaining()

    # 章节测验常常挂在「第二页卡片」里，mArg 只给当前页的附件，看不到它。
    # 只有确实还剩任务点时才翻页找测验——否则 146 章每章白等 30 秒。
    if (remaining is None or remaining > 0) and cfg.task.do_quiz and cfg.quiz.engine == "browser":
        quiz_url = ""
        try:
            player = get_player(cfg, api)
            quiz_url = player.find_quiz_url(api.study_url(course, chapter))
        except Exception as exc:  # noqa: BLE001
            # 这里别用 debug：方法缺失/接口变化会让「章节测验」被静默跳过，
            # 用户只看到任务点永远差一个。至少要能在日志里看见。
            log.warning("探测章节测验失败（本章可能漏掉章节测验）: %s", exc)
        if quiz_url:
            m = re.search(r"workId=(\d+)", quiz_url)
            wid = m.group(1) if m else ""
            done_titles = [s.title for s in res.stats if s.kind == "quiz"]
            if wid and not any(wid in t for t in done_titles):
                from .quiz import run_quiz_browser

                log.info("发现章节测验 workId=%s，开始作答", wid)
                try:
                    qres = run_quiz_browser(player, api, ai, cfg, course, chapter, wid,
                                            title=f"章节测验 {wid}", quiz_url=quiz_url)
                    st = TaskStat(
                        kind="quiz", title=f"章节测验 {wid}",
                        ok=qres.accepted > 0 and qres.submitted,
                        skipped=qres.accepted == 0 or qres.already,
                        note=qres.message, submitted=qres.submitted,
                        saved=qres.saved, blocked=qres.blocked, score=qres.score,
                    )
                except Exception as exc:  # noqa: BLE001
                    log.warning("章节测验执行失败: %s", exc)
                    st = TaskStat(kind="quiz", title=f"章节测验 {wid}", note=f"异常: {exc}")
                res.stats.append(st)
                api.s.human_sleep()
                remaining = _read_remaining()

    if remaining is not None:
        res.note = f"服务端剩余任务点 {remaining}"
        if remaining > 0:
            log.warning("章节《%s》仍有 %d 个任务点未完成", chapter.title[:24], remaining)
        else:
            log.info("章节《%s》任务点已清零 ✅", chapter.title[:24])

    log.info(
        "章节完成: %d/%d 任务点%s",
        res.done,
        res.total,
        f"（服务端剩余 {remaining}）" if remaining is not None else "",
    )
    return res

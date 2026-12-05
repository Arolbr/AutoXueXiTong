"""接口模式：不播视频，直接把进度"报"上去。

为什么要有它：浏览器真播必须占用前台标签，Chrome 对后台标签会节流，
所以一个浏览器同一时刻只能播一个视频（见 parallel.py 顶部那段踩坑记录）。
改成 HTTP 上报后就没有窗口/焦点/解码这些限制，一个进程可以同时跑好几路。

参数与签名来自对 mooc-ans/multimedia/log 的实测：
    * URL 路径用 cpi（课程 person id），但 enc 和 userid 参数要用 cookie 里的 _uid；
    * otherInfo 必须是任务点原始的 otherInfo，且要**去掉** &courseId= 后缀，否则 403；
    * enc = md5("[clazzId][uid][jobid][objectId][playingTime*1000][盐][duration*1000][0_duration]")；
    * 先发一次 isdrag=4（拖动/瞬移），服务端认了就直接完成；
    * 不认就按时间轴循环上报，每次间隔 2 秒以上（上报太密极易触发验证码）。
"""
from __future__ import annotations

import hashlib
import random
import threading
import time
from typing import Any

from . import endpoints as ep
from .errors import CaptchaBlocked
from .logger import get

log = get("videoapi")

SALT = "d_yHJ!$pdA~5"
VIDEO_REFERER = "https://mooc1.chaoxing.com/ananas/modules/video/index.html?v=2025-0725-1842"
AUDIO_REFERER = "https://mooc1.chaoxing.com/ananas/modules/audio/index_new.html?v=2025-0725-1842"


class _Limiter:
    """进程级上报限速：所有线程共用一个节拍，避免并发时把请求打成一团。"""

    def __init__(self, gap: float = 2.0):
        self.gap = gap
        self._lock = threading.Lock()
        self._last = 0.0

    def wait(self, jitter: float = 1.0) -> None:
        with self._lock:
            now = time.time()
            delta = self._last + self.gap + random.uniform(0, jitter) - now
            if delta > 0:
                time.sleep(delta)
            self._last = time.time()


LIMITER = _Limiter(2.0)


def enc_of(clazz_id: str, uid: str, jobid: str, object_id: str,
           playing_time: int, duration: int) -> str:
    raw = (f"[{clazz_id}][{uid}][{jobid}][{object_id}]"
           f"[{int(playing_time) * 1000}][{SALT}][{int(duration) * 1000}][0_{int(duration)}]")
    return hashlib.md5(raw.encode()).hexdigest()


def _clean_other(raw: dict[str, Any], job: Any) -> str:
    """otherInfo 取任务点原始值，并去掉 &courseId= 尾巴（带着会被 403）。"""
    other = str(raw.get("otherInfo") or (job.extra or {}).get("other_info") or "")
    return other.split("&")[0].strip()


def _status(api: Any, course: Any, job: Any) -> dict[str, Any]:
    info = api.get_video_status(job.object_id, course.school_id)
    if not isinstance(info, dict) or info.get("status") != "success":
        raise RuntimeError(f"取视频信息失败: {(info or {}).get('status')}")
    return info


def _report(api: Any, course: Any, job: Any, dtoken: str, uid: str,
            playing_time: int, duration: int, isdrag: int,
            other_info: str, raw: dict[str, Any], audio: bool = False) -> tuple[bool, int]:
    """发一次上报，返回 (isPassed, http_status)。403 交给调用方做恢复。"""
    cpi = course.cpi or course.person_id or uid
    url = ep.MULTIMEDIA_LOG.format(userid=cpi, dtoken=dtoken)
    params: dict[str, Any] = {
        "clazzId": course.clazz_id,
        "playingTime": int(playing_time),
        "duration": int(duration),
        "clipTime": f"0_{int(duration)}",
        "objectId": job.object_id,
        "otherInfo": other_info,
        "courseId": course.course_id,
        "jobid": job.job_id,
        "userid": uid,
        "isdrag": isdrag,
        "view": "pc",
        "enc": enc_of(course.clazz_id, uid, job.job_id, job.object_id, playing_time, duration),
        "rt": "0.9",
        "dtype": "Audio" if audio else "Video",
        "_t": int(time.time() * 1000),
    }
    if raw.get("videoFaceCaptureEnc"):
        params["videoFaceCaptureEnc"] = raw["videoFaceCaptureEnc"]
    if raw.get("attDuration"):
        params["attDuration"] = raw["attDuration"]
    if raw.get("attDurationEnc"):
        params["attDurationEnc"] = raw["attDurationEnc"]

    LIMITER.wait()
    resp = api.s.get(url, params=params,
                     headers={"Referer": AUDIO_REFERER if audio else VIDEO_REFERER})
    if resp.status_code == 200:
        try:
            return bool(resp.json().get("isPassed")), 200
        except ValueError:
            return False, 200
    return False, resp.status_code


def _ui_progress(ratio: float, text: str) -> None:
    """把进度喂给 UI（网页里的泳道进度条就是靠它动的）。"""
    try:
        from . import ui

        ui.progress("video", ratio, text)
    except Exception:  # noqa: BLE001
        pass


def play_video_api(api: Any, cfg: Any, course: Any, chapter: Any, job: Any,
                   audio: bool = False):
    """接口模式刷一个视频/音频任务点。"""
    from .tasks import TaskStat  # 延迟导入，避免和 tasks 循环依赖
    st = TaskStat(kind="audio" if audio else "video", title=job.title)
    raw = dict((job.extra or {}).get("raw") or {})
    other = _clean_other(raw, job)

    try:
        info = _status(api, course, job)
    except Exception as exc:  # noqa: BLE001
        st.note = f"取视频信息失败: {exc}"
        log.warning("%s", st.note)
        return st

    dtoken = str(info.get("dtoken") or job.dtoken or "")
    duration = int(info.get("duration") or job.duration or 0)
    if duration <= 0:
        duration = 600
    uid = api.s.uid or str(course.cpi or course.person_id)
    if not dtoken:
        st.note = "缺 dtoken，无法上报"
        return st

    # 1) 可选：先试一次"瞬移"（isdrag=4）。
    #    实测：服务端对 isdrag=4 只记进度、不判通过；若从 0 直接跳满，
    #    进度被写成"满"却仍不过，反而更难收尾。所以默认关闭，
    #    只在 cfg.video.api_jump 打开、且已有足够进度时才试。
    use_jump = bool(getattr(cfg.video, "api_jump", False))
    if use_jump:
        try:
            played = 0
            try:
                _, played_ms = api.video_state(course, chapter, job)
                played = int(played_ms) // 1000
            except Exception:  # noqa: BLE001
                played = int(raw.get("playTime") or 0) // 1000
            if played >= max(60, duration // 2):
                passed, code = _report(api, course, job, dtoken, uid, duration, duration, 4, other, raw, audio)
                if passed:
                    st.ok = True
                    st.note = "接口上报完成（瞬移）"
                    log.info("接口模式完成: %s", job.title[:28])
                    return st
                if code == 403:
                    log.warning("瞬移被拒(403): %s", job.title[:28])
        except Exception as exc:  # noqa: BLE001
            log.warning("瞬移尝试异常（继续按时间轴上报）: %s", exc)

    # 2) 按时间轴逐步上报
    #    接口模式固定按真实时间（1.0x）推进：服务端会对比"上报间隔"和"进度增量"，
    #    2x 以上经常被判成异常、进度不认（参考实现默认也是 1x）。
    wanted = max(1.0, float(getattr(cfg.video, "playback_rate", 2.0) or 1.0))
    speed = 1.0
    if wanted > 1.0:
        log.info("接口模式按 1.0x 上报（配置的 %sx 只对浏览器模式生效）", wanted)
    # 起始进度以服务端为准（任务点快照里的 playTime 经常是 0，不能信）
    play_time = 0.0
    try:
        _, played_ms = api.video_state(course, chapter, job)
        play_time = float(played_ms) / 1000.0
    except Exception:  # noqa: BLE001
        play_time = float(raw.get("playTime") or 0) / 1000.0

    if play_time >= duration:
        # 进度已满但服务端不认：多半是人脸核验 / 异常标记，接口模式救不回来
        st.note = ("进度已满但服务端未判通过（常见于之前被快进上报过的视频），"
                   "接口模式无法补救；engine=auto 时会自动改用浏览器真播")
        log.warning("%s: %s", job.title[:26], st.note)
        _ui_progress(1.0, "进度满但未通过")
        return st

    last_logged = 0.0
    next_wait = random.uniform(30, 90)
    if speed > 1:
        next_wait = min(next_wait, 30)
    last_iter = time.time()
    attempts = 0
    deadline = time.time() + max(60.0, (duration - play_time) / speed * 2 + 60)

    log.info("接口模式开始: %s（%ss，已播 %ss，%sx）",
             job.title[:28], duration, int(play_time), speed)
    last_ui = 0.0
    while play_time < duration:
        attempts += 1
        if time.time() > deadline:
            st.note = f"接口上报超时（{int(play_time)}/{duration}s，服务端未认可进度）"
            _ui_progress(play_time / duration, st.note)
            return st
        if play_time - last_logged >= next_wait:
            passed, code = _report(api, course, job, dtoken, uid, int(play_time), duration, 3, other, raw, audio)
            if passed:
                st.ok = True
                st.note = "接口上报完成"
                _ui_progress(1.0, "完成")
                log.info("接口模式完成: %s", job.title[:28])
                return st
            if code == 403:
                raise CaptchaBlocked(f"接口上报 403: {job.title[:24]}")
            last_logged = play_time
            next_wait = random.uniform(30, 90)
            _ui_progress(play_time / duration, f"{int(play_time)}/{duration}s")
        dt = (time.time() - last_iter) * speed
        last_iter = time.time()
        play_time = min(float(duration), play_time + dt)
        # 进度条要实时：每 0.3 秒喂一次（上报是 30~90 秒一次，只靠它进度条会卡住不动）
        now_ts = time.time()
        if now_ts - last_ui >= 0.3:
            last_ui = now_ts
            _ui_progress(play_time / duration, f"{int(play_time)}/{duration}s")

    # 3) 补一枪：到点了但服务端还没认
    for _ in range(3):
        passed, code = _report(api, course, job, dtoken, uid, duration, duration, 3, other, raw, audio)
        if passed:
            st.ok = True
            st.note = "接口上报完成（末尾补报）"
            _ui_progress(1.0, "完成")
            return st
        if code == 403:
            raise CaptchaBlocked(f"接口上报 403: {job.title[:24]}")
        time.sleep(2)

    st.note = "上报到时长上限，服务端仍未认"
    _ui_progress(0.0, st.note)
    return st


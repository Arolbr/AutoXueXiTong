"""学习通业务接口封装。

解析一律「先结构化、后正则兜底」：站点改版时正则能多撑一阵子。
每次解析都留 DEBUG 日志，方便对照抓包结果校准。
"""
from __future__ import annotations

import json
import random
import re
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlparse

from lxml import html as lxml_html

from . import endpoints as ep
from .config import Config
from .http import ChaoxingSession
from .logger import get

log = get("api")


class CaptchaBlocked(RuntimeError):
    """学习通风控拦截（202 + 9010 图片验证码）。"""


# 考试类任务点：有监考/限时，[task] do_exam 默认关。
# 只看标题，不去猜 worktype 的语义（猜错会把普通测验当考试跳过）。
_EXAM_HINTS = ("考试", "期末", "期中", "补考", "统考", "重考", "补考")


def _looks_like_exam(title: str) -> bool:
    t = title or ""
    return any(k in t for k in _EXAM_HINTS)


# ====================================================================== 数据模型 ====
@dataclass
class Course:
    course_id: str
    clazz_id: str
    title: str
    teacher: str = ""
    person_id: str = ""
    cpi: str = ""
    school_id: str = ""
    raw_href: str = ""

    @property
    def key(self) -> str:
        return f"{self.course_id}:{self.clazz_id}"

    def __str__(self) -> str:
        return f"{self.title} [{self.key}]"


@dataclass
class Chapter:
    knowledge_id: str
    title: str
    index: int = 0
    num: str = "0"
    enc: str = ""
    finished: bool = False
    job_count: int = 0
    raw_href: str = ""
    children: list["Chapter"] = field(default_factory=list)


@dataclass
class Job:
    """一个任务点（视频 / 文档 / 音频 / 测验）。"""

    kind: str            # video | document | audio | quiz | work | unknown
    job_id: str = ""
    object_id: str = ""
    title: str = ""
    dtoken: str = ""
    duration: int = 0
    finished: bool = False
    extra: dict[str, Any] = field(default_factory=dict)


# ====================================================================== 主客户端 ====
class ChaoxingAPI:
    def __init__(self, session: ChaoxingSession, cfg: Config):
        self.s = session
        self.cfg = cfg
        self.person_id: str = session.s.cookies.get("personId", "") or ""
        self.school_id: str = session.s.cookies.get("fid", "") or ""

    # ------------------------------------------------------------------ 工具 ----
    @staticmethod
    def _safe_xpath(doc: Any, patterns: list[str]) -> list[Any]:
        """按顺序试多套 XPath，第一个有结果的返回；单条写错不影响整体。"""
        for pat in patterns:
            try:
                nodes = doc.xpath(pat)
            except Exception as exc:  # noqa: BLE001
                log.debug("XPath 无效 %s: %s", pat[:60], exc)
                continue
            if nodes:
                return nodes
        return []

    @staticmethod
    def _q(href: str, key: str, default: str = "") -> str:
        try:
            qs = parse_qs(urlparse(href).query)
            vals = qs.get(key) or qs.get(key.lower())
            return vals[0] if vals else default
        except Exception:  # noqa: BLE001
            return default

    def _params(self, **kw: Any) -> dict[str, Any]:
        base = {
            "t": int(time.time() * 1000),
            "ut": "s",
            "v": "20160407-1",
            "cpi": str(int(time.time() * 1000))[:13],
        }
        base.update(kw)
        return base

    # ------------------------------------------------------------------ 课程列表 ----
    def list_courses(self) -> list[Course]:
        found: dict[str, Course] = {}

        # ① v8 / mooc2 的新接口
        for url, params in (
            (
                ep.COURSE_LIST,
                {
                    "courseType": "1",
                    "courseFolderId": "0",
                    "baseEducation": "0",
                    "superstarClass": "0",
                    "pageIndex": "0",
                },
            ),
            (ep.COURSE_LIST, {"courseType": "1", "pageIndex": "0"}),
            (ep.COURSE_LIST_LEGACY, {"courseType": "1", "pageIndex": "0"}),
        ):
            try:
                r = self.s.get(url, params=params, referer=ep.ICHAOXING + "/")
                if r.status_code == 200 and r.text.strip():
                    for c in self._parse_course_html(r.text):
                        found.setdefault(c.key, c)
            except Exception as exc:  # noqa: BLE001
                log.debug("课程列表接口失败 %s: %s", url, exc)

        # ② 兜底：i.chaoxing.com 主页里内嵌的课程链接
        if not found:
            try:
                page = self.s.get_text(ep.HOME, referer=ep.ICHAOXING + "/")
                for c in self._parse_course_html(page):
                    found.setdefault(c.key, c)
            except Exception as exc:  # noqa: BLE001
                log.debug("首页兜底解析失败: %s", exc)

        courses = list(found.values())
        log.info("发现课程 %d 门", len(courses))
        for c in courses:
            log.debug("  %s", c)
        return courses

    def _parse_course_html(self, page: str) -> list[Course]:
        out: list[Course] = []
        if not page:
            return out

        # --- 结构化：div.course id="c_{courseid}" info="{clazzid}_{cpi}" ---
        try:
            doc = lxml_html.fromstring(page)
        except Exception:  # noqa: BLE001
            doc = None

        if doc is not None:
            cards = self._safe_xpath(
                doc,
                [
                    '//div[contains(@class,"course") and @id and starts-with(@id,"c_")]',
                    '//div[@id and starts-with(@id,"c_")]',
                    '//*[@courseid or @courseId or @data-courseid]',
                ],
            )
            for node in cards:
                cid = (node.get("id") or "").removeprefix("c_").strip()
                if not cid.isdigit():
                    cid = (
                        node.get("courseid")
                        or node.get("courseId")
                        or node.get("data-courseid")
                        or ""
                    ).strip()
                info = node.get("info") or ""
                clz, cpi = "", ""
                if "_" in info:
                    parts = info.split("_")
                    clz = parts[0].strip()
                    cpi = parts[1].strip() if len(parts) > 1 else ""
                if not clz:
                    clz = (
                        node.get("clazzid")
                        or node.get("clazzId")
                        or node.get("data-clazzid")
                        or ""
                    ).strip()
                    # class 里也可能有 stu_{clazzid}
                    m = re.search(r"stu_(\d+)", node.get("class") or "")
                    if m:
                        clz = m.group(1)
                if not (cid.isdigit() and clz.isdigit()):
                    continue

                title = ""
                tnode = self._safe_xpath(
                    node,
                    ['.//*[contains(@class,"course-name")]', './/*[contains(@class,"course-title")]'],
                )
                if tnode:
                    title = (tnode[0].get("title") or tnode[0].text or "").strip()
                if not title:
                    a = self._safe_xpath(node, [".//a[@title]"])
                    if a:
                        title = (a[0].get("title") or "").strip()
                if not title:
                    title = self._clean_text(node.xpath("string(.)"))[:60]

                teacher = ""
                master = self._safe_xpath(node, ['.//*[contains(@class,"course-teacher") or contains(@class,"teacher")]'])
                if master:
                    teacher = self._clean_text(master[0].xpath("string(.)"))[:40]

                out.append(
                    Course(
                        course_id=cid,
                        clazz_id=clz,
                        title=title or f"课程{cid}",
                        teacher=teacher,
                        person_id=cpi,
                        cpi=cpi,
                    )
                )

        # --- 正则兜底：href 里同时带 courseId 与 clazzid ---
        if not out:
            pat = re.compile(
                r'href="([^"]*(?:courseId|courseid)=(\d+)[^"]*(?:clazzid|classId|clazzId)=(\d+)[^"]*)"'
                r'[^>]*(?:title="([^"]*)")?',
                re.I,
            )
            for m in pat.finditer(page):
                href, cid, clz, title = m.group(1), m.group(2), m.group(3), m.group(4) or ""
                cpi = self._q(href, "cpi")
                out.append(
                    Course(
                        course_id=cid,
                        clazz_id=clz,
                        title=(title.strip() or f"课程{cid}")[:80],
                        person_id=cpi,
                        cpi=cpi,
                        raw_href=href,
                    )
                )

        # 去重
        uniq: dict[str, Course] = {}
        for c in out:
            if c.course_id and c.clazz_id:
                uniq.setdefault(c.key, c)
        return list(uniq.values())

    @staticmethod
    def _clean_text(s: str) -> str:
        txt = re.sub(r"<[^>]+>", "", s or "")          # 去掉 <font color=Red> 之类
        txt = txt.replace("&nbsp;", " ").replace("&amp;", "&")
        return re.sub(r"\s+", " ", txt).strip()

    # ------------------------------------------------------------------ 章节树 ----
    def list_chapters(self, course: Course) -> list[Chapter]:
        """章节页：mooc2-ans/mycourse/studentcourse（需要 courseid/clazzid/cpi，enc 可选）。"""
        pages: list[str] = []
        t = int(time.time() * 1000)

        # ① 主入口：studentcourse
        try:
            r = self.s.get(
                ep.CHAPTER_PAGE,
                params={
                    "courseid": course.course_id,
                    "clazzid": course.clazz_id,
                    "cpi": course.cpi or course.person_id or self.person_id,
                    "t": t,
                },
                referer=ep.ICHAOXING + "/",
            )
            pages.append(r.text or "")
        except Exception as exc:  # noqa: BLE001
            log.debug("studentcourse 失败: %s", exc)

        # ② 兜底：stucoursemiddle（会 302 到带 enc 的章节页）
        if not any(self._has_chapter_nodes(p) for p in pages):
            try:
                r = self.s.get(
                    ep.COURSE_MIDDLE,
                    params={
                        "courseid": course.course_id,
                        "clazzid": course.clazz_id,
                        "cpi": course.cpi or course.person_id or self.person_id,
                        "ismooc2": "1",
                        "v": "2",
                    },
                    referer=ep.ICHAOXING + "/",
                )
                pages.append(r.text or "")
            except Exception as exc:  # noqa: BLE001
                log.debug("stucoursemiddle 失败: %s", exc)

        # ③ 兜底：老的 studentcourse
        if not any(self._has_chapter_nodes(p) for p in pages):
            try:
                r = self.s.get(
                    ep.COURSE_STUDENT,
                    params={
                        "courseId": course.course_id,
                        "clazzid": course.clazz_id,
                        "personId": course.person_id or self.person_id,
                        "ut": "s",
                        "t": t,
                    },
                    referer=ep.ICHAOXING + "/",
                )
                pages.append(r.text or "")
            except Exception as exc:  # noqa: BLE001
                log.debug("studentcourse(legacy) 失败: %s", exc)

        chapters: list[Chapter] = []
        for page in pages:
            m = re.search(r'id="courseBelongSchoolId"\s+value="(\d+)"', page or "")
            if m:
                course.school_id = m.group(1)
            chapters = self._parse_chapters(page)
            if chapters:
                break
        if not chapters:
            log.warning("课程《%s》章节解析为空（可能本课没有开放章节，或结构变化）", course.title)
        log.info("课程《%s》解析到 %d 个章节", course.title, len(chapters))
        return chapters

    @staticmethod
    def _has_chapter_nodes(page: str) -> bool:
        return bool(re.search(r'id="cur\d+"|class="[^"]*chapter_item', page or ""))

    def _parse_chapters(self, page: str, page_enc: str = "") -> list[Chapter]:
        out: list[Chapter] = []
        seen: set[str] = set()
        if not page:
            return out

        enc = page_enc
        m = re.search(r'id="enc"\s+value="([^"]*)"', page)
        if m:
            enc = m.group(1)

        def job_count(node: Any) -> int:
            v = self._safe_xpath(node, ['.//input[contains(@class,"knowledgeJobCount")]/@value'])
            if v:
                try:
                    return int(str(v[0]).strip())
                except ValueError:
                    return 0
            t = node.xpath("string(.)")
            mm = re.search(r"(\d+)\s*个待完成任务点", t)
            return int(mm.group(1)) if mm else 0

        def is_finished(node: Any) -> bool:
            """章节是否完成：以「剩余任务点数量」为准，isPassed 只管视频。"""
            cls = node.get("class") or ""
            if any(x in cls for x in ("finished", "Completed", "complete")):
                return True
            if self._safe_xpath(node, ['.//*[contains(@class,"icon_Completed") or contains(@class,"catalog_jindu_ok")]']):
                return True
            txt = node.xpath("string(.)")
            if "已完成" in txt and "待完成" not in txt:
                return True
            # 没有待完成任务点 = 这一节做完了（课件/测验也计入这里）
            return job_count(node) == 0

        # 结构化：div.chapter_item id="cur{knowledgeid}"
        try:
            doc = lxml_html.fromstring(page)
        except Exception:  # noqa: BLE001
            doc = None

        if doc is not None:
            nodes = self._safe_xpath(
                doc,
                [
                    '//div[contains(@class,"chapter_item") and starts-with(@id,"cur")]',
                    '//div[contains(@class,"chapter_item")]',
                ],
            )
            for idx, node in enumerate(nodes):
                kid = (node.get("id") or "")[3:] if (node.get("id") or "").startswith("cur") else ""
                onclick = node.get("onclick") or ""
                mo = re.search(r"toOld\(\s*'?(\d+)'?\s*,\s*'?(\d+)'?\s*,\s*'?(\d+)'?", onclick)
                if not kid.isdigit() and mo:
                    kid = mo.group(2)
                if not (kid.isdigit() and kid not in seen):
                    continue
                seen.add(kid)

                title = (node.get("title") or "").strip()
                if not title:
                    sp = self._safe_xpath(node, ['.//*[contains(@class,"catalog_name")]//span[@title]'])
                    if sp:
                        title = (sp[0].get("title") or sp[0].text or "").strip()
                if not title:
                    cn = self._safe_xpath(node, ['.//*[contains(@class,"catalog_name")]'])
                    if cn:
                        title = self._clean_text(cn[0].xpath("string(.)"))
                title = self._clean_text(title)[:80]

                num = ""
                sb = self._safe_xpath(node, ['.//*[contains(@class,"catalog_sbar")]'])
                if sb:
                    num = self._clean_text(sb[0].xpath("string(.)"))

                out.append(
                    Chapter(
                        knowledge_id=kid,
                        title=title or f"章节{kid}",
                        index=idx,
                        num=num or str(idx + 1),
                        enc=enc,
                        finished=is_finished(node),
                        job_count=job_count(node),
                        raw_href=f"{ep.MOOC1}/mycourse/studentstudy?chapterId={kid}&courseId=" + (mo.group(1) if mo else "") + f"&clazzid=" + (mo.group(3) if mo else ""),
                    )
                )

        # 正则兜底：toOld('courseid','knowledgeid','clazzid',n)
        if not out:
            for idx, mo in enumerate(
                re.finditer(
                    r'<div[^>]*class="[^"]*chapter_item[^"]*"[^>]*id="cur(\d+)"[^>]*?(?:title="([^"]*)")?[^>]*>',
                    page,
                )
            ):
                kid, title = mo.group(1), mo.group(2) or ""
                if kid in seen:
                    continue
                seen.add(kid)
                block = page[mo.end(): mo.end() + 800]
                mm = re.search(r"(\d+)\s*个待完成任务点", block)
                out.append(
                    Chapter(
                        knowledge_id=kid,
                        title=title or f"章节{kid}",
                        index=idx,
                        num=str(idx + 1),
                        enc=enc,
                        job_count=int(mm.group(1)) if mm else 0,
                    )
                )
        return out

    # ------------------------------------------------------------------ 任务点 ----
    def study_url(self, course: Course, chapter: Chapter) -> str:
        return (
            f"{ep.STUDY_PAGE}?chapterId={chapter.knowledge_id}"
            f"&courseId={course.course_id}&clazzid={course.clazz_id}"
            f"&enc={chapter.enc or ''}&cpi={course.cpi or course.person_id or self.person_id}&ut=s"
        )

    def load_marg(self, course: Course, chapter: Chapter) -> dict[str, Any]:
        """课程卡片页里的 mArg JSON：比 iframe HTML 多出 isPassed/attDurationEnc 等字段。"""
        try:
            r = self.s.get(
                ep.CARD_HTML_ANS,
                params={
                    "clazzid": course.clazz_id,
                    "courseid": course.course_id,
                    "knowledgeid": chapter.knowledge_id,
                    "ut": "s",
                    "cpi": course.cpi or course.person_id or self.person_id,
                    "v": "2025-0424-1038-3",
                    "mooc2": 1,
                },
                referer=self.study_url(course, chapter),
            )
        except Exception as exc:  # noqa: BLE001
            log.debug("mArg 请求失败: %s", exc)
            return {}
        body = (r.text or "").replace(" ", "")
        m = re.findall(r"mArg=\{(.*?)\};", body)
        if not m:
            return {}
        try:
            return json.loads("{" + m[0] + "}")
        except ValueError:
            return {}

    def video_state(self, course: Course, chapter: Chapter, job: Job) -> tuple[bool, int]:
        """服务端对这条视频的记录：(isPassed, playTime 毫秒)。

        playTime 是服务端记下的「最后播放位置」，用它区分两种失败：
          - playTime 没到结尾 → 没播完，值得重播；
          - playTime 已经等于时长却还不认 → 服务端在别处卡着（人脸核验/异常标记），
            再播一遍也是白烧时间，还会更容易触发风控。
        """
        data = self.load_marg(course, chapter)
        for a in data.get("attachments") or []:
            if str(a.get("jobid")) == str(job.job_id) or str(a.get("objectId")) == str(job.object_id):
                try:
                    return bool(a.get("isPassed")), int(a.get("playTime") or 0)
                except (TypeError, ValueError):
                    return bool(a.get("isPassed")), 0
        return False, 0

    def check_video_passed(self, course: Course, chapter: Chapter, job: Job) -> bool | None:
        """服务端到底认不认这个视频任务点。None = 查不到。"""
        data = self.load_marg(course, chapter)
        for a in data.get("attachments") or []:
            if str(a.get("jobid")) == str(job.job_id) or str(a.get("objectId")) == str(job.object_id):
                return bool(a.get("isPassed"))
        return None

    def get_jobs(self, course: Course, chapter: Chapter) -> list[Job]:
        """任务点清单。

        优先解析课程卡片页里的 mArg JSON——它带完整的 type / property.module，
        能区分视频、文档课件、图片课件（insertimage）和测验（work）。
        iframe HTML 作为兜底。

        注意：被风控时接口回 202 + 验证码页，必须当成「被拦截」抛错，
        不能当成「本章没有任务点」——否则会把没做的章节记成已完成。
        """
        data = self.load_marg(course, chapter)
        if data.get("attachments"):
            jobs = self._parse_marg_jobs(data)
            log.debug("mArg 任务点 %d 个: %s", len(jobs), [(j.kind, j.title[:10]) for j in jobs])
            return jobs

        params = self._params(
            clazzid=course.clazz_id,
            courseid=course.course_id,
            knowledgeid=chapter.knowledge_id,
            num=chapter.num or "0",
            ut="s",
            cpi=course.cpi or course.person_id or self.person_id,
            isRedirect="false",
            personId=course.cpi or course.person_id or self.person_id,
            enc=chapter.enc or "",
        )
        ref = self.study_url(course, chapter)
        captcha_tries = 0
        for url in (ep.CARD_HTML_ANS, ep.CARD_HTML):
            while True:
                try:
                    r = self.s.get(url, params=params, referer=ref)
                except Exception as exc:  # noqa: BLE001
                    log.debug("任务点接口异常 %s: %s", url, exc)
                    break
                page = r.text or ""
                # 202 / 验证码页 = 被风控。先试着自动识别验证码，失败才抛错。
                if r.status_code == 202 or "操作异常" in page or "verifyPng" in page or "ucode" in page:
                    if captcha_tries < 1:
                        captcha_tries += 1
                        log.warning("遇到风控验证码，开始自动识别（失败会请你手动输入）…")
                        try:
                            import concurrent.futures as _cf

                            from .captcha import solve

                            log.info("验证码: 开始处理（最多等 90 秒）")
                            with _cf.ThreadPoolExecutor(max_workers=1) as _pool:
                                _fut = _pool.submit(solve, self.s, ref)
                                try:
                                    _ok = bool(_fut.result(timeout=90))
                                except _cf.TimeoutError:
                                    log.warning("验证码处理超时（>90s），放弃本轮")
                                    _ok = False
                            if _ok:
                                log.info("验证码已通过，重试接口")
                                time.sleep(1.5)
                                continue
                        except Exception as exc:  # noqa: BLE001
                            log.debug("验证码处理异常: %s", exc)
                    raise CaptchaBlocked(f"章节《{chapter.title}》被学习通风控拦截（9010 验证码）")
                if "<iframe" in page:
                    jobs = self._parse_jobs_html(page)
                    log.debug("iframe 任务点 %d 个", len(jobs))
                    return jobs
                if page.lstrip().startswith("{"):
                    try:
                        js = json.loads(page)
                    except ValueError:
                        break
                    if isinstance(js, dict):
                        return self._parse_jobs(js)
                break
        log.warning("章节《%s》未取到任务点", chapter.title)
        return []

    def _parse_marg_jobs(self, data: dict[str, Any]) -> list[Job]:
        """mArg.attachments -> Job 列表。"""
        jobs: list[Job] = []
        for a in data.get("attachments") or []:
            if not isinstance(a, dict):
                continue
            prop = a.get("property") or {}
            if not isinstance(prop, dict):
                prop = {}
            t = str(a.get("type") or "").strip().lower()
            module = str(prop.get("module") or "").strip().lower()
            name = str(a.get("name") or prop.get("name") or "").strip()

            kind = ""
            if t in ("video",) or module in ("insertvideo", "video"):
                kind = "video"
            elif t in ("document", "doc") or module in ("insertdoc", "insertimage", "insertimg",
                                                        "insertppt", "document", "doc"):
                # 只有 insertimage（正文插图）需要过滤：它们没有 jobid、job 也不是 True，
                # 而且在多个章节共用同一批 objectId，当成任务点会被反复读几十遍，
                # 每遍 72 秒，章节却一个都不减少（12-03 实测：40 章 117 次无效阅读）。
                #
                # insertdoc / insertppt 不能过滤！实测 3.10：
                #   module=insertdoc job=None jobid=None，但章节剩余=2（1 视频 + 1 文档），
                # 说明文档任务点本来就不带 job 标记，过滤掉就整类文档都扫不到了。
                if module in ("insertimage", "insertimg") and not (
                    a.get("job") or a.get("jobid") or prop.get("jobid")
                ):
                    continue
                kind = "document"
            elif module in ("insertbook", "book", "insertbook2"):
                # 图书任务点：走 innerbook 阅读器（图片渲染，翻页要专门的流程）
                kind = "book"
            elif t in ("workid", "work", "homework") or module in ("work", "insertwork"):
                kind = "quiz"
            elif module in ("insertbbs", "insertbbsi", "insertaudio"):
                # 讨论/音频：讨论跳过；音频按文档处理（播放即上报）
                if module == "insertaudio":
                    kind = "audio"
                else:
                    continue
            elif not t and not module:
                continue
            else:
                kind = "document" if prop.get("objectid") or a.get("objectId") else "unknown"
                if kind == "unknown":
                    continue

            jobid = str(a.get("jobid") or prop.get("jobid") or "")
            obj = str(a.get("objectId") or prop.get("objectid") or "")
            extra_book = {}
            if kind == "book":
                extra_book = {
                    "jtoken": str(a.get("jtoken") or prop.get("jtoken") or ""),
                    "end": str(prop.get("end") or ""),
                    "start": str(prop.get("start") or ""),
                    "bookname": str(prop.get("bookname") or ""),
                }
            if not (jobid or obj):
                continue
            jobs.append(
                Job(
                    kind=kind,
                    job_id=jobid,
                    object_id=obj,
                    title=(name or f"{kind}:{jobid or obj}")[:80],
                    dtoken="",
                    duration=int(a.get("attDuration") or 0),
                    # isPassed 只对视频有效；课件/测验的完成度只能看章节任务点剩余数，
                    # 所以这里不拿 isPassed 去标它们，免得误判成「已完成」或永远「未完成」。
                    finished=bool(a.get("isPassed")) if kind == "video" else False,
                    extra={
                        "mid": a.get("mid", ""),
                        "other_info": str(a.get("otherInfo") or "").split("&")[0],
                        "att_duration_enc": a.get("attDurationEnc", ""),
                        "face_enc": a.get("videoFaceCaptureEnc", ""),
                        "play_time": a.get("playTime", 0),
                        "module": module,
                        "is_exam": _looks_like_exam(name),
                        "raw": a,
                        **(extra_book or {}),
                    },
                )
            )
        return jobs

    def _parse_jobs_html(self, page: str) -> list[Job]:
        import html as html_mod

        jobs: list[Job] = []
        seen: set[str] = set()
        module_kind = {
            "insertvideo": "video",
            "insertaudio": "audio",
            "insertdoc": "document",
            "document": "document",
            # 图片课件：学习通的 ppt 截图集，type 字段是 None，只能靠 module 认
            "insertimage": "document",
            "insertimg": "document",
            "insertppt": "document",
            "work": "quiz",
            "insertwork": "quiz",
            "quiz": "quiz",
            # 讨论区任务点不需要做
            "insertbbs": "skip",
            "insertbbsi": "skip",
        }
        for m in re.finditer(r"<iframe[^>]*>", page):
            tag = m.group(0)
            mm = re.search(r'module="([^"]*)"', tag)
            if not mm:
                continue
            module = mm.group(1).strip()
            kind = module_kind.get(module, "unknown")
            if kind in ("unknown", "skip"):
                continue
            dm = re.search(r'data="([^"]*)"', tag)
            data: dict[str, Any] = {}
            if dm:
                try:
                    data = json.loads(html_mod.unescape(dm.group(1)))
                except ValueError:
                    data = {}
            finished = "ans-job-finished" in tag or "job-finished" in tag

            if kind == "quiz":
                wid = str(data.get("workid") or data.get("workId") or "")
                if not wid:
                    continue
                key = f"quiz:{wid}"
                if key in seen:
                    continue
                seen.add(key)
                jobs.append(
                    Job(
                        kind="quiz",
                        job_id=wid,
                        title=str(data.get("title") or f"测验{wid}")[:60],
                        finished=finished,
                        extra={
                            "worktype": data.get("worktype", ""),
                            "mid": data.get("mid", ""),
                            "is_exam": _looks_like_exam(str(data.get("title") or "")),
                            "raw": data,
                        },
                    )
                )
                continue

            obj = str(data.get("objectid") or data.get("objectId") or "")
            jid = str(data.get("jobid") or data.get("jobId") or data.get("_jobid") or "")
            name = str(data.get("name") or data.get("title") or f"{kind}:{obj or jid}")
            key = f"{kind}:{jid or obj}"
            if not (obj or jid) or key in seen:
                continue
            seen.add(key)
            jobs.append(
                Job(
                    kind=kind,
                    job_id=jid,
                    object_id=obj,
                    title=self._clean_text(name[:80]),
                    finished=finished,
                    extra={
                        "mid": data.get("mid", ""),
                        "pagenum": data.get("pagenum", 0),
                        "size": data.get("size", 0),
                        "type": data.get("type", ""),
                        "raw": data,
                    },
                )
            )
        return jobs

    def get_video_status(self, objectid: str, school_id: str = "") -> dict[str, Any]:
        """视频素材信息：dtoken / duration / filename。k 必须是学校 id。"""
        js = self.s.get_json(
            ep.VIDEO_STATUS.format(objectid=objectid),
            params={
                "k": school_id or self.school_id or "0",
                "flag": "normal",
                "ro": "0",
                "_dc": int(time.time() * 1000),
            },
            referer=ep.MOOC1 + "/",
        )
        return js if isinstance(js, dict) else {}

    def _parse_jobs(self, js: dict[str, Any]) -> list[Job]:
        jobs: list[Job] = []
        attachments = js.get("attachments") or []
        if isinstance(attachments, str):
            try:
                attachments = json.loads(attachments)
            except Exception:  # noqa: BLE001
                attachments = []

        for att in attachments:
            if not isinstance(att, dict):
                continue
            j = self._job_from_attachment(att)
            if j:
                jobs.append(j)

        # cards 里也可能挂测验（type=workid）
        for card in js.get("cards") or []:
            if not isinstance(card, dict):
                continue
            for key in ("workid", "jobid"):
                if card.get(key):
                    jid = str(card[key])
                    if not any(x.job_id == jid for x in jobs):
                        jobs.append(
                            Job(
                                kind="quiz",
                                job_id=jid,
                                title=str(card.get("title") or card.get("name") or f"测验{jid}")[:60],
                                extra={"card": card},
                            )
                        )
        log.debug("任务点 %d 个: %s", len(jobs), [j.kind for j in jobs])
        return jobs

    def _job_from_attachment(self, att: dict[str, Any]) -> Job | None:
        props = att.get("property") or {}
        if isinstance(props, str):
            try:
                props = json.loads(props)
            except Exception:  # noqa: BLE001
                props = {}

        jt = str(att.get("jobtype") or props.get("jobtype") or "").lower()
        atype = str(att.get("type") or att.get("filetype") or "").lower()
        object_id = str(att.get("objectid") or att.get("objectId") or "")
        job_id = str(att.get("jobid") or att.get("jobId") or "")
        title = str(att.get("name") or att.get("title") or att.get("property", {}).get("name") or "")
        if isinstance(title, dict):
            title = str(title)
        title = re.sub(r"\s+", " ", title)[:80]
        dtoken = str(att.get("dtoken") or props.get("dtoken") or "")
        duration = 0
        for k in ("duration", "videoduration", "length"):
            v = props.get(k) or att.get(k)
            if v:
                try:
                    duration = int(float(v))
                    break
                except (TypeError, ValueError):
                    continue
        finished = str(att.get("isPassed") or att.get("ispassed") or "").lower() in {"1", "true"}
        status = str(att.get("status") or props.get("status") or "").lower()

        kind = "unknown"
        if jt in {"video", "insertvideo"} or "video" in atype or duration > 0 or dtoken:
            kind = "video"
        elif jt in {"document", "insertdoc"} or atype in {"doc", "pdf", "ppt", "pptx", "docx", "xls", "xlsx"}:
            kind = "document"
        elif jt in {"audio", "insertaudio"} or "audio" in atype:
            kind = "audio"
        elif jt in {"work", "quiz"} or "work" in atype:
            kind = "quiz"

        if kind == "unknown" and not job_id:
            return None
        return Job(
            kind=kind,
            job_id=job_id,
            object_id=object_id,
            title=self._clean_text(title or f"{kind}:{object_id or job_id}"),
            dtoken=dtoken,
            duration=duration,
            finished=finished or status in {"1", "pass", "finished"},
            extra={"property": props, "raw": att, "is_exam": _looks_like_exam(title) if kind == "quiz" else False},
        )

    # ------------------------------------------------------------------ 视频 ----
    def report_video(
        self,
        course: Course,
        chapter: Chapter,
        job: Job,
        *,
        playing_time: int,
        duration: int,
        is_drag: int = 0,
    ) -> dict[str, Any]:
        """requests 直连上报（新版服务端校验播放会话，通常 403；浏览器引擎可用时不用它）。"""
        userid = course.cpi or course.person_id or self.person_id
        if not job.dtoken:
            log.warning("任务点 %s 缺 dtoken，跳过上报", job.title)
            return {"isPassed": False, "msg": "no dtoken"}
        url = ep.MULTIMEDIA_LOG.format(userid=userid, dtoken=job.dtoken)
        other = (
            f"nodeId_{chapter.knowledge_id}-cpi_{userid}"
            f"-rt_d-ds_d-ff_d-be_0_0-vt_1-v_6-enc_"
        )
        params = {
            "clazzId": course.clazz_id,
            "playingTime": playing_time,
            "duration": duration,
            "clipTime": f"0_{duration}",
            "objectId": job.object_id,
            "otherInfo": other,
            "courseId": course.course_id,
            "jobid": job.job_id,
            "userid": userid,
            "isdrag": is_drag,
            "view": "pc",
            "enc": chapter.enc or "",
            "rt": "0.9",
            "videoFaceCaptureEnc": "",
            "dtype": "Video",
            "_t": int(time.time() * 1000),
            "attDuration": duration,
            "attDurationEnc": "",
            "courseEngineInfo": "false",
        }
        try:
            r = self.s.get(url, params=params, referer=ep.MOOC1 + "/")
        except Exception as exc:  # noqa: BLE001
            log.debug("视频上报异常: %s", exc)
            return {"isPassed": False}
        try:
            js = r.json()
        except ValueError:
            log.debug("视频上报返回非 JSON: %s", (r.text or "")[:120])
            return {"isPassed": False, "status": r.status_code}
        if isinstance(js, dict):
            log.debug("视频上报 %s/%s -> %s", playing_time, duration, js.get("isPassed"))
        return js if isinstance(js, dict) else {"isPassed": False}

    # ------------------------------------------------------------------ 文档 ----
    def finish_document(self, course: Course, chapter: Chapter, job: Job) -> bool:
        """文档任务点：打开一次即算完成，服务端按 HTTP 200 判定。

        jtoken 必须取任务点原始字段（raw.jtoken），不是视频那个 dtoken；
        另外带上 _dc 时间戳——少了它服务端会返回非 JSON，看起来像"上报未确认"。
        """
        raw = (job.extra or {}).get("raw") or {}
        jtoken = str(raw.get("jtoken") or job.dtoken or "")
        params = {
            "jobid": job.job_id,
            "knowledgeid": chapter.knowledge_id,
            "courseid": course.course_id,
            "clazzid": course.clazz_id,
            "jtoken": jtoken,
            "_dc": int(time.time() * 1000),
        }
        try:
            r = self.s.get(ep.JOB_DOCUMENT, params=params, referer=ep.MOOC1 + "/")
        except Exception as exc:  # noqa: BLE001
            log.warning("文档任务点上报异常: %s", exc)
            return False
        ok = r.status_code == 200
        log.info("文档任务点 %s -> HTTP %s%s", job.title[:26], r.status_code,
                 "" if ok else f"（{(r.text or '')[:80]}）")
        return ok

    def finish_audio(self, course: Course, chapter: Chapter, job: Job, seconds: int) -> bool:
        params = self._params(
            jobid=job.job_id,
            knowledgeid=chapter.knowledge_id,
            courseid=course.course_id,
            clazzid=course.clazz_id,
            jtoken=job.dtoken,
            enc=chapter.enc or "",
            playTime=seconds,
            personId=course.person_id or self.person_id,
        )
        js = self.s.get_json(ep.JOB_READ, params=params, referer=ep.MOOC1 + "/")
        log.debug("音频任务点 %s -> %s", job.title, js)
        return bool(js)

    # ------------------------------------------------------------------ 测验/作业列表 ----
    def list_works(self, course: Course, kind: str = "quiz") -> list[dict[str, Any]]:
        params = self._params(
            classId=course.clazz_id,
            courseId=course.course_id,
            isdisplaytable="2",
            mooc="1",
            ut="s",
            enc="",
            personId=course.person_id or self.person_id,
        )
        r = self.s.get(ep.WORK_LIST, params=params, referer=ep.MOOC1 + "/")
        page = r.text or ""
        works = self._parse_work_list(page, course)
        log.info("课程《%s》%s 列表 %d 条", course.title, "测验" if kind == "quiz" else "作业", len(works))
        return works

    def _parse_work_list(self, page: str, course: Course) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        if not page:
            return out

        # 结构化
        try:
            doc = lxml_html.fromstring(page)
            rows = doc.xpath('//*[@workid or @workId or @data-workid]')
            for node in rows:
                wid = (node.get("workid") or node.get("workId") or node.get("data-workid") or "").strip()
                if not wid:
                    continue
                title = ""
                scope = node.xpath("ancestor::tr[1]") or node.xpath("ancestor::li[1]") or [node]
                txt = " ".join(scope[0].xpath(".//text()"))
                m = re.search(r"([^\s]{2,40})", txt)
                title = m.group(1) if m else f"作业{wid}"
                out.append(
                    {
                        "work_id": wid,
                        "title": title.strip(),
                        "raw_text": re.sub(r"\s+", " ", txt)[:300],
                    }
                )
        except Exception:  # noqa: BLE001
            pass

        # 正则兜底
        if not out:
            pat = re.compile(r'workId["\']?\s*[:=]\s*["\']?(\d{5,})', re.I)
            for m in pat.finditer(page):
                wid = m.group(1)
                if wid not in {w["work_id"] for w in out}:
                    out.append({"work_id": wid, "title": f"作业{wid}", "raw_text": ""})
        return out

    # ------------------------------------------------------------------ 测验内容 ----
    def fetch_work(self, course: Course, work_id: str) -> dict[str, Any]:
        params = self._params(
            workId=work_id,
            courseId=course.course_id,
            classId=course.clazz_id,
            ut="s",
            enc="",
            personId=course.person_id or self.person_id,
            isdisplaytable="2",
            mooc="1",
        )
        r = self.s.get(ep.WORK_VIEW, params=params, referer=ep.MOOC1 + "/")
        return {"url": r.url, "html": r.text or "", "status": r.status_code}

    def submit_work(self, course: Course, work_id: str, answers: list[dict[str, Any]]) -> dict[str, Any]:
        """提交测验/作业。answers: [{question_id, answer, type}]"""
        payload = {
            "courseId": course.course_id,
            "classId": course.clazz_id,
            "workId": work_id,
            "mooc": "1",
            "ut": "s",
            "personId": course.person_id or self.person_id,
            "answer": json.dumps(answers, ensure_ascii=False),
        }
        try:
            r = self.s.post(ep.WORK_SUBMIT, data=payload, referer=ep.MOOC1 + "/")
            try:
                js = r.json()
            except ValueError:
                js = {"raw": (r.text or "")[:500], "status_code": r.status_code}
            return js if isinstance(js, dict) else {"raw": js}
        except Exception as exc:  # noqa: BLE001
            return {"error": str(exc)}

    # ------------------------------------------------------------------ 已完成状态 ----
    def chapter_progress(self, course: Course, chapter: Chapter) -> dict[str, Any]:
        params = self._params(
            clazzid=course.clazz_id,
            courseid=course.course_id,
            knowledgeid=chapter.knowledge_id,
            num=chapter.num or "0",
            isRedirect="false",
            personId=course.person_id or self.person_id,
            enc=chapter.enc,
        )
        js = self.s.get_json(ep.CHAPTER_CARDS, params=params, referer=ep.MOOC1 + "/")
        return js if isinstance(js, dict) else {}

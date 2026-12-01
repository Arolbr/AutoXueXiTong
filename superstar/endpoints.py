"""学习通接口地址集中表。

所有 URL 模板都放这里，站点改版时只改这一个文件。
{...} 是 str.format 占位符，调用处统一传参。
"""
from __future__ import annotations

PASSPORT = "https://passport2.chaoxing.com"
ICHAOXING = "https://i.chaoxing.com"
MOOC1 = "https://mooc1.chaoxing.com"
MOOC2 = "https://mooc2-ans.chaoxing.com"
V8 = "https://v8.chaoxing.com"
API = "https://mooc1-api.chaoxing.com"

# ---------------------------------------------------------------- 登录 ----
LOGIN_PAGE = f"{PASSPORT}/login?refer=https%3A%2F%2Fi.chaoxing.com"
LOGIN_FANYA = f"{PASSPORT}/fanyalogin"
LOGIN_API = f"{PASSPORT}/api/login"
LOGIN_CAPTCHA = f"{PASSPORT}/num/code"
USER_INFO = f"{MOOC1}/visit/interaction"
HOME = f"{ICHAOXING}/base"

# ---------------------------------------------------------------- 课程 ----
COURSE_LIST = f"{MOOC2}/mooc2-ans/visit/courselistdata"
COURSE_LIST_LEGACY = f"{MOOC1}/visit/courselistdata"
COURSE_MIDDLE = f"{MOOC1}/visit/stucoursemiddle"
CHAPTER_PAGE = f"{MOOC2}/mooc2-ans/mycourse/studentcourse"
COURSE_DETAIL = f"{MOOC2}/mooc2-ans/mycourse/stu"
COURSE_STUDENT = f"{MOOC1}/mycourse/studentcourse"

# ---------------------------------------------------------------- 任务点 ----
CARD_HTML = f"{MOOC1}/knowledge/cards"
CARD_HTML_ANS = f"{MOOC1}/mooc-ans/knowledge/cards"
STUDY_PAGE = f"{MOOC1}/mycourse/studentstudy"
VIDEO_STATUS = f"{MOOC1}/ananas/status/{{objectid}}"
# 真实上报走 mooc-ans 前缀，并需浏览器内播放会话（纯 requests 会 403）
MULTIMEDIA_LOG = f"{MOOC1}/mooc-ans/multimedia/log/a/{{userid}}/{{dtoken}}"
CHAPTER_CARDS = CARD_HTML
VIDEO_LOG = f"{MOOC1}/multimedia/log/a/{{userid}}/{{dtoken}}"
JOB_DOCUMENT = f"{MOOC1}/ananas/job/document"
JOB_READ = f"{MOOC1}/ananas/job/readv2"
JOB_VIDEO = f"{MOOC1}/ananas/job/video"

# ---------------------------------------------------------------- 测验 ----
WORK_LIST = f"{MOOC1}/mooc-ans/work/getAllWork"
WORK_VIEW = f"{MOOC1}/mooc-ans/work/selectWorkQuestionYiPiYue"
WORK_SUBMIT = f"{MOOC1}/mooc-ans/work/addStudentWorkNew"
WORK_SUBMIT_WEB = f"{MOOC1}/mooc-ans/work/addStudentWorkNewWeb"
WORK_STATUS = f"{MOOC1}/mooc-ans/work/workStatus"

# ---------------------------------------------------------------- 作业 ----
HOMEWORK_LIST = f"{MOOC1}/mooc-ans/work/getAllWork"
HOMEWORK_SUBMIT = f"{MOOC1}/mooc-ans/work/addStudentWorkNew"

# ---------------------------------------------------------------- 统计 ----
STATUS = f"{MOOC1}/mycourse/studentstudy"

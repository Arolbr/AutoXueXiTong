"""离线自测：不联网，验证解析器 / 加密 / 配置读取是否正常。

用法: python tools/selftest.py
"""
from __future__ import annotations

import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from superstar import config as cfg_mod  # noqa: E402
from superstar.ai import AIAnswerer, Question  # noqa: E402
from superstar.crypto import aes_decrypt, aes_encrypt  # noqa: E402
from superstar.quiz import build_submit_payload, detect_type, parse_questions_html  # noqa: E402

FAIL = 0


def check(name: str, cond: bool, extra: str = "") -> None:
    global FAIL
    if cond:
        print(f"  ok   {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name} {extra}")


print("== 1. 配置 ==")
cfg = cfg_mod.load()
check("读取 config.ini", cfg.account.username != "")
check("accuracy 落在 0~1", 0 <= cfg.ai.accuracy <= 1, str(cfg.ai.accuracy))
check("endpoint 拼接", cfg.ai.endpoint.endswith("/chat/completions"), cfg.ai.endpoint)

print("== 2. AES 加解密 ==")
enc = aes_encrypt("062712lx")
check("加密非空且 base64", bool(enc) and all(c in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/=" for c in enc), enc)
check("解密还原", aes_decrypt(enc) == "062712lx", aes_decrypt(enc))

print("== 3. 题型识别 ==")
check("单选", detect_type("1.(单选题)下列说法正确的是", 4) == "single")
check("多选", detect_type("(多选题)", 4) == "multiple")
check("判断", detect_type("(判断题)", 2) == "judge")
check("填空", detect_type("(填空题)", 0) == "fill")
check("简答", detect_type("(简答题)", 0) == "short")

print("== 4. HTML 题目解析 ==")
SAMPLE = """
<html><body>
<div class="questionLi" data="101">
  <h3 class="mark_name">1.<span>(单选题)</span> 下列哪个是 Python 的关键字？</h3>
  <ul class="mark_letter">
    <li><a>A、list</a></li>
    <li><a>B、def</a></li>
    <li><a>C、array</a></li>
    <li><a>D、printf</a></li>
  </ul>
</div>
<div class="questionLi" data="102">
  <h3 class="mark_name">2.<span>(多选题)</span> 下列属于 HTTP 方法的有？</h3>
  <ul class="mark_letter">
    <li><a>A、GET</a></li>
    <li><a>B、POST</a></li>
    <li><a>C、FETCH</a></li>
    <li><a>D、DELETE</a></li>
  </ul>
</div>
<div class="questionLi" data="103">
  <h3 class="mark_name">3.<span>(判断题)</span> TCP 是面向连接的协议。</h3>
</div>
</body></html>
"""
qs = parse_questions_html(SAMPLE)
check("解析出 3 题", len(qs) == 3, str(len(qs)))
if len(qs) == 3:
    check("q1 类型 single", qs[0].qtype == "single", qs[0].qtype)
    check("q1 4 个选项", len(qs[0].options) == 4, str(qs[0].options))
    check("q1 选项文本", qs[0].options[1][1] == "def", qs[0].options[1][1])
    check("q2 类型 multiple", qs[1].qtype == "multiple", qs[1].qtype)
    check("q3 类型 judge", qs[2].qtype == "judge", qs[2].qtype)
    check("题干已去掉题号", not qs[0].stem.startswith("1."), qs[0].stem)

print("== 5. AI 答案归一化 ==")
answerer = AIAnswerer(cfg)
q1 = Question(qid="1", qtype="single", stem="x", options=[("A", "a"), ("B", "b"), ("C", "c"), ("D", "d")])
check("单选去多余", answerer._normalize(q1, "B 因为...") == "B", answerer._normalize(q1, "B 因为..."))
q2 = Question(qid="2", qtype="multiple", stem="x", options=[("A", "a"), ("B", "b"), ("C", "c"), ("D", "d")])
check("多选排序去重", answerer._normalize(q2, "D,A,D") == "AD", answerer._normalize(q2, "D,A,D"))
q3 = Question(qid="3", qtype="judge", stem="x")
check("判断归一", answerer._normalize(q3, "√") == "正确", answerer._normalize(q3, "√"))
check("JSON 提取", AIAnswerer._extract_json('好的```json\n{"answer":"A","confidence":0.9}\n```') is not None)
check("JSON 提取裸对象", AIAnswerer._extract_json('{"answer":"A"}') == {"answer": "A"})
check("置信度百分比换算", abs(AIAnswerer._to_float(90, 0) - 0.9) < 1e-6)

print("== 6. 提交报文 ==")
from superstar.ai import Answer  # noqa: E402

ans = [
    Answer(question=q1, value="B", confidence=0.9, source="ai", accepted=True),
    Answer(question=q2, value="", confidence=0.2, source="ai", accepted=False),
    Answer(question=q3, value="正确", confidence=0.8, source="ai", accepted=True),
]
body = build_submit_payload(ans)
check("只收达标题", len(body["pairs"]) == 2, str(body["pairs"]))
check("json 格式", '"1": "B"' in body["json"], body["json"])
check("flat 格式", body["flat"].get("answer[0]") == "B", str(body["flat"]))

print("== 7. 选项归一（防止脏选项进 AI）==")
from superstar.quiz import normalize_options  # noqa: E402

# 新版 JS 输出的形状：{k,v}
new_shape = normalize_options([
    {"k": "A", "v": "数量性"}, {"k": "B", "v": "总体性"},
    {"k": "C", "v": "具体性"}, {"k": "D", "v": "差异性"},
])
check("新形状 4 项", len(new_shape) == 4, new_shape)
check("字母 A-D", "".join(k for k, _ in new_shape) == "ABCD", new_shape)
check("文本无字母残留", new_shape[0][1] == "数量性", new_shape[0][1])

# 字符串形状（兼容旧页面/href 兜底）
str_shape = normalize_options(["A、逻辑性审核", "B、准确性审核", "C、适用性审核"])
check("字符串 3 项", [k for k, _ in str_shape] == ["A", "B", "C"], str_shape)
check("字符串文本", str_shape[1][1] == "准确性审核", str_shape[1][1])

# 旧实现的污染形状：重复字母 + 只有字母的假选项，必须被丢掉，
# 而且丢掉假选项后，真正的 B 还能补回来。
dirty = normalize_options([{"k": "A", "v": "数量性"}, {"k": "B", "v": "A"},
                           {"k": "B", "v": "总体性"}, {"k": "D", "v": "B"}])
check("单字母假选项被丢弃", [k for k, _ in dirty] == ["A", "B"], dirty)
check("真选项补回 B", dict(dirty).get("B") == "总体性", dirty)

print("== 8. 作业剩余时间 / 配置开关 ==")
from superstar.homework import parse_remaining_hours  # noqa: E402

check("剩余276小时47分钟", abs((parse_remaining_hours("… 剩余276小时47分钟") or 0) - 276.78) < 0.1)
check("剩余3天2小时", parse_remaining_hours("剩余3天2小时") == 74)
check("剩余40分钟", abs((parse_remaining_hours("剩余40分钟") or 0) - 0.667) < 0.01)
check("已截止", parse_remaining_hours("已截止") == 0)
check("没写剩余时间", parse_remaining_hours("待批阅 智能分析") is None)
check("答题通道路由", cfg.quiz.engine in {"browser", "requests"}, cfg.quiz.engine)
# config.ini 里 double_check=true 且 verify_rounds=0 时，应折算成 1 轮复核
check("double_check 会落到 verify_rounds", cfg.ai.verify_rounds >= 1, cfg.ai.verify_rounds)
check("min_score_ratio 读到", 0 < cfg.homework.min_score_ratio <= 1, cfg.homework.min_score_ratio)

print("== 9. items -> Question（模拟新区块输出）==")
from superstar.quiz import questions_from_items  # noqa: E402

SIM = [
    {"id": "405843386", "type": "填空题", "stem": "变动成本法于20世纪30年代起源于____，最初用于企业内部管理。",
     "opts": [], "score": 20},
    {"id": "405843387", "type": "判断题", "stem": "变动成本法最初起源于19世纪的英国，主要用于企业对外财务报告编制。",
     "opts": [{"k": "A", "v": "对"}, {"k": "B", "v": "错"}], "score": 20},
    {"id": "405843388", "type": "判断题", "stem": "变动成本法20世纪30年代起源于美国，最初用于企业内部管理。",
     "opts": [{"k": "A", "v": "对"}, {"k": "B", "v": "错"}], "score": 20},
    {"id": "405843389", "type": "简答题", "stem": "请简述变动成本法将固定制造费用作为期间成本处理的理论依据。",
     "opts": [], "score": 20},
    {"id": "405843390", "type": "多选题", "stem": "下列关于变动成本法理论依据的表述中，正确的有（）。",
     "opts": [{"k": "A", "v": "固定制造费用与生产能力相关"}, {"k": "B", "v": "固定制造费用不受产量影响"},
              {"k": "C", "v": "固定制造费用应计入当期损益"}, {"k": "D", "v": "固定制造费用应计入产品成本"},
              {"k": "E", "v": "固定制造费用应按产量分摊"}], "score": 20},
]
qs_sim = questions_from_items(SIM)
check("5 题", len(qs_sim) == 5, len(qs_sim))
check("q1 填空", qs_sim[0].qtype == "fill", qs_sim[0].qtype)
check("q2 判断", qs_sim[1].qtype == "judge", qs_sim[1].qtype)
check("q2 选项 2 个", [k for k, _ in qs_sim[1].options] == ["A", "B"], qs_sim[1].options)
check("q2 选项文本", dict(qs_sim[1].options)["A"] == "对", qs_sim[1].options)
check("q5 多选", qs_sim[4].qtype == "multiple", qs_sim[4].qtype)
check("q5 选项 A-E", [k for k, _ in qs_sim[4].options] == list("ABCDE"), qs_sim[4].options)
check("题分读到", qs_sim[4].score == 20, qs_sim[4].score)

print("== 10. OCR 文本清洗（别把卷头写进题干）==")
from superstar.quiz import _clean_ocr  # noqa: E402

ocr_bad = "作业暂时保存提交2026年秋季学期知识测试题题量:60满分：100作答时间：11-02 15:48至2027-01-02 16:48一.单选题（83分）1. (单选题)《习近平法治思想学习纲要》指出，习近平法治思想是( )最新成果。"
ocr_ok = _clean_ocr(ocr_bad)
check("卷头被切掉", "题量" not in ocr_ok and "作答时间" not in ocr_ok, ocr_ok)
check("题干保留", ocr_ok.startswith("(单选题)") or "习近平法治思想" in ocr_ok, ocr_ok)
# 只有卷头、连题目锚点都没有 → 整段作废（调用方会保留原 DOM 题干）
check("纯卷头作废", _clean_ocr("题量:5 满分：100 作答时间:10-13 12:00") == "",
      _clean_ocr("题量:5 满分：100 作答时间:10-13 12:00"))
check("正常 OCR 不受影响", _clean_ocr("1.(单选题) 下列哪个是关键字？ A. list B. def") != "")

print("== 12. 验证码（手动输入链路）==")
from superstar import captcha as cap  # noqa: E402


class _Resp:
    def __init__(self, status: int, text: str):
        self.status_code = status
        self.text = text


class _Sess:
    def __init__(self, resp: _Resp):
        self.resp = resp

    def post(self, *a, **k):
        return self.resp


check("输入清洗", cap._normalize_code(" ab-cd! ") == "abcd", cap._normalize_code(" ab-cd! "))
check("输入裁剪长度", len(cap._normalize_code("abcdefgh")) == 6)
check("302 视为通过", cap._submit(_Sess(_Resp(302, "")), "", "abcd") is True)
check("200 空响应视为通过", cap._submit(_Sess(_Resp(200, "")), "", "abcd") is True)
check("200 但提示「验证码错误」判失败",
      cap._submit(_Sess(_Resp(200, "验证码错误")), "", "abcd") is False)
check("500 判失败", cap._submit(_Sess(_Resp(500, "err")), "", "abcd") is False)
# 保存路径必须每次都不同，否则看图程序不刷新，用户看到旧图
p1 = cap.CAPTCHA_DIR / f"s1-{time.time_ns()}.png"
p2 = cap.CAPTCHA_DIR / f"s2-{time.time_ns()}.png"
check("验证码图路径唯一", str(p1) != str(p2))
# 404/410 = 图过期，不是"输错了"：要能区分出来（实机 3 小时才输入就是这个 404）
_ok, _st = cap._post_code(_Sess(_Resp(404, "")), "", "abcd")
check("404 判为过期", _ok is False and _st == "expired", _st)
_ok, _st = cap._post_code(_Sess(_Resp(302, "")), "", "abcd")
check("302 判为通过", _ok is True and _st == "ok", _st)
print("== 13. 报告统计口径 ==")
from superstar.api import Chapter  # noqa: E402
from superstar.runner import CourseReport  # noqa: E402
from superstar.tasks import ChapterResult, TaskStat  # noqa: E402

rep = CourseReport(title="T", key="1:2")
cr = ChapterResult(chapter=Chapter(knowledge_id="1", title="ch"))
cr.stats = [
    TaskStat(kind="quiz", title="q1", ok=True, submitted=True, note="提交=True；页面=已提交"),
    TaskStat(kind="quiz", title="q2", ok=False, blocked=True, note="已阻止提交"),
    TaskStat(kind="quiz", title="q3", ok=True, note="只填不交"),
    TaskStat(kind="video", title="v", ok=True),
]
rep.merge(cr)
check("quiz_done 计 2", rep.quiz_done == 2, rep.quiz_done)
check("quiz_submitted 认字段不认文案", rep.quiz_submitted == 1, rep.quiz_submitted)
check("video_done 计 1", rep.video_done == 1, rep.video_done)
check("失败只记真失败", len(rep.failed) == 1, rep.failed)

print()
print("失败项:", FAIL)
sys.exit(1 if FAIL else 0)

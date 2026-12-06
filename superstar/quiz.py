"""测验解析与作答。

流程：拉取测验页 -> 解析题目（HTML 或 JSON 两种来源）-> AI 逐题作答
-> 按 accuracy 阈值过滤 -> 组提交报文 -> 提交 -> 记录分数。

题目结构在不同页面版本里差异很大，所以解析器是多套选择器 + 正则兜底。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any

from lxml import html as lxml_html

from .ai import AIAnswerer, Answer, Question
from .api import ChaoxingAPI, Chapter, Course
from .config import Config
from .logger import get

log = get("quiz")

_OPT_SPLIT = re.compile(r"^([A-Za-z])[\s、.．:：)）]\s*(.*)$", re.S)

_TYPE_RULES: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"多选|多项选择|不定项"), "multiple"),
    (re.compile(r"单选|单项选择"), "single"),
    (re.compile(r"判断"), "judge"),
    (re.compile(r"填空"), "fill"),
    (re.compile(r"简答|问答|论述|名词解释|计算|分析|案例"), "short"),
]


def detect_type(text: str, option_count: int = 0) -> str:
    for pat, t in _TYPE_RULES:
        if pat.search(text or ""):
            return t
    if option_count == 2:
        return "judge"
    if option_count >= 2:
        return "single"
    if option_count == 0:
        return "fill"
    return "unknown"


@dataclass
class QuizResult:
    total: int = 0
    answered: int = 0
    accepted: int = 0
    skipped: int = 0
    submitted: bool = False
    saved: bool = False          # 只存了草稿（暂时保存）
    blocked: bool = False        # 被 min_score_ratio 等策略主动拦截，没有提交
    already: bool = False        # 之前已经交过
    score: str = ""
    answers: list[Answer] = field(default_factory=list)
    message: str = ""


# ====================================================================== 通用 ====
def normalize_options(raw: Any) -> list[tuple[str, str]]:
    """把 JS / JSON 传来的选项统一成 [(字母, 文本)]。

    为什么要有这个函数：
        页面抓下来的选项可能是 {k,v} 对象、可能是 "A. 文本" 字符串，
        还可能因为选择器命中重叠而重复。这里统一做三件事：
          1. 字母取出来、大写、只留一位；
          2. 同一个字母只保留第一条（重复的直接丢，避免 ("B","A") 这种垃圾）；
          3. 没有字母的按 A/B/C… 顺序补。
    """
    out: list[tuple[str, str]] = []
    seen: set[str] = set()
    for o in raw or []:
        k = v = ""
        if isinstance(o, dict):
            k = str(o.get("k") or o.get("letter") or o.get("key") or "")
            v = str(o.get("v") or o.get("text") or o.get("value") or "")
        elif isinstance(o, (list, tuple)) and len(o) >= 2:
            k, v = str(o[0]), str(o[1])
        else:
            s = str(o or "").strip()
            m = _OPT_SPLIT.match(s)
            if m:
                k, v = m.group(1), m.group(2)
            else:
                v = s
        k = re.sub(r"[^A-Za-z]", "", k).upper()[:1]
        v = re.sub(r"\s+", " ", v or "").strip()
        if not v:
            continue
        # 整个「选项文本」只有一个字母 = 那是选项字母本身，不是选项内容。
        # 旧版选择器把容器和字母 span 各抓一次，产生的正是这种东西。
        if len(v) == 1 and v.isascii() and v.isalpha():
            continue
        if not k or k in seen:
            if k and k in seen:
                continue      # 同字母的第二条 = 选择器命中重叠，丢掉
            k = next((chr(65 + i) for i in range(26) if chr(65 + i) not in seen), "")
        if not k:
            continue
        seen.add(k)
        out.append((k, v[:200]))
    return out


# ====================================================================== 解析 ====
def _clean(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text or "")
    text = text.replace("\xa0", " ").replace("&nbsp;", " ")
    return re.sub(r"\s+", " ", text).strip()


def _parse_options(node: Any) -> list[tuple[str, str]]:
    """从题目节点里抽选项。兼容 ul/li、div.option、label 多种结构。"""
    texts: list[str] = []

    # 结构化
    for xp in (
        './/*[contains(@class,"mark_letter")]//li//text()',
        './/*[contains(@class,"option")]//text()',
        './/label[contains(@class,"option")]//text()',
        './/div[contains(@class,"answerList")]//text()',
    ):
        found = [t for t in node.xpath(xp) if _clean(t)]
        if len(found) >= 2 and len(found) > len(texts):
            texts = found

    if not texts:
        # 兜底：A、xxx 形式的行
        raw = _clean(node.xpath("string(.)"))
        chunks = re.split(r"(?=[A-Za-z][、.．:：)）])", raw)
        texts = [c.strip() for c in chunks[1:] if c.strip()]

    options: list[tuple[str, str]] = []
    for t in texts:
        t = _clean(t)
        if not t:
            continue
        m = _OPT_SPLIT.match(t)
        if m:
            key, val = m.group(1).upper(), m.group(2).strip()
        else:
            key, val = chr(ord("A") + len(options)), t
        if len(key) == 1 and key not in [k for k, _ in options]:
            options.append((key, val[:200]))
    return options


def parse_questions_html(page: str) -> list[Question]:
    out: list[Question] = []
    if not page:
        return out
    try:
        doc = lxml_html.fromstring(page)
    except Exception:  # noqa: BLE001
        doc = None

    nodes: list[Any] = []
    if doc is not None:
        for xp in (
            '//div[contains(@class,"questionLi")]',
            '//div[contains(@class,"TiMu")]',
            '//div[contains(@class,"question-item")]',
            '//li[contains(@class,"question")]',
            '//div[@data-questionid]',
        ):
            nodes = doc.xpath(xp)
            if nodes:
                break

    if not nodes:
        # 纯正则兜底：按「数字.」切题
        blocks = re.split(r'(?=<(?:div|li|p)[^>]*>\s*(?:<[^>]+>\s*)*\d+[、.．])', page)
        for i, b in enumerate(blocks[1:], 1):
            q = _question_from_text(_clean(b), qid=str(i))
            if q and q.stem:
                out.append(q)
        return out

    for i, node in enumerate(nodes):
        qid = (
            node.get("data-questionid")
            or node.get("data")
            or node.get("questionid")
            or node.get("id")
            or str(i + 1)
        )
        qid = re.sub(r"\D", "", str(qid)) or str(i + 1)

        head = " ".join(
            _clean(t)
            for t in node.xpath(
                './/*[contains(@class,"mark_name") or contains(@class,"question-title")'
                ' or contains(@class,"stem") or contains(@class,"title")]//text()'
            )
        )
        whole = _clean(node.xpath("string(.)"))
        stem_src = head or whole
        if not stem_src:
            continue
        options = _parse_options(node)
        qtype = detect_type(whole[:60] + " " + head[:60], len(options))
        stem = re.sub(r"^\s*\d+[、.．]\s*", "", stem_src)
        stem = re.sub(r"^[（(【\[](?:单选题|多选题|判断题|填空题|简答题|论述题)[）)】\]]\s*", "", stem)
        out.append(
            Question(
                qid=qid,
                qtype=qtype,
                stem=stem[:600],
                options=options,
                raw={"html": node.text_content()[:1200] if hasattr(node, "text_content") else ""},
            )
        )
    log.debug("HTML 解析到 %d 题", len(out))
    return out


def _question_from_text(text: str, qid: str) -> Question | None:
    options = _parse_options_from_text(text)
    stem = re.split(r"(?=[A-Za-z][、.．:：)）])", text)[0]
    stem = re.sub(r"^\s*\d+[、.．]\s*", "", stem).strip()
    if not stem:
        return None
    return Question(qid=qid, qtype=detect_type(text[:80], len(options)), stem=stem[:600], options=options)


def _parse_options_from_text(text: str) -> list[tuple[str, str]]:
    chunks = re.split(r"(?=[A-Za-z][、.．:：)）])", text)
    out: list[tuple[str, str]] = []
    for c in chunks[1:]:
        m = _OPT_SPLIT.match(c.strip())
        if m:
            out.append((m.group(1).upper(), _clean(m.group(2))[:200]))
    return out


def parse_questions_json(data: dict[str, Any]) -> list[Question]:
    """兼容 getWork / getQuestion JSON：questionList[].{id, name, type, options}"""
    out: list[Question] = []
    items: list[Any] = []
    for key in ("questionList", "questions", "data", "list", "questionArray"):
        v = data.get(key)
        if isinstance(v, list) and v:
            items = v
            break
        if isinstance(v, dict):
            for k2 in ("questionList", "questions", "list"):
                if isinstance(v.get(k2), list):
                    items = v[k2]
                    break
    for i, it in enumerate(items):
        if not isinstance(it, dict):
            continue
        qid = str(it.get("id") or it.get("questionId") or it.get("qid") or i + 1)
        stem = _clean(str(it.get("name") or it.get("title") or it.get("stem") or it.get("questionName") or ""))
        tname = str(it.get("type") or it.get("questionType") or it.get("typeName") or "")
        opts: list[tuple[str, str]] = []
        raw_opts = it.get("options") or it.get("optionList") or it.get("answers") or []
        if isinstance(raw_opts, str):
            raw_opts = _parse_options_from_text(raw_opts)
        for j, o in enumerate(raw_opts):
            if isinstance(o, dict):
                k = str(o.get("key") or o.get("name") or o.get("option") or chr(65 + j)).strip().upper()[:1]
                v = _clean(str(o.get("value") or o.get("content") or o.get("text") or ""))
            else:
                k, v = chr(65 + j), _clean(str(o))
            if k:
                opts.append((k, v[:200]))
        if not stem:
            continue
        out.append(Question(qid=qid, qtype=detect_type(tname, len(opts)), stem=stem[:600], options=opts, raw=it))
    log.debug("JSON 解析到 %d 题", len(out))
    return out


def parse_any(payload: dict[str, Any]) -> list[Question]:
    page = payload.get("html") or ""
    qs = parse_questions_html(page)
    if qs:
        return qs
    js = payload.get("json")
    if isinstance(js, dict):
        return parse_questions_json(js)
    return []


def questions_from_items(items: list[dict[str, Any]]) -> list[Question]:
    """把 JS_WORK_PICK 抓到的 items 转成 Question。

    quiz 和 homework 共用这一份，避免两边各写一套解析然后慢慢跑偏。
    items 里每条形如：
        {id, type, stem, opts:[{k,v}], imgs:[...], rect:{...}, score}
    """
    out: list[Question] = []
    for i, it in enumerate(items, 1):
        if not isinstance(it, dict):
            continue
        stem = str(it.get("stem") or "").strip()
        if not stem:
            continue
        opts = normalize_options(it.get("opts"))
        out.append(
            Question(
                qid=str(it.get("id") or i),
                qtype=detect_type(str(it.get("type") or "") + " " + stem, len(opts)),
                stem=stem[:600],
                options=opts,
                images=list(it.get("imgs") or []),
                rect=it.get("rect"),
                score=float(it.get("score") or 0),
            )
        )
    return out


# ====================================================================== 作答 ====
_REVIEW_JS = r"""(()=>{
  const t=document.body?document.body.innerText:'';
  const marks=/我的答案\s*[:：]|正确答案\s*[:：]|答案解析\s*[:：]/.test(t);
  const boxes=document.querySelectorAll('.answerBg, .answerBg2').length;
  return JSON.stringify({marks:marks, boxes:boxes});
})()"""


def review_state(player: Any, ctx: int | None) -> tuple[bool, int]:
    """页面是不是「答案回顾/已提交」视图：(有答案标记, 可点选项框数量)。

    只看文案不够：真正的作答页也可能出现「我的答案」占位；
    只看选项框也不够：有的题型本来就没有 answerBg。
    两个条件一起用才准：有答案标记 + 一个可点选项都没有 = 已交过。
    """
    raw = player.eval_in_ctx(ctx, _REVIEW_JS, 12) if ctx else player._eval(_REVIEW_JS, 12)
    try:
        data = json.loads(raw) if raw else {}
    except ValueError:
        data = {}
    if not isinstance(data, dict):
        data = {}
    return bool(data.get("marks")), int(data.get("boxes") or 0)


def answer_questions(
    questions: list[Question],
    answerer: AIAnswerer,
    cfg: Config,
    player: Any = None,
    shots: dict[int, str] | None = None,
    vision: Any = None,
    reviewer: Any = None,
) -> list[Answer]:
    """逐题作答。

    分流规则：
      - 带图的题 -> 独立的图片识别接口（vision.py）；没配置就跳过
      - 纯文字题 -> 文本 AI（ai.py）
    """
    shots = shots or {}
    results: list[Answer] = []
    pending: list[tuple[Answer, Any]] = []
    for idx, q in enumerate(questions, 1):
        if q.has_image:
            shot = shots.get(idx - 1, "")
            if vision is not None and getattr(vision, "usable", False):
                ans = vision.answer(q, shot)
                if ans.value and ans.confidence >= cfg.ai.accuracy:
                    ans.accepted = True
            else:
                miss = getattr(getattr(cfg, "vision", None), "missing", [])
                ans = Answer(
                    question=q,
                    value="",
                    confidence=0.0,
                    source="none",
                    reason="未配置图片识别接口（缺 " + "/".join(miss) + "），跳过" if miss else "未配置图片识别接口，跳过",
                )
        else:
            ans = answerer.answer(q)
        # 低置信但 AI 给了答案的客观题：照样填。
        # 空着 = 必 0 分；填错也是 0 分，但 AI 首选答对的概率远高于随机，
        # 所以「不空题」比「严格阈值」更划算（用户实测空题率高）。
        if (not ans.accepted) and ans.value and q.qtype in ("single", "multiple", "judge"):
            ans.accepted = True
            ans.reason = (ans.reason + "；低置信仍采纳，避免空题").strip("；")
            ans.source = "low-conf"

        results.append(ans)
        if reviewer is not None and q.qtype in ("single", "multiple", "judge"):
            try:
                pending.append((ans, reviewer.check_async(q, ans)))
            except Exception as exc:  # noqa: BLE001
                log.debug("提交复查失败（%s）: %s", q.qid, exc)
        flag = "✔" if ans.accepted else "✖"
        tag = " [图]" if q.has_image else ""
        log.info(
            "[%d/%d] %s%s %s -> %s  %.2f (%s)",
            idx, len(questions), flag, tag, q.stem[:40], ans.value or "跳过", ans.confidence, ans.source,
        )

    # 等复查线程的结果：有改判就覆盖（做题线程已经继续做后面的题了，这里是收尾）
    for ans, fut in pending:
        try:
            rev = fut.result(timeout=180)
        except Exception:  # noqa: BLE001
            continue
        if rev is None or not getattr(rev, "value", ""):
            continue
        if rev.value != ans.value or not ans.value:
            log.info("采纳复查（%s）：%r -> %r", ans.question.qid, ans.value or "-", rev.value)
            ans.value = rev.value
            ans.confidence = getattr(rev, "confidence", 0.0)
            ans.source = "review"
            ans.accepted = True
    return results


def ocr_questions(questions: list[Question], player: Any, cfg: Config) -> dict[int, str]:
    """给每道题截图并 OCR，用干净文本替换被字体混淆的题干。返回 {题序: 截图base64}。"""
    shots: dict[int, str] = {}
    if player is None or not cfg.ai.ocr_enabled:
        log.warning("题目文本来自 DOM；若命中 font-cxsecret 会变成乱码，建议开启 [ai] ocr_enabled")
        return shots
    from .ocr import get_ocr

    engine = get_ocr(cfg.ai.ocr_enabled)
    if not engine.enabled:
        return shots

    for i, q in enumerate(questions):
        try:
            b64 = player.screenshot_question(i)
        except Exception as exc:  # noqa: BLE001
            log.debug("第 %d 题截图失败: %s", i + 1, exc)
            continue
        if not b64:
            continue
        shots[i] = b64
        text = engine.recognize(b64)
        if not text:
            continue
        cleaned = _clean_ocr(text)
        stem, opts = _split_ocr(cleaned)
        if len(opts) >= 2 and stem and len(stem) >= 4:
            # 题干和选项一起用 OCR 的干净文本覆盖（DOM 里是混淆字形）
            q.stem = stem[:1500]
            q.options = opts
            q.raw["ocr"] = True
            q.raw["ocr_options"] = True
            log.debug("第 %d 题 OCR 覆盖题干+选项 %d 项: %s", i + 1, len(opts), stem[:40])
        elif stem and len(stem) >= 4:
            # 选项没切出来也要覆盖题干：宁可题干是 OCR 的、选项用 DOM 的字母，
            # 也比把混淆字形喂给 AI 强（12-04 微生物学就是这样把答案答歪的）。
            q.stem = stem[:1500]
            q.raw["ocr"] = True
            log.warning("第 %d 题只 OCR 到题干，选项仍用 DOM（可能混淆）: %s", i + 1, stem[:30])
        elif len(cleaned) >= max(8, int(len(q.stem) * 0.5)):
            log.debug("第 %d 题 OCR: %s", i + 1, cleaned[:60])
            q.stem = cleaned[:1500]
            q.raw["ocr"] = True
    return shots


_OCR_HEADER = re.compile(
    r"题量\s*[:：]?\s*\d|满分\s*[:：]?\s*\d|作答时间|作业暂时保存|智能分析"
    r"|我的答案\s*[:：]|正确答案\s*[:：]|答案解析\s*[:：]"
)
_OCR_ANCHOR = re.compile(
    r"\d{1,3}\s*[.、．]\s*[（(【]\s*(?:单选题|多选题|判断题|不定项|填空题|简答题|论述题"
    r"|名词解释|计算题|分析题|案例|多项选择|单项选择)"
)


_OCR_OPT_RE = re.compile(r"([A-E])\s*[O0]?\s*[、.．:：]?\s*(?=[\u4e00-\u9fa5])")


def _split_ocr(text: str) -> tuple[str, list[tuple[str, str]]]:
    """把 OCR 文本切成「题干 + 选项」。

    学习通的 font-cxsecret 只混淆 DOM 文本，屏幕上是正常字形，
    所以 OCR 出来的选项才是真选项：
        【单选题】1999年5月7日午夜…大使馆 A 华约 B 北约 C 北美联合组织 D 欧洲共同体
    不这么做，AI 看到的是「A.嶭约 B.嶮约」，只能瞎猜（实测就把「北约」答成了 A）。
    """
    text = text or ""
    marks = [(m.start(), m.end(), m.group(1)) for m in _OCR_OPT_RE.finditer(text)]
    if len(marks) < 2:
        return text.strip(), []
    opts: list[tuple[str, str]] = []
    for i, (_s, e0, letter) in enumerate(marks):
        end = marks[i + 1][0] if i + 1 < len(marks) else len(text)
        seg = text[e0:end].strip()
        seg = re.sub(r"[O0\s、.．:：]+$", "", seg).strip()
        if seg:
            opts.append((letter, seg[:120]))
    letters = [k for k, _ in opts]
    if len(opts) < 2 or len(set(letters)) != len(letters):
        return text.strip(), []
    stem = re.sub(r"[O0\s、.．:：]+$", "", text[: marks[0][0]].strip())
    return stem, opts


def _clean_ocr(text: str) -> str:
    """去掉答题框工具栏和卷头带来的噪声，只留题干主体。

    第 1 题的截图常常把整张卷子的卷头（题量/满分/作答时间）一起截进来，
    这类文本一旦覆盖掉本来干净的 DOM 题干，就会把卷头写进题库 key
    （下次命中直接给出卷头对应的错误答案），所以这里必须挡掉。
    """
    for junk in ("上传附件", "[填空题]", "(填空题)", "【填空题】"):
        text = text.replace(junk, "")
    # 答题框区域从「第一空：」「第二空：」开始，后面都是编辑器的图标噪声
    text = re.split(r"第[一二三四五六七八九十]空\s*[：:]", text)[0]
    # 去掉残留的单字碎片（OCR 把图标识别成「国」「回」「力」这类）
    text = re.sub(r"(?<=[\u4e00-\u9fa5])(国可|国回|力回鸟|回白)(?=[\u4e00-\u9fa5])", "", text)
    text = re.sub(r"\s+", " ", text).strip()

    # 卷头污染：从第一个「题号.(题型)」处切；切不到就整段作废，保留原 DOM 题干
    m = _OCR_ANCHOR.search(text)
    if m and m.start() > 0:
        text = text[m.start():]
    elif m is None and _OCR_HEADER.search(text):
        return ""
    text = re.sub(r"^\s*\d{1,3}\s*[.、．]\s*", "", text)
    return text.strip()


def build_submit_payload(answers: list[Answer]) -> dict[str, Any]:
    """学习通两套提交格式都生成，提交层依次尝试。"""
    pairs = [
        {"question_id": a.question.qid, "answer": a.value, "type": a.question.qtype}
        for a in answers
        if a.accepted and a.value
    ]
    flat: dict[str, str] = {}
    for i, p in enumerate(pairs):
        flat[f"answer[{i}]"] = p["answer"]
        flat[f"answerwqbid[{i}]"] = p["question_id"]
    return {
        "pairs": pairs,
        "json": json.dumps({p["question_id"]: p["answer"] for p in pairs}, ensure_ascii=False),
        "flat": flat,
    }


def run_quiz(
    api: ChaoxingAPI,
    answerer: AIAnswerer,
    cfg: Config,
    course: Course,
    chapter: Chapter,
    work_id: str,
    title: str = "",
) -> QuizResult:
    res = QuizResult()
    log.info("开始测验《%s》 id=%s", title or (chapter.title if chapter else "未命名"), work_id)

    payload: dict[str, Any] = {}
    try:
        payload = api.fetch_work(course, work_id)
    except Exception as exc:  # noqa: BLE001
        res.message = f"拉取测验失败: {exc}"
        log.warning(res.message)
        return res

    questions = parse_any(payload)
    res.total = len(questions)
    if not questions:
        res.message = "未解析到题目（页面结构可能变化，用 --dump-quiz 保存页面排查）"
        log.warning(res.message)
        return res

    answers = answer_questions(questions, answerer, cfg)
    res.answers = answers
    res.answered = sum(1 for a in answers if a.value)
    res.accepted = sum(1 for a in answers if a.accepted and a.value)
    res.skipped = res.total - res.accepted

    if not res.accepted:
        res.message = "没有达到准确率阈值的题目，未提交"
        log.warning(res.message)
        return res

    if cfg.runtime.dry_run:
        res.message = f"[演练] 应提交 {res.accepted}/{res.total} 题: {build_submit_payload(answers)['pairs']}"
        log.info(res.message)
        return res

    if not cfg.quiz.auto_submit:
        res.message = "auto_submit=false，只作答不提交"
        log.info(res.message)
        return res

    body = build_submit_payload(answers)
    attempts = 1 + max(0, cfg.quiz.submit_retry)
    for i in range(attempts):
        try:
            js = api.submit_work(course, work_id, body["pairs"])
            log.debug("提交返回: %s", js)
            ok = _submit_ok(js)
            if ok:
                res.submitted = True
                res.score = _extract_score(js)
                res.message = f"提交成功 {res.accepted}/{res.total} 题" + (f" 得分 {res.score}" if res.score else "")
                log.info(res.message)
                return res
            res.message = f"提交失败: {js}"
        except Exception as exc:  # noqa: BLE001
            res.message = f"提交异常: {exc}"
        log.warning("第 %d 次提交未成功: %s", i + 1, res.message)
    return res


def _as_items(raw: str) -> dict[str, Any]:
    try:
        data = json.loads(raw) if raw else {}
    except ValueError:
        data = {}
    return data if isinstance(data, dict) else {}


def _no_items_message(player: Any, where: str) -> str:
    if player.page_face_required():
        return "本课需要先在手机 APP 完成人脸采集，网页端无法继续"
    if player.page_blocked():
        return f"{where}被风控拦到验证页，需要先过验证码"
    return f"{where}里没有找到题目节点"


def run_quiz_browser(
    player: Any,
    api: ChaoxingAPI,
    answerer: AIAnswerer,
    cfg: Config,
    course: Course,
    chapter: Chapter,
    work_id: str,
    title: str = "",
    quiz_url: str = "",
    reviewer: Any = None,
) -> QuizResult:
    """浏览器内完成章节测验：取题 -> AI 作答 -> 填 DOM ->（按配置）提交。

    quiz_url 非空 = 直接打开这个测验页（章节测验常常在第二页卡片里，
    从章节页翻页拿到的就是它），题目就在主文档，不用再找 iframe。
    题目带 font-cxsecret 混淆，所以整条链路都走浏览器。
    """
    import time as _t

    from .browser import JS_WORK_PICK

    res = QuizResult()
    log.info("处理章节测验《%s》 workid=%s", title or chapter.title, work_id)

    ctx: int | None = None
    data: dict[str, Any] = {}

    if quiz_url:
        t0 = _t.time()
        log.info("  → 打开测验页: %s", quiz_url[:90])
        try:
            player._navigate(quiz_url)
        except Exception as exc:  # noqa: BLE001
            res.message = f"打开测验页失败: {exc}"
            log.warning(res.message)
            return res
        log.info("  → 已打开（%.1fs），等页面渲染…", _t.time() - t0)
        _t.sleep(8)
        log.info("  → 处理验证码/弹层")
        player.inline_captcha()
        player.dismiss_overlays()
        _t.sleep(2)
        log.info("  → 抓题干（%.1fs）", _t.time() - t0)
        data = _as_items(player._eval(JS_WORK_PICK, 25))
        log.info("  → 抓到题目 %d 个", len(data.get("items") or []))
        if not (data.get("items") or []):
            try:
                data = player.extract_work(quiz_url)
            except Exception as exc:  # noqa: BLE001
                log.debug("直连测验页提取失败: %s", exc)
    else:
        try:
            player._navigate(api.study_url(course, chapter))
        except Exception as exc:  # noqa: BLE001
            res.message = f"打开章节失败: {exc}"
            log.warning(res.message)
            return res
        _t.sleep(cfg.video.load_timeout / 3 + 10)
        player.inline_captcha()
        player.dismiss_overlays()
        ctx = player.find_frame_ctx("doHomeWorkNew", timeout=15)
        if not ctx:
            # 有的章节页默认停在别的任务点上，测验 iframe 不会自动加载：
            # 点一下测验卡片再找一次（找不到就算了，下面还有整页兜底）
            if player.open_work_card(work_id):
                _t.sleep(6)
                ctx = player.find_frame_ctx("doHomeWorkNew", timeout=25)
        raw = player.eval_in_ctx(ctx, JS_WORK_PICK, 25) if ctx else ""
        data = _as_items(raw)
        if not (data.get("items") or []):
            try:
                data = player.extract_work(api.study_url(course, chapter))
            except Exception as exc:  # noqa: BLE001
                log.debug("回退提取失败: %s", exc)

    items = data.get("items") or []
    dropped = int(data.get("dropped") or 0)
    if dropped:
        log.warning("有 %d 个题目节点没提到题干（卷头/容器节点），已跳过", dropped)
    if not items:
        res.message = _no_items_message(player, "测验页" if quiz_url else "章节页")
        log.warning(res.message)
        return res

    return _finish_quiz(player, api, answerer, cfg, course, chapter, work_id,
                        title, res, items, ctx)


def _finish_quiz(player, api, answerer, cfg, course, chapter, work_id,
                 title, res: QuizResult, items: list[dict[str, Any]],
                 ctx: int | None) -> QuizResult:
    """题目已抓到，后面全是「作答 -> 填 -> 交」，直连和 iframe 两条路共用。"""
    import time as _t

    # 已提交过的测验打开的是「答案回顾」页：有「我的答案/正确答案」标记，
    # 而且一个可点的选项框都没有。这种页面不能当新题重做——白填一遍还会记成失败。
    marks, boxes = review_state(player, ctx)
    if marks and boxes == 0:
        res.already = True
        res.message = "该测验已提交过（页面是答案回顾页），跳过"
        log.info(res.message)
        return res

    questions = questions_from_items(items)
    log.info("  → 解析出题目 %d 道", len(questions))
    res.total = len(questions)
    if not questions:
        res.message = "题目节点都在，但题干全为空（页面结构可能变化）"
        log.warning(res.message)
        return res

    # ---------- 字体反混淆（font-cxsecret）----------
    # DOM 里是「病嬿嬾孀」这种假字，直接喂 AI 必错；先用页面自带字体
    # 把字形和标准汉字比对，还原成真字，再走 OCR（OCR 只留作兜底）。
    if "font-cxsecret" in json.dumps(items, ensure_ascii=False):
        try:
            from .fontmap import apply as _fm_apply
            from .fontmap import ensure_mapping

            sample = "".join(q.stem + "".join(t for _, t in q.options) for q in questions)
            log.info("  → 字体反混淆中（首次构建字形缓存可能要 1~2 分钟）…")
            t_fm = _t.time()
            import concurrent.futures as _fut

            with _fut.ThreadPoolExecutor(max_workers=1) as _pool:
                _f = _pool.submit(ensure_mapping, player, getattr(api, "s", None), sample)
                try:
                    mp = _f.result(timeout=150)
                except _fut.TimeoutError:
                    log.warning("字体反混淆超时（>150s），跳过，用原始文本作答")
                    mp = None
            log.info("  → 反混淆完成（%.1fs）", _t.time() - t_fm)
            if mp:
                hit = 0
                for q in questions:
                    before = q.stem
                    q.stem = _fm_apply(mp, q.stem)
                    q.options = [(l, _fm_apply(mp, t)) for l, t in q.options]
                    if q.stem != before:
                        hit += 1
                    q.raw["deobf"] = True
                log.info("字体反混淆：还原 %d 个字形，覆盖 %d 题", len(mp), hit)
                res.message += f"；字体反混淆 {len(mp)} 字"
            else:
                log.warning("字体反混淆没建出映射，退回 OCR")
        except Exception as exc:  # noqa: BLE001
            log.warning("字体反混淆失败: %s", exc)

    # ---- OCR 截图：给 120 秒上限，卡住就跳过（无截图也能靠文本作答） ----
    import concurrent.futures as _cf

    log.info("  → OCR 截图…")
    t_ocr = _t.time()
    shots: list = []
    with _cf.ThreadPoolExecutor(max_workers=1) as _p:
        _f = _p.submit(ocr_questions, questions, player, cfg)
        try:
            shots = _f.result(timeout=120)
        except _cf.TimeoutError:
            log.warning("OCR 截图超时（>120s），跳过，按纯文本作答")
        except Exception as exc:  # noqa: BLE001
            log.warning("OCR 截图失败: %s", exc)
    log.info("  → OCR 完成（%.1fs，截图 %d 张）", _t.time() - t_ocr, len(shots or []))

    from .vision import VisionAnswerer

    # ---- AI 作答：给 300 秒上限，超时按"未作答"结束，别拖到看门狗 ----
    log.info("  → AI 作答中（%d 题）…", len(questions))
    t_ans = _t.time()
    answers: list = []
    with _cf.ThreadPoolExecutor(max_workers=1) as _p:
        _f = _p.submit(answer_questions, questions, answerer, cfg,
                       player=player, shots=shots,
                       vision=VisionAnswerer(cfg), reviewer=reviewer)
        try:
            answers = _f.result(timeout=300)
        except _cf.TimeoutError:
            log.warning("AI 作答超时（>300s），本题跳过")
            res.message = (res.message or "") + "；AI 作答超时"
        except Exception as exc:  # noqa: BLE001
            log.warning("AI 作答失败: %s", exc)
            res.message = (res.message or "") + f"；AI 作答失败: {exc}"
    log.info("  → 作答完成（%.1fs，作答 %d 题）", _t.time() - t_ans,
             sum(1 for a in answers if getattr(a, "value", "")))
    res.answers = answers
    res.answered = sum(1 for a in answers if a.value)
    res.accepted = sum(1 for a in answers if a.accepted and a.value)
    res.skipped = res.total - res.accepted

    draft = cfg.storage.data_dir / "quiz_drafts"
    draft.mkdir(parents=True, exist_ok=True)
    (draft / f"{work_id}.json").write_text(
        json.dumps(
            {
                "work_id": work_id,
                "course": course.key,
                "chapter": chapter.title,
                "questions": [
                    {"qid": q.qid, "type": q.qtype, "stem": q.stem, "options": q.options}
                    for q in questions
                ],
                "answers": [
                    {"qid": a.question.qid, "answer": a.value, "confidence": a.confidence, "source": a.source}
                    for a in answers
                ],
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )

    res.message = (
        f"已提取 {res.total} 题，AI 作答 {res.answered} 题（达标 {res.accepted}）"
    )

    # 填 DOM：选择题点选项，填空/简答写 UEditor
    pairs: list[dict[str, Any]] = []
    text_pairs: list[dict[str, Any]] = []
    for a in answers:
        if not (a.accepted and a.value):
            continue
        q = a.question
        if q.qtype in ("single", "multiple"):
            pairs.append({"qid": q.qid, "letters": list(a.value)})
        elif q.qtype == "judge":
            pairs.append({"qid": q.qid, "letters": [], "match": a.value})
        elif q.qtype == "fill":
            text_pairs.append({"qid": q.qid, "values": [v for v in a.value.split("|||") if v != ""]})
        elif q.qtype == "short":
            text_pairs.append({"qid": q.qid, "values": [a.value]})

    filled = player.fill_answers(pairs, ctx=ctx) if pairs else {"filled": 0}
    if text_pairs:
        # 填空/简答要先点开作答框，UEditor 和隐藏 input 才会被创建
        player.open_text_editors([p["qid"] for p in text_pairs], ctx=ctx)
        _t.sleep(1.5)
        filled_text = player.fill_text_answers(text_pairs, ctx=ctx)
    else:
        filled_text = {"filled": 0}
    total_filled = filled.get("filled", 0) + filled_text.get("filled", 0)
    res.message += f"，已填选择 {filled.get('filled', 0)} 题、填空/简答 {filled_text.get('filled', 0)} 题"

    # ---------- 复查补填 ----------
    # 首轮填不进去的题（AI 有答案但 DOM 没对上 / 答案低于阈值被丢弃），
    # 换一条路径重答一次：跳过题库缓存、走完整 AI 调用（含 verify_rounds 复查），
    # 仍然填不上才走最后的盲选兜底。
    failed = [d for d in (filled.get("details") or []) if not d.get("ok")]
    retry_sel: list[dict[str, Any]] = []
    retry_txt: list[dict[str, Any]] = []
    by_qid = {str(q.qid): q for q in questions}
    for d in failed:
        q = by_qid.get(str(d.get("qid") or ""))
        if q is None:
            continue
        try:
            again = answerer.answer(q, allow_db=False)
        except Exception as exc:  # noqa: BLE001
            log.warning("复查重答失败（%s）: %s", q.qid, exc)
            continue
        if not again.value:
            continue
        if q.qtype in ("single", "multiple"):
            retry_sel.append({"qid": q.qid, "letters": list(again.value)})
        elif q.qtype == "judge":
            retry_sel.append({"qid": q.qid, "letters": [], "match": again.value})
        elif q.qtype == "fill":
            retry_txt.append({"qid": q.qid, "values": [v for v in again.value.split("|||") if v != ""]})
        else:
            retry_txt.append({"qid": q.qid, "values": [again.value]})

    if retry_sel or retry_txt:
        log.warning("复查补填：首轮 %d 题没填上，重新作答 %d 题", len(failed), len(retry_sel) + len(retry_txt))
        if retry_sel:
            filled2 = player.fill_answers(retry_sel, ctx=ctx)
            total_filled += filled2.get("filled", 0)
            res.message += f"，复查补填选择 {filled2.get('filled', 0)} 题"
        if retry_txt:
            player.open_text_editors([p2["qid"] for p2 in retry_txt], ctx=ctx)
            _t.sleep(1.2)
            filled_t2 = player.fill_text_answers(retry_txt, ctx=ctx)
            total_filled += filled_t2.get("filled", 0)
            res.message += f"，复查补填文本 {filled_t2.get('filled', 0)} 题"

    # 兜底：复查也没填上的，点第一个选项，至少不留白。
    want = len(pairs)
    got = filled.get("filled", 0)
    if got < want:
        ff = player.force_fill_all() if hasattr(player, "force_fill_all") else {}
        if ff.get("fixed"):
            log.warning("有 %d 题没填上，已兜底补选 %d 题", want - got, ff["fixed"])
            res.message += f"，兜底补选 {ff['fixed']} 题"

    # ---------- 硬闸：混淆页面 OCR 没覆盖就不提交 ----------
    # DOM 是 font-cxsecret 混淆字形，OCR 没覆盖到的话喂给 AI 的就是乱码，
    # 提交上去等于瞎答（还占次数）。宁可跳过，让人工处理。
    if "font-cxsecret" in json.dumps(items, ensure_ascii=False):
        covered = sum(1 for q in questions if q.raw.get("ocr"))
        if len(questions) and covered * 2 < len(questions):
            log.error("题干命中字体混淆，但 OCR 只覆盖 %d/%d 题，为避免提交乱码答案，已跳过提交",
                      covered, len(questions))
            res.message += f"；OCR 仅覆盖 {covered}/{len(questions)} 题，已跳过提交"
            return res
        res.message += f"；OCR 覆盖 {covered}/{len(questions)} 题"

    # 提交（受 [quiz] auto_submit 控制）
    if cfg.runtime.dry_run:
        res.message += "（演练模式，未提交）"
    elif not cfg.quiz.auto_submit:
        res.message += "；quiz.auto_submit=false，只填不交"
    elif total_filled == 0:
        res.message += "；没有可填的题，不提交"
    else:
        sub = player.submit_page(confirm=True, ctx=ctx)
        _t.sleep(2)
        page_now = (player.eval_in_ctx(ctx, "(document.body?document.body.innerText:'').replace(/\\s+/g,' ').slice(0,200)", 12)
                    if ctx else player.page_text(200))
        res.submitted = bool(sub.get("confirmed")) or ("提交成功" in str(page_now)) or ("已完成" in str(page_now))
        if cfg.quiz.record_score:
            score = _extract_score({"text": str(page_now)})
            if score:
                res.score = score
        # 页面文本在混淆课程里是乱码（font-cxsecret），别把乱码写进日志
        snippet = str(page_now)[:60]
        rare = sum(1 for ch in snippet if "\u3400" <= ch <= "\u4dbf" or "\u5b00" <= ch <= "\u5caf")
        if rare > len(snippet) * 0.2:
            snippet = "（字体混淆，文本不可读）"
        res.message += f"；提交={sub.get('confirmed')}；页面={snippet}"

    if "font-cxsecret" in json.dumps(items, ensure_ascii=False):
        res.message += "；题干含字体混淆，已用 OCR 校正"
    log.info(res.message)
    return res


def _submit_ok(js: Any) -> bool:
    if not isinstance(js, dict):
        return False
    if js.get("error"):
        return False
    for k in ("status", "success", "result", "isSuccess"):
        v = js.get(k)
        if v in (True, 1, "true", "True", "success", "1"):
            return True
    msg = str(js.get("msg") or js.get("message") or js.get("raw") or "")
    return any(x in msg for x in ("成功", "提交完成", "已提交"))


def _extract_score(js: dict[str, Any]) -> str:
    for k in ("score", "totalScore", "grade", "getScore"):
        if k in js and js[k] not in (None, ""):
            return str(js[k])
    text = json.dumps(js, ensure_ascii=False)
    # 交卷页会同时出现「本次成绩：100」和「共1题,50.0分」，优先取前者，
    # 否则会把每题的分数当成总分。
    m = re.search(r"(?:本次|本次成绩|成绩|得分)\s*[:：]\s*(\d+(?:\.\d+)?)", text)
    if m:
        return m.group(1)
    m = re.search(r"(\d+(?:\.\d+)?)\s*分", text)
    return m.group(1) if m else ""

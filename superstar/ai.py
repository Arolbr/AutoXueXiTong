"""AI 答题引擎。

- 接口：任意 OpenAI 兼容 /chat/completions（deepseek / openai / moonshot / 本地 ollama）
- 输出：强制模型回 JSON {"answer": "...", "confidence": 0.0~1.0, "reason": "..."}
- 准确率控制：confidence < config.accuracy 时按 low_confidence_action 处理
- 本地题库：答过的题写 sqlite，下次直接命中，省 token 也稳定
"""
from __future__ import annotations

import hashlib
import json
import re
import sqlite3
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import requests

from .config import Config
from .logger import get

log = get("ai")

TYPE_CN = {
    "single": "单选题",
    "multiple": "多选题",
    "judge": "判断题",
    "fill": "填空题",
    "short": "简答题",
    "unknown": "题目",
}


@dataclass
class Question:
    qid: str
    qtype: str = "unknown"
    stem: str = ""
    options: list[tuple[str, str]] = field(default_factory=list)  # [(A, 文本)]
    images: list[dict[str, Any]] = field(default_factory=list)   # [{src,w,h}]
    rect: dict[str, Any] | None = None
    raw: dict[str, Any] = field(default_factory=dict)
    score: float = 0.0          # 该小题分值（从题干 "(单选题, 20分)" 解析）

    @property
    def has_image(self) -> bool:
        return bool(self.images)

    def cache_key(self) -> str:
        payload = json.dumps(
            {
                "t": self.qtype,
                "s": re.sub(r"\s+", "", self.stem),
                "o": [[k, re.sub(r"\s+", "", v)] for k, v in self.options],
            },
            ensure_ascii=False,
            sort_keys=True,
        )
        return hashlib.sha1(payload.encode()).hexdigest()

    def render(self) -> str:
        lines = [f"题型：{TYPE_CN.get(self.qtype, '题目')}", f"题目：{self.stem}"]
        for k, v in self.options:
            lines.append(f"{k}. {v}")
        return "\n".join(lines)

    def option_letters(self) -> list[str]:
        return [k for k, _ in self.options]


@dataclass
class Answer:
    question: Question
    value: str = ""            # "A" / "AB" / "正确" / 填空文本
    confidence: float = 0.0
    source: str = "none"       # db | ai | rule | none
    reason: str = ""
    accepted: bool = False     # 是否达到 accuracy 阈值，可提交
    # ---- 答案复查审计 ----
    verify_history: list[dict[str, Any]] = field(default_factory=list)  # 每轮的 value/confidence
    verify_agreement: float = 1.0    # 各轮一致比例（1.0 = 全部一致）

    def __str__(self) -> str:
        return f"{self.question.qid}:{self.value or '-'}({self.confidence:.2f},{self.source})"


# ====================================================================== 题库 ====
class AnswerDB:
    def __init__(self, path: Path):
        self.path = path
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init()

    def _conn(self) -> sqlite3.Connection:
        c = sqlite3.connect(self.path, timeout=10)
        c.execute("PRAGMA journal_mode=WAL")
        return c

    def _init(self) -> None:
        with self._conn() as c:
            c.execute(
                """
                CREATE TABLE IF NOT EXISTS answers (
                    key TEXT PRIMARY KEY,
                    qtype TEXT, stem TEXT, options TEXT,
                    value TEXT, confidence REAL, source TEXT,
                    hits INTEGER DEFAULT 0,
                    created_at TEXT, updated_at TEXT
                )
                """
            )

    def get(self, key: str) -> Answer | None:
        with self._conn() as c:
            row = c.execute(
                "SELECT qtype,stem,options,value,confidence,source,hits FROM answers WHERE key=?",
                (key,),
            ).fetchone()
            if not row:
                return None
            c.execute("UPDATE answers SET hits=hits+1, updated_at=? WHERE key=?", (time.strftime("%F %T"), key))
        qtype, stem, options_json, value, conf, source, _hits = row
        q = Question(qid=key, qtype=qtype, stem=stem, options=[tuple(x) for x in json.loads(options_json or "[]")])
        return Answer(question=q, value=value, confidence=float(conf or 1.0), source=source or "db")

    def put(self, q: Question, ans: Answer) -> None:
        now = time.strftime("%F %T")
        with self._conn() as c:
            c.execute(
                """
                INSERT INTO answers(key,qtype,stem,options,value,confidence,source,created_at,updated_at)
                VALUES(?,?,?,?,?,?,?,?,?)
                ON CONFLICT(key) DO UPDATE SET
                  value=excluded.value, confidence=excluded.confidence,
                  source=excluded.source, updated_at=excluded.updated_at
                """,
                (
                    q.cache_key(), q.qtype, q.stem,
                    json.dumps(q.options, ensure_ascii=False),
                    ans.value, ans.confidence, ans.source, now, now,
                ),
            )

    def count(self) -> int:
        with self._conn() as c:
            return int(c.execute("SELECT COUNT(*) FROM answers").fetchone()[0])


# ====================================================================== AI ====
SYSTEM_PROMPT = """你是中国高校在线课程的答题助手，精通各学科客观题。
必须严格遵守：
1. 只输出一个 JSON 对象，不要 markdown 代码块，不要任何解释性文字在 JSON 之外。
2. JSON 格式：{"answer": "...", "confidence": 0.0到1.0的小数, "reason": "一句话依据"}
3. answer 规则：
   - 单选题：只写选项字母，如 "B"
   - 多选题：按字母升序连写，如 "ABD"，不要加逗号空格
   - 判断题：只写 "正确" 或 "错误"
   - 填空题：多个空用 ||| 分隔，按顺序给出
   - 简答题：60 字以内直接作答
4. confidence 是你对答案正确性的真实把握，不确定就写低值，不要一律写 0.9。
5. 如果题目信息不足以判断，answer 写 ""，confidence 写 0.0。

【多选题必须逐项校验，这是最容易出错的地方】
多选题错一个选项就整题 0 分，所以务必：
- 把每个选项拿去和题干逐一比对，看它是否严格满足题干的全部限定词
  （如「基本」「主要」「一定」「必须」「全部」「属于」「包括」）。
- 题干说的是「包括」「构成要素」这类开放性表述时，凡是确实属于该范畴的都要选，
  不要因为「看起来次要」就漏选。
- 题干有明确限定（如「仅」「只」「不属于」）时，不要多选。
- 常见陷阱：选项本身说法正确但超出题干范围 → 不选；
  选项表述正确且属于题干所问范畴 → 必选。
- 选完后自检一遍：漏选和多选各会失分，逐个问「这个选项放进答案里站得住吗」。
- 只有一个正确答案时说明题干其实在问单选，此时只给一个字母。"""


class AIAnswerer:
    def __init__(self, cfg: Config):
        self.cfg = cfg
        self.ai = cfg.ai
        self.db = AnswerDB(cfg.storage.answer_db)
        self._last_call = 0.0

    # ---------------------------------------------------------------- 主入口 ----
    def answer(self, q: Question, allow_db: bool = True, image_b64: str = "") -> Answer:
        # 1) 本地题库
        if allow_db:
            hit = self.db.get(q.cache_key())
            if hit:
                # 题库里的答案是历史结果，可能是错的（或者当时的模型不如现在）。
                # 开了复查就抽一票：和题库不一致时以复查为准，避免一条错答案被反复复用。
                if (
                    self.ai.verify_rounds > 0
                    and q.qtype in ("single", "multiple", "judge")
                    and hit.value
                ):
                    extra = self._ask_verify(q, 0)
                    if extra is not None and extra.value and extra.value != hit.value:
                        log.warning(
                            "题库与复查不一致（%s）：题库=%r 复查=%r，采用复查",
                            q.qid, hit.value, extra.value,
                        )
                        extra.question = q
                        extra.accepted = True
                        extra.source = "verify>db"
                        return extra
                hit.accepted = True
                hit.question = q
                log.debug("题库命中 %s -> %s", q.qid, hit.value)
                return hit

        # 2) 图片题：文本模型看不了图，交给独立的图片识别接口（见 vision.py）
        if q.has_image:
            return Answer(
                question=q,
                value="",
                confidence=0.0,
                source="none",
                reason=f"题目含 {len(q.images)} 张图，需走图片识别接口",
            )

        # 3) 题型开关
        if q.qtype in {"fill", "short"} and not self.ai.answer_subjective:
            return Answer(question=q, value="", confidence=0.0, source="none", reason="主观题未开启")

        if not self.ai.usable:
            rule = self._rule_based(q)
            if rule:
                return rule
            return Answer(question=q, confidence=0.0, source="none", reason="AI 未配置")

        # 3) AI 作答（含重问）
        best: Answer | None = None
        attempts = 1 + (self.ai.retry if self.ai.low_confidence_action == "retry" else 0)
        for i in range(max(1, attempts)):
            ans = self._ask(q, attempt=i)
            if ans is None:
                continue
            if best is None or ans.confidence > best.confidence:
                best = ans
            if ans.confidence >= self.ai.accuracy:
                break
            log.debug("第 %d 次作答置信度 %.2f < %.2f，重试", i + 1, ans.confidence, self.ai.accuracy)

        if best is None:
            rule = self._rule_based(q)
            return rule or Answer(question=q, confidence=0.0, source="none", reason="AI 无响应")

        best.question = q

        # ---------- 独立答案复查 ----------
        # 只对客观题做（主观题文本天然不同，投票无意义）。
        # 每轮都是全新调用、不带任何历史、明确要求无视先前结论，避免「浑水摸鱼」。
        if (
            self.ai.verify_rounds > 0
            and q.qtype in ("single", "multiple", "judge")
            and best.value
        ):
            rounds: list[Answer] = []
            for i in range(self.ai.verify_rounds):
                extra = self._ask_verify(q, i)
                if extra is None:
                    log.warning("复查第 %d 轮无响应（%s），本轮作废", i + 1, q.qid)
                    continue
                rounds.append(extra)

            if rounds:
                winner, agreement, history = self._vote([best] + rounds)
                log.info(
                    "复查 %s（%s）：%s → 一致率 %.0f%%",
                    q.qid, q.qtype,
                    " / ".join(f"{h['value'] or '-'}@{h['confidence']:.2f}" for h in history),
                    agreement * 100,
                )
                if agreement < self.ai.verify_min_agreement:
                    log.warning(
                        "复查一致率仅 %.0f%%（低于 %.0f%%），答案 %r 存疑，已采用多数派",
                        agreement * 100, self.ai.verify_min_agreement * 100, winner.value,
                    )
                winner.question = q
                winner.verify_history = history
                winner.verify_agreement = agreement
                winner.source = "ai+verify"
                best = winner
            else:
                log.warning("复查全部失败（%s），沿用首次答案", q.qid)

        # 主观题（填空/简答/论述）没有唯一标准答案，AI 的 confidence 天然偏低；
        # 选择题则是「空着一定 0 分，填了至少有概率对」，所以阈值也放低——
        # 宁可猜一个也别留白。
        if q.qtype in ("fill", "short"):
            threshold = 0.3
        elif q.qtype in ("single", "multiple", "judge"):
            threshold = min(self.ai.accuracy, 0.5)
        else:
            threshold = self.ai.accuracy
        if best.confidence >= threshold:
            best.accepted = True
            self.db.put(q, best)
        else:
            if self.ai.low_confidence_action == "guess" and q.options:
                import random

                pick = random.choice(self._smart_candidates(q))
                best = Answer(question=q, value=pick, confidence=best.confidence, source="guess", reason="低置信度随机")
                best.accepted = True
            else:
                best.accepted = False
        return best

    def _ask_verify(self, q: Question, round_idx: int) -> Answer | None:
        """独立复查：全新上下文、不透露任何前次结论、强制重新推演。

        与 _ask 的区别：
          - prompt 明确要求「当成第一次见到」，不允许参考先前判断
          - temperature 递增，降低同一错误被重复命中的概率
          - 每轮只带 system + 本题，绝不携带任何历史对话
        """
        user = q.render()
        user += (
            f"\n\n【独立复核 第 {round_idx + 1} 轮】\n"
            "这道题此前已经有过一次判断，但你必须完全无视它，把本题当成第一次见到：\n"
            "1) 重新逐字读题干，标出所有限定词（仅/都/必须/属于/包括/不属于…）；\n"
            "2) 逐个选项独立评估：这个选项成立吗？它是否落在题干所问的范围内？\n"
            "3) 不要因为「上一次大概选了什么」而倾向某个答案；\n"
            "4) 多选题要分别检查漏选和多选两种风险；\n"
            "5) 给出你自己独立得出的结论和真实把握度。"
        )
        if q.qtype == "judge" and not q.options:
            user += "\n\n（这是判断题，答 正确 或 错误）"

        body = {
            "model": self.ai.model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user},
            ],
            # 温度递增：让几轮之间产生差异性，避免同样的错误被复现
            "temperature": round(self.ai.temperature + 0.15 * (round_idx + 1), 2),
            "max_tokens": self.ai.max_tokens,
            "stream": False,
        }
        return self._post_and_parse(q, body, tag=f"verify#{round_idx + 1}")

    def _post_and_parse(self, q: Question, body: dict[str, Any], tag: str = "") -> Answer | None:
        """发一次请求并解析成 Answer（_ask / _ask_verify 共用）。"""
        headers = {"Content-Type": "application/json"}
        if self.ai.api_key:
            headers["Authorization"] = f"Bearer {self.ai.api_key}"

        gap = time.time() - self._last_call
        if gap < 1.0:
            time.sleep(1.0 - gap)
        self._last_call = time.time()

        try:
            r = requests.post(
                self.ai.endpoint,
                headers=headers,
                json=body,
                timeout=min(self.ai.timeout, self.ai.per_question_timeout),
                proxies=self.cfg.network.proxies or None,
            )
        except requests.RequestException as exc:
            log.warning("AI 请求失败(%s): %s", tag, exc)
            return None

        if r.status_code != 200:
            log.warning("AI 接口 %s(%s): %s", r.status_code, tag, (r.text or "")[:300])
            return None
        try:
            js = r.json()
            content = js["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            log.warning("AI 响应解析失败(%s): %s / %s", tag, exc, (r.text or "")[:200])
            return None

        data = self._extract_json(content)
        if not data:
            log.debug("AI 未回 JSON(%s): %s", tag, content[:200])
            return Answer(question=q, value="", confidence=0.0, source="ai", reason=content[:80])

        raw_ans = str(data.get("answer", "")).strip()
        conf = self._to_float(data.get("confidence"), 0.0)
        value = self._normalize(q, raw_ans)
        if not value:
            conf = 0.0
        log.debug("AI 作答(%s) %s -> %s (%.2f)", tag, q.qid, value, conf)
        return Answer(
            question=q,
            value=value,
            confidence=conf,
            source="ai",
            reason=str(data.get("reason", ""))[:120],
        )

    def _vote(self, answers: list[Answer]) -> tuple[Answer, float, list[dict[str, Any]]]:
        """对多轮结果投票：多数派胜出，平票取置信度高的。

        返回 (最终答案, 一致性比例, 审计记录)。
        """
        valid = [a for a in answers if a is not None]
        if not valid:
            return Answer(question=None, value="", confidence=0.0, source="none"), 0.0, []

        def norm(a: Answer) -> str:
            return (a.value or "").strip().upper()

        tally: dict[str, int] = {}
        for a in valid:
            k = norm(a)
            tally[k] = tally.get(k, 0) + 1

        total = len(valid)
        # 空答案不参与竞争（除非全部为空）
        non_empty = {k: v for k, v in tally.items() if k}
        pool = non_empty or tally
        top_votes = max(pool.values())
        leaders = [k for k, v in pool.items() if v == top_votes]

        if len(leaders) == 1:
            winner_key = leaders[0]
        else:
            # 平票：在并列的答案里选置信度之和最高的那一组
            best_sum = -1.0
            winner_key = leaders[0]
            for k in leaders:
                s = sum(a.confidence for a in valid if norm(a) == k)
                if s > best_sum:
                    best_sum = s
                    winner_key = k

        winner = next((a for a in valid if norm(a) == winner_key), valid[0])
        agreement = top_votes / total if total else 0.0

        history = [
            {"round": i + 1, "value": a.value, "confidence": round(a.confidence, 3)}
            for i, a in enumerate(valid)
        ]
        return winner, agreement, history

    def _ask(self, q: Question, attempt: int = 0) -> Answer | None:
        user = q.render()
        if attempt:
            user += "\n\n（上一次判断把握不足，请重新独立审题后再给结论，仍不确定就降低 confidence。）"
        if q.qtype == "judge" and not q.options:
            user += "\n\n（这是判断题，答 正确 或 错误）"

        body = {
            "model": self.ai.model,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user},
            ],
            "temperature": self.ai.temperature + (0.1 * attempt),
            "max_tokens": self.ai.max_tokens,
            "stream": False,
        }
        headers = {"Content-Type": "application/json"}
        if self.ai.api_key:
            headers["Authorization"] = f"Bearer {self.ai.api_key}"

        # 简易限速：两次 AI 调用间隔 ≥1s
        gap = time.time() - self._last_call
        if gap < 1.0:
            time.sleep(1.0 - gap)
        self._last_call = time.time()

        try:
            r = requests.post(
                self.ai.endpoint,
                headers=headers,
                json=body,
                timeout=min(self.ai.timeout, self.ai.per_question_timeout),
                proxies=self.cfg.network.proxies or None,
            )
        except requests.RequestException as exc:
            log.warning("AI 请求失败: %s", exc)
            return None

        if r.status_code != 200:
            log.warning("AI 接口 %s: %s", r.status_code, (r.text or "")[:300])
            return None
        try:
            js = r.json()
            content = js["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            log.warning("AI 响应解析失败: %s / %s", exc, (r.text or "")[:200])
            return None

        data = self._extract_json(content)
        if not data:
            log.debug("AI 未回 JSON: %s", content[:200])
            return Answer(question=q, value="", confidence=0.0, source="ai", reason=content[:80])

        raw_ans = str(data.get("answer", "")).strip()
        conf = self._to_float(data.get("confidence"), 0.0)
        value = self._normalize(q, raw_ans)
        if not value:
            conf = 0.0
        log.debug("AI 作答 %s -> %s (%.2f) %s", q.qid, value, conf, data.get("reason", ""))
        return Answer(
            question=q,
            value=value,
            confidence=max(0.0, min(1.0, conf)),
            source="ai",
            reason=str(data.get("reason", ""))[:120],
        )

    # ---------------------------------------------------------------- 解析 ----
    @staticmethod
    def _extract_json(text: str) -> dict[str, Any] | None:
        if not text:
            return None
        text = text.strip()
        text = re.sub(r"^```(?:json)?|```$", "", text, flags=re.M).strip()
        try:
            obj = json.loads(text)
            return obj if isinstance(obj, dict) else None
        except ValueError:
            pass
        # 抓最外层 {}
        depth = 0
        start = -1
        candidates: list[str] = []
        for i, ch in enumerate(text):
            if ch == "{":
                if depth == 0:
                    start = i
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0 and start >= 0:
                    candidates.append(text[start : i + 1])
        for c in reversed(candidates):
            try:
                obj = json.loads(c)
                if isinstance(obj, dict):
                    return obj
            except ValueError:
                continue
        return None

    @staticmethod
    def _to_float(v: Any, default: float) -> float:
        try:
            f = float(v)
            if f > 1.0 and f <= 100.0:
                f = f / 100.0
            return f
        except (TypeError, ValueError):
            return default

    def _normalize(self, q: Question, raw: str) -> str:
        if not raw:
            return ""
        raw = raw.strip()
        letters = q.option_letters()
        if q.qtype in {"single", "multiple"} and letters:
            up = raw.upper()
            got = [c for c in up if c in letters]
            got = sorted(set(got))
            if not got:
                # 可能回的是选项文本
                for k, v in q.options:
                    if v and v.strip() == raw:
                        got = [k]
                        break
            if q.qtype == "single" and len(got) > 1:
                got = got[:1]
            return "".join(got)
        if q.qtype == "judge":
            t = raw.replace(" ", "")
            if any(x in t for x in ("正确", "对", "√", "T", "true", "True")):
                return "正确"
            if any(x in t for x in ("错误", "错", "×", "F", "false", "False")):
                return "错误"
            return t[:4]
        return raw

    # ---------------------------------------------------------------- 兜底 ----
    @staticmethod
    def _smart_candidates(q: Question) -> list[str]:
        """常见考试里 B/C 命中率略高，用来兜底猜。"""
        letters = q.option_letters()
        order = [x for x in ("B", "C", "A", "D") if x in letters]
        return order + [x for x in letters if x not in order] or ["A"]

    def _rule_based(self, q: Question) -> Answer | None:
        """无 AI 时的规则兜底：判断题默认正确，选择题按长度启发。"""
        if q.qtype == "judge":
            return Answer(question=q, value="正确", confidence=0.5, source="rule", reason="默认正确")
        if q.qtype in {"single", "multiple"} and q.options:
            pick = self._smart_candidates(q)[0]
            return Answer(question=q, value=pick, confidence=0.3, source="rule", reason="规则兜底")
        return None

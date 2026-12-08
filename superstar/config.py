"""配置加载：把 config.ini 解析成强类型对象，其它模块只读 dataclass。

设计原则：所有可变参数只出现在 config.ini，代码里不硬编码账号、模型、课程。
"""
from __future__ import annotations

import configparser
import os
from dataclasses import dataclass, field
import os
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = ROOT / "config.ini"

_TRUE = {"1", "true", "yes", "on", "y", "t"}
_FALSE = {"0", "false", "no", "off", "n", "f", ""}


def _as_bool(raw: str | None, default: bool = False) -> bool:
    if raw is None:
        return default
    v = raw.strip().lower()
    if v in _TRUE:
        return True
    if v in _FALSE:
        return False
    return default


def _as_int(raw: str | None, default: int = 0) -> int:
    try:
        return int(float(str(raw).strip()))   # 兼容 "27.0"，否则静默退回默认值
    except (TypeError, ValueError):
        return default


def _as_float(raw: str | None, default: float = 0.0) -> float:
    try:
        return float(str(raw).strip())
    except (TypeError, ValueError):
        return default


def _as_list(raw: str | None) -> list[str]:
    if not raw:
        return []
    out: list[str] = []
    for piece in raw.replace("，", ",").replace(";", ",").split(","):
        piece = piece.strip()
        if piece:
            out.append(piece)
    return out


def _as_int_list(raw: str | None) -> list[int]:
    out: list[int] = []
    for piece in _as_list(raw):
        try:
            out.append(int(piece))
        except ValueError:
            continue
    return out


def _path(raw: str | None, default: str) -> Path:
    p = Path((raw or default).strip())
    return p if p.is_absolute() else (ROOT / p)


@dataclass
class AccountCfg:
    username: str = ""
    password: str = ""
    login_mode: str = "auto"
    school_id: str = "-1"
    force_relogin: bool = False
    captcha_mode: str = "manual"
    captcha_dir: Path = field(default_factory=lambda: ROOT / "data/captcha")
    cookie: str = ""          # 浏览器复制的一整串 cookie，优先级最高


@dataclass
class CourseCfg:
    course_ids: list[str] = field(default_factory=list)
    include_keywords: list[str] = field(default_factory=list)
    exclude_keywords: list[str] = field(default_factory=list)
    max_courses: int = 0
    max_chapters: int = 0
    chapter_order: str = "forward"

    def wants_course(self, title: str) -> bool:
        t = title or ""
        if self.include_keywords and not any(k in t for k in self.include_keywords):
            return False
        if self.exclude_keywords and any(k in t for k in self.exclude_keywords):
            return False
        return True


@dataclass
class TaskCfg:
    do_video: bool = True
    do_document: bool = True
    do_audio: bool = True
    do_quiz: bool = True
    do_homework: bool = True
    do_exam: bool = False
    skip_finished: bool = True
    speed: float = 1.5
    doc_read_seconds: int = 10
    delay_min: float = 1.5
    delay_max: float = 4.0
    course_delay_min: float = 5.0
    course_delay_max: float = 12.0


@dataclass
class AICfg:
    enabled: bool = True
    provider: str = "deepseek"
    base_url: str = "https://api.deepseek.com/v1"
    model: str = "deepseek-chat"
    api_key: str = ""
    temperature: float = 0.2
    max_tokens: int = 1024
    timeout: int = 60
    accuracy: float = 0.85          # 最低置信度阈值
    low_confidence_action: str = "retry"
    retry: int = 2
    answer_subjective: bool = True
    per_question_timeout: int = 90

    # ---- 答案复查：独立重新作答，投票定案（0 = 关闭）----
    verify_rounds: int = 0          # 首次作答之外，再做几轮独立复核
    verify_min_agreement: float = 0.5
    review_max_rounds: int = 10     # 单题最多复查几轮（投票制）

    # ---- 本地 OCR：截图转文字，绕过字体混淆（不需要 key）----
    ocr_enabled: bool = True

    @property
    def endpoint(self) -> str:
        base = self.base_url.rstrip("/")
        if base.endswith("/chat/completions"):
            return base
        return base + "/chat/completions"

    @property
    def usable(self) -> bool:
        if not self.enabled:
            return False
        if self.provider.lower() in {"ollama", "custom"} and not self.api_key:
            return True
        return bool(self.api_key)


@dataclass
class FaceCfg:
    """人脸核验自动化。y4m 为假摄像头视频源（Chrome 只认 Y4M）。"""

    y4m: str = ""                 # 例如 data/face.y4m；留空=不启用（走人工）
    auto_click: bool = True       # 自动点"开始验证/同意"这类按钮
    h5_mobile: bool = True        # 人脸页优先试移动端 H5（网页摄像头采集）
    wait_seconds: int = 45        # 点完之后等多久算通过


@dataclass
class VideoCfg:
    engine: str = "browser"              # browser=真实播放(推荐) / requests=直接上报
    headless: bool = True
    playback_rate: float = 1.5
    chrome_path: str = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
    profile_dir: Path = field(default_factory=lambda: ROOT / "data" /
        os.environ.get("SUPERSTAR_PROFILE", "chrome-profile"))   # 每个任务一个目录，便于精确回收
    port: int = 9340
    load_timeout: int = 45
    idle_timeout: int = 240
    keep_open: bool = False
    concurrency: int = 1                 # 同时播放几路（1=串行，2=两路并行）
    show_progress: bool = True           # 终端进度条


@dataclass
class VisionCfg:
    """独立的图片识别接口。

    三个字段（base_url / model / api_key）缺任何一个，usable 就是 False，
    所有带图的题目一律跳过——不会拿文本模型去猜看不见的图。
    """

    base_url: str = ""
    model: str = ""
    api_key: str = ""

    @property
    def usable(self) -> bool:
        return bool(self.base_url.strip() and self.model.strip() and self.api_key.strip())

    @property
    def endpoint(self) -> str:
        base = self.base_url.strip().rstrip("/")
        if not base:
            return ""
        return base if base.endswith("/chat/completions") else base + "/chat/completions"

    @property
    def missing(self) -> list[str]:
        miss = []
        if not self.base_url.strip():
            miss.append("base_url")
        if not self.model.strip():
            miss.append("model")
        if not self.api_key.strip():
            miss.append("api_key")
        return miss


@dataclass
class QuizCfg:
    # 答题通道：browser=在页面里点选项/写富文本（推荐，能过 mooc-p2 校验）
    #           requests=纯接口提交（多数课会 403，仅兜底）
    engine: str = "browser"
    auto_submit: bool = True
    double_check: bool = False
    record_score: bool = True
    submit_retry: int = 2


@dataclass
class HomeworkCfg:
    auto_submit: bool = False
    homework_ids: list[int] = field(default_factory=list)
    skip_subjective: bool = True
    min_remaining_hours: float = 2.0
    # 预计得分占总分低于这个比例就不提交（空白题扣分后）
    min_score_ratio: float = 0.8


@dataclass
class NetworkCfg:
    proxy: str = ""
    timeout: int = 20
    retries: int = 3
    concurrency: int = 1
    rate_limit: float = 0.8
    user_agent: str = (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    )

    @property
    def proxies(self) -> dict[str, str]:
        p = self.proxy.strip()
        if not p:
            return {}
        return {"http": p, "https": p}


@dataclass
class StorageCfg:
    data_dir: Path = field(default_factory=lambda: ROOT / "data")
    log_dir: Path = field(default_factory=lambda: ROOT / "data/logs")
    cookie_file: Path = field(default_factory=lambda: ROOT / "data/cookies.json")
    answer_db: Path = field(default_factory=lambda: ROOT / "data/answers.sqlite3")
    report_file: Path = field(default_factory=lambda: ROOT / "data/report.json")
    log_level: str = "INFO"
    log_keep_days: int = 14


@dataclass
class RuntimeCfg:
    dry_run: bool = False
    # 多泳道并行：视频 / 文档+音频 / 章节测验 / 作业 各一条线程（各用一个 Chrome）
    parallel: bool = True
    lanes_foreground: bool = True   # 非视频泳道是否允许在视频空闲时切前台
    color: bool = True
    continue_on_error: bool = True
    max_minutes_per_course: int = 0     # 0 = 不限制（默认）
    print_report: bool = True


@dataclass
class Config:
    account: AccountCfg = field(default_factory=AccountCfg)
    course: CourseCfg = field(default_factory=CourseCfg)
    task: TaskCfg = field(default_factory=TaskCfg)
    video: VideoCfg = field(default_factory=VideoCfg)
    face: FaceCfg = field(default_factory=FaceCfg)
    ai: AICfg = field(default_factory=AICfg)
    vision: VisionCfg = field(default_factory=VisionCfg)
    quiz: QuizCfg = field(default_factory=QuizCfg)
    homework: HomeworkCfg = field(default_factory=HomeworkCfg)
    network: NetworkCfg = field(default_factory=NetworkCfg)
    storage: StorageCfg = field(default_factory=StorageCfg)
    runtime: RuntimeCfg = field(default_factory=RuntimeCfg)
    source: Path = DEFAULT_CONFIG

    # 常用派生值
    @property
    def cookie_path(self) -> Path:
        return self.storage.cookie_file

    def ensure_dirs(self) -> None:
        for p in (
            self.storage.data_dir,
            self.storage.log_dir,
            self.account.captcha_dir,
            self.storage.answer_db.parent,
        ):
            p.mkdir(parents=True, exist_ok=True)


def load(path: str | os.PathLike[str] | None = None) -> Config:
    src = Path(path).expanduser() if path else DEFAULT_CONFIG
    cp = configparser.ConfigParser(inline_comment_prefixes=("#", ";"))
    cp.optionxform = str.lower  # type: ignore[assignment]
    if not src.exists():
        raise FileNotFoundError(f"找不到配置文件: {src}")
    # utf-8-sig：兼容记事本/WPS 保存时带的 BOM
    cp.read(src, encoding="utf-8-sig")

    def sec(name: str) -> dict[str, str]:
        return dict(cp[name]) if cp.has_section(name) else {}

    a, c = sec("account"), sec("course")
    t, ai = sec("task"), sec("ai")
    vd = sec("video")
    vs = sec("vision")
    q, hw = sec("quiz"), sec("homework")
    n, s = sec("network"), sec("storage")
    r = sec("runtime")

    # 双重校验：旧开关 double_check 现在真正生效 —— 它等价于「独立复核 1 轮」。
    # 以前这两个键都在配置里躺着没人读，属于「改了没反应」的假开关。
    verify_rounds = max(0, _as_int(ai.get("verify_rounds"), 0))
    if verify_rounds == 0 and _as_bool(q.get("double_check"), False):
        verify_rounds = 1
    quiz_engine = q.get("engine", "browser").strip().lower() or "browser"
    if quiz_engine not in {"browser", "requests"}:
        quiz_engine = "browser"

    cfg = Config(
        account=AccountCfg(
            username=a.get("username", "").strip(),
            password=a.get("password", "").strip(),
            login_mode=a.get("login_mode", "auto").strip().lower(),
            school_id=a.get("school_id", "-1").strip(),
            force_relogin=_as_bool(a.get("force_relogin"), False),
            captcha_mode=a.get("captcha_mode", "manual").strip().lower(),
            captcha_dir=_path(a.get("captcha_dir"), "data/captcha"),
            cookie=a.get("cookie", "").strip(),
        ),
        course=CourseCfg(
            course_ids=_as_list(c.get("course_ids")),
            include_keywords=_as_list(c.get("include_keywords")),
            exclude_keywords=_as_list(c.get("exclude_keywords")),
            max_courses=_as_int(c.get("max_courses"), 0),
            max_chapters=_as_int(c.get("max_chapters"), 0),
            chapter_order=c.get("chapter_order", "forward").strip().lower(),
        ),
        task=TaskCfg(
            do_video=_as_bool(t.get("do_video"), True),
            do_document=_as_bool(t.get("do_document"), True),
            do_audio=_as_bool(t.get("do_audio"), True),
            do_quiz=_as_bool(t.get("do_quiz"), True),
            do_homework=_as_bool(t.get("do_homework"), True),
            do_exam=_as_bool(t.get("do_exam"), False),
            skip_finished=_as_bool(t.get("skip_finished"), True),
            speed=_as_float(t.get("speed"), 1.5) or 1.0,
            doc_read_seconds=_as_int(t.get("doc_read_seconds"), 10),
            delay_min=_as_float(t.get("delay_min"), 1.5),
            delay_max=_as_float(t.get("delay_max"), 4.0),
            course_delay_min=_as_float(t.get("course_delay_min"), 5.0),
            course_delay_max=_as_float(t.get("course_delay_max"), 12.0),
        ),
        video=VideoCfg(
            engine=vd.get("engine", "browser").strip().lower(),
            headless=_as_bool(vd.get("headless"), True),
            playback_rate=_as_float(vd.get("playback_rate"), 1.5) or 1.0,
            chrome_path=vd.get("chrome_path", VideoCfg().chrome_path).strip().strip('"'),
            profile_dir=_path(vd.get("profile_dir"), "data/chrome-profile"),
            port=_as_int(vd.get("port"), 9340),
            load_timeout=_as_int(vd.get("load_timeout"), 45),
            idle_timeout=_as_int(vd.get("idle_timeout"), 240),
            keep_open=_as_bool(vd.get("keep_open"), False),
            concurrency=max(1, min(6, _as_int(vd.get("concurrency"), 1))),
            show_progress=_as_bool(vd.get("show_progress"), True),
        ),
        ai=AICfg(
            enabled=_as_bool(ai.get("enabled"), True),
            provider=ai.get("provider", "deepseek").strip().lower(),
            base_url=ai.get("base_url", "https://api.deepseek.com/v1").strip(),
            model=ai.get("model", "deepseek-chat").strip(),
            api_key=ai.get("api_key", "").strip(),
            temperature=_as_float(ai.get("temperature"), 0.2),
            max_tokens=_as_int(ai.get("max_tokens"), 1024),
            timeout=_as_int(ai.get("timeout"), 60),
            accuracy=_as_float(ai.get("accuracy"), 0.85),
            low_confidence_action=ai.get("low_confidence_action", "retry").strip().lower(),
            retry=_as_int(ai.get("retry"), 2),
            answer_subjective=_as_bool(ai.get("answer_subjective"), True),
            per_question_timeout=_as_int(ai.get("per_question_timeout"), 90),
            verify_rounds=verify_rounds,
            verify_min_agreement=_as_float(ai.get("verify_min_agreement"), 0.5),
            review_max_rounds=_as_int(ai.get("review_max_rounds"), 10),
            ocr_enabled=_as_bool(ai.get("ocr_enabled"), True),
        ),
        vision=VisionCfg(
            base_url=vs.get("base_url", "").strip(),
            model=vs.get("model", "").strip(),
            api_key=vs.get("api_key", "").strip(),
        ),
        quiz=QuizCfg(
            engine=quiz_engine,
            auto_submit=_as_bool(q.get("auto_submit"), True),
            double_check=_as_bool(q.get("double_check"), False),
            record_score=_as_bool(q.get("record_score"), True),
            submit_retry=_as_int(q.get("submit_retry"), 2),
        ),
        homework=HomeworkCfg(
            auto_submit=_as_bool(hw.get("auto_submit"), False),
            homework_ids=_as_int_list(hw.get("homework_ids")),
            skip_subjective=_as_bool(hw.get("skip_subjective"), True),
            min_remaining_hours=_as_float(hw.get("min_remaining_hours"), 2.0),
            min_score_ratio=_as_float(hw.get("min_score_ratio"), 0.8),
        ),
        network=NetworkCfg(
            proxy=n.get("proxy", "").strip(),
            timeout=_as_int(n.get("timeout"), 20),
            retries=_as_int(n.get("retries"), 3),
            concurrency=max(1, _as_int(n.get("concurrency"), 1)),
            rate_limit=_as_float(n.get("rate_limit"), 0.8),
            user_agent=n.get("user_agent", NetworkCfg().user_agent).strip(),
        ),
        storage=StorageCfg(
            data_dir=_path(s.get("data_dir"), "data"),
            log_dir=_path(s.get("log_dir"), "data/logs"),
            cookie_file=_path(s.get("cookie_file"), "data/cookies.json"),
            answer_db=_path(s.get("answer_db"), "data/answers.sqlite3"),
            report_file=_path(s.get("report_file"), "data/report.json"),
            log_level=s.get("log_level", "INFO").strip().upper(),
            log_keep_days=_as_int(s.get("log_keep_days"), 14),
        ),
        runtime=RuntimeCfg(
            dry_run=_as_bool(r.get("dry_run"), False),
            parallel=_as_bool(r.get("parallel"), True),
            lanes_foreground=_as_bool(r.get("lanes_foreground"), True),
            color=_as_bool(r.get("color"), True),
            continue_on_error=_as_bool(r.get("continue_on_error"), True),
            max_minutes_per_course=_as_int(r.get("max_minutes_per_course"), 0),
            print_report=_as_bool(r.get("print_report"), True),
        ),
        source=src,
    )
    cfg.ensure_dirs()
    return cfg


def dump(cfg: Config) -> dict[str, Any]:
    """脱敏后输出当前生效配置，供 --show-config 使用。"""
    import dataclasses

    def walk(obj: Any) -> Any:
        if dataclasses.is_dataclass(obj):
            return {f.name: walk(getattr(obj, f.name)) for f in dataclasses.fields(obj)}
        if isinstance(obj, Path):
            return str(obj)
        if isinstance(obj, list):
            return list(obj)
        return obj

    data = walk(cfg)
    key = data["ai"].get("api_key") or ""
    if key:
        data["ai"]["api_key"] = key[:4] + "***" + key[-4:] if len(key) > 8 else "***"
    if data["account"].get("password"):
        data["account"]["password"] = "***"
    return data


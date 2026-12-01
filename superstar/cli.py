"""命令行入口：python -m superstar <子命令>"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from . import config as cfg_mod
from . import endpoints as ep
from .api import ChaoxingAPI
from .config import Config
from .http import ChaoxingSession, RedirectionToLogin
from .logger import console, get, setup
from .login import ensure_login

log = get("cli")


def _fix_console_encoding() -> None:
    """Windows 控制台默认 GBK，强制 UTF-8 输出中文。"""
    import os

    os.environ.setdefault("PYTHONIOENCODING", "utf-8")
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except Exception:  # noqa: BLE001
            pass


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="superstar",
        description="学习通自动化：课程 / 知识点 / 任务点 / 测验 / 作业",
        formatter_class=argparse.RawTextHelpFormatter,
    )
    p.add_argument("-c", "--config", default=None, help="配置文件路径（默认 ./config.ini）")
    p.add_argument("--log-level", default=None, help="覆盖日志级别 DEBUG/INFO/WARNING/ERROR")

    sub = p.add_subparsers(dest="cmd")

    run_p = sub.add_parser("run", help="开始刷课（默认命令）")
    run_p.add_argument("--only", default="", help="只做指定类型: video,document,audio,quiz,homework")
    run_p.add_argument("--course", default=None, help="只刷指定 courseId 或课程名片段")

    lg = sub.add_parser("login", help="强制重新登录并保存 cookie")
    lg.add_argument("--cookie", default="", help="直接导入浏览器复制的 cookie 字符串")

    sub.add_parser("logout", help="清掉本地 cookie（换账号时用）")
    sub.add_parser("courses", help="列出账号下的课程与 courseId:clazzId")

    ch = sub.add_parser("chapters", help="列出某门课的章节")
    ch.add_argument("--course", required=True, help="courseId 或 courseId:clazzId")

    pr = sub.add_parser("probe", help="接口连通性自检（不提交任何数据）")
    pr.add_argument("--dump", default="", help="把原始响应保存到指定目录")

    sub.add_parser("show-config", help="打印脱敏后的生效配置")

    qz = sub.add_parser("quiz", help="单独调试某个测验/作业 ID")
    qz.add_argument("--work-id", required=True)
    qz.add_argument("--course", required=True, help="courseId:clazzId")

    return p


def _load(args: argparse.Namespace) -> Config:
    cfg = cfg_mod.load(args.config)
    if args.log_level:
        cfg.storage.log_level = args.log_level.upper()
    setup(cfg.storage.log_dir, cfg.storage.log_level, cfg.runtime.color, cfg.storage.log_keep_days)
    return cfg


def cmd_run(cfg: Config, args: argparse.Namespace) -> int:
    from .runner import Runner

    only = {x.strip() for x in (getattr(args, "only", "") or "").split(",") if x.strip()}
    runner = Runner(cfg, only=only, course_filter=getattr(args, "course", None))
    rep = runner.run()
    ok = sum(1 for c in rep.courses for s in c.failed) == 0
    return 0 if ok else 2


def cmd_login(cfg: Config, args: argparse.Namespace) -> int:
    from .login import Login

    s = ChaoxingSession(cfg)
    lg = Login(s, cfg)
    if getattr(args, "cookie", ""):
        if not lg.import_cookie(args.cookie):
            console().print("[red]cookie 解析失败[/red]")
            return 1
        if lg._verify():  # noqa: SLF001
            s.save_cookies()
            console().print("[green]cookie 有效，已保存[/green]")
            return 0
        console().print("[red]cookie 无效或已过期[/red]")
        return 1
    ensure_login(s, cfg, force=True)
    s.save_cookies()
    console().print("[green]cookie 已保存[/green]")
    return 0


def cmd_logout(cfg: Config, _args: argparse.Namespace) -> int:
    p = cfg.storage.cookie_file
    if p.exists():
        p.unlink()
        console().print(f"[green]已删除本地登录状态:[/green] {p}")
    else:
        console().print("[yellow]本地没有 cookie，无需清理[/yellow]")
    console().print("下次运行会用 config.ini 里的账号密码重新登录。")
    return 0


def cmd_courses(cfg: Config, _args: argparse.Namespace) -> int:
    from .course import select_courses

    s = ChaoxingSession(cfg)
    ensure_login(s, cfg)
    api = ChaoxingAPI(s, cfg)
    api.person_id = s.s.cookies.get("personId", "") or api.person_id
    courses = api.list_courses()
    if not courses:
        console().print("[yellow]没有解析到课程。先运行 probe --dump data/dump 看看原始响应。[/yellow]")
        return 1
    console().print()
    for i, c in enumerate(courses, 1):
        console().print(f"{i:>3}. [cyan]{c.title}[/cyan]    [bold]{c.key}[/bold]")
    console().print(f"\n共 {len(courses)} 门。把需要的 ID 填进 config.ini 的 course_ids。")
    return 0


def cmd_chapters(cfg: Config, args: argparse.Namespace) -> int:
    from .course import parse_course_spec

    s = ChaoxingSession(cfg)
    ensure_login(s, cfg)
    api = ChaoxingAPI(s, cfg)
    course = parse_course_spec(args.course, s.s.cookies.get("personId", ""))
    if not course:
        console().print("[red]course 参数格式应为 courseId:clazzId[/red]")
        return 1
    if not course.clazz_id:
        for c in api.list_courses():
            if c.course_id == course.course_id:
                course = c
                break
    else:
        for c in api.list_courses():
            if c.key == course.key:
                course = c
                break
    chapters = api.list_chapters(course)
    for ch in chapters:
        flag = "√" if ch.finished else " "
        console().print(f"[{flag}] {ch.index + 1:>3}. {ch.title}  (knowledgeid={ch.knowledge_id}, num={ch.num})")
    console().print(f"\n共 {len(chapters)} 章")
    return 0


def cmd_probe(cfg: Config, args: argparse.Namespace) -> int:
    """接口自检：逐项 GET，打印状态码与片段，便于判断哪一步失效。"""
    dump_dir = Path(args.dump) if args.dump else None
    if dump_dir:
        dump_dir.mkdir(parents=True, exist_ok=True)

    s = ChaoxingSession(cfg)
    checks: list[tuple[str, str]] = [
        ("登录页", ep.LOGIN_PAGE),
        ("首页", ep.HOME),
    ]
    results: list[tuple[str, str, int, int]] = []
    for name, url in checks:
        try:
            r = s.get(url, referer="https://i.chaoxing.com/")
            results.append((name, url, r.status_code, len(r.content or b"")))
            if dump_dir:
                (dump_dir / f"{name}.html").write_text(r.text or "", encoding="utf-8", errors="ignore")
        except Exception as exc:  # noqa: BLE001
            results.append((name, url, -1, 0))
            console().print(f"[red]{name} 失败: {exc}[/red]")

    try:
        ensure_login(s, cfg)
    except Exception as exc:  # noqa: BLE001
        console().print(f"[red]登录失败: {exc}[/red]")
        console().print(
            "[yellow]若提示「账号密码错误」，说明密码不对（学习通会按次数冻结 15 分钟）。\n"
            "改用 cookie：浏览器登录 v8.chaoxing.com → F12 → Network → 复制 cookie，\n"
            "填到 config.ini 的 [account] cookie = 里，然后重跑 probe。[/yellow]"
        )
        return 1

    api = ChaoxingAPI(s, cfg)
    api.person_id = s.s.cookies.get("personId", "") or api.person_id
    console().print(f"personId = {api.person_id or '未知'}")

    courses = api.list_courses()
    console().print(f"课程解析: {len(courses)} 门")
    if dump_dir:
        (dump_dir / "courses.json").write_text(
            json.dumps([c.__dict__ for c in courses], ensure_ascii=False, indent=2), encoding="utf-8"
        )

    if courses:
        c = courses[0]
        chapters = api.list_chapters(c)
        console().print(f"《{c.title}》章节解析: {len(chapters)} 章")
        if dump_dir:
            (dump_dir / "chapters.json").write_text(
                json.dumps([ch.__dict__ for ch in chapters], ensure_ascii=False, indent=2, default=str),
                encoding="utf-8",
            )
        if chapters:
            jobs = api.get_jobs(c, chapters[0])
            console().print(f"首章任务点: {len(jobs)} 个 -> {[(j.kind, j.title[:16]) for j in jobs]}")
            if dump_dir:
                (dump_dir / "jobs.json").write_text(
                    json.dumps([{**j.__dict__, "extra": None} for j in jobs], ensure_ascii=False, indent=2, default=str),
                    encoding="utf-8",
                )

    console().print()
    for name, url, code, size in results:
        color = "green" if code == 200 else "red"
        console().print(f"[{color}]{code:>4}[/{color}] {name:<8} {size:>8} B  {url}")
    console().print("\n[green]探针完成。若课程/章节为 0，用 --dump 保存的原始 HTML 对照选择器校准。[/green]")
    return 0


def cmd_show_config(cfg: Config, _args: argparse.Namespace) -> int:
    console().print_json(json.dumps(cfg_mod.dump(cfg), ensure_ascii=False, indent=2, default=str))
    return 0


def cmd_quiz(cfg: Config, args: argparse.Namespace) -> int:
    from .ai import AIAnswerer
    from .course import parse_course_spec
    from .quiz import run_quiz

    s = ChaoxingSession(cfg)
    ensure_login(s, cfg)
    api = ChaoxingAPI(s, cfg)
    course = parse_course_spec(args.course, s.s.cookies.get("personId", ""))
    if not course:
        console().print("[red]course 参数格式应为 courseId:clazzId[/red]")
        return 1
    res = run_quiz(api, AIAnswerer(cfg), cfg, course, None, args.work_id)  # type: ignore[arg-type]
    console().print(f"题目 {res.total}  作答 {res.answered}  达标 {res.accepted}  提交 {res.submitted}")
    console().print(res.message)
    for a in res.answers:
        console().print(f"  {a}")
    return 0 if res.submitted or cfg.runtime.dry_run else 2


def main(argv: list[str] | None = None) -> int:
    _fix_console_encoding()
    parser = build_parser()
    # 兼容 `python -m superstar run --only video`
    args = parser.parse_args(argv)
    cmd = args.cmd or "run"

    cfg = _load(args)
    handlers = {
        "run": cmd_run,
        "login": cmd_login,
        "logout": cmd_logout,
        "courses": cmd_courses,
        "chapters": cmd_chapters,
        "probe": cmd_probe,
        "show-config": cmd_show_config,
        "quiz": cmd_quiz,
    }
    fn = handlers.get(cmd, cmd_run)
    if not hasattr(args, "only"):
        args.only = ""  # type: ignore[attr-defined]
    if not hasattr(args, "course"):
        args.course = None  # type: ignore[attr-defined]
    try:
        return fn(cfg, args)
    except KeyboardInterrupt:
        try:
            from .tasks import close_player

            close_player()
        except Exception:  # noqa: BLE001
            pass
        console().print("\n[yellow]已中断（浏览器已关闭）[/yellow]")
        return 130
    except RedirectionToLogin as exc:
        console().print(f"[red]会话失效: {exc}  试试 `python -m superstar login`[/red]")
        return 3
    except Exception as exc:  # noqa: BLE001
        log.exception("运行失败: %s", exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

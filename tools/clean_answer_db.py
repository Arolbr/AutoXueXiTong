"""清理本地题库里被「卷头 / 污染选项」写进去的脏记录。

背景：
    旧版题干抽取会把作业卷头（题量/满分/作答时间）当成第 1 题题干，
    选项抽取又会把 `.answerBg` 容器和里面的字母 span 各记一次，
    于是库里存下这种 key：
        stem = "作业暂时保存提交(选修）项目一作业题量：5满分：100作答时间：…"
        options = [["A","对"],["B","A"],["B","错"],["D","B"]]
    这些 key 一旦命中，下次答题会直接复用错误答案，而且不再花 token 纠正。

用法：
    python tools/clean_answer_db.py            # 只预览，不删
    python tools/clean_answer_db.py --apply    # 备份后删除
"""
from __future__ import annotations

import json
import re
import shutil
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from superstar.config import load  # noqa: E402

# 卷头特征
JUNK_STEM = re.compile(r"题量\s*[:：]\s*\d|满分\s*[:：]\s*\d|作答时间|作业暂时保存|智能分析")
# 只由一个字母构成的「选项文本」，只可能来自被污染的抽取
LETTER_ONLY = re.compile(r"^[A-Za-z]$")


def is_junk(stem: str, options_json: str) -> tuple[bool, str]:
    if JUNK_STEM.search(stem or ""):
        return True, "题干是卷头"
    try:
        opts = json.loads(options_json or "[]")
    except ValueError:
        return True, "options 不是合法 JSON"
    if not isinstance(opts, list):
        return False, ""
    seen: set[str] = set()
    for o in opts:
        try:
            k, v = str(o[0]), str(o[1])
        except (TypeError, IndexError):
            return True, "options 结构异常"
        if LETTER_ONLY.match(v.strip()):
            return True, f"选项 {k} 的文本只有一个字母（{v}）"
        if k in seen:
            return True, f"选项字母重复（{k}）"
        seen.add(k)
    return False, ""


def main() -> int:
    apply = "--apply" in sys.argv
    cfg = load()
    db = cfg.storage.answer_db
    if not db.exists():
        print(f"题库不存在: {db}")
        return 0

    con = sqlite3.connect(db)
    rows = con.execute("SELECT key,qtype,stem,options,value FROM answers").fetchall()
    bad: list[tuple[str, str, str]] = []
    for key, qtype, stem, options, value in rows:
        junk, why = is_junk(stem, options)
        if junk:
            bad.append((key, why, f"{qtype} | {str(stem)[:42]}… -> {value!r}"))

    print(f"题库共 {len(rows)} 条，脏记录 {len(bad)} 条")
    for _key, why, desc in bad[:40]:
        print(f"  - [{why}] {desc}")
    if len(bad) > 40:
        print(f"  … 还有 {len(bad) - 40} 条")

    if not bad:
        return 0
    if not apply:
        print("\n只预览，未删除。确认无误后加 --apply 执行（会先备份）。")
        return 0

    backup = db.with_name(f"{db.name}.bak-{time.strftime('%Y%m%d-%H%M%S')}")
    shutil.copy2(db, backup)
    print(f"\n已备份到 {backup}")
    with con:
        con.executemany("DELETE FROM answers WHERE key=?", [(k,) for k, _w, _d in bad])
    left = con.execute("SELECT COUNT(*) FROM answers").fetchone()[0]
    con.close()
    print(f"已删除 {len(bad)} 条，剩余 {left} 条")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

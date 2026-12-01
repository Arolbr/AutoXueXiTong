"""验证 enc 算法：枚举参数组合，找能对上抓包值的那个。"""
from __future__ import annotations

from hashlib import md5

TARGET = "8d08e6704f09ec915445c03e98bd06cd"
CLAZZ = "145334073"
UID = "485338477"
JOBID = "1572166572028801"
OBJ = "fad31d108eaf3857d4c47551dac127d7"
DUR = 671
SALT = "d_yHJ!$pdA~5"


def md5hex(s: str) -> str:
    return md5(s.encode()).hexdigest()


def try_all() -> None:
    pats = {
        "A": lambda pt: f"[{CLAZZ}][{UID}][{JOBID}][{OBJ}][{pt * 1000}][{SALT}][{DUR * 1000}][0_{DUR}]",
        "B": lambda pt: f"[{CLAZZ}][{UID}][{JOBID}][{OBJ}][{pt}][{SALT}][{DUR}][0_{DUR}]",
        "C": lambda pt: f"[{CLAZZ}][{JOBID}][{OBJ}][{pt * 1000}][{SALT}][{DUR * 1000}][0_{DUR}]",
        "D": lambda pt: f"[{CLAZZ}][{UID}][{JOBID}][{OBJ}][{pt}][{SALT}][{DUR}][0_{DUR}]",
    }
    for name, fn in pats.items():
        for pt in (0, 1, 2, 30, 58, 59, 60, 84, 100):
            got = md5hex(fn(pt))
            flag = "  <<<< MATCH" if got == TARGET else ""
            print(f"{name} pt={pt:4d} -> {got}{flag}")


try_all()

# 再试一个方向：不带方括号
print("\n--- 无方括号 ---")
for pt in (0, 59):
    s = f"{CLAZZ}{UID}{JOBID}{OBJ}{pt * 1000}{SALT}{DUR * 1000}0_{DUR}"
    print(f"pt={pt} -> {md5hex(s)}")

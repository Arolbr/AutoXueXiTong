"""分析两个 APK：第三方是不是壳/辅助工具，官方的人脸 SDK 是什么。"""
from __future__ import annotations

import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
APK_DIR = ROOT / "data" / "apk"

FACE_SDK_HINTS = [
    ("旷视 FacePlusPlus", ["megvii", "facepp", "FaceLive"]),
    ("商汤 SenseTime", ["sense", "SenseID", "stmobile"]),
    ("百度人脸", ["baidu", "BDFace", "idl-face"]),
    ("腾讯优图", ["youtu", "YTFace"]),
    ("阿里/其他", ["aliyun", "faceverify"]),
    ("超星自研", ["chaoxing", "cxface", "starface"]),
    ("活体检测", ["liveness", "Liveness", "actionLive", "silentLive"]),
]

for name in ("chaoxing-mod.apk", "chaoxing-official.apk"):
    p = APK_DIR / name
    if not p.exists():
        print(f"缺文件 {name}")
        continue
    print(f"\n{'='*60}\n{name}  ({p.stat().st_size/1024/1024:.1f} MB)")
    try:
        z = zipfile.ZipFile(p)
    except Exception as exc:  # noqa: BLE001
        print("  打不开:", exc)
        continue
    names = z.namelist()
    print(f"  文件数: {len(names)}")

    so = [n for n in names if n.endswith(".so")]
    print(f"  .so 库: {len(so)}")
    for n in sorted({Path(s).name for s in so})[:18]:
        print("     ", n)

    # 关键目录
    for d in ("assets/", "lib/", "META-INF/"):
        cnt = sum(1 for n in names if n.startswith(d))
        print(f"  {d:12s} {cnt} 个")

    # 人脸 SDK 探测
    joined = "\n".join(names)
    print("  人脸 SDK 线索:")
    hit = False
    for label, keys in FACE_SDK_HINTS:
        found = [k for k in keys if k.lower() in joined.lower()]
        if found:
            hit = True
            print(f"     {label:16s} <- {found}")
    if not hit:
        print("     （文件名里没匹配到明显 SDK，可能在 dex 内部）")

    # dex 数量
    dex = [n for n in names if re.match(r"classes\d*\.dex", Path(n).name)]
    print(f"  dex: {len(dex)} 个 {[Path(d).name for d in dex[:6]]}")

    # 是否有主 APP 特征
    marker = [n for n in names if "chaoxing" in n.lower()]
    print(f"  含 chaoxing 的路径: {len(marker)}")
    for n in marker[:5]:
        print("     ", n[:90])

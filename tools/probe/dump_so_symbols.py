"""解析 libCrw*.so 的导出符号，找人脸/活体相关的 hook 点。"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LIB = ROOT / "data" / "apk" / "lib"

try:
    from elftools.elf.elffile import ELFFile
except ImportError:
    print("缺 pyelftools，尝试 pip 安装：")
    import subprocess

    subprocess.run([sys.executable, "-m", "pip", "install", "-q", "pyelftools"], check=False)
    from elftools.elf.elffile import ELFFile

KEY_HINTS = (
    "live", "face", "detect", "spoof", "liveness", "quality", "compare",
    "verify", "silent", "action", "crw", "init", "native", "jni",
)


def dump(path: Path) -> None:
    print(f"\n{'='*70}\n{path.name}  ({path.stat().st_size/1024:.0f} KB)")
    with path.open("rb") as fh:
        elf = ELFFile(fh)
        symtab = elf.get_section_by_name(".dynsym")
        if not symtab:
            print("  没有 .dynsym")
            return
        rows = []
        for sym in symtab.iter_symbols():
            name = sym.name or ""
            if not name:
                continue
            info = sym["st_info"]
            if info["type"] not in ("STT_FUNC", "STT_OBJECT"):
                continue
            if sym["st_shndx"] == "SHN_UNDEF":
                continue
            rows.append((name, hex(sym["st_value"]), sym["st_size"], info["type"]))

        print(f"  导出符号 {len(rows)} 个")
        # 先列关键
        key = [r for r in rows if any(h in r[0].lower() for h in KEY_HINTS)]
        print(f"  关键符号 {len(key)} 个：")
        for name, addr, size, typ in key[:40]:
            print(f"    {addr:>12s}  {size:>7d}  {typ:10s}  {name[:90]}")
        # Java_ 开头的 JNI
        jni = [r for r in rows if r[0].startswith("Java_")]
        if jni:
            print(f"\n  JNI 入口 {len(jni)} 个：")
            for name, addr, size, typ in jni[:25]:
                print(f"    {addr:>12s}  {name[:110]}")


for n in ("libCrwLiveDetect.so", "libCrwDLiveDetect.so", "libCrwSpoof_dazzl.so", "libCrwFastFaceDetect.so"):
    p = LIB / n
    if p.exists():
        dump(p)

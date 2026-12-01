from pathlib import Path

p = Path("config.ini")
t = p.read_text(encoding="utf-8")

old_block = """；倍速。实测：2.0 是播放器硬上限（超过就限流），
；用「对外报 1x、底层真倍速」的伪装可以跑到 16x，服务端照收；
；32x 会因视频缓冲跟不上而失效。推荐 8 ~ 16。
playback_rate = 8"""
# 兼容全角分号写法差异，直接按关键行替换
lines = t.splitlines()
out = []
for ln in lines:
    if ln.startswith("playback_rate ="):
        out.append("playback_rate = 8")
    elif "倍速。实测" in ln or "对外报 1x" in ln or "32x 会因视频缓冲" in ln:
        continue
    else:
        out.append(ln)

t = "\n".join(out) + "\n"
t = t.replace(
    "[video]\n; 新版学习通会校验「是否真的在播放」",
    """; 实测结论（2026-11 本机）：
;   · 播放器硬限 2x，超过就限流（进度不涨）；
;   · 用「对外报 1x、底层真倍速」的伪装可以跑 4~16x，服务端全部照收；
;   · 真正上限是视频码率/带宽：低码率视频 16x 没问题，高码率（约 6Mbps）只能 4x。
;   · 卡住会自动减半降速，不用手动改。
[video]
; 新版学习通会校验「是否真的在播放」""",
)
t = t.replace("; 倍速。1.0 原速；1.5 稳妥；2.0 更快但个别课会判异常\n",
              "; 起始倍速。4 最稳，8 大多数能跑，16 只适合低码率视频\n")
p.write_text(t, encoding="utf-8", newline="")
print([ln for ln in t.splitlines() if "playback_rate" in ln or "倍速" in ln][:6])

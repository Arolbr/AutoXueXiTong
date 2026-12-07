"""把一张照片转成 Chrome 假摄像头用的 Y4M 视频（无需 ffmpeg）。

用法：
    R:\\python\\python.exe -X utf8 tools\\make_face_y4m.py 照片.jpg [输出.y4m]

原理：Y4M = 明文头 + 每帧 "FRAME\\n" + Y/U/V 三个平面。
逐帧把照片做轻微缩放/平移（制造活体动感），循环播放即可骗过"画面是静止图"的检测。
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PIL import Image

W, H = 480, 360          # 分辨率越小文件越小；学习通要求不高
FPS = 15
SECONDS = 8


def frame_yuv(img: Image.Image, zoom: float) -> bytes:
    """按 zoom 轻微放缩后转 YUV420（BT.601 全范围）。"""
    w, h = int(W * zoom), int(H * zoom)
    im = img.resize((w, h), Image.LANCZOS)
    left = (w - W) // 2
    top = (h - H) // 2
    im = im.crop((left, top, left + W, top + H))
    arr = np.asarray(im.convert("RGB"), dtype=np.float32)

    r, g, b = arr[..., 0], arr[..., 1], arr[..., 2]
    y = 0.299 * r + 0.587 * g + 0.114 * b
    u = -0.169 * r - 0.331 * g + 0.500 * b + 128
    v = 0.500 * r - 0.419 * g - 0.081 * b + 128

    y = np.clip(y, 0, 255).astype(np.uint8)
    u = np.clip(u, 0, 255).astype(np.uint8)
    v = np.clip(v, 0, 255).astype(np.uint8)

    # 420：色度平面下采样一半
    u2 = u.reshape(H // 2, 2, W // 2, 2).mean(axis=(1, 3)).astype(np.uint8)
    v2 = v.reshape(H // 2, 2, W // 2, 2).mean(axis=(1, 3)).astype(np.uint8)
    return y.tobytes() + u2.tobytes() + v2.tobytes()


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    src = Path(sys.argv[1])
    if not src.exists():
        print(f"找不到照片: {src}")
        return 1
    out = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("data/face.y4m")
    out.parent.mkdir(parents=True, exist_ok=True)

    img = Image.open(src).convert("RGB")
    # 居中裁成 4:3，避免变形
    iw, ih = img.size
    want = W / H
    if iw / ih > want:
        nw = int(ih * want)
        img = img.crop(((iw - nw) // 2, 0, (iw + nw) // 2, ih))
    else:
        nh = int(iw / want)
        img = img.crop((0, (ih - nh) // 2, iw, (ih + nh) // 2))

    total = FPS * SECONDS
    with out.open("wb") as f:
        f.write(f"YUV4MPEG2 W{W} H{H} F{FPS}:1 Ip A1:1 C420jpeg\n".encode())
        for i in range(total):
            # 1.00 ~ 1.04 缓慢缩放，模拟轻微呼吸/移动
            zoom = 1.0 + 0.04 * (0.5 - 0.5 * np.cos(2 * np.pi * i / total))
            f.write(b"FRAME\n")
            f.write(frame_yuv(img, zoom))

    print(f"已生成: {out}  ({out.stat().st_size/1024/1024:.1f} MB, {total} 帧, {FPS}fps)")
    print("在 config.ini 里设置： [face] y4m = " + str(out).replace("\\", "/"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

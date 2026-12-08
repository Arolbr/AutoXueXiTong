"""准备人脸素材：输出 <base>.jpg 和 <base>.y4m 两份。

用法：
    python prep_face.py <输入文件> <输出基名>
输入支持：jpg/png/webp（图片）或 .y4m（视频）
输出：
    <输出基名>.jpg    给接口提交用（真彩原图）
    <输出基名>.y4m    给 Chrome 假摄像头用
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PIL import Image

W, H = 480, 360
FPS = 15
SECONDS = 8


def load_rgb(src: Path) -> Image.Image:
    if src.suffix.lower() == ".y4m":
        with src.open("rb") as f:
            header = f.readline().decode("ascii", "ignore")
            w = h = 0
            for tok in header.split():
                if tok.startswith("W"):
                    w = int(tok[1:])
                elif tok.startswith("H"):
                    h = int(tok[1:])
            if not f.readline().startswith(b"FRAME"):
                raise SystemExit("y4m 里没有帧")
            y = f.read(w * h)
        return Image.frombytes("L", (w, h), y).convert("RGB")
    return Image.open(src).convert("RGB")


def fit_4x3(img: Image.Image) -> Image.Image:
    iw, ih = img.size
    want = W / H
    if iw / ih > want:
        nw = int(ih * want)
        return img.crop(((iw - nw) // 2, 0, (iw + nw) // 2, ih))
    nh = int(iw / want)
    return img.crop((0, (ih - nh) // 2, iw, (ih + nh) // 2))


def frame_yuv(img: Image.Image, zoom: float) -> bytes:
    w, h = int(W * zoom), int(H * zoom)
    im = img.resize((w, h), Image.LANCZOS)
    im = im.crop(((w - W) // 2, (h - H) // 2, (w - W) // 2 + W, (h - H) // 2 + H))
    arr = np.asarray(im, dtype=np.float32)
    r, g, b = arr[..., 0], arr[..., 1], arr[..., 2]
    y = 0.299 * r + 0.587 * g + 0.114 * b
    u = -0.169 * r - 0.331 * g + 0.500 * b + 128
    v = 0.500 * r - 0.419 * g - 0.081 * b + 128
    y = np.clip(y, 0, 255).astype(np.uint8)
    u = np.clip(u, 0, 255).astype(np.uint8)
    v = np.clip(v, 0, 255).astype(np.uint8)
    u2 = u.reshape(H // 2, 2, W // 2, 2).mean(axis=(1, 3)).astype(np.uint8)
    v2 = v.reshape(H // 2, 2, W // 2, 2).mean(axis=(1, 3)).astype(np.uint8)
    return y.tobytes() + u2.tobytes() + v2.tobytes()


def main() -> int:
    if len(sys.argv) < 3:
        print(__doc__)
        return 2
    src, base = Path(sys.argv[1]), Path(sys.argv[2]).with_suffix("")
    base.parent.mkdir(parents=True, exist_ok=True)

    img = load_rgb(src)
    full = fit_4x3(img)

    jpg = base.with_suffix(".jpg")
    full.save(jpg, format="JPEG", quality=92)
    print(f"jpg: {jpg} ({jpg.stat().st_size // 1024} KB)")

    y4m = base.with_suffix(".y4m")
    total = FPS * SECONDS
    with y4m.open("wb") as f:
        f.write(f"YUV4MPEG2 W{W} H{H} F{FPS}:1 Ip A1:1 C420jpeg\n".encode())
        for i in range(total):
            zoom = 1.0 + 0.04 * (0.5 - 0.5 * np.cos(2 * np.pi * i / total))
            f.write(b"FRAME\n")
            f.write(frame_yuv(full, zoom))
    print(f"y4m: {y4m} ({y4m.stat().st_size / 1024 / 1024:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

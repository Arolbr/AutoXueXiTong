"""人脸素材：输出 <base>.jpg 与 <base>.y4m（给 Chrome 假摄像头用）。

针对"假摄像头成功率"做的优化：
  * 640x480 / 30fps（贴近真实摄像头常见规格，避免被识别为异常设备）
  * 缓速推近 + 轻微横移 + 亮度呼吸（避免"完全静止帧"被判静态图）
  * C420jpeg 色彩格式（Chrome 兼容性最好）

用法：
    python prep_face.py <输入图片/y4m> <输出基名>
"""
from __future__ import annotations

import sys
from pathlib import Path

import numpy as np
from PIL import Image

W, H = 640, 480
FPS = 30
SECONDS = 6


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
                raise SystemExit("y4m 没有帧")
            y = f.read(w * h)
        return Image.frombytes("L", (w, h), y).convert("RGB")
    return Image.open(src).convert("RGB")


def fit(img: Image.Image) -> Image.Image:
    iw, ih = img.size
    want = W / H
    if iw / ih > want:
        nw = int(ih * want)
        return img.crop(((iw - nw) // 2, 0, (iw + nw) // 2, ih))
    nh = int(iw / want)
    return img.crop((0, (ih - nh) // 2, iw, (ih + nh) // 2))


def frame(img: Image.Image, t: float, total: int) -> bytes:
    """t ∈ [0,1)：缓慢推近 + 横移 + 亮度呼吸。"""
    zoom = 1.0 + 0.05 * (0.5 - 0.5 * np.cos(2 * np.pi * t))
    dx = int(6 * np.sin(2 * np.pi * t))
    w, h = int(W * zoom), int(H * zoom)
    im = img.resize((w, h), Image.LANCZOS)
    left = (w - W) // 2 + dx
    top = (h - H) // 2
    im = im.crop((left, top, left + W, top + H))

    arr = np.asarray(im, dtype=np.float32)
    flick = 1.0 + 0.012 * np.sin(2 * np.pi * 2 * t)     # 亮度轻微起伏
    arr = np.clip(arr * flick, 0, 255)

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

    img = fit(load_rgb(src))
    jpg = base.with_suffix(".jpg")
    img.save(jpg, format="JPEG", quality=92)

    total = FPS * SECONDS
    y4m = base.with_suffix(".y4m")
    with y4m.open("wb") as f:
        f.write(f"YUV4MPEG2 W{W} H{H} F{FPS}:1 Ip A1:1 C420jpeg\n".encode())
        for i in range(total):
            f.write(b"FRAME\n")
            f.write(frame(img, i / total, total))

    print(f"jpg: {jpg} ({jpg.stat().st_size // 1024} KB)")
    print(f"y4m: {y4m} ({y4m.stat().st_size / 1024 / 1024:.1f} MB, {W}x{H}@{FPS}fps)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

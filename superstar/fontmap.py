"""学习通字体混淆（font-cxsecret）反混淆。

原理
----
学习通把题目文字换成"生僻字"，再用自定义字体把这些码位渲染成正确的字形：
屏幕上是「病毒」，DOM 里是「病嬿嬾孀」。

所以 DOM 文本对 AI 完全无意义，错题率就是这么来的。

做法
----
1. 在页面里找 `@font-face`（family 含 cxsecret，或任意自定义字体），拿字体文件字节；
2. 用 fontTools 解析 cmap，得到「假码位 → 字形」；
3. 用 PIL 把每个字形渲染成位图，和系统字体（simhei/simsun）渲染的常用汉字逐像素比对，
   字形完全一样 → 这个假码位其实就是那个汉字；
4. 生成映射表缓存到 data/fontmap-<sha1>.json，之后同一字体直接复用。
"""
from __future__ import annotations

import hashlib
import io
import json
import re
from pathlib import Path

import numpy as np

from .logger import get

log = get("fontmap")

CACHE_DIR = Path("data")
SIZE = 24           # 位图边长：24 已经足够区分字形，比 32 快近一倍
MAX_DIST = 0.18     # 归一化距离阈值，超过认为没匹配上


# ---------------------------------------------------------------- 候选字 ----
def _candidates() -> list[str]:
    """常用汉字（GB2312 可编码的那些）+ ASCII，约 6800 个。"""
    out: list[str] = [chr(c) for c in range(0x20, 0x7F)]
    for hi in range(0xB0, 0xF8):
        for lo in range(0xA1, 0xFF):
            try:
                ch = bytes([hi, lo]).decode("gb2312")
            except Exception:  # noqa: BLE001
                continue
            if ch not in out:
                out.append(ch)
    return out


_CAND_CACHE: tuple[list[str], np.ndarray] | None = None


_FONT_CACHE: dict[str, object] = {}
_CAND_FILE = CACHE_DIR / f"fontcand{SIZE}.npy"


def _font_obj(font_bytes: bytes):
    """缓存 FreeType 字体对象：ImageFont.truetype 每次都要重新解析字体，6800 次就是灾难。"""
    from PIL import ImageFont

    key = hashlib.sha1(font_bytes).hexdigest()[:16]
    obj = _FONT_CACHE.get(key)
    if obj is None:
        obj = ImageFont.truetype(io.BytesIO(font_bytes), SIZE)
        _FONT_CACHE[key] = obj
    return obj


def _render(font_bytes: bytes, text: str) -> np.ndarray | None:
    from PIL import Image, ImageDraw

    try:
        f = _font_obj(font_bytes)
    except Exception:  # noqa: BLE001
        return None
    img = Image.new("L", (SIZE, SIZE), 255)
    ImageDraw.Draw(img).text((2, 0), text, font=f, fill=0)
    arr = np.asarray(img, dtype=np.float32) / 255.0
    return 1.0 - arr          # 黑底白字，便于比较


def _candidate_matrix() -> tuple[list[str], np.ndarray]:
    global _CAND_CACHE
    if _CAND_CACHE is not None:
        return _CAND_CACHE
    chars = _candidates()
    font_file = b""
    for p in ("C:/Windows/Fonts/simhei.ttf", "C:/Windows/Fonts/simsun.ttc"):
        try:
            font_file = Path(p).read_bytes()
            break
        except Exception:  # noqa: BLE001
            continue
    if not font_file:
        log.warning("找不到系统字体（simhei/simsun），无法建映射")
        _CAND_CACHE = (chars, np.zeros((0, SIZE * SIZE), dtype=np.float32))
        return _CAND_CACHE
    if _CAND_FILE.exists():
        try:
            keep = json.loads(_CAND_FILE.with_suffix(".json").read_text(encoding="utf-8"))
            mat = np.load(_CAND_FILE)
            if len(keep) == len(mat):
                _CAND_CACHE = (keep, mat)
                return _CAND_CACHE
        except Exception:  # noqa: BLE001
            pass

    vecs = []
    keep: list[str] = []
    for ch in chars:
        v = _render(font_file, ch)
        if v is None:
            continue
        vecs.append(v.reshape(-1))
        keep.append(ch)
    mat = np.stack(vecs) if vecs else np.zeros((0, SIZE * SIZE), dtype=np.float32)
    _CAND_CACHE = (keep, mat)
    try:
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        np.save(_CAND_FILE, mat)
        _CAND_FILE.with_suffix(".json").write_text(json.dumps(keep, ensure_ascii=False), encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    return _CAND_CACHE


# ---------------------------------------------------------------- 字体解析 ----
def _font_to_bytes(raw: bytes) -> bytes:
    """woff/woff2 → ttf（PIL 只认 ttf）。"""
    if raw[:4] in (b"\x00\x01\x00\x00", b"OTTO", b"true"):
        return raw
    from fontTools.ttLib import TTFont

    f = TTFont(io.BytesIO(raw))
    f.flavor = None
    buf = io.BytesIO()
    f.save(buf)
    return buf.getvalue()


def build_mapping(font_raw: bytes, wanted: str = "") -> dict[str, str]:
    """字形比对，返回 {假字: 真字}。

    wanted: 页面里实际出现过的字符。只还原这些，不然一个全量中文字体
    有两万多码位，逐个渲染要十几分钟（实测踩过）。
    """
    from fontTools.ttLib import TTFont

    try:
        ttf = _font_to_bytes(font_raw)
    except Exception as exc:  # noqa: BLE001
        log.warning("字体转换失败: %s", exc)
        return {}

    try:
        tt = TTFont(io.BytesIO(ttf))
        cmap: dict[int, str] = {}
        for table in tt["cmap"].tables:
            cmap.update(table.cmap)
    except Exception as exc:  # noqa: BLE001
        log.warning("字体解析失败: %s", exc)
        return {}

    chars, mat = _candidate_matrix()
    if not len(chars):
        return {}

    if wanted:
        codes = [ord(c) for c in dict.fromkeys(wanted) if ord(c) in cmap]
    else:
        codes = [c for c in cmap if 0x4E00 <= c <= 0x9FFF][:1500]

    mapping: dict[str, str] = {}
    for code in codes:
        fake = chr(code)
        if not (0x4E00 <= code <= 0x9FFF or 0x20 <= code <= 0x7E):
            continue
        v = _render(ttf, fake)
        if v is None:
            continue
        vec = v.reshape(-1)
        if not vec.any():
            continue
        d = np.abs(mat - vec).mean(axis=1)
        idx = int(d.argmin())
        if d[idx] <= MAX_DIST:
            real = chars[idx]
            if real != fake:
                mapping[fake] = real
    return mapping


# ---------------------------------------------------------------- 缓存 ----
def _cache_path(font_raw: bytes) -> Path:
    h = hashlib.sha1(font_raw).hexdigest()[:16]
    return CACHE_DIR / f"fontmap-{h}.json"


def cached_mapping(font_raw: bytes) -> dict[str, str]:
    path = _cache_path(font_raw)
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            pass
    return {}


def mapping_for(font_raw: bytes, wanted: str = "") -> dict[str, str]:
    path = _cache_path(font_raw)
    if path.exists():
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
            if not wanted or all(mapping_has(cached, ch) for ch in wanted):
                return cached
            mp = dict(cached)
            mp.update(build_mapping(font_raw, wanted))
            return mp
        except Exception:  # noqa: BLE001
            pass
    mp = build_mapping(font_raw, wanted)
    if mp:
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(json.dumps(mp, ensure_ascii=False), encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
    return mp


def mapping_has(mapping: dict[str, str], ch: str) -> bool:
    return ch in mapping or not (0x4E00 <= ord(ch) <= 0x9FFF)


def apply(mapping: dict[str, str], text: str) -> str:
    if not mapping or not text:
        return text
    return "".join(mapping.get(ch, ch) for ch in text)


# ---------------------------------------------------------------- 页面采集 ----
JS_FONT_URLS = r"""(()=>{
  const urls=[];
  const push=(s)=>{ if(s && urls.indexOf(s)<0) urls.push(s); };
  for (const ss of document.styleSheets){
    try{
      for (const r of ss.cssRules){
        const t=r.cssText||'';
        if(r.type===5 || /@font-face/i.test(t)){
          const m=t.match(/url\(["']?([^"')]+)["']?\)/i);
          if(m) push(m[1]);
        }
      }
    }catch(e){}
  }
  document.querySelectorAll('style').forEach(s=>{
    const t=s.textContent||'';
    if(/@font-face/i.test(t)){
      const re=/url\(["']?([^"')]+)["']?\)/gi; let m;
      while((m=re.exec(t))) push(m[1]);
    }
  });
  return JSON.stringify(urls.slice(0,8));
})()"""

JS_FETCH_B64 = r"""(async(url)=>{
  try{
    const r = await fetch(url, {credentials:'include'});
    const b = await r.arrayBuffer();
    let s=''; const u=new Uint8Array(b);
    for(let i=0;i<u.length;i++) s+=String.fromCharCode(u[i]);
    return JSON.stringify({ok:true, size:u.length, b64:btoa(s)});
  }catch(e){ return JSON.stringify({ok:false, err:String(e)}); }
})"""


def fetch_from_page(player, session=None) -> bytes:
    """从当前页面拿到混淆字体字节（优先 CDP 抓，失败退回 requests）。"""
    try:
        raw = player._eval(JS_FONT_URLS, 15)
        urls = json.loads(raw) if raw else []
    except Exception:  # noqa: BLE001
        urls = []
    if not urls:
        return b""
    for u in urls:
        if not re.search(r"\.(woff2?|ttf|otf)(\?|$)", u, re.I):
            continue
        try:
            js = f"({JS_FETCH_B64})({json.dumps(u)})"
            raw = player._eval(f"(async()=>{js})()", 25)
            data = json.loads(raw) if raw else {}
            if data.get("ok") and data.get("b64"):
                import base64

                return base64.b64decode(data["b64"])
        except Exception:  # noqa: BLE001
            pass
        if session is not None:
            try:
                r = session.get(u, referer=u)
                if r.status_code == 200 and len(r.content or b"") > 1024:
                    return r.content
            except Exception:  # noqa: BLE001
                pass
    return b""


def ensure_mapping(player, session=None, text: str = "") -> dict[str, str]:
    """拿当前页面的字体并建映射（失败返回空字典）。"""
    raw = fetch_from_page(player, session)
    if not raw:
        log.debug("页面里没找到可用的混淆字体")
        return {}
    mp = mapping_for(raw, text)
    if mp:
        log.info("字体反混淆：%d 个字形已还原（字体 %d 字节）", len(mp), len(raw))
    else:
        log.warning("字体反混淆失败：字形没能匹配到标准汉字（%d 字节）", len(raw))
    return mp

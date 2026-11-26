#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""common.py -- 曼德博集与三体演示共用的底层工具。

包含:
  * 本地依赖目录 _vendor 的自动挂载
  * 统一时间基: fps(每秒更新次数) / dt(每次更新的虚拟时间) / duration(总时长)
  * 连续调色板、背景、暗角、字体
  * ffmpeg 原始帧管道视频写入、WAV 写入、音视频封装
"""

from __future__ import annotations

import math
import os
import shutil
import subprocess
import sys
import tempfile
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

# --------------------------------------------------------------------------
# 本地依赖目录(本机无法写系统 site-packages,因此把 wheel 解包在这里)
# --------------------------------------------------------------------------
ROOT = Path(__file__).resolve().parent
VENDOR_DIR = ROOT / "_vendor"
if VENDOR_DIR.is_dir():
    _vendor = str(VENDOR_DIR)
    if _vendor not in sys.path:
        sys.path.insert(0, _vendor)

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont


# --------------------------------------------------------------------------
# 基础小工具
# --------------------------------------------------------------------------
def clamp(x: float, lo: float, hi: float) -> float:
    return lo if x < lo else hi if x > hi else x


def lerp(a, b, t):
    return a + (b - a) * t


def smoothstep(t: float) -> float:
    t = clamp(t, 0.0, 1.0)
    return t * t * (3.0 - 2.0 * t)


def hex_rgb(s: str) -> tuple[int, int, int]:
    s = s.strip().lstrip("#")
    return tuple(int(s[i : i + 2], 16) for i in (0, 2, 4))


def human_time(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    m, s = divmod(seconds, 60.0)
    if m >= 1:
        return f"{int(m):d}:{s:05.2f}"
    return f"{s:.2f}s"


def ensure_dir(path: str | Path) -> Path:
    p = Path(path)
    p.mkdir(parents=True, exist_ok=True)
    return p


# --------------------------------------------------------------------------
# 时间基
# --------------------------------------------------------------------------
@dataclass
class TimeBase:
    fps: float
    dt: float
    duration: float
    frames: int

    @property
    def real_duration(self) -> float:
        return self.frames / self.fps

    @property
    def virtual_duration(self) -> float:
        return (self.frames - 1) * self.dt

    def time_of_frame(self, i: int) -> float:
        return i * self.dt

    def summary(self) -> str:
        return (
            f"fps={self.fps:g}  dt={self.dt:.6g}s  frames={self.frames}  "
            f"实际时长={self.real_duration:.3f}s  虚拟时间={self.virtual_duration:.3f}s"
        )


def add_time_args(parser, duration: float = 20.0) -> None:
    g = parser.add_argument_group("时间控制(两个任务通用)")
    g.add_argument(
        "--fps",
        type=float,
        default=30.0,
        help="每秒更新次数,也就是视频帧率(默认 30)",
    )
    g.add_argument(
        "--dt",
        type=float,
        default=None,
        help="每次更新推进的虚拟时间,单位秒;默认等于 1/fps",
    )
    g.add_argument(
        "--duration",
        type=float,
        default=duration,
        help=f"总时长,单位秒(默认 {duration:g});总帧数 = round(duration * fps)",
    )


def resolve_timebase(args) -> TimeBase:
    fps = float(args.fps)
    if not (0.5 <= fps <= 240.0):
        raise SystemExit("--fps 必须在 0.5 到 240 之间")
    dt = float(args.dt) if args.dt is not None else 1.0 / fps
    if not (1e-6 <= dt <= 60.0):
        raise SystemExit("--dt 必须在 1e-6 到 60 秒之间")
    duration = float(args.duration)
    if duration <= 0:
        raise SystemExit("--duration 必须大于 0")
    frames = max(1, int(round(duration * fps)))
    tb = TimeBase(fps=fps, dt=dt, duration=duration, frames=frames)
    print(f"[时间基] {tb.summary()}", flush=True)
    return tb


# --------------------------------------------------------------------------
# ffmpeg
# --------------------------------------------------------------------------
_FFMPEG: str | None = None


def find_ffmpeg() -> str:
    """优先使用 imageio-ffmpeg 自带的二进制,其次系统 PATH 中的 ffmpeg。"""
    global _FFMPEG
    if _FFMPEG:
        return _FFMPEG

    candidates: list[str] = []
    env = os.environ.get("FFMPEG_BIN")
    if env:
        candidates.append(env)
    try:
        import imageio_ffmpeg  # type: ignore

        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe:
            candidates.append(exe)
    except Exception:
        pass
    which = shutil.which("ffmpeg")
    if which:
        candidates.append(which)

    for c in candidates:
        if c and Path(c).exists():
            _FFMPEG = str(Path(c))
            return _FFMPEG
    raise RuntimeError(
        "找不到 ffmpeg。请安装 imageio-ffmpeg(pip install imageio-ffmpeg),"
        "或把 ffmpeg 放到 PATH,或设置环境变量 FFMPEG_BIN。"
    )


def ffmpeg_version() -> str:
    exe = find_ffmpeg()
    try:
        out = subprocess.run(
            [exe, "-version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
        ).stdout
        return out.splitlines()[0] if out else "unknown"
    except Exception:
        return "unknown"


class VideoWriter:
    """把 RGB 帧通过管道喂给 ffmpeg,编码为 H.264 MP4。"""

    def __init__(
        self,
        path: str | Path,
        width: int,
        height: int,
        fps: float,
        crf: int = 18,
        preset: str = "medium",
        ffmpeg: str | None = None,
    ) -> None:
        self.path = Path(path)
        ensure_dir(self.path.parent)
        self.width = int(width) - int(width) % 2
        self.height = int(height) - int(height) % 2
        if (self.width, self.height) != (width, height):
            print(
                f"[提示] 视频尺寸调整为偶数 {self.width}x{self.height}", flush=True
            )
        self.fps = float(fps)
        self._log_path = self.path.with_suffix(".ffmpeg.log")
        self._log = open(self._log_path, "wb")
        exe = ffmpeg or find_ffmpeg()
        cmd = [
            exe,
            "-y",
            "-loglevel",
            "error",
            "-f",
            "rawvideo",
            "-vcodec",
            "rawvideo",
            "-s",
            f"{self.width}x{self.height}",
            "-pix_fmt",
            "rgb24",
            "-r",
            f"{self.fps:g}",
            "-i",
            "-",
            "-an",
            "-c:v",
            "libx264",
            "-preset",
            preset,
            "-crf",
            str(crf),
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(self.path),
        ]
        self.proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=self._log,
        )
        self._written = 0

    def write(self, frame: Image.Image | np.ndarray) -> None:
        if isinstance(frame, Image.Image):
            if frame.size != (self.width, self.height):
                frame = frame.convert("RGB").resize(
                    (self.width, self.height), Image.LANCZOS
                )
            elif frame.mode != "RGB":
                frame = frame.convert("RGB")
            arr = np.asarray(frame, dtype=np.uint8)
        else:
            arr = np.asarray(frame, dtype=np.uint8)
            if arr.shape != (self.height, self.width, 3):
                raise ValueError(
                    f"帧尺寸不对: {arr.shape}, 期望 {(self.height, self.width, 3)}"
                )
        try:
            assert self.proc.stdin is not None
            self.proc.stdin.write(arr.tobytes())
        except (BrokenPipeError, OSError) as exc:
            self._raise_with_log(f"写入视频失败: {exc}")
        self._written += 1

    def close(self) -> None:
        if self.proc.stdin:
            try:
                self.proc.stdin.close()
            except Exception:
                pass
        ret = self.proc.wait()
        try:
            self._log.close()
        except Exception:
            pass
        if ret != 0:
            self._raise_with_log(f"ffmpeg 编码失败 (exit {ret})")
        try:
            self._log_path.unlink()
        except OSError:
            pass
        if not self.path.exists() or self.path.stat().st_size < 1024:
            raise RuntimeError(f"视频文件没有正常生成: {self.path}")
        print(
            f"[视频] {self.path.name}  {self._written} 帧  "
            f"{self.path.stat().st_size / 1e6:.1f} MB",
            flush=True,
        )

    def _raise_with_log(self, msg: str) -> None:
        try:
            self._log.flush()
            text = self._log_path.read_text(errors="replace")[-2000:]
        except Exception:
            text = "(无日志)"
        raise RuntimeError(f"{msg}\n--- ffmpeg ---\n{text}")


def mux_audio(
    video_path: str | Path,
    audio_path: str | Path,
    output_path: str | Path,
    ffmpeg: str | None = None,
) -> Path:
    """把视频与 WAV 封装成带 AAC 音轨的 MP4。"""
    video_path = Path(video_path)
    audio_path = Path(audio_path)
    output_path = Path(output_path)
    ensure_dir(output_path.parent)
    tmp = output_path.with_name(output_path.stem + ".__mux.mp4")
    if tmp.exists():
        tmp.unlink()
    exe = ffmpeg or find_ffmpeg()
    cmd = [
        exe,
        "-y",
        "-loglevel",
        "error",
        "-i",
        str(video_path),
        "-i",
        str(audio_path),
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-shortest",
        "-movflags",
        "+faststart",
        str(tmp),
    ]
    res = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if res.returncode != 0 or not tmp.exists():
        raise RuntimeError(f"音视频封装失败:\n{res.stderr[-2000:]}")
    os.replace(tmp, output_path)
    return output_path


# --------------------------------------------------------------------------
# 音频文件
# --------------------------------------------------------------------------
def write_wav(path: str | Path, audio: np.ndarray, sample_rate: int = 44100) -> Path:
    """audio: float32/float64, shape (n,) 或 (n,2), 范围约 [-1, 1]。"""
    path = Path(path)
    ensure_dir(path.parent)
    a = np.asarray(audio, dtype=np.float64)
    if a.ndim == 1:
        a = np.stack([a, a], axis=1)
    if a.ndim != 2 or a.shape[1] != 2:
        raise ValueError("音频必须是 (n,) 或 (n,2)")
    a = np.clip(a, -1.0, 1.0)
    pcm = (a * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(int(sample_rate))
        wf.writeframes(pcm.tobytes())
    return path


def read_wav(path: str | Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as wf:
        sr = wf.getframerate()
        n = wf.getnframes()
        ch = wf.getnchannels()
        data = np.frombuffer(wf.readframes(n), dtype="<i2").astype(np.float32) / 32768.0
    if ch == 2:
        data = data.reshape(-1, 2)
    return data, sr


# --------------------------------------------------------------------------
# 颜色 / 调色板 / 背景
# --------------------------------------------------------------------------
def make_cyclic_palette(stops: Sequence[tuple[float, str]], n: int = 4096) -> np.ndarray:
    """在 RGB 空间做平滑、首尾相接的循环调色板。

    stops: [(位置 0..1, '#rrggbb'), ...], 位置递增, 最好以 0 开始。
    返回 (n,3) uint8。
    """
    pts = [(float(p), np.array(hex_rgb(c), dtype=np.float32)) for p, c in stops]
    pts.sort(key=lambda x: x[0])
    if pts[0][0] > 0:
        pts.insert(0, (0.0, pts[0][1]))
    if pts[-1][0] < 1.0:
        pts.append((1.0, pts[0][1]))
    else:
        pts[-1] = (1.0, pts[0][1])

    pos = np.array([p for p, _ in pts], dtype=np.float32)
    cols = np.stack([c for _, c in pts], axis=0)

    x = np.linspace(0.0, 1.0, n, endpoint=False, dtype=np.float32)
    idx = np.searchsorted(pos, x, side="right") - 1
    idx = np.clip(idx, 0, len(pos) - 2)
    t = (x - pos[idx]) / np.maximum(pos[idx + 1] - pos[idx], 1e-8)
    t = t * t * (3.0 - 2.0 * t)
    rgb = cols[idx] * (1.0 - t[:, None]) + cols[idx + 1] * t[:, None]
    return np.clip(rgb, 0, 255).astype(np.uint8)


def colorize_escape(
    mu: np.ndarray,
    palette: np.ndarray,
    freq: float,
    phase: float,
    interior: tuple[int, int, int] = (3, 5, 12),
) -> np.ndarray:
    """把连续逃逸时间 mu(<0 表示集合内部)映射成 RGB 图像。"""
    h, w = mu.shape
    out = np.empty((h, w, 3), dtype=np.uint8)
    outside = mu >= 0.0
    n = len(palette)
    idx = (mu[outside] * freq + phase) % 1.0
    p = idx * (n - 1)
    i0 = p.astype(np.int32)
    f = (p - i0).astype(np.float32)[:, None]
    i1 = (i0 + 1) % n
    rgb = palette[i0].astype(np.float32) * (1.0 - f) + palette[i1].astype(
        np.float32
    ) * f
    out[outside] = np.clip(rgb, 0, 255).astype(np.uint8)
    out[~outside] = interior
    return out


def make_background(
    width: int,
    height: int,
    top: tuple[int, int, int],
    bottom: tuple[int, int, int],
    glows: Sequence[tuple[float, float, float, tuple[int, int, int], float]] = (),
) -> Image.Image:
    """竖直渐变 + 若干柔和的径向光斑。glows: (cx,cy,半径占比,颜色,强度)。"""
    yy = np.linspace(0.0, 1.0, height, dtype=np.float32)[:, None, None]
    a = np.array(top, dtype=np.float32)[None, None, :]
    b = np.array(bottom, dtype=np.float32)[None, None, :]
    base = a * (1.0 - yy) + b * yy
    base = np.broadcast_to(base, (height, width, 3)).copy()

    if glows:
        xg = np.linspace(0.0, 1.0, width, dtype=np.float32)[None, :]
        yg = np.linspace(0.0, 1.0, height, dtype=np.float32)[:, None]
        aspect = width / max(height, 1)
        for cx, cy, rad, color, strength in glows:
            d = np.sqrt(((xg - cx) * aspect) ** 2 + (yg - cy) ** 2)
            m = np.exp(-((d / max(rad, 1e-4)) ** 2) * 2.2) * float(strength)
            base += np.array(color, dtype=np.float32)[None, None, :] * m[:, :, None]
    return Image.fromarray(np.clip(base, 0, 255).astype(np.uint8), "RGB")


def vignette_image(width: int, height: int, strength: float = 0.30, power: float = 2.4) -> Image.Image:
    """返回可与画面相乘的暗角图(RGB)。"""
    x = np.linspace(-1.0, 1.0, width, dtype=np.float32)[None, :]
    y = np.linspace(-1.0, 1.0, height, dtype=np.float32)[:, None] * (height / max(width, 1))
    r = np.sqrt(x * x + y * y) / 1.15
    v = 1.0 - float(strength) * np.clip(r, 0.0, 1.0) ** float(power)
    g = np.clip(v * 255.0, 0, 255).astype(np.uint8)
    return Image.fromarray(g, "L").convert("RGB")


# --------------------------------------------------------------------------
# 字体 / 绘制
# --------------------------------------------------------------------------
_FONT_DIRS = [
    Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts",
    Path("/usr/share/fonts"),
    Path("/System/Library/Fonts"),
    Path.home() / "AppData/Local/Microsoft/Windows/Fonts",
]
_FONT_FILES = {
    "ui": ["segoeui.ttf", "arial.ttf", "DejaVuSans.ttf"],
    "bold": ["segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"],
    "mono": ["consola.ttf", "cour.ttf", "DejaVuSansMono.ttf"],
    "mono_bold": ["consolab.ttf", "courbd.ttf", "DejaVuSansMono-Bold.ttf"],
    "cjk": ["msyh.ttc", "simhei.ttf", "PingFang.ttc", "NotoSansCJK-Regular.ttc"],
    "cjk_bold": ["msyhbd.ttc", "msyhbd.ttf", "simhei.ttf", "PingFang.ttc"],
}
_FONT_CACHE: dict[tuple[str, int], ImageFont.FreeTypeFont] = {}


def font(kind: str, size: int) -> ImageFont.FreeTypeFont:
    size = max(6, int(size))
    key = (kind, size)
    if key in _FONT_CACHE:
        return _FONT_CACHE[key]
    for name in _FONT_FILES.get(kind, _FONT_FILES["ui"]):
        for d in _FONT_DIRS:
            p = d / name
            if p.exists():
                try:
                    f = ImageFont.truetype(str(p), size)
                    _FONT_CACHE[key] = f
                    return f
                except Exception:
                    continue
    f = ImageFont.load_default()
    _FONT_CACHE[key] = f  # type: ignore[assignment]
    return f  # type: ignore[return-value]


def rounded_panel(
    img: Image.Image,
    box: Sequence[float],
    radius: float = 12,
    fill: tuple[int, int, int, int] = (8, 12, 22, 150),
    outline: tuple[int, int, int, int] | None = (100, 130, 170, 55),
    width: int = 1,
) -> Image.Image:
    """在图像上叠一个半透明圆角面板;返回新 RGB 图。"""
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(overlay)
    d.rounded_rectangle(tuple(box), radius=radius, fill=fill, outline=outline, width=width)
    return Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")


# --------------------------------------------------------------------------
# 进度条
# --------------------------------------------------------------------------
def make_progress(iterable: Iterable, total: int, desc: str):
    try:
        from tqdm import tqdm  # type: ignore

        return tqdm(
            iterable,
            total=total,
            desc=desc,
            ncols=96,
            dynamic_ncols=True,
            file=sys.stdout,
            leave=True,
        )
    except Exception:
        return iterable


# --------------------------------------------------------------------------
# 自检:python common.py
# --------------------------------------------------------------------------
def _selftest() -> None:
    import time

    print("numpy", np.__version__)
    print("Pillow", Image.__version__)
    print("ffmpeg", ffmpeg_version())
    print("_vendor", VENDOR_DIR, VENDOR_DIR.is_dir())

    out = ensure_dir(ROOT / "outputs" / "_selftest")
    w, h, fps = 192, 108, 10
    frames = 10

    pal = make_cyclic_palette(
        [(0.0, "#2b0f54"), (0.25, "#0f7fd6"), (0.5, "#17d4c4"), (0.75, "#ff9e4a"), (1.0, "#d84bff")]
    )
    t0 = time.time()
    vw = VideoWriter(out / "selftest_silent.mp4", w, h, fps, crf=24, preset="veryfast")
    for i in range(frames):
        yy = np.linspace(0, 1, h, dtype=np.float32)[:, None]
        xx = np.linspace(0, 1, w, dtype=np.float32)[None, :]
        field = np.sin(10 * xx + i * 0.7) * np.cos(8 * yy - i * 0.4)
        rgb = pal[((field + 1) * 0.5 * (len(pal) - 1)).astype(np.int32)]
        img = Image.fromarray(rgb, "RGB")
        d = ImageDraw.Draw(img)
        d.text((8, 8), f"frame {i}", font=font("mono", 12), fill=(255, 255, 255))
        vw.write(img)
    vw.close()

    sr = 44100
    t = np.arange(int(sr * frames / fps), dtype=np.float32) / sr
    tone = 0.2 * np.sin(2 * np.pi * 440 * t) * np.exp(-t * 2)
    write_wav(out / "selftest.wav", tone, sr)
    mux_audio(out / "selftest_silent.mp4", out / "selftest.wav", out / "selftest.mp4")
    print(f"selftest ok  {time.time() - t0:.2f}s  -> {out / 'selftest.mp4'}")


if __name__ == "__main__":
    _selftest()

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""mandelbrot.py -- 曼德博集合生成过程可视化(图片 + 视频)。

特点
  * 连续逃逸时间(smooth iteration)着色,无可见色带
  * 高饱和循环调色板 + 缓慢色相流动,过渡自然
  * 2x 超采样抗锯齿,可选 bloom 辉光与暗角
  * 两种生成叙事:
      zoom   (默认) 镜头持续深入,迭代上限随深度自动增加,
             细丝结构在"越算越多"的过程中逐渐显现
      refine        固定镜头,迭代上限随时间增长,
             展示从粗糙轮廓到精细边界的计算过程
  * 统一时间基:--fps / --dt / --duration

用法示例
    python mandelbrot.py --duration 12 --fps 30
    python mandelbrot.py --mode refine --iter-start 20 --iter-rate 40
    python mandelbrot.py --palette ember --width 960 --height 540
    python mandelbrot.py --no-video --png-width 2560 --png-height 1440
"""

from __future__ import annotations

import argparse
import math
import sys
import time
from pathlib import Path

import common as C

import numpy as np
from numba import njit, prange
from PIL import Image, ImageChops, ImageDraw, ImageFilter


# --------------------------------------------------------------------------
# numba 内核:连续逃逸时间
# --------------------------------------------------------------------------
@njit(cache=True, parallel=True, fastmath=True)
def _mandel_kernel(
    width: int,
    height: int,
    x0: float,
    x1: float,
    y0: float,
    y1: float,
    max_iter: int,
    bail: float,
):
    mu_out = np.empty((height, width), np.float32)
    dist_out = np.empty((height, width), np.float32)
    log2 = math.log(2.0)
    for j in prange(height):
        y = y0 + (y1 - y0) * (j + 0.5) / height
        for i in range(width):
            x = x0 + (x1 - x0) * (i + 0.5) / width
            zx = 0.0
            zy = 0.0
            dx = 0.0
            dy = 0.0
            n = 0
            while n < max_iter:
                zx2 = zx * zx
                zy2 = zy * zy
                if zx2 + zy2 > bail:
                    break
                # 距离估计所需的导数 dz/dc
                ndx = 2.0 * (zx * dx - zy * dy) + 1.0
                ndy = 2.0 * (zx * dy + zy * dx)
                dx = ndx
                dy = ndy
                zy = 2.0 * zx * zy + y
                zx = zx2 - zy2 + x
                n += 1
            if n == max_iter:
                mu_out[j, i] = -1.0
                dist_out[j, i] = 1e9
            else:
                m2 = zx * zx + zy * zy
                mod = math.sqrt(m2)
                dmag = math.sqrt(dx * dx + dy * dy)
                if m2 < 1e-30:
                    mu_out[j, i] = float(n)
                    dist_out[j, i] = 0.0
                else:
                    log_zn = 0.5 * math.log(m2)
                    nu = math.log(log_zn / log2) / log2
                    mu = n + 1.0 - nu
                    mu_out[j, i] = mu if mu > 0.0 else 0.0
                    dist_out[j, i] = mod * math.log(mod) / max(dmag, 1e-20)
    return mu_out, dist_out


# --------------------------------------------------------------------------
# 调色板
# --------------------------------------------------------------------------
PALETTES = {
    "cosmic": [
        (0.00, "#04040c"),
        (0.07, "#0a1235"),
        (0.16, "#123f8f"),
        (0.26, "#0f86b8"),
        (0.36, "#1fd0c0"),
        (0.46, "#8fe87a"),
        (0.56, "#ffe66d"),
        (0.66, "#ff9e4a"),
        (0.76, "#ff5e7a"),
        (0.86, "#b44dff"),
        (0.94, "#5a1fa0"),
        (1.00, "#04040c"),
    ],
    "ember": [
        (0.00, "#0a0306"),
        (0.10, "#2a0710"),
        (0.22, "#6b0f22"),
        (0.34, "#b52a2a"),
        (0.46, "#f05a28"),
        (0.58, "#ffb03a"),
        (0.68, "#ffe08a"),
        (0.78, "#ff6b6b"),
        (0.88, "#b43a7a"),
        (0.95, "#4a0f30"),
        (1.00, "#0a0306"),
    ],
    "ice": [
        (0.00, "#02060f"),
        (0.10, "#071a33"),
        (0.22, "#0d3b66"),
        (0.34, "#147a9e"),
        (0.46, "#2fc4d8"),
        (0.58, "#9fe8ff"),
        (0.68, "#dff7ff"),
        (0.78, "#7f9fff"),
        (0.88, "#3a4fbf"),
        (0.95, "#111a4a"),
        (1.00, "#02060f"),
    ],
}

ACCENTS = {
    "cosmic": "#7fe7ff",
    "ember": "#ffc27a",
    "ice": "#b8f2ff",
}


# --------------------------------------------------------------------------
# 动画状态
# --------------------------------------------------------------------------
def state_at(t: float, args) -> dict:
    """返回 t 时刻的镜头与迭代参数。"""
    if args.mode == "zoom":
        span = args.span * (2.0 ** (-args.zoom_speed * t))
        span = max(args.min_span, span)
        depth = math.log2(max(args.span / span, 1.0))
        max_iter = int(round(min(args.iter_max, args.iter_start + args.iter_gain * depth)))
        tb = getattr(args, "tb", None)
        total = max(tb.virtual_duration, 1e-9) if tb is not None else 1.0
        if getattr(args, "start_cx", None) is not None:
            u = C.smoothstep(t / total)
            cx = args.start_cx + (args.cx - args.start_cx) * u
            cy = args.start_cy + (args.cy - args.start_cy) * u
        else:
            cx, cy = args.cx, args.cy
    else:  # refine
        span = args.span
        depth = 0.0
        max_iter = int(round(min(args.iter_max, args.iter_start + args.iter_rate * t)))
        cx, cy = args.cx, args.cy
    max_iter = max(8, max_iter)
    phase = args.color_speed * t
    return {
        "cx": cx,
        "cy": cy,
        "span": span,
        "depth": depth,
        "max_iter": max_iter,
        "phase": phase,
        "time": t,
        "zoom": args.span / span,
    }


# --------------------------------------------------------------------------
# 渲染
# --------------------------------------------------------------------------
def render_field(state: dict, width: int, height: int, ss: float):
    w = max(2, int(round(width * ss)))
    h = max(2, int(round(height * ss)))
    aspect = height / width
    x0 = state["cx"] - state["span"] * 0.5
    x1 = state["cx"] + state["span"] * 0.5
    y0 = state["cy"] - state["span"] * aspect * 0.5
    y1 = state["cy"] + state["span"] * aspect * 0.5
    return _mandel_kernel(w, h, x0, x1, y0, y1, int(state["max_iter"]), 256.0)


def colorize_escape_dist(
    mu: np.ndarray,
    dist: np.ndarray,
    palette: np.ndarray,
    freq: float,
    phase: float,
    span: float,
    width: int,
    glow: float,
    accent: tuple[int, int, int],
    interior: tuple[int, int, int] = (2, 3, 9),
) -> np.ndarray:
    """连续逃逸时间给色相,到集合的距离给亮度与边缘辉光。"""
    h, w = mu.shape
    out = np.empty((h, w, 3), dtype=np.uint8)
    outside = mu >= 0.0
    if not np.any(outside):
        out[:, :] = interior
        return out

    # 以最终输出像素为单位的距离
    dpx = dist[outside] / max(span / max(width, 1), 1e-12)
    smooth = 1.0 / (1.0 + (dpx / 10.0) ** 0.8)

    n = len(palette)
    idx = (mu[outside] * freq + phase) % 1.0
    p = idx * (n - 1)
    i0 = p.astype(np.int32)
    f = (p - i0).astype(np.float32)[:, None]
    i1 = (i0 + 1) % n
    rgb = palette[i0].astype(np.float32) * (1.0 - f) + palette[i1].astype(
        np.float32
    ) * f
    rgb *= (0.30 + 0.70 * smooth).astype(np.float32)[:, None]
    if glow > 0:
        g = (np.exp(-dpx / 5.0) * float(glow)).astype(np.float32)[:, None]
        rgb += np.array(accent, dtype=np.float32)[None, :] * g

    out[outside] = np.clip(rgb, 0, 255).astype(np.uint8)
    out[~outside] = interior
    return out


def apply_bloom(img: Image.Image, strength: float, threshold: float = 138.0, radius: float = 10.0) -> Image.Image:
    if strength <= 0:
        return img
    arr = np.asarray(img, dtype=np.float32)
    lum = arr.max(axis=2)
    mask = np.clip((lum - threshold) / max(1.0, 255.0 - threshold), 0.0, 1.0) ** 1.6
    if not np.any(mask > 0):
        return img
    glow = (arr * mask[:, :, None]).astype(np.uint8)
    glow_img = Image.fromarray(glow, "RGB").filter(ImageFilter.GaussianBlur(radius))
    b = np.asarray(glow_img, dtype=np.float32) * float(strength)
    out = 255.0 - (255.0 - arr) * (255.0 - b) / 255.0
    return Image.fromarray(np.clip(out, 0, 255).astype(np.uint8), "RGB")


def draw_hud(
    img: Image.Image,
    state: dict,
    tb: C.TimeBase,
    frame: int,
    args,
    label: str = "MANDELBROT",
    subtitle: str = "曼德博集合 · 生成可视化",
) -> Image.Image:
    W, H = img.size
    s = H / 720.0
    accent = C.hex_rgb(ACCENTS[args.palette])
    white = (233, 242, 255)
    muted = (145, 168, 196)
    faint = (95, 118, 145)

    # 面板
    m = int(26 * s)
    pw = int(430 * s)
    ph = int(94 * s)
    p_right = int(330 * s)
    overlay = Image.new("RGBA", img.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    radius = int(13 * s)
    od.rounded_rectangle(
        [m, m, m + pw, m + ph],
        radius=radius,
        fill=(6, 10, 20, 190),
        outline=(120, 150, 190, 55),
        width=1,
    )
    od.rounded_rectangle(
        [W - m - p_right, m, W - m, m + ph],
        radius=radius,
        fill=(6, 10, 20, 190),
        outline=(120, 150, 190, 55),
        width=1,
    )
    # 左侧强调条
    od.rounded_rectangle(
        [m, m, m + int(4 * s), m + ph],
        radius=int(2 * s),
        fill=(*accent, 220),
    )
    img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")

    d = ImageDraw.Draw(img)
    x = m + int(22 * s)
    d.text((x, m + int(15 * s)), label, font=C.font("bold", int(25 * s)), fill=white)
    d.text(
        (x, m + int(53 * s)),
        subtitle,
        font=C.font("cjk", int(14 * s)),
        fill=muted,
    )
    d.text(
        (x, m + int(74 * s)),
        f"{args.mode.upper()}  ·  {args.palette}  ·  {tb.fps:g} fps",
        font=C.font("mono", int(11 * s)),
        fill=faint,
    )

    # 右侧参数
    rx = W - m - int(18 * s)
    lines = [
        (f"zoom × {state['zoom']:.3g}", white, "mono_bold", 17),
        (f"iter  {state['max_iter']}", white, "mono", 15),
        (f"c = {state['cx']:.7f} {state['cy']:+.7f} i", muted, "mono", 12),
    ]
    y = m + int(14 * s)
    for text, color, fk, fs in lines:
        d.text((rx, y), text, font=C.font(fk, int(fs * s)), fill=color, anchor="ra")
        y += int((26 if fs >= 15 else 22) * s)

    # 底部进度
    t = state["time"]
    total = max(tb.virtual_duration, 1e-9)
    p = C.clamp(t / total, 0.0, 1.0)
    bx0, bx1 = int(38 * s), W - int(38 * s)
    by = H - int(28 * s)
    bh = max(2, int(4 * s))
    d.rounded_rectangle([bx0, by, bx1, by + bh], radius=bh // 2, fill=(24, 34, 48))
    if p > 0:
        d.rounded_rectangle(
            [bx0, by, bx0 + int((bx1 - bx0) * p), by + bh],
            radius=bh // 2,
            fill=accent,
        )
    d.text(
        (bx0, by - int(18 * s)),
        f"t {t:5.1f}s / {total:5.1f}s",
        font=C.font("mono", int(11 * s)),
        fill=muted,
    )
    d.text(
        (bx1, by - int(18 * s)),
        f"frame {frame + 1}/{tb.frames}   dt {tb.dt:.4f}s",
        font=C.font("mono", int(11 * s)),
        fill=faint,
        anchor="ra",
    )
    return img


def render_image(
    state: dict,
    width: int,
    height: int,
    ss: float,
    palette: np.ndarray,
    vignette: Image.Image,
    args,
    label: str = "MANDELBROT",
    subtitle: str = "曼德博集合 · 生成可视化",
    hud: bool = True,
) -> Image.Image:
    t0 = time.time()
    mu, dist = render_field(state, width, height, ss)
    rgb = colorize_escape_dist(
        mu,
        dist,
        palette,
        freq=args.color_freq,
        phase=state["phase"],
        span=state["span"],
        width=width,
        glow=args.dist_glow,
        accent=C.hex_rgb(ACCENTS[args.palette]),
        interior=(2, 3, 9),
    )
    img = Image.fromarray(rgb, "RGB")
    if img.size != (width, height):
        img = img.resize((width, height), Image.LANCZOS)
    img = apply_bloom(img, args.bloom, radius=9.0 * (height / 720.0))
    img = ImageChops.multiply(img, vignette)
    if hud:
        img = draw_hud(img, state, args.tb, args._frame, args, label=label, subtitle=subtitle)
    args._last_render_seconds = time.time() - t0
    return img


# --------------------------------------------------------------------------
# 参数
# --------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="曼德博集合生成过程可视化:输出图片 + 视频",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    C.add_time_args(p, duration=20.0)
    g = p.add_argument_group("画面")
    g.add_argument("--width", type=int, default=1280, help="视频宽度")
    g.add_argument("--height", type=int, default=720, help="视频高度")
    g.add_argument("--supersample", type=float, default=2.0, help="视频抗锯齿超采样倍数")
    g.add_argument("--bloom", type=float, default=0.18, help="辉光强度,0 关闭")
    g.add_argument("--dist-glow", type=float, default=0.10, help="边界距离辉光强度,0 关闭")
    g.add_argument("--palette", choices=sorted(PALETTES), default="cosmic", help="调色板")
    g.add_argument("--crf", type=int, default=18, help="H.264 质量(越小越清晰)")

    g = p.add_argument_group("镜头与生成")
    g.add_argument("--mode", choices=["zoom", "refine"], default="zoom", help="zoom=深入;refine=固定镜头细化")
    g.add_argument(
        "--center",
        type=str,
        default=None,
        help="终点中心 cx,cy;默认 zoom 为 -1.749,0,refine 为 -0.6,0",
    )
    g.add_argument(
        "--start-center",
        type=str,
        default="-0.65,0",
        help="zoom 起点中心 cx,cy;与 --center 相同则不平移",
    )
    g.add_argument("--span", type=float, default=4.1, help="初始视野宽度(复数平面单位)")
    g.add_argument("--zoom-speed", type=float, default=0.28, help="zoom 模式:每虚拟秒放大多少 octave")
    g.add_argument("--min-span", type=float, default=1e-7, help="zoom 模式的最小视野")
    g.add_argument("--iter-start", type=int, default=140, help="初始迭代上限")
    g.add_argument("--iter-gain", type=float, default=100.0, help="zoom 模式:每深入 1 octave 增加的迭代数")
    g.add_argument("--iter-rate", type=float, default=28.0, help="refine 模式:每虚拟秒增加的迭代数")
    g.add_argument("--iter-max", type=int, default=4000, help="迭代上限的硬上限")

    g = p.add_argument_group("颜色")
    g.add_argument("--color-freq", type=float, default=0.035, help="调色板循环频率(每单位迭代)")
    g.add_argument("--color-speed", type=float, default=0.05, help="色相流动速度(每虚拟秒循环数)")

    g = p.add_argument_group("输出")
    g.add_argument("--outdir", type=str, default="outputs", help="输出目录")
    g.add_argument("--name", type=str, default="mandelbrot", help="输出文件名前缀")
    g.add_argument("--no-video", action="store_true", help="不生成视频")
    g.add_argument("--no-image", action="store_true", help="不生成图片")
    g.add_argument("--png-width", type=int, default=1920, help="图片宽度")
    g.add_argument("--png-height", type=int, default=1080, help="图片高度")
    g.add_argument("--png-supersample", type=float, default=2.0, help="图片抗锯齿超采样")
    g.add_argument("--png-at", type=float, default=1.0, help="图片取动画进度的位置(0..1,默认结尾)")
    return p


def parse_center(text: str) -> tuple[float, float]:
    try:
        a, b = text.replace(" ", "").split(",")
        return float(a), float(b)
    except Exception as exc:
        raise SystemExit(f"--center 需要 'cx,cy' 形式: {text!r} ({exc})")


def _fix_negative_values(argv: list[str] | None) -> list[str]:
    """允许 --center -0.75,0.1 这种以负号开头的取值。"""
    argv = list(sys.argv[1:] if argv is None else argv)
    out: list[str] = []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a in ("--center", "--start-center") and i + 1 < len(argv) and argv[i + 1].startswith("-") and "," in argv[i + 1]:
            out.append(a + "=" + argv[i + 1])
            i += 2
        else:
            out.append(a)
            i += 1
    return out


def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(_fix_negative_values(argv))
    if args.center is None:
        args.center = "-0.6,0" if args.mode == "refine" else "-1.749,0"
    args.cx, args.cy = parse_center(args.center)
    if args.start_center:
        args.start_cx, args.start_cy = parse_center(args.start_center)
    else:
        args.start_cx, args.start_cy = None, None
    tb = C.resolve_timebase(args)
    args.tb = tb
    args._frame = 0
    args._last_render_seconds = 0.0

    if args.width % 2 or args.height % 2:
        print("[提示] 视频宽高会向下取偶", flush=True)
    outdir = C.ensure_dir(Path(args.outdir))
    palette = C.make_cyclic_palette(PALETTES[args.palette])
    vig = C.vignette_image(args.width, args.height, strength=0.32)

    total_virtual = max(tb.virtual_duration, 1e-9)
    video_path = outdir / f"{args.name}.mp4"
    image_path = outdir / f"{args.name}_still.png"

    print(
        f"[模式] {args.mode}  起点=({args.start_cx if args.start_cx is not None else args.cx:.6f},"
        f" {args.start_cy if args.start_cy is not None else args.cy:.6f})"
        f"  终点=({args.cx:.6f}, {args.cy:.6f})  初始视野={args.span:g}",
        flush=True,
    )
    print(f"[调色板] {args.palette}  bloom={args.bloom:g}  超采样={args.supersample:g}", flush=True)

    # ---------------- 视频 ----------------
    if not args.no_video:
        writer = C.VideoWriter(video_path, args.width, args.height, tb.fps, crf=args.crf)
        t_start = time.time()
        frames = C.make_progress(range(tb.frames), tb.frames, "Mandelbrot 视频")
        try:
            for f in frames:
                args._frame = f
                t = f * tb.dt
                st = state_at(t, args)
                img = render_image(st, args.width, args.height, args.supersample, palette, vig, args)
                writer.write(img)
                if hasattr(frames, "set_postfix"):
                    frames.set_postfix(
                        iter=st["max_iter"],
                        zoom=f"{st['zoom']:.3g}",
                        sec=f"{args._last_render_seconds:.2f}",
                    )
        finally:
            if hasattr(frames, "close"):
                frames.close()
        writer.close()
        elapsed = time.time() - t_start
        print(
            f"[完成] {video_path}  渲染 {elapsed:.1f}s  "
            f"({elapsed / max(tb.frames, 1):.3f}s/帧)",
            flush=True,
        )

    # ---------------- 图片 ----------------
    if not args.no_image:
        t_img = total_virtual * C.clamp(args.png_at, 0.0, 1.0)
        st = state_at(t_img, args)
        args._frame = int(round(args.png_at * (tb.frames - 1)))
        pv = C.vignette_image(args.png_width, args.png_height, strength=0.32)
        t_start = time.time()
        img = render_image(
            st,
            args.png_width,
            args.png_height,
            args.png_supersample,
            palette,
            pv,
            args,
            label="MANDELBROT",
            subtitle="曼德博集合 · 静态图",
        )
        C.ensure_dir(image_path.parent)
        img.save(image_path, "PNG", optimize=True)
        print(
            f"[完成] {image_path}  {args.png_width}x{args.png_height}  "
            f"{time.time() - t_start:.2f}s  (iter={st['max_iter']}, zoom×{st['zoom']:.3g})",
            flush=True,
        )


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n[中断] 用户取消", flush=True)
        raise SystemExit(130)

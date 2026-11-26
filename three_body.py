#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""three_body.py -- 三体运动模拟 + C 大调三个八度的声化。

功能
  * 质量、初始位置、初始速度均可通过命令行指定(也可用预设)
  * 始终在质心系:每步把质心平移到原点,并消去整体动量
  * 坐标轴随运动自动缩放:快速拉远保证不出画,缓慢拉近保持自然
  * x 轴按 C 大调三个八度分成 21 段(或半音阶 36 段);
    任意物体穿过 x 轴(y=0)时,按穿越点的 x 坐标触发对应音高的拨弦音
  * 输出:带 AAC 音轨的 MP4、静帧 PNG、音符事件 CSV、能量 CSV、WAV

统一时间基
  --fps       每秒更新次数(视频帧率)
  --dt        每次更新推进的虚拟时间
  --duration  总时长(秒);帧数 = round(duration*fps)
  物理以 dt 推进;声音与画面都按"帧/秒"对齐,改 dt 只改变慢放/快放倍率。

用法
  python three_body.py
  python three_body.py --preset pythagorean --duration 18
  python three_body.py --masses "3,4,5" --positions "1,3;-2,-1;1,-1" --velocities "0,0;0,0;0,0"
  python three_body.py --no-audio --duration 10
"""

from __future__ import annotations

import argparse
import bisect
import csv
import math
import re
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import common as C

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter

# --------------------------------------------------------------------------
# 常量
# --------------------------------------------------------------------------
NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]
MAJOR_STEPS = [0, 2, 4, 5, 7, 9, 11]

BODY_COLORS = [
    C.hex_rgb("#ff5d73"),  # 珊瑚红
    C.hex_rgb("#4cc9f0"),  # 青
    C.hex_rgb("#ffd166"),  # 金
]
OCTAVE_COLORS = [
    C.hex_rgb("#2ec4b6"),
    C.hex_rgb("#5b8cff"),
    C.hex_rgb("#ff7ab6"),
]

PRESETS = {
    "figure8": {
        "m": [1.0, 1.0, 1.0],
        "p": [
            [0.97000436, -0.24308753],
            [-0.97000436, 0.24308753],
            [0.0, 0.0],
        ],
        "v": [
            [0.466203685, 0.43236573],
            [0.466203685, 0.43236573],
            [-0.93240737, -0.86473146],
        ],
        "desc": "8 字形周期解(Chenciner-Montgomery)",
    },
    "pythagorean": {
        "m": [3.0, 4.0, 5.0],
        "p": [[1.0, 3.0], [-2.0, -1.0], [1.0, -1.0]],
        "v": [[0.0, 0.0], [0.0, 0.0], [0.0, 0.0]],
        "desc": "Burrau 毕达哥拉斯三体(混沌散射)",
    },
    "random": {
        "m": [1.0, 1.0, 1.0],
        "p": [[1.0, 0.0], [-0.5, 0.866], [-0.5, -0.866]],
        "v": [[0.0, 0.6], [-0.52, -0.3], [0.52, -0.3]],
        "desc": "随机扰动(由 --seed 决定)",
    },
}


def random_preset(seed: int) -> dict:
    rng = np.random.default_rng(seed)
    m = 0.6 + 1.2 * rng.random(3)
    ang = np.sort(rng.uniform(0, 2 * np.pi, 3))
    rad = 0.7 + 0.9 * rng.random(3)
    p = np.stack([rad * np.cos(ang), rad * np.sin(ang)], axis=1)
    # 切向速度 + 少量径向扰动
    vt = 0.35 + 0.30 * rng.random(3)
    v = np.stack([-np.sin(ang) * vt, np.cos(ang) * vt], axis=1)
    v += rng.normal(0, 0.06, (3, 2))
    return {"m": m.tolist(), "p": p.tolist(), "v": v.tolist(), "desc": f"random seed={seed}"}


# --------------------------------------------------------------------------
# 参数解析
# --------------------------------------------------------------------------
def parse_triples(text: str, what: str) -> np.ndarray:
    parts = [p.strip() for p in re.split(r"[;|]", text.strip()) if p.strip()]
    if len(parts) != 3:
        raise SystemExit(f"{what} 需要 3 组,用 ; 分隔,例如 '1,2;-3,4;0,0'(收到 {len(parts)} 组)")
    out = []
    for p in parts:
        vals = [float(v) for v in p.replace(",", " ").split()]
        if len(vals) != 2:
            raise SystemExit(f"{what} 的每组必须是 'x,y':{p!r}")
        out.append(vals)
    return np.array(out, dtype=np.float64)


def parse_masses(text: str) -> np.ndarray:
    vals = [float(v) for v in text.replace(";", ",").split(",") if v.strip()]
    if len(vals) != 3:
        raise SystemExit("--masses 需要 3 个正数,例如 '1,1,1'")
    if any(v <= 0 for v in vals):
        raise SystemExit("--masses 必须全部为正")
    return np.array(vals, dtype=np.float64)


def _fix_negative_values(argv: list[str] | None) -> list[str]:
    """允许 --positions "-2,-1;..." 这类以负号开头的值。"""
    argv = list(sys.argv[1:] if argv is None else argv)
    out: list[str] = []
    i = 0
    opts = ("--masses", "--positions", "--velocities")
    while i < len(argv):
        a = argv[i]
        if a in opts and i + 1 < len(argv) and argv[i + 1].startswith("-") and (
            "," in argv[i + 1] or ";" in argv[i + 1]
        ):
            out.append(a + "=" + argv[i + 1])
            i += 2
        else:
            out.append(a)
            i += 1
    return out


# --------------------------------------------------------------------------
# 物理
# --------------------------------------------------------------------------
def accelerations(pos: np.ndarray, mass: np.ndarray, G: float, eps: float) -> np.ndarray:
    diff = pos[None, :, :] - pos[:, None, :]  # diff[i,j] = r_j - r_i
    r2 = np.einsum("ijk,ijk->ij", diff, diff) + eps * eps
    inv_r3 = G / (r2 * np.sqrt(r2))
    np.fill_diagonal(inv_r3, 0.0)
    return np.einsum("ij,ijk->ik", mass[None, :] * inv_r3, diff)


def rk4_step(pos, vel, h, mass, G, eps):
    k1x = vel
    k1v = accelerations(pos, mass, G, eps)
    k2x = vel + 0.5 * h * k1v
    k2v = accelerations(pos + 0.5 * h * k1x, mass, G, eps)
    k3x = vel + 0.5 * h * k2v
    k3v = accelerations(pos + 0.5 * h * k2x, mass, G, eps)
    k4x = vel + h * k3v
    k4v = accelerations(pos + h * k3x, mass, G, eps)
    pos_new = pos + h / 6.0 * (k1x + 2 * k2x + 2 * k3x + k4x)
    vel_new = vel + h / 6.0 * (k1v + 2 * k2v + 2 * k3v + k4v)
    return pos_new, vel_new


def total_energy(pos, vel, mass, G, eps):
    kin = 0.5 * float(np.sum(mass * np.sum(vel * vel, axis=1)))
    diff = pos[None, :, :] - pos[:, None, :]
    r = np.sqrt(np.sum(diff * diff, axis=2) + eps * eps)
    iu = np.triu_indices(3, 1)
    pot = -G * float(np.sum(mass[iu[0]] * mass[iu[1]] / r[iu]))
    return kin + pot


def simulate(mass, pos0, vel0, G, eps, dt, frames, n_sub):
    fine_pos = np.empty((frames, n_sub + 1, 3, 2), dtype=np.float64)
    fine_vel = np.empty((frames, n_sub + 1, 3, 2), dtype=np.float64)
    energy = np.empty(frames, dtype=np.float64)
    h = dt / n_sub
    m_total = float(mass.sum())
    pos = pos0.copy()
    vel = vel0.copy()
    for f in range(frames):
        fine_pos[f, 0] = pos
        fine_vel[f, 0] = vel
        energy[f] = total_energy(pos, vel, mass, G, eps)
        for k in range(1, n_sub + 1):
            pos, vel = rk4_step(pos, vel, h, mass, G, eps)
            com = (mass[:, None] * pos).sum(axis=0) / m_total
            pos -= com
            comv = (mass[:, None] * vel).sum(axis=0) / m_total
            vel -= comv
            fine_pos[f, k] = pos
            fine_vel[f, k] = vel
    return fine_pos, fine_vel, energy


def compute_view(frames_pos, frames_vel, dt, plot_w, plot_h, margin=1.28, lookahead=0.22,
                 tau_out=0.10, tau_in=1.15):
    """因果式自动缩放:拉远快、拉近慢。"""
    ahead = frames_pos + frames_vel * lookahead
    ext = np.maximum(np.abs(frames_pos), np.abs(ahead))
    x_need = ext[:, :, 0].max(axis=1)
    y_need = ext[:, :, 1].max(axis=1) * (plot_w / plot_h)
    target = np.maximum(x_need, y_need) * margin
    target = np.maximum(target, 0.08)
    n = len(target)
    R = np.empty(n, dtype=np.float64)
    R[0] = target[0]
    for f in range(1, n):
        tau = tau_out if target[f] > R[f - 1] else tau_in
        a = 1.0 - math.exp(-dt / max(tau, 1e-6))
        R[f] = R[f - 1] + (target[f] - R[f - 1]) * a
    return np.maximum(R, max(0.05, 0.55 * target[0]))


# --------------------------------------------------------------------------
# 音阶与事件
# --------------------------------------------------------------------------
def note_table(scale: str, octaves: int, base_midi: int):
    steps = MAJOR_STEPS if scale == "major" else list(range(12))
    notes = []
    for o in range(octaves):
        for s in steps:
            midi = base_midi + 12 * o + s
            name = f"{NOTE_NAMES[midi % 12]}{midi // 12 - 1}"
            freq = 440.0 * (2.0 ** ((midi - 69) / 12.0))
            notes.append((midi, name, freq))
    return notes


def band_of(x: float, R: float, n: int) -> int:
    u = 0.5 * (x / max(R, 1e-12) + 1.0)
    return min(n - 1, max(0, int(math.floor(u * n))))


@dataclass
class NoteEvent:
    t: float
    frame: int
    body: int
    band: int
    midi: int
    name: str
    freq: float
    speed: float
    pan: float
    x_cross: float


def detect_events(fine_pos, fine_vel, R, tb, notes, note_gap):
    """只在物体穿过 x 轴(y 变号)时触发音符。

    穿越点的 x 坐标映射到 C 大调音段;穿越时刻用 y 的线性插值精确定位,
    这样声音起点与视频帧严格对齐。
    """
    n_sub = fine_pos.shape[1] - 1
    n_notes = len(notes)
    events: list[NoteEvent] = []
    last_t = [-1e9, -1e9, -1e9]
    duration = tb.frames / tb.fps
    for f in range(tb.frames):
        Rf = float(R[f])
        for k in range(1, n_sub + 1):
            for i in range(3):
                x0 = float(fine_pos[f, k - 1, i, 0])
                y0 = float(fine_pos[f, k - 1, i, 1])
                x1 = float(fine_pos[f, k, i, 0])
                y1 = float(fine_pos[f, k, i, 1])
                # 严格变号,或恰好落在轴上(只记一次)
                crossed = (y0 * y1 < 0.0) or (y1 == 0.0 and y0 != 0.0)
                if not crossed:
                    continue
                den = y1 - y0
                frac = 0.5 if abs(den) < 1e-15 else (-y0 / den)
                frac = min(1.0, max(0.0, frac))
                t = (f + (k - 1 + frac) / n_sub) / tb.fps
                if not (0.0 <= t < duration - 1e-9):
                    continue
                if t - last_t[i] < note_gap:
                    continue
                x_cross = x0 + frac * (x1 - x0)
                b = band_of(x_cross, Rf, n_notes)
                midi, name, freq = notes[b]
                speed = float(np.linalg.norm(fine_vel[f, k, i]))
                pan = min(0.9, max(-0.9, x_cross / Rf))
                events.append(
                    NoteEvent(
                        t=t,
                        frame=f,
                        body=i,
                        band=b,
                        midi=midi,
                        name=name,
                        freq=freq,
                        speed=speed,
                        pan=pan,
                        x_cross=x_cross,
                    )
                )
                last_t[i] = t
    events.sort(key=lambda e: e.t)
    return events


# --------------------------------------------------------------------------
# 音频合成
# --------------------------------------------------------------------------
def pluck(freq: float, dur: float, body: int, sr: int) -> np.ndarray:
    n = max(16, int(dur * sr))
    t = np.arange(n, dtype=np.float64) / sr
    attack = 1.0 - np.exp(-t / 0.004)
    if body == 0:
        tau = 1.35
        partials = [(1.0, 1.0), (2.0, 0.32), (3.0, 0.14), (4.0, 0.06)]
    elif body == 1:
        tau = 1.05
        partials = [(1.0, 1.0), (2.01, 0.46), (3.02, 0.22), (4.7, 0.10), (6.1, 0.05)]
    else:
        tau = 1.20
        partials = [(1.0, 1.0), (2.0, 0.50), (3.0, 0.28), (4.0, 0.15), (5.0, 0.08)]
    sig = np.zeros(n, dtype=np.float64)
    norm = sum(a for _, a in partials)
    for p, a in partials:
        sig += a * np.sin(2 * np.pi * freq * p * t + 0.35 * body + 0.4 * p)
    sig *= (attack * np.exp(-t / tau)) / norm
    # 轻微失谐的副音,增加温暖的立体感
    sig += 0.20 * np.sin(2 * np.pi * freq * 1.0032 * t + 0.7) * attack * np.exp(
        -t / (tau * 0.85)
    )
    sig /= max(1.0, np.max(np.abs(sig)) + 1e-9)
    return sig.astype(np.float32)


def fft_convolve(x: np.ndarray, ir: np.ndarray) -> np.ndarray:
    n = len(x) + len(ir) - 1
    nfft = 1 << (n - 1).bit_length()
    y = np.fft.irfft(np.fft.rfft(x, nfft) * np.fft.rfft(ir, nfft), nfft)
    return y[: len(x)]


def make_ir(sr: int, seed: int, length: float = 1.25, decay: float = 0.30):
    rng = np.random.default_rng(seed + 991)
    n = int(sr * length)
    t = np.arange(n, dtype=np.float64) / sr
    env = np.exp(-t / decay)
    ir_l = rng.standard_normal(n) * env
    ir_r = rng.standard_normal(n) * env
    ir_l[0] = 1.0
    ir_r[0] = 1.0
    for tap, gain in [(0.021, 0.55), (0.037, 0.35), (0.053, 0.22)]:
        idx = int(tap * sr)
        if idx < n:
            ir_l[idx] += gain
            ir_r[idx] += gain * 0.9
    ir_l /= np.sqrt(np.sum(ir_l * ir_l)) + 1e-9
    ir_r /= np.sqrt(np.sum(ir_r * ir_r)) + 1e-9
    return ir_l, ir_r


def synth_audio(events, duration, sr, args):
    n = max(1, int(round(duration * sr)))
    mix = np.zeros((n, 2), dtype=np.float64)
    if not events:
        return mix
    speeds = np.array([e.speed for e in events], dtype=np.float64)
    vref = max(1e-6, float(np.percentile(speeds, 85)))
    for e in events:
        start = int(e.t * sr)
        if start >= n:
            continue
        note_dur = min(2.8, max(0.20, duration - e.t + 0.5))
        sig = pluck(e.freq, note_dur, e.body, sr)
        v = min(1.2, e.speed / vref)
        gain = 0.12 * (0.40 + 0.60 * v)
        pan = e.pan
        theta = (pan + 1.0) * math.pi / 4.0
        gl, gr = math.cos(theta), math.sin(theta)
        end = min(n, start + len(sig))
        mix[start:end, 0] += sig[: end - start] * gain * gl
        mix[start:end, 1] += sig[: end - start] * gain * gr

    if args.reverb > 0:
        ir_l, ir_r = make_ir(sr, args.seed)
        wet_l = fft_convolve(mix[:, 0], ir_l)
        wet_r = fft_convolve(mix[:, 1], ir_r)
        wet = np.stack([wet_l, wet_r], axis=1)
        wet_peak = max(1e-9, float(np.max(np.abs(wet))))
        mix = mix * (1.0 - args.reverb) + wet / wet_peak * args.reverb

    # 淡入淡出
    fi = min(n, int(0.02 * sr))
    if fi > 0:
        mix[:fi] *= np.linspace(0.0, 1.0, fi)[:, None]
    fo = min(n, int(0.55 * sr))
    if fo > 0:
        mix[-fo:] *= np.linspace(1.0, 0.0, fo)[:, None]

    peak = float(np.max(np.abs(mix)))
    if peak > 0:
        mix *= 0.88 / peak
    mix = np.tanh(mix * 1.15) / np.tanh(1.15)
    return mix.astype(np.float32)


# --------------------------------------------------------------------------
# 绘制
# --------------------------------------------------------------------------
def geometry(width: int, height: int):
    s = height / 720.0
    left = 64.0 * s
    right = width - 64.0 * s
    top = 104.0 * s
    bottom = height - 96.0 * s
    return left, top, right, bottom, s


def lighten(col, t: float):
    return tuple(int(c + (255 - c) * t) for c in col)


def blend(a, b, t: float):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


class Renderer:
    def __init__(self, width, height, tb, frames_pos, frames_vel, R, events, energy_err, notes, args):
        self.width = int(width)
        self.height = int(height)
        self.tb = tb
        self.pos = frames_pos
        self.vel = frames_vel
        self.R = np.asarray(R, dtype=np.float64)
        self.events = events
        self.event_times = [e.t for e in events]
        self.energy_err = energy_err
        self.notes = notes
        self.n_notes = len(notes)
        self.steps_per_octave = 7 if args.scale == "major" else 12
        self.args = args

        self.left, self.top, self.right, self.bottom, self.s = geometry(self.width, self.height)
        self.plot_w = self.right - self.left
        self.plot_h = self.bottom - self.top
        self.trail_frames = max(2, int(round(args.trail / max(tb.dt, 1e-9))))

        s = self.s
        self.f_title = C.font("cjk_bold", int(23 * s))
        self.f_sub = C.font("mono", int(9 * s))
        self.f_legend = C.font("mono", int(10 * s))
        self.f_note = C.font("mono_bold", int(10 * s))
        self.f_mono = C.font("mono", int(10 * s))
        self.f_mono_small = C.font("mono", int(9 * s))
        self.f_cjk = C.font("cjk", int(10 * s))

        self.vignette = C.vignette_image(self.width, self.height, strength=0.30)
        self.base = self._make_base()

    def _make_base(self):
        w, h = self.width, self.height
        img = C.make_background(
            w,
            h,
            (5, 7, 14),
            (9, 13, 24),
            glows=[
                (0.16, 0.22, 0.38, (62, 30, 96), 0.085),
                (0.84, 0.74, 0.42, (10, 66, 84), 0.075),
            ],
        )
        d = ImageDraw.Draw(img)
        rng = np.random.default_rng(self.args.seed + 17)
        s = self.s
        for _ in range(150):
            x = float(rng.uniform(0, 1) * w)
            y = float(rng.uniform(0, 0.94) * h)
            r = float(rng.uniform(0.35, 1.25)) * s
            b = int(rng.uniform(28, 92))
            d.ellipse([x - r, y - r, x + r, y + r], fill=(b, b, min(255, b + 14)))
        return ImageChops.multiply(img, self.vignette)

    # ---- 坐标 ----
    def w2s(self, x, y, R):
        sc = self.plot_w / (2.0 * R)
        cx = (self.left + self.right) * 0.5
        cy = (self.top + self.bottom) * 0.5
        return cx + x * sc, cy - y * sc

    def screen_pos(self, R):
        sc = self.plot_w / (2.0 * R)
        cx = (self.left + self.right) * 0.5
        cy = (self.top + self.bottom) * 0.5
        return np.stack([cx + self.pos[:, 0] * sc, cy - self.pos[:, 1] * sc], axis=1)

    def _in_plot(self, x, y, pad=0.0):
        return (
            self.left - pad <= x <= self.right + pad
            and self.top - pad <= y <= self.bottom + pad
        )

    def _active_events(self, t):
        if not self.events:
            return []
        lo = bisect.bisect_left(self.event_times, t - 0.42)
        hi = bisect.bisect_right(self.event_times, t)
        return self.events[lo:hi]

    def _last_event_for(self, body, t):
        hi = bisect.bisect_right(self.event_times, t)
        for e in reversed(self.events[:hi]):
            if t - e.t > 1.2:
                break
            if e.body == body:
                return e
        return None

    # ---- 各层 ----
    def _draw_axis(self, canvas, f, Rf):
        """x 轴本身就是 21 段音阶;物体穿过 y=0 时在穿越点闪光。"""
        tnow = f / self.tb.fps
        layer = Image.new("RGBA", (self.width, self.height), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        s = self.s
        n = self.n_notes
        edges = np.linspace(self.left, self.right, n + 1)
        cy = (self.top + self.bottom) * 0.5

        # 轴底色与彩色音段
        d.line(
            [self.left, cy, self.right, cy],
            fill=(205, 225, 250, 28),
            width=max(1, int(1.0 * s)),
        )
        for j in range(n):
            octave = j // self.steps_per_octave
            col = OCTAVE_COLORS[octave % len(OCTAVE_COLORS)]
            x0, x1 = float(edges[j]), float(edges[j + 1])
            d.line([x0, cy, x1, cy], fill=(*col, 220), width=max(2, int(3.2 * s)))
            d.line(
                [x0, cy - 4 * s, x0, cy + 4 * s],
                fill=(230, 242, 255, 95),
                width=1,
            )
        # 八度分隔刻度更长
        for j in range(0, n + 1, self.steps_per_octave):
            x = float(edges[j])
            d.line(
                [x, cy - 9 * s, x, cy + 9 * s],
                fill=(235, 245, 255, 160),
                width=max(1, int(1.3 * s)),
            )
        # 本帧内的穿越事件:高亮音段 + 穿越点脉冲
        for e in self._active_events(tnow):
            age = tnow - e.t
            if age < 0 or age > 0.42:
                continue
            k = 1.0 - age / 0.42
            octave = e.band // self.steps_per_octave
            col = OCTAVE_COLORS[octave % len(OCTAVE_COLORS)]
            d.line(
                [edges[e.band], cy, edges[e.band + 1], cy],
                fill=(*col, 255),
                width=max(3, int(5.0 * s)),
            )
            sx, _ = self.w2s(e.x_cross, 0.0, Rf)
            d.line(
                [sx, cy - 10 * s, sx, cy + 10 * s],
                fill=(*col, int(165 * k)),
                width=max(1, int(2.0 * s)),
            )
            rr = (18.0 + 34.0 * (age / 0.42)) * s
            d.ellipse(
                [sx - rr, cy - rr, sx + rr, cy + rr],
                outline=(*col, int(180 * k)),
                width=max(1, int(2.0 * s)),
            )
        # 边框
        d.rectangle(
            [self.left, self.top, self.right, self.bottom],
            outline=(150, 175, 205, 42),
            width=1,
        )
        return Image.alpha_composite(canvas, layer)

    def _draw_trails(self, canvas, f, Rf):
        s = self.s
        # 历史轨迹幽灵:帮助看出三体共享的几何路径
        stride = max(1, (f + 1) // 280)
        for i in range(3):
            ghost = Image.new("RGBA", (self.width, self.height), (0, 0, 0, 0))
            dg = ImageDraw.Draw(ghost)
            ks = list(range(0, f + 1, stride))
            if ks[-1] != f:
                ks.append(f)
            pts = [self.w2s(float(self.pos[k, i, 0]), float(self.pos[k, i, 1]), Rf) for k in ks]
            for k in range(1, len(pts)):
                if self._in_plot(pts[k - 1][0], pts[k - 1][1], 2 * s) and self._in_plot(
                    pts[k][0], pts[k][1], 2 * s
                ):
                    dg.line([pts[k - 1], pts[k]], fill=(*BODY_COLORS[i], 20), width=max(1, int(1.2 * s)))
            canvas = Image.alpha_composite(canvas, ghost)

        k0 = max(0, f - self.trail_frames)
        glow = Image.new("RGBA", (self.width, self.height), (0, 0, 0, 0))
        core = Image.new("RGBA", (self.width, self.height), (0, 0, 0, 0))
        dg = ImageDraw.Draw(glow)
        dc = ImageDraw.Draw(core)
        for i in range(3):
            col = BODY_COLORS[i]
            pts = [self.w2s(float(self.pos[k, i, 0]), float(self.pos[k, i, 1]), Rf) for k in range(k0, f + 1)]
            npts = max(2, len(pts))
            for k in range(1, len(pts)):
                x0, y0 = pts[k - 1]
                x1, y1 = pts[k]
                if not (self._in_plot(x0, y0, 4 * s) and self._in_plot(x1, y1, 4 * s)):
                    continue
                # 0 = 最老的一段, 1 = 天体当前位置; 头部亮、尾部淡出
                newness = k / npts
                c = lighten(col, 0.38 * newness)
                dc.line(
                    [x0, y0, x1, y1],
                    fill=(*c, int(240 * (newness ** 1.35))),
                    width=max(1, int(round((1.2 + 2.0 * newness) * s))),
                )
                dg.line(
                    [x0, y0, x1, y1],
                    fill=(*c, int(55 * (newness ** 2.0))),
                    width=max(2, int(round((5.0 + 5.0 * newness) * s))),
                )
        glow = glow.filter(ImageFilter.GaussianBlur(6.0 * s))
        canvas = Image.alpha_composite(canvas, glow)
        return Image.alpha_composite(canvas, core)

    def _draw_bodies(self, canvas, f, Rf):
        layer = Image.new("RGBA", (self.width, self.height), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        s = self.s
        tnow = f / self.tb.fps
        for i in range(3):
            sx, sy = self.w2s(float(self.pos[f, i, 0]), float(self.pos[f, i, 1]), Rf)
            if not self._in_plot(sx, sy, 18 * s):
                continue
            col = BODY_COLORS[i]
            for rr, aa in [(20, 22), (13, 46), (8, 95)]:
                d.ellipse(
                    [sx - rr * s, sy - rr * s, sx + rr * s, sy + rr * s],
                    fill=(*col, aa),
                )
            d.ellipse(
                [sx - 5.2 * s, sy - 5.2 * s, sx + 5.2 * s, sy + 5.2 * s],
                fill=(*lighten(col, 0.55), 255),
            )
            d.ellipse(
                [sx - 6.5 * s, sy - 6.5 * s, sx + 6.5 * s, sy + 6.5 * s],
                outline=(255, 255, 255, 170),
                width=max(1, int(s)),
            )
            ev = self._last_event_for(i, tnow)
            if ev is not None and 0.0 <= tnow - ev.t < 0.42:
                age = (tnow - ev.t) / 0.42
                rr = (8 + 60 * age) * s
                a = int(150 * (1.0 - age))
                d.ellipse([sx - rr, sy - rr, sx + rr, sy + rr], outline=(*col, a), width=max(1, int(2 * s)))
        return Image.alpha_composite(canvas, layer)

    def _draw_ruler(self, canvas, Rf, f):
        d = ImageDraw.Draw(canvas)
        s = self.s
        n = self.n_notes
        y0 = self.bottom + 6 * s
        y1 = self.bottom + 48 * s
        d.rectangle([self.left - 8 * s, y0 - 2 * s, self.right + 8 * s, y1 + 4 * s], fill=(5, 8, 14))
        edges = np.linspace(self.left, self.right, n + 1)
        tnow = f / self.tb.fps
        active_bands = {}
        for e in self._active_events(tnow):
            age = tnow - e.t
            if 0 <= age < 0.42:
                active_bands[e.band] = max(active_bands.get(e.band, 0.0), 1.0 - age / 0.42)
        for j in range(n):
            octave = j // self.steps_per_octave
            col = OCTAVE_COLORS[octave % len(OCTAVE_COLORS)]
            if j in active_bands:
                fill = blend((16, 22, 34), col, 0.55 + 0.35 * active_bands[j])
            else:
                fill = blend((12, 17, 27), col, 0.20)
            d.rectangle([edges[j], y0, edges[j + 1], y1], fill=fill)
            d.line([edges[j], y0, edges[j], y1], fill=(9, 13, 22), width=1)
        d.line([self.left, y1, self.right, y1], fill=(120, 150, 185), width=1)
        for j, (_, name, _) in enumerate(self.notes):
            cx = (edges[j] + edges[j + 1]) * 0.5
            d.text(
                (cx, y0 + 7 * s),
                name,
                font=self.f_note if self.steps_per_octave <= 7 else self.f_mono_small,
                fill=(214, 228, 245),
                anchor="ma",
            )
        # 每个物体当前 x 位置在标尺上的落点
        for i in range(3):
            sx, _ = self.w2s(float(self.pos[f, i, 0]), float(self.pos[f, i, 1]), Rf)
            if self.left <= sx <= self.right:
                d.rectangle(
                    [sx - 1.6 * s, y0, sx + 1.6 * s, y1],
                    fill=BODY_COLORS[i],
                )
                d.polygon(
                    [
                        (sx - 5 * s, y0 - 1 * s),
                        (sx + 5 * s, y0 - 1 * s),
                        (sx, y0 + 5 * s),
                    ],
                    fill=BODY_COLORS[i],
                )
        d.text(
            (self.right, y1 + 6 * s),
            f"{'C 大调' if self.steps_per_octave == 7 else '半音阶'} · "
            f"{self.n_notes // self.steps_per_octave} 个八度 · {self.n_notes} 段 · "
            f"x ∈ [-{Rf:.3g}, +{Rf:.3g}]",
            font=self.f_cjk,
            fill=(120, 145, 175),
            anchor="ra",
        )

    def _draw_hud(self, canvas, f, Rf):
        s = self.s
        tnow = f / self.tb.fps
        n = self.n_notes
        current = [band_of(float(self.pos[f, i, 0]), Rf, n) for i in range(3)]
        left_w = 392 * s
        left_h = 126 * s
        right_w = 282 * s
        right_h = 112 * s
        m = 26 * s
        overlay = Image.new("RGBA", (self.width, self.height), (0, 0, 0, 0))
        d = ImageDraw.Draw(overlay)
        rad = int(13 * s)
        d.rounded_rectangle(
            [m, m, m + left_w, m + left_h],
            radius=rad,
            fill=(6, 10, 20, 195),
            outline=(120, 150, 190, 55),
            width=1,
        )
        d.rounded_rectangle(
            [self.width - m - right_w, m, self.width - m, m + right_h],
            radius=rad,
            fill=(6, 10, 20, 195),
            outline=(120, 150, 190, 55),
            width=1,
        )
        d.rounded_rectangle(
            [m, m, m + 4 * s, m + left_h],
            radius=int(2 * s),
            fill=(*OCTAVE_COLORS[0], 220),
        )
        out = Image.alpha_composite(canvas.convert("RGBA"), overlay).convert("RGB")
        d = ImageDraw.Draw(out)
        x = m + 22 * s
        title = "三体运动 · C 大调声化" if self.steps_per_octave == 7 else "三体运动 · 半音阶声化"
        subtitle = "THREE-BODY / C-MAJOR SONIFICATION" if self.steps_per_octave == 7 else "THREE-BODY / CHROMATIC SONIFICATION"
        d.text((x, m + 12 * s), title, font=self.f_title, fill=(234, 243, 255))
        d.text(
            (x, m + 45 * s),
            subtitle,
            font=self.f_sub,
            fill=(135, 160, 190),
        )
        y = m + 68 * s
        for i in range(3):
            col = BODY_COLORS[i]
            d.ellipse([x, y + 3 * s, x + 7 * s, y + 10 * s], fill=col)
            _, name, freq = self.notes[current[i]]
            d.text(
                (x + 14 * s, y),
                f"B{i + 1}  m={self.args.masses_arr[i]:.2f}   x→{name}",
                font=self.f_legend,
                fill=(205, 220, 238),
            )
            d.text(
                (m + left_w - 18 * s, y),
                f"{freq:6.1f} Hz",
                font=self.f_mono_small,
                fill=(125, 150, 180),
                anchor="ra",
            )
            y += 17 * s

        rx = self.width - m - 18 * s
        d.text(
            (rx, m + 12 * s),
            f"t {tnow:5.2f} / {self.tb.frames / self.tb.fps:5.2f} s",
            font=self.f_mono,
            fill=(230, 240, 255),
            anchor="ra",
        )
        d.text(
            (rx, m + 30 * s),
            f"view R = {Rf:.4f}",
            font=self.f_mono_small,
            fill=(160, 185, 212),
            anchor="ra",
        )
        d.text(
            (rx, m + 46 * s),
            f"fps {self.tb.fps:g} · dt {self.tb.dt:.4f} s",
            font=self.f_mono_small,
            fill=(160, 185, 212),
            anchor="ra",
        )
        eerr = float(self.energy_err[min(f, len(self.energy_err) - 1)])
        d.text(
            (rx, m + 62 * s),
            f"ΔE/E = {eerr:+.2e}",
            font=self.f_mono_small,
            fill=(150, 175, 200),
            anchor="ra",
        )
        last = None
        for e in reversed(self.events):
            if e.t <= tnow:
                last = e
                break
        if last is not None and tnow - last.t < 1.5:
            d.text(
                (rx, m + 82 * s),
                f"♪ {last.name}  {last.freq:.1f} Hz  B{last.body + 1}",
                font=self.f_mono,
                fill=OCTAVE_COLORS[(last.band // self.steps_per_octave) % 3],
                anchor="ra",
            )
        else:
            d.text((rx, m + 82 * s), "♪ —", font=self.f_mono, fill=(110, 135, 160), anchor="ra")
        return out

    def render(self, f: int) -> Image.Image:
        f = min(max(int(f), 0), self.tb.frames - 1)
        Rf = float(self.R[f])
        canvas = self.base.convert("RGBA")
        canvas = self._draw_trails(canvas, f, Rf)
        canvas = self._draw_bodies(canvas, f, Rf)

        # 体位置到音符标尺的投影线
        layer = Image.new("RGBA", (self.width, self.height), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        s = self.s
        for i in range(3):
            sx, sy = self.w2s(float(self.pos[f, i, 0]), float(self.pos[f, i, 1]), Rf)
            if self._in_plot(sx, sy, 2 * s):
                d.line(
                    [sx, sy, sx, self.bottom - 1 * s],
                    fill=(*BODY_COLORS[i], 38),
                    width=max(1, int(1.2 * s)),
                )
        canvas = Image.alpha_composite(canvas, layer)

        # x 轴:21 段音阶 + 穿越点闪光
        canvas = self._draw_axis(canvas, f, Rf)

        # 质心 / 坐标原点
        layer = Image.new("RGBA", (self.width, self.height), (0, 0, 0, 0))
        d = ImageDraw.Draw(layer)
        s = self.s
        cx = (self.left + self.right) * 0.5
        cy = (self.top + self.bottom) * 0.5
        d.line([cx - 7 * s, cy, cx + 7 * s, cy], fill=(190, 210, 230, 70), width=1)
        d.line([cx, cy - 7 * s, cx, cy + 7 * s], fill=(190, 210, 230, 70), width=1)
        d.ellipse([cx - 12 * s, cy - 12 * s, cx + 12 * s, cy + 12 * s], outline=(170, 195, 220, 36), width=1)
        canvas = Image.alpha_composite(canvas, layer)
        img = canvas.convert("RGB")

        # 音符标尺
        self._draw_ruler(img, Rf, f)

        # 体标签
        d = ImageDraw.Draw(img)
        for i in range(3):
            sx, sy = self.w2s(float(self.pos[f, i, 0]), float(self.pos[f, i, 1]), Rf)
            if not self._in_plot(sx, sy, 24 * s):
                continue
            tx = sx + 12 * s
            ty = sy - 18 * s
            if tx > self.right - 90 * s:
                tx = sx - 12 * s
                anchor = "ra"
            else:
                anchor = "la"
            if ty < self.top + 4 * s:
                ty = sy + 10 * s
            d.text(
                (tx + 1.2, ty + 1.2),
                f"B{i + 1} · m={self.args.masses_arr[i]:.2f}",
                font=self.f_mono_small,
                fill=(0, 0, 0),
                anchor=anchor,
            )
            d.text(
                (tx, ty),
                f"B{i + 1} · m={self.args.masses_arr[i]:.2f}",
                font=self.f_mono_small,
                fill=(225, 236, 250),
                anchor=anchor,
            )

        # HUD
        return self._draw_hud(img, f, Rf)


# --------------------------------------------------------------------------
# 参数
# --------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="三体运动 + C 大调三个八度声化（物体穿过 x 轴时发声）",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    C.add_time_args(p, duration=20.0)
    g = p.add_argument_group("三体参数")
    g.add_argument("--preset", choices=sorted(PRESETS), default="figure8", help="初始条件预设")
    g.add_argument("--masses", type=str, default=None, help="质量,如 '1,1,1'")
    g.add_argument("--positions", type=str, default=None, help="初始位置,如 '0.97,-0.24; -0.97,0.24; 0,0'")
    g.add_argument("--velocities", type=str, default=None, help="初始速度,如 '0.46,0.43; 0.46,0.43; -0.93,-0.86'")
    g.add_argument("--G", type=float, default=1.0, help="引力常数")
    g.add_argument("--softening", type=float, default=0.08, help="引力软化长度,防止近距离奇点")
    g.add_argument("--substep", type=float, default=0.001, help="积分最大子步长(虚拟时间)")
    g.add_argument("--max-substeps", type=int, default=400, help="每帧最大子步数")
    g.add_argument("--seed", type=int, default=7, help="随机预设/音频混响种子")

    g = p.add_argument_group("声化")
    g.add_argument("--scale", choices=["major", "chromatic"], default="major", help="major=C 大调自然音阶;chromatic=半音阶")
    g.add_argument("--octaves", type=int, default=3, help="八度数量")
    g.add_argument("--base-midi", type=int, default=60, help="最低音 MIDI(C4=60)")
    g.add_argument("--note-gap", type=float, default=0.12, help="同一物体两次穿越 x 轴发声的最小间隔(秒)")
    g.add_argument("--reverb", type=float, default=0.18, help="混响比例 0..1")
    g.add_argument("--no-audio", action="store_true", help="不生成音频/音轨")

    g = p.add_argument_group("画面")
    g.add_argument("--width", type=int, default=1280, help="视频宽度")
    g.add_argument("--height", type=int, default=720, help="视频高度")
    g.add_argument("--trail", type=float, default=2.8, help="拖尾时长(虚拟秒)")
    g.add_argument("--crf", type=int, default=18, help="H.264 质量")
    g.add_argument("--still-at", type=float, default=0.72, help="静帧取动画进度的位置 0..1")
    g.add_argument("--png-width", type=int, default=1920, help="静帧宽度")
    g.add_argument("--png-height", type=int, default=1080, help="静帧高度")

    g = p.add_argument_group("输出")
    g.add_argument("--outdir", type=str, default="outputs", help="输出目录")
    g.add_argument("--name", type=str, default="three_body", help="输出文件名前缀")
    g.add_argument("--no-video", action="store_true", help="不生成视频")
    g.add_argument("--no-image", action="store_true", help="不生成静帧")
    return p


# --------------------------------------------------------------------------
# 主流程
# --------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> None:
    args = build_parser().parse_args(_fix_negative_values(argv))
    tb = C.resolve_timebase(args)
    if tb.frames < 2:
        raise SystemExit("至少需要 2 帧")
    if args.G <= 0:
        raise SystemExit("--G 必须为正")
    if args.softening <= 0:
        raise SystemExit("--softening 必须为正")
    if args.octaves < 1:
        raise SystemExit("--octaves 至少为 1")
    if not (0.0 <= args.reverb <= 1.0):
        raise SystemExit("--reverb 必须在 0..1 之间")
    if args.note_gap < 0:
        raise SystemExit("--note-gap 不能为负")

    # 初始条件
    preset = random_preset(args.seed) if args.preset == "random" else PRESETS[args.preset]
    mass = np.array(preset["m"], dtype=np.float64)
    pos = np.array(preset["p"], dtype=np.float64)
    vel = np.array(preset["v"], dtype=np.float64)
    if args.masses is not None:
        mass = parse_masses(args.masses)
    if args.positions is not None:
        pos = parse_triples(args.positions, "--positions")
    if args.velocities is not None:
        vel = parse_triples(args.velocities, "--velocities")
    args.masses_arr = mass

    # 质心系
    m_total = float(mass.sum())
    pos -= (mass[:, None] * pos).sum(axis=0) / m_total
    vel -= (mass[:, None] * vel).sum(axis=0) / m_total

    n_sub = max(1, min(args.max_substeps, int(math.ceil(tb.dt / args.substep))))
    h_eff = tb.dt / n_sub
    if h_eff > args.substep * 1.01:
        print(f"[提示] 子步数被 --max-substeps 限制,实际子步长 {h_eff:.5f}s", flush=True)

    print(f"[预设] {args.preset}: {preset.get('desc','')}", flush=True)
    print(f"[质量] {mass.tolist()}  G={args.G:g}  软化={args.softening:g}", flush=True)
    print(f"[初始位置] {np.round(pos, 6).tolist()}", flush=True)
    print(f"[初始速度] {np.round(vel, 6).tolist()}", flush=True)
    print(f"[积分] 每帧 {n_sub} 子步,子步长 {h_eff:.6f}s,帧数 {tb.frames}", flush=True)

    t0 = time.time()
    fine_pos, fine_vel, energy = simulate(mass, pos, vel, args.G, args.softening, tb.dt, tb.frames, n_sub)
    frames_pos = fine_pos[:, 0].copy()
    frames_vel = fine_vel[:, 0].copy()
    e0 = energy[0]
    energy_err = (energy - e0) / max(abs(e0), 1e-12)
    print(
        f"[模拟] {time.time() - t0:.2f}s  能量相对漂移 max={np.max(np.abs(energy_err)):.2e}",
        flush=True,
    )

    notes = note_table(args.scale, args.octaves, args.base_midi)
    if len(notes) != args.octaves * (7 if args.scale == "major" else 12):
        raise SystemExit("音阶表异常")

    outdir = C.ensure_dir(Path(args.outdir))
    # 先用视频几何计算自动缩放
    left, top, right, bottom, _ = geometry(args.width, args.height)
    R = compute_view(frames_pos, frames_vel, tb.dt, right - left, bottom - top)
    events = detect_events(fine_pos, fine_vel, R, tb, notes, args.note_gap)
    print(
        f"[声化] {len(events)} 次穿越 x 轴;"
        f" 音域 {notes[0][1]}..{notes[-1][1]} ({notes[0][2]:.1f}..{notes[-1][2]:.1f} Hz)",
        flush=True,
    )
    if events:
        print(
            f"[声化] 每秒约 {len(events) / (tb.frames / tb.fps):.2f} 个音,"
            f" 最多同时触发 {max(1, int(0.42 * tb.fps))} 帧内的音段高亮",
            flush=True,
        )

    # 输出 CSV
    ev_csv = outdir / f"{args.name}_events.csv"
    with open(ev_csv, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(
            ["t_audio_s", "frame", "body", "band", "note", "midi", "freq_hz", "speed", "pan", "x_cross"]
        )
        for e in events:
            w.writerow(
                [
                    f"{e.t:.6f}",
                    e.frame,
                    e.body + 1,
                    e.band,
                    e.name,
                    e.midi,
                    f"{e.freq:.3f}",
                    f"{e.speed:.6f}",
                    f"{e.pan:.4f}",
                    f"{e.x_cross:.6f}",
                ]
            )
    en_csv = outdir / f"{args.name}_energy.csv"
    with open(en_csv, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.writer(fh)
        w.writerow(["frame", "t_virtual_s", "energy", "relative_error"])
        for i in range(tb.frames):
            w.writerow([i, f"{i * tb.dt:.6f}", f"{energy[i]:.12g}", f"{energy_err[i]:.6e}"])
    print(f"[输出] {ev_csv.name} / {en_csv.name}", flush=True)

    # 音频
    audio_path = outdir / f"{args.name}.wav"
    if not args.no_audio:
        t0 = time.time()
        audio = synth_audio(events, tb.frames / tb.fps, 44100, args)
        C.write_wav(audio_path, audio, 44100)
        peak = float(np.max(np.abs(audio))) if len(audio) else 0.0
        print(f"[音频] {audio_path.name}  {time.time() - t0:.2f}s  peak={peak:.3f}", flush=True)

    # 视频
    silent = outdir / f"{args.name}_silent.mp4"
    final_video = outdir / f"{args.name}.mp4"
    if not args.no_video:
        renderer = Renderer(
            args.width, args.height, tb, frames_pos, frames_vel, R, events, energy_err, notes, args
        )
        writer = C.VideoWriter(silent, args.width, args.height, tb.fps, crf=args.crf)
        t0 = time.time()
        it = C.make_progress(range(tb.frames), tb.frames, "三体视频")
        try:
            for f in it:
                writer.write(renderer.render(f))
                if hasattr(it, "set_postfix"):
                    it.set_postfix(R=f"{R[f]:.3f}", notes=len(events))
        finally:
            if hasattr(it, "close"):
                it.close()
        writer.close()
        if not args.no_audio:
            C.mux_audio(silent, audio_path, final_video)
            try:
                silent.unlink()
            except OSError:
                pass
            print(f"[完成] {final_video}  {time.time() - t0:.1f}s", flush=True)
        else:
            if final_video.exists():
                final_video.unlink()
            silent.replace(final_video)
            print(f"[完成] {final_video} (无音频)  {time.time() - t0:.1f}s", flush=True)

    # 静帧
    if not args.no_image:
        f_still = int(round(C.clamp(args.still_at, 0.0, 1.0) * (tb.frames - 1)))
        left2, top2, right2, bottom2, _ = geometry(args.png_width, args.png_height)
        if abs((args.png_width / args.png_height) - (args.width / args.height)) > 1e-4:
            R_still = compute_view(
                frames_pos, frames_vel, tb.dt, right2 - left2, bottom2 - top2
            )
        else:
            R_still = R
        renderer2 = Renderer(
            args.png_width,
            args.png_height,
            tb,
            frames_pos,
            frames_vel,
            R_still,
            events,
            energy_err,
            notes,
            args,
        )
        t0 = time.time()
        img = renderer2.render(f_still)
        still_path = outdir / f"{args.name}_still.png"
        img.save(still_path, "PNG", optimize=True)
        print(f"[完成] {still_path}  {args.png_width}x{args.png_height}  {time.time() - t0:.2f}s", flush=True)

    print(
        f"[汇总] 输出目录 {outdir.resolve()}  "
        f"最大能量漂移 {np.max(np.abs(energy_err)):.2e}  "
        f"穿越 x 轴 {len(events)} 次",
        flush=True,
    )


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n[中断] 用户取消", flush=True)
        raise SystemExit(130)

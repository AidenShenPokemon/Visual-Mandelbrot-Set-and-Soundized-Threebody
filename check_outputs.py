#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""check_outputs.py -- 交付自检（按分类目录）。

目录约定：
    outputs/photo/    所有 PNG 静帧
    outputs/video/    所有 MP4
    outputs/demo/     主演示的 WAV / CSV
    outputs/variants/ 60 s 版本的 WAV / CSV

用法:
    python check_outputs.py
    python check_outputs.py outputs
"""

from __future__ import annotations

import argparse
import csv
import re
import subprocess
import sys
from pathlib import Path

import common as C

VIDEOS = [
    ("mandelbrot_seahorse.mp4", False),
    ("mandelbrot_elephant.mp4", False),
    ("mandelbrot_mini_nested.mp4", False),
    ("mandelbrot_rabbit.mp4", False),
    ("three_body.mp4", True),
    ("three_body_random5.mp4", True),
    ("three_body_random13.mp4", True),
    ("three_body_binary.mp4", True),
]
PHOTOS = [
    "00_overview.png",
    "mandelbrot_seahorse_still.png",
    "mandelbrot_elephant_still.png",
    "mandelbrot_mini_nested_still.png",
    "mandelbrot_rabbit_still.png",
    "three_body_still.png",
    "three_body_random5_still.png",
    "three_body_random13_still.png",
    "three_body_binary_still.png",
]
AUDIO = [
    ("demo", "three_body.wav"),
    ("variants", "three_body_random5.wav"),
    ("variants", "three_body_random13.wav"),
    ("variants", "three_body_binary.wav"),
]
DATA = [
    ("demo", "three_body_events.csv"),
    ("demo", "three_body_energy.csv"),
    ("variants", "three_body_random5_events.csv"),
    ("variants", "three_body_random5_energy.csv"),
    ("variants", "three_body_random13_events.csv"),
    ("variants", "three_body_random13_energy.csv"),
    ("variants", "three_body_binary_events.csv"),
    ("variants", "three_body_binary_energy.csv"),
]


def ffmpeg_info(path: Path) -> tuple[float | None, list[str]]:
    exe = C.find_ffmpeg()
    p = subprocess.run(
        [exe, "-hide_banner", "-i", str(path)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    text = p.stderr or ""
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", text)
    dur = None
    if m:
        dur = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    streams = [line.strip() for line in text.splitlines() if line.strip().startswith("Stream #")]
    return dur, streams


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="检查分类后的交付物")
    ap.add_argument("root", nargs="?", default="outputs")
    args = ap.parse_args(argv)
    root = Path(args.root)
    photo_dir = root / "photo"
    video_dir = root / "video"
    failures = 0

    print("== 视频 ==")
    for name, need_audio in VIDEOS:
        p = video_dir / name
        if not p.exists():
            print(f"[MISS] {p}")
            failures += 1
            continue
        dur, streams = ffmpeg_info(p)
        has_video = any("Video:" in s for s in streams)
        has_audio = any("Audio:" in s for s in streams)
        flags = ("V" if has_video else "-") + ("A" if has_audio else "-")
        print(f"[OK] {name:36s} {dur:6.2f}s [{flags}] {p.stat().st_size / 1e6:7.1f} MB")
        if not has_video:
            print("      [FAIL] 没有视频流")
            failures += 1
        if need_audio and not has_audio:
            print("      [FAIL] 没有音频流")
            failures += 1

    print("\n== 图片 ==")
    for name in PHOTOS:
        p = photo_dir / name
        if not p.exists():
            print(f"[MISS] {p}")
            failures += 1
        else:
            print(f"[OK] {name:36s} {p.stat().st_size / 1e6:7.2f} MB")

    print("\n== 音频 ==")
    for sub, name in AUDIO:
        p = root / sub / name
        if not p.exists():
            print(f"[MISS] {p}")
            failures += 1
            continue
        audio, sr = C.read_wav(p)
        import numpy as np

        peak = float(np.max(np.abs(audio))) if len(audio) else 0.0
        print(f"[OK] {p.as_posix():48s} {len(audio) / sr:6.2f}s  peak={peak:.3f}")
        if peak <= 0:
            print("      [FAIL] 静音")
            failures += 1

    print("\n== 数据 ==")
    for sub, name in DATA:
        p = root / sub / name
        if not p.exists():
            print(f"[MISS] {p}")
            failures += 1
            continue
        rows = list(csv.DictReader(open(p, encoding="utf-8-sig")))
        if "events" in name:
            note_set = sorted({r["note"] for r in rows})
            print(f"[OK] {p.as_posix():48s} {len(rows):3d} 次穿轴  notes={','.join(note_set)}")
        else:
            errs = [abs(float(r["relative_error"])) for r in rows]
            print(f"[OK] {p.as_posix():48s} {len(rows):3d} 帧  max|dE/E|={max(errs):.2e}")

    print()
    if failures:
        print(f"[RESULT] FAIL ({failures} 项)")
        return 1
    print("[RESULT] PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())

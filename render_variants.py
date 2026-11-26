#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""render_variants.py -- 用不同初始参数渲染多版本。

曼德博：4 个 20 秒版本，不同初始中心/视野/缩放路径，形态不同（同一个 cosmic 调色板）。
三体：3 个 60 秒版本，不同质量/位置/速度。

用法:
    python render_variants.py --list
    python render_variants.py --only mandelbrot
    python render_variants.py --only three_body
    python render_variants.py                 # 全部

产物在 outputs/variants/，日志在 outputs/variants/logs/。
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "outputs" / "variants"
LOGS = OUT / "logs"

CASES = [
    # ---------------- 曼德博：20 s，不同初始区域/形态 ----------------
    {
        "name": "mandelbrot_seahorse",
        "script": "mandelbrot.py",
        "desc": "海马谷：V 形峡谷与两壁触须结构",
        "args": [
            "--duration", "20", "--fps", "24",
            "--width", "960", "--height", "540", "--supersample", "1.5",
            "--png-width", "1920", "--png-height", "1080", "--png-supersample", "2",
            "--palette", "cosmic",
            "--center=-0.7453,0.1127", "--start-center=-0.68,0.1",
            "--span", "3.8", "--zoom-speed", "0.25",
            "--iter-start", "140", "--iter-gain", "110",
        ],
    },
    {
        "name": "mandelbrot_elephant",
        "script": "mandelbrot.py",
        "desc": "象谷：弧形扇贝边界",
        "args": [
            "--duration", "20", "--fps", "24",
            "--width", "960", "--height", "540", "--supersample", "1.5",
            "--png-width", "1920", "--png-height", "1080", "--png-supersample", "2",
            "--palette", "cosmic",
            "--center=0.292,0.014", "--start-center=-0.35,0.02",
            "--span", "3.8", "--zoom-speed", "0.3",
            "--iter-start", "140", "--iter-gain", "110",
        ],
    },
    {
        "name": "mandelbrot_mini_nested",
        "script": "mandelbrot.py",
        "desc": "嵌套小曼德博：完整的小集合与放射细丝",
        "args": [
            "--duration", "20", "--fps", "24",
            "--width", "960", "--height", "540", "--supersample", "1.5",
            "--png-width", "1920", "--png-height", "1080", "--png-supersample", "2",
            "--palette", "cosmic",
            "--center=-1.749,0", "--start-center=-0.65,0",
            "--span", "3.8", "--zoom-speed", "0.3",
            "--iter-start", "140", "--iter-gain", "110",
        ],
    },
    {
        "name": "mandelbrot_rabbit",
        "script": "mandelbrot.py",
        "desc": "兔子/触角区：分叉的芽状结构",
        "args": [
            "--duration", "20", "--fps", "24",
            "--width", "960", "--height", "540", "--supersample", "1.5",
            "--png-width", "1920", "--png-height", "1080", "--png-supersample", "2",
            "--palette", "cosmic",
            "--center=-0.16,1.03", "--start-center=-0.6,0.5",
            "--span", "3.8", "--zoom-speed", "0.3",
            "--iter-start", "140", "--iter-gain", "110",
        ],
    },
    # ---------------- 三体：60 s ----------------
    {
        "name": "three_body_random5",
        "script": "three_body.py",
        "desc": "随机初值 seed=5，R 有界、穿轴密集、12 种音高",
        "args": [
            "--preset", "random", "--seed", "5",
            "--duration", "60", "--fps", "30",
            "--width", "1280", "--height", "720",
            "--png-width", "1920", "--png-height", "1080", "--still-at", "0.55",
        ],
    },
    {
        "name": "three_body_random13",
        "script": "three_body.py",
        "desc": "随机初值 seed=13，R 有界、15 种音高",
        "args": [
            "--preset", "random", "--seed", "13",
            "--duration", "60", "--fps", "30",
            "--width", "1280", "--height", "720",
            "--png-width", "1920", "--png-height", "1080", "--still-at", "0.55",
        ],
    },
    {
        "name": "three_body_binary",
        "script": "three_body.py",
        "desc": "自定义双星(1,1)+第三体(0.5)，层级系统",
        "args": [
            "--masses", "1,1,0.5",
            "--positions", "-0.5,0;0.5,0;0,2.0",
            "--velocities", "0,-0.70710678;0,0.70710678;1.11803399,0",
            "--duration", "60", "--fps", "30",
            "--width", "1280", "--height", "720",
            "--png-width", "1920", "--png-height", "1080", "--still-at", "0.55",
        ],
    },
]


def show(only: str = "all") -> None:
    for c in CASES:
        if only != "all" and not c["name"].startswith("mandelbrot" if only == "mandelbrot" else "three_body"):
            continue
        print(f"{c['name']:28s} {c['desc']}")
        print(f"    python {c['script']} " + " ".join(c["args"]))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=["all", "mandelbrot", "three_body"], default="all")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--skip-existing", action="store_true")
    args = ap.parse_args()

    if args.list:
        show(args.only)
        return 0

    OUT.mkdir(parents=True, exist_ok=True)
    LOGS.mkdir(parents=True, exist_ok=True)
    todo = [
        c for c in CASES
        if args.only == "all"
        or (args.only == "mandelbrot" and c["name"].startswith("mandelbrot"))
        or (args.only == "three_body" and c["name"].startswith("three_body"))
    ]
    print(f"共 {len(todo)} 个版本，输出 {OUT}")
    failures = []
    for i, c in enumerate(todo, 1):
        mp4 = OUT / f"{c['name']}.mp4"
        if args.skip_existing and mp4.exists():
            print(f"[{i}/{len(todo)}] 跳过已存在 {c['name']}")
            continue
        cmd = [sys.executable, str(ROOT / c["script"]), *c["args"], "--outdir", str(OUT), "--name", c["name"]]
        log = LOGS / f"{c['name']}.log"
        print(f"[{i}/{len(todo)}] {c['name']}  ({c['desc']})")
        print("    " + " ".join(cmd[1:]))
        if args.dry_run:
            continue
        t0 = time.time()
        with open(log, "w", encoding="utf-8", errors="replace") as fh:
            p = subprocess.run(cmd, cwd=str(ROOT), stdout=fh, stderr=subprocess.STDOUT)
        dt = time.time() - t0
        ok = p.returncode == 0 and mp4.exists()
        print(f"    {'OK' if ok else 'FAIL'}  {dt:.1f}s  log={log.name}")
        if not ok:
            failures.append(c["name"])

    print()
    if failures:
        print("FAILED:", ", ".join(failures))
        return 1
    print(f"ALL DONE -> {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

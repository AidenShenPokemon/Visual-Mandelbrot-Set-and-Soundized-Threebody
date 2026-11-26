# 混沌与分形 · 两个交互式可视化程序

两个独立的 Python 程序，共用一套“时间控制”和渲染/编码底层：

| 文件 | 作用 |
|---|---|
| `mandelbrot.py` | 任务 1：曼德博集合生成过程可视化，输出 **PNG 静帧 + MP4 视频** |
| `three_body.py` | 任务 2：三体运动模拟 + C 大调三个八度的声化，输出 **带音轨的 MP4 + PNG + WAV + CSV** |
| `common.py` | 共用：时间基、连续调色板、字体、ffmpeg 视频管道、WAV/音视频封装、自检 |
| `requirements.txt` | 在别的机器上安装依赖用 |
| `render_variants.py` | 批量渲染多版本：曼德博 4×20s（不同初始区域/形态）+ 三体 3×60s |
| `run_variants.bat` | Windows 一键渲染上述 7 个版本 |
| `check_outputs.py` | 交付自检：检查视频流/音频流、穿越事件、能量漂移、WAV 是否静音 |

两个任务都严格使用同一组时间旋钮：

- **`--fps`**：每秒更新多少次（同时也是视频帧率）
- **`--dt`**：每次更新推进多少“虚拟时间”（秒），默认 `1/fps`
- **`--duration`**：总时长（秒）

帧数 `N = round(duration × fps)`；虚拟时间总长 `≈ (N−1) × dt`。
因此：**fps 决定平滑度，dt 决定运动快慢（慢放/快放），duration 决定片长**；三者互不替代。

---

## 1. 环境

本机（Windows + Anaconda Python 3.10）已经带了一个本地依赖目录 `_vendor/`：
`numba 0.61.2`、`llvmlite 0.44.0`、`imageio-ffmpeg 0.8.1`（含 ffmpeg 9.0.2 可执行文件）。
脚本启动时会自动把 `_vendor` 加入 `sys.path`，所以直接：

```bat
python mandelbrot.py --help
python three_body.py --help
```

即可。依赖的 `numpy`、`Pillow`、`tqdm` 使用系统 Python 里已有的版本。

换到别的机器时，删除/忽略 `_vendor`，执行：

```bat
pip install -r requirements.txt
```

`imageio-ffmpeg` 会自带 ffmpeg；如果系统已有 ffmpeg，也会自动使用（顺序：环境变量 `FFMPEG_BIN` → imageio-ffmpeg → PATH）。
自检：

```bat
python common.py
```

会打印 numpy/Pillow/ffmpeg 版本，并生成一个带 AAC 音轨的 1 秒测试 MP4。

---

## 2. 任务 1：曼德博集合

### 2.1 一句话

用连续逃逸时间 + 距离估计着色，从全集平滑飞向 `−1.749` 附近的小曼德博集；迭代上限随放大深度自动增加，结构在缩放中不断“生成”出来。

### 2.2 直接运行

```bat
python mandelbrot.py
```

默认参数（`--duration 20 --fps 30 --dt 1/30 --zoom-speed 0.28`）会得到：

- `outputs/mandelbrot.mp4`（1280×720，600 帧，20s，H.264）
- `outputs/mandelbrot_still.png`（1920×1080，动画结尾的小曼德博集）

常用示例：

```bat
:: 固定镜头，从 20 次迭代逐步算到 800 次，展示“从粗糙到精细”的生成过程
python mandelbrot.py --mode refine --iter-start 20 --iter-rate 60 --duration 14

:: 更慢的推进（dt 变小 = 慢放），更长的片
python mandelbrot.py --fps 60 --dt 0.008 --duration 20

:: 换配色 / 更大的画布
python mandelbrot.py --palette ember --width 1920 --height 1080 --supersample 1.2

:: 只出图，不出视频
python mandelbrot.py --no-video --png-width 3840 --png-height 2160 --png-supersample 2

:: 从全集中心飞向海马谷
python mandelbrot.py --center="-0.75,0.1" --start-center="-0.6,0" --zoom-speed 0.5
```

### 2.3 主要参数

| 参数 | 默认 | 说明 |
|---|---|---|
| `--mode zoom\|refine` | `zoom` | `zoom`：镜头深入 + 迭代随深度增加；`refine`：固定镜头，迭代随时间增加 |
| `--center cx,cy` | zoom: `-1.749,0`；refine: `-0.6,0` | 终点中心；负号开头时建议写成 `--center="-0.75,0.1"`（脚本也做了兼容） |
| `--start-center cx,cy` | `-0.65,0` | zoom 起点中心；设为与 `--center` 相同即不平移 |
| `--span` | `4.1` | 初始视野宽度（复平面单位） |
| `--zoom-speed` | `0.28` | 每虚拟秒放大多少 octave |
| `--min-span` | `1e-7` | 最小视野 |
| `--iter-start` | `140` | 初始迭代上限 |
| `--iter-gain` | `100` | zoom 模式每深入 1 octave 增加的迭代数 |
| `--iter-rate` | `28` | refine 模式每虚拟秒增加的迭代数 |
| `--iter-max` | `4000` | 迭代硬上限 |
| `--color-freq` | `0.035` | 调色板循环频率（每单位迭代） |
| `--color-speed` | `0.05` | 色相流动速度（每虚拟秒循环数） |
| `--dist-glow` | `0.10` | 依据到集合距离的边界辉光强度 |
| `--bloom` | `0.18` | 高光 bloom 强度 |
| `--palette` | `cosmic` | `cosmic` / `ember` / `ice` |
| `--supersample` | `2.0` | 视频超采样抗锯齿倍数 |
| `--png-*` | 1920×1080 / 2.0 | 静帧尺寸与超采样 |
| `--png-at` | `1.0` | 静帧取动画进度（0=起点，1=终点） |

### 2.4 画面实现

- **连续逃逸时间**：`mu = n + 1 − log2(log|z|/log2)`，消除整数迭代造成的色带。
- **距离估计**：同时递推 `dz/dc`，得到逃逸点到集合的近似距离；距离近的地方提亮并加一点辉光，深处不会一片死黑。
- **循环调色板**：RGB 空间平滑插值 + 首尾相接；`--color-freq` 控制色带密度，`--color-speed` 让色相缓慢流动。
- **抗锯齿**：先按 `size × supersample` 渲染，再用 LANCZOS 缩回；`--mode zoom` 的深度每增加 1 octave，迭代上限增加 `--iter-gain`。
- **HUD**：左上标题、右上 zoom/迭代/中心、底部进度条与 `dt` 信息，方便检查参数是否按预期生效。

---

## 3. 任务 2：三体运动 + C 大调声化

### 3.1 一句话

RK4 + 子步长积分三体引力，每步把质心拉回原点；坐标轴按运动因果缩放；x 轴均分为 C 大调三个八度的 21 个音段（C4–B6），任一物体**穿过 x 轴（y=0）**时，按穿越点的 x 坐标取音高发声，声音与画面严格按帧对齐。

### 3.2 直接运行

```bat
python three_body.py
```

默认（8 字形周期解，20 秒，30fps，1280×720）会得到：

- `outputs/three_body.mp4`（H.264 + AAC 立体声）
- `outputs/three_body_still.png`（1920×1080）
- `outputs/three_body.wav`（可单独听）
- `outputs/three_body_events.csv`（每次穿越：时间/帧/物体/音段/音名/MIDI/频率/速度/声像/穿越点 x）
- `outputs/three_body_energy.csv`（每帧总能量与相对误差）

自定义初始条件：

```bat
:: 质量、位置、速度都用分号分隔三个物体，位置/速度每组是 x,y
python three_body.py ^
  --masses "1,1,1" ^
  --positions "0.97000436,-0.24308753;-0.97000436,0.24308753;0,0" ^
  --velocities "0.466203685,0.43236573;0.466203685,0.43236573;-0.93240737,-0.86473146"

:: 毕达哥拉斯三体（混沌散射，后期会把物体甩得很远）
python three_body.py --preset pythagorean --duration 20 --softening 0.08 --substep 0.001

:: 慢放：dt 比 1/fps 小
python three_body.py --fps 60 --dt 0.008 --duration 24

:: 半音阶版本（36 段），或换低八度（C3 起）
python three_body.py --scale chromatic --octaves 3
python three_body.py --base-midi 48
```

> 负号开头的 `--positions` / `--velocities` 建议用引号包住；脚本也兼容 `--positions=-2,-1;1,-1;1,3` 写法。
> 若你的 shell 把 `;` 解释成命令分隔符，请整体加引号（cmd 下用 `^` 续行）。

### 3.3 物理与坐标轴

- **积分**：经典 RK4；每帧再切成 `ceil(dt / substep)` 个子步（上限 `--max-substeps`），默认子步长 `1 ms`。
- **软化**：`r² → r² + ε²`，默认 `ε = 0.08`，避免近距离奇点。需要更“硬”的近距离效果时可用 `--softening 0.01 --substep 0.0003`，但要注意能量误差。
- **质心恒为原点**：初始化先减去质心位置和整体动量；之后每个子步都再做一次质心平移与动量清零。
- **自动缩放**：`R` 由三体位置和速度前瞻决定；拉远快（时间常数 0.10 s）、拉近慢（1.15 s），并在 HUD 显示 `view R`。纵向按 16:9 画布换算，保证圆形天体不被拉扁。
- **能量**：`energy.csv` 记录总能量；HUD 显示 `ΔE/E`。figure-8 默认参数下约 `1e-13` 量级；强混沌/近距离掠过时会变大，可减小 `--substep` 或增大 `--softening`。

### 3.4 声化规则

> 注意：**不是“进入某个竖直音段”就发声**，而是物体**穿过 x 轴（y=0）的那一刻**，按穿越点的 x 坐标取音高。

- x 轴（当前可见范围 `[-R, +R]`）**均分**为 `octaves × 7` 段（C 大调自然音阶）：
  `C4 D4 E4 F4 G4 A4 B4 C5 … B6`，共 21 段；`--scale chromatic` 时是 `octaves × 12` 段。
- 音高按十二平均律：`f = 440 × 2^((MIDI−69)/12)`，C4=261.63 Hz，B6=1975.53 Hz。
- **触发**：只有物体**穿过 x 轴（y 由正变负或由负变正）**时才发声。程序在每个积分子步检查 y 的符号变化，用线性插值求出精确的穿越时刻和穿越点 `x_cross`，再映射到音段；同一物体默认至少间隔 `--note-gap 0.12 s`，避免在轴上快速抖动刷屏。声音起点与视频帧按 `t = (frame + 子步比例) / fps` 对齐。
- **音色**：三个物体分别是暖拨弦 / 钟琴 / 亮拨弦三种泛音组合；力度随过轴速度，声像随 `x_cross` 位置（左低右高），加 18% 混响。
- **视觉同步**：x 轴本身画成 21 段彩色音阶；穿越瞬间在穿越点 `(x_cross, 0)` 出现脉冲环，并高亮该音段；底部音名标尺同步高亮，标尺上还有每个物体当前 x 的落点，表示“若现在穿轴会发哪个音”。

### 3.5 主要参数

| 参数 | 默认 | 说明 |
|---|---|---|
| `--preset` | `figure8` | `figure8` 周期解 / `pythagorean` 混沌散射 / `random`（用 `--seed`） |
| `--masses` | 预设 | 3 个正数 |
| `--positions` | 预设 | `x,y;x,y;x,y` |
| `--velocities` | 预设 | `vx,vy;vx,vy;vx,vy` |
| `--G` | `1.0` | 引力常数 |
| `--softening` | `0.08` | 引力软化长度 |
| `--substep` | `0.001` | 最大积分子步长（虚拟秒） |
| `--max-substeps` | `400` | 每帧子步上限 |
| `--scale` | `major` | `major`=C 大调 7 音/八度；`chromatic`=12 半音 |
| `--octaves` | `3` | 八度数 |
| `--base-midi` | `60` | 最低音（60=C4） |
| `--note-gap` | `0.12` | 同一物体两次穿越 x 轴发声的最小间隔（秒） |
| `--reverb` | `0.18` | 混响比例 |
| `--trail` | `2.8` | 拖尾时长（虚拟秒）；靠近天体的头部最亮，向后淡出 |
| `--still-at` | `0.72` | 静帧取动画进度 |

### 3.6 输出字段

`three_body_events.csv`：

```text
t_audio_s, frame, body, band, note, midi, freq_hz, speed, pan, x_cross
```

`body` 是 1/2/3；`band` 是 0..20（major）或 0..35（chromatic）；`pan` 在 [-0.9, 0.9]；`x_cross` 是穿越 x 轴时的世界坐标 x（当前视野下的单位）。

`three_body_energy.csv`：

```text
frame, t_virtual_s, energy, relative_error
```

---

## 4. 演示与验证

### 4.1 成品目录（已分类）

```text
outputs/photo/                         所有 PNG 静帧（9 张）
  00_overview.png                      8 个版本的总览
  mandelbrot_seahorse_still.png        20s · 海马谷
  mandelbrot_elephant_still.png        20s · 象谷
  mandelbrot_mini_nested_still.png     20s · 嵌套小曼德博
  mandelbrot_rabbit_still.png          20s · 兔子/触角区
  three_body_still.png                 18s · 主演示
  three_body_random5_still.png         60s 版本
  three_body_random13_still.png        60s 版本
  three_body_binary_still.png          60s 版本

outputs/video/                         所有 MP4（8 个）
  mandelbrot_seahorse.mp4              20 s / 960×540 / 24fps
  mandelbrot_elephant.mp4              20 s
  mandelbrot_mini_nested.mp4           20 s
  mandelbrot_rabbit.mp4                20 s
  three_body.mp4                       18 s / 1280×720 / 30fps，带音轨
  three_body_random5.mp4               60 s，带音轨
  three_body_random13.mp4              60 s，带音轨
  three_body_binary.mp4                60 s，带音轨

outputs/demo/                          主演示的 WAV / CSV
  three_body.wav
  three_body_events.csv
  three_body_energy.csv

outputs/variants/                      60s 三体版本的 WAV / CSV
  three_body_random5.wav / *_events.csv / *_energy.csv
  three_body_random13.wav / *_events.csv / *_energy.csv
  three_body_binary.wav / *_events.csv / *_energy.csv
```

### 4.2 多版本（曼德博 4×20s / 三体 3×60s）

`render_variants.py` 用不同初始参数批量渲染 7 个版本：

```bat
python render_variants.py --list       :: 只看参数
python render_variants.py               :: 全部 7 个
python render_variants.py --only mandelbrot
python render_variants.py --only three_body
```

**曼德博：4 个 20s 版本，同一个 cosmic 调色板，只改变初始区域/视野/缩放路径，让形态不同。**

| 名称 | 初始区域 | 终帧形态 |
|---|---|---|
| `mandelbrot_seahorse` | `center=-0.7453,0.1127`，`start=-0.68,0.1`，`span=3.8`，`zoom-speed=0.25` | 海马谷 V 形峡谷 + 两壁触须 |
| `mandelbrot_elephant` | `center=0.292,0.014`，`start=-0.35,0.02`，`span=3.8`，`zoom-speed=0.3` | 象谷弧形扇贝边界 |
| `mandelbrot_mini_nested` | `center=-1.749,0`，`start=-0.65,0`，`span=3.8`，`zoom-speed=0.3` | 嵌套小曼德博 + 放射细丝 |
| `mandelbrot_rabbit` | `center=-0.16,1.03`，`start=-0.6,0.5`，`span=3.8`，`zoom-speed=0.3` | 兔子/触角状分叉 |

**三体：3 个 60s 版本，不同质量/位置/速度。**

| 名称 | 初始参数 | 说明 |
|---|---|---|
| `three_body_random5` | `--preset random --seed 5` | R≤3.2，114 次穿轴，12 种音高 |
| `three_body_random13` | `--preset random --seed 13` | R≤4.46，128 次穿轴，15 种音高 |
| `three_body_binary` | `masses=1,1,0.5`，`positions=-0.5,0;0.5,0;0,2.0`，`velocities=0,-0.7071;0,0.7071;1.1180,0` | 双星 + 第三体，60 次穿轴，能量漂移 ~1e-14 |

- 曼德博版本：20 s / 960×540 / 24 fps / 1.5× 超采样，另出 1920×1080 静帧。
- 三体版本：60 s / 1280×720 / 30 fps，带 AAC 音轨、WAV、事件 CSV、能量 CSV 和 1920 静帧。
- 产物：视频在 `outputs/video/`，静帧在 `outputs/photo/`；WAV/CSV 在 `outputs/variants/`。
- `three_body.mp4` 是 18 s 主演示，三个 60 s 版本是不同的初始参数。

### 4.3 验证命令

```bat
:: 一键自检：视频/音频流、事件数、能量漂移、WAV 是否静音
python check_outputs.py

:: 也可以直接看 MP4 的流信息（ffmpeg 在 _vendor/imageio_ffmpeg/binaries/ 下）
python -c "import imageio_ffmpeg as i, subprocess; subprocess.run([i.get_ffmpeg_exe(), '-hide_banner', '-i', 'outputs/video/three_body.mp4'])"

:: 看穿越 x 轴事件
python -c "import csv; rows=list(csv.DictReader(open('outputs/demo/three_body_events.csv',encoding='utf-8-sig'))); print(len(rows), rows[:3])"

:: 看能量漂移（最后一列最大绝对值）
python -c "import csv; r=list(csv.DictReader(open('outputs/demo/three_body_energy.csv',encoding='utf-8-sig'))); print('max |dE/E| =', max(abs(float(x['relative_error'])) for x in r))"
```

### 4.4 已知限制（诚实说明）

- 三体使用**固定步长 RK4 + 软化**，不是自适应/正则化积分器。极端近距离掠过（如毕达哥拉斯问题）需要更小 `--substep` 或更大 `--softening`；HUD 与 CSV 会把能量误差显示出来，不会假装没发生。
- 默认的 8 字形周期解，穿轴点恰好集中在大约 `x = ±1.1` 和 `x = 0` 三个位置，所以默认演示只会听到 `E4 / F5 / G6` 三个音；这是该周期解的几何性质。想要更丰富的音高分布，可用 `--preset pythagorean`、`--preset random` 或自定义初值。
- `pythagorean` 预设后期会把天体甩到很远，自动缩放会把画面拉得很空，这是该初值问题的物理结果，不是渲染 bug。
- 曼德博的深焦处边界细丝会有高频彩噪；这是分形本身在像素尺度上的细节，靠 `--supersample` 与 `--color-freq` 调节。视频为了速度默认 `1.5×` 超采样，静帧默认 `2×`。
- 颜色与字体使用系统 `Microsoft YaHei`/`Consolas`；其它系统会自动回退到可用字体。

---

## 5. 运行时间参考（本机实测）

| 任务 | 参数 | 时间 |
|---|---|---|
| `common.py` 自检 | 192×108，10 帧 | < 1 s |
| 三体小样 | 640×360，3 s，12 fps | 约 1 s 渲染 |
| 三体演示 | 1280×720，18 s，30 fps，540 帧 | 约 47 s（含音频/封装） |
| 曼德博 20s 版本 | 960×540，24 fps，480 帧，1.5× 超采样 | 约 3–4 min/个 |
| 曼德博静帧 | 1920×1080，2× 超采样 | 约 4–6 s |
| 60 s 三体版本 | 1280×720，30 fps，1800 帧 | 约 3.5–5 min/个 |

（均为本机 22 线程 CPU + numba 并行的量级，具体随 CPU/磁盘变化。）

---

## 6. 文件清单

```text
mandelbrot.py          任务 1 主程序
three_body.py          任务 2 主程序
common.py              共用底层 + 自检
check_outputs.py       交付自检
render_variants.py     多版本批量渲染（4×20s 曼德博 + 3×60s 三体）
run_variants.bat       一键渲染 7 个版本
requirements.txt       依赖
_vendor/               本机离线依赖（numba/llvmlite/imageio-ffmpeg）
outputs/photo/         所有 PNG 静帧（9 张）
outputs/video/         所有 MP4（8 个）
outputs/demo/          主演示的 WAV / CSV
outputs/variants/      60 秒三体版本的 WAV / CSV
```

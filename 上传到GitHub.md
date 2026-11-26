# 上传到 GitHub

> 本地仓库**已经建好并提交完毕**（分支 `main`，50 个文件，约 156MB）。
> 剩下的只有一步：在 GitHub 上建一个空仓库，然后把本地提交推上去。

---

## 一、为什么这一步要你自己动手

当前这台机器上，命令行环境的 HTTPS 访问被限制（`schannel: AcquireCredentialsHandle failed`），
git 无法连上 github.com；而且仓库需要登录你的 GitHub 账号。
在你自己的资源管理器 / 终端里操作就完全正常。

---

## 二、最快的方式：双击脚本

双击文件夹里的 **`push_to_github.bat`**，按提示输入：

1. GitHub 用户名
2. 仓库名（回车用默认 `chaos-fractal`）
3. 浏览器会自动打开新建仓库页面 → 填仓库名 → **不要勾选 README / .gitignore / license** → Create
4. 回到黑窗口按任意键 → 自动 push

完成后会打印并打开 `https://github.com/你的用户名/仓库名`。

---

## 三、手动方式（资源管理器右上角地址栏输入 cmd 回车，然后逐条执行）

```bat
git init -b main
git add -A
git commit -m "初始提交"

:: 先到 https://github.com/new 建一个空仓库，名字比如 chaos-fractal
git remote add origin https://github.com/你的用户名/chaos-fractal.git
git push -u origin main
```

第一次 push 会弹出浏览器窗口让你登录 GitHub，登录后自动凭据会存进
Windows 凭据管理器，以后不用再登录。

---

## 四、已经帮你处理好的事

| 项目 | 状态 |
|---|---|
| `.gitignore` | 已写好，排除了 `_vendor/`（204MB 依赖）、`__pycache__/`、各类缓存 |
| 初始提交 | 已完成，50 个文件 / 约 156MB，工作区干净 |
| 分支名 | `main`（和 GitHub 默认一致，不用改） |
| 提交身份 | AidenShenPokemon <szgpokemon@163.com>（取自你的全局 git 配置） |

**为什么排除 `_vendor/`**：里面 `ffmpeg-win-x86_64-v9.0.2.exe`（101MB）和
`llvmlite.dll`（85MB）都超过 GitHub 单文件 100MB 的硬限制，推上去会直接被拒。
它是可重建的依赖目录，别的机器执行 `pip install -r requirements.txt` 就能装回来
（README 里本来也是这么写的）。

---

## 五、常见报错

> **双击后窗口一闪而过？** 原脚本用的是 LF 换行，Windows 批处理必须用 CRLF，已修复。
> 若还出现，就在文件夹地址栏输入 `cmd` 回车，再敲 `push_to_github.bat` 运行，这样报错信息会留在窗口里。

| 报错 | 处理 |
|---|---|
| `Support for password authentication was removed` | GitHub 不收账号密码。让弹窗走浏览器登录；或在 GitHub → Settings → Developer settings → Personal access tokens 生成 token 当密码用 |
| `repository not found` / `403` | 仓库还没建、名字拼错，或 token 没有 `repo` 权限 |
| `Updates were rejected` | 建仓库时勾了 README。先 `git pull --rebase origin main`，再 `git push -u origin main` |
| push 卡在 `Writing objects` 很久 | 156MB 正常，国内上传几分钟到十几分钟。断网重跑即可，已传的会跳过 |
| `GH001: Large files detected` | 说明有大文件混进来了，见下一节 |

---

## 六、想给仓库瘦身

现在 156MB 里，视频 `outputs/video`（79MB）和 `outputs/variants`（31MB）
占了七成。如果只想留源码 + 图片 + 文档，在 **push 之前** 执行：

```bat
git rm -r --cached outputs/video outputs/variants RESULT/backup
git commit -m "不追踪大体积视频与备份"
```

然后编辑 `.gitignore`，把这三行的 `#` 去掉：

```
# outputs/video/
# outputs/variants/
# RESULT/backup/
```

再 push，仓库大约只剩 **35MB**。

> 注意：一旦已经 push 成功再想删，就得重写 git 历史了，所以想瘦身请在 push 前做。

---

## 七、之后怎么更新

```bat
git add -A
git commit -m "改了什么"
git push
```

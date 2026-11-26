@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
title 上传到 GitHub

set "GIT=D:\ai\Git\cmd\git.exe"
if not exist "%GIT%" set "GIT=git"

echo ==================================================
echo   混沌与分形小组作业  --^>  GitHub
echo ==================================================
echo.

if not exist ".git" (
    echo [1/4] 初始化本地仓库...
    "%GIT%" init -b main
    "%GIT%" config core.quotepath false
    "%GIT%" add -A
    "%GIT%" commit -m "初始提交"
) else (
    echo [1/4] 本地仓库已存在，跳过初始化
)
echo.

set "UN="
set /p UN=请输入你的 GitHub 用户名: 
if not defined UN goto bad_user

set "RN=chaos-fractal"
set "RN_IN="
set /p RN_IN=仓库名（直接回车 = chaos-fractal）: 
if defined RN_IN set "RN=%RN_IN%"

set "URL=https://github.com/%UN%/%RN%.git"
echo.
echo [2/4] 接下来会打开浏览器创建仓库，请填写：
echo        Repository name = %RN%
echo        Public / Private 自选
echo        不要勾选 Add a README file、.gitignore、license（会冲突）
echo.
start "" "https://github.com/new?name=%RN%"
echo 创建好之后回到这个窗口，按任意键继续...
pause >nul
echo.

echo [3/4] 关联远程仓库 %URL%
"%GIT%" remote remove origin >nul 2>nul
"%GIT%" remote add origin "%URL%"
echo.

echo [4/4] 开始推送（约 156MB，第一次比较慢，别关窗口）...
"%GIT%" push -u origin main
if errorlevel 1 goto failed

echo.
echo ==================================================
echo   上传成功： https://github.com/%UN%/%RN%
echo ==================================================
start "" "https://github.com/%UN%/%RN%"
pause
exit /b 0

:bad_user
echo.
echo 用户名不能为空。
pause
exit /b 1

:failed
echo.
echo 推送失败，常见原因：
echo   1) 用户名或仓库名写错      --^> 确认 https://github.com/%UN%/%RN% 能打开
echo   2) 需要登录                --^> 弹出浏览器登录窗口时用 GitHub 账号登录即可
echo   3) 仓库里已有 README 等文件 --^> 先执行  git pull --rebase origin main  再重新推送
echo   4) 网络超时                --^> 重跑一次本脚本，已推送的部分会跳过
pause
exit /b 1

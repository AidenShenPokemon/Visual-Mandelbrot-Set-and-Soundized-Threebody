@echo off
chcp 65001 >nul
cd /d "%~dp0"
title Upload to GitHub

set "GIT=D:\ai\Git\cmd\git.exe"
if exist "%GIT%" goto havegit
set "GIT=git"
:havegit

echo ==================================================
echo    混沌与分形小组作业  --^>  GitHub
echo ==================================================
echo.

if exist ".git" goto havereop
echo [1/4] 初始化本地仓库...
"%GIT%" init -b main
"%GIT%" config core.quotepath false
"%GIT%" add -A
"%GIT%" commit -m "初始提交"
goto afterinit
:havereop
echo [1/4] 本地仓库已存在，跳过初始化
:afterinit
echo.

set "UN="
set /p UN=请输入你的 GitHub 用户名: 
if defined UN goto haveuser
echo.
echo 用户名不能为空。
pause
exit /b 1
:haveuser

set "RN=chaos-fractal"
set "RN_IN="
set /p RN_IN=仓库名（直接回车 = chaos-fractal）: 
if not defined RN_IN goto havename
set "RN=%RN_IN%"
:havename

set "URL=https://github.com/%UN%/%RN%.git"
echo.
echo [2/4] 浏览器会打开新建仓库页面；没弹出就手动复制这个网址：
echo       https://github.com/new
echo.
echo       仓库名填：%RN%
echo       不要勾选 Add a README file / .gitignore / license
echo.
start "" "https://github.com/new?name=%RN%"
pause
echo.

echo [3/4] 关联远程仓库 %URL%
"%GIT%" remote remove origin >nul 2>nul
"%GIT%" remote add origin "%URL%"
"%GIT%" remote -v
echo.

echo [4/4] 开始推送（约 156MB，第一次比较慢，别关窗口）...
"%GIT%" push -u origin main
if errorlevel 1 goto failed

echo.
echo ==================================================
echo   上传成功！ https://github.com/%UN%/%RN%
echo ==================================================
start "" "https://github.com/new?name=%RN%"
pause
exit /b 0

:failed
echo.
echo 推送失败，常见原因：
echo   1) 用户名或仓库名写错 -- 打开 https://github.com/%UN%/%RN% 看是否存在
echo   2) 需要登录 -- 弹出浏览器登录窗口时用 GitHub 账号登录
echo   3) 仓库里已有 README -- 先执行 git pull --rebase origin main 再重推
echo   4) 网络超时 -- 直接重跑本脚本，已传的部分会跳过
pause
exit /b 1

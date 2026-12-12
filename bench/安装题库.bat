@echo off
chcp 936 >nul
title 安装题库
cd /d "%~dp0"
where py >nul 2>nul
if not errorlevel 1 (
  py -3 "安装题库.py" %*
  goto :end
)
where python >nul 2>nul
if not errorlevel 1 (
  python "安装题库.py" %*
  goto :end
)
echo.
echo [没有找到 Python]
echo 这台电脑没有装 Python。题库本身不装也能看：直接双击本文件夹里的
echo   记忆库评测器.html
echo 想看别人跑出来多少：双击 别人跑出来多少.html
echo.
pause
:end
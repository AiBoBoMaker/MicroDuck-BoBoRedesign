@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "WSL_ROOT="
for /f "delims=" %%I in ('wsl -d Ubuntu-22.04 wslpath -a "%CD%"') do set "WSL_ROOT=%%I"
if not defined WSL_ROOT (
  echo 没有 Ubuntu-22.04 发行版。请先安装 WSL Ubuntu 22.04。
  exit /b 1
)
wsl -d Ubuntu-22.04 -e bash -lc "cd '%WSL_ROOT%' && bash scripts/build-uboot-zero3w-hat.sh %*"
exit /b %ERRORLEVEL%

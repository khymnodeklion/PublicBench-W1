@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PYTHONDONTWRITEBYTECODE=1
where py >nul 2>nul
if %errorlevel%==0 (
  py -3 -B -m w1pub
) else (
  python -B -m w1pub
)
echo.
echo 如果上面提示找不到 Python：请先到 https://www.python.org/downloads/ 安装 3.11 或更新的版本，安装时勾选 Add python.exe to PATH。
pause

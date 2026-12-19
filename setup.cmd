@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

set "NO_PAUSE="
if /i "%~1"=="--no-pause" set "NO_PAUSE=1"

echo ==================================================
echo   TranslateCraft 一键环境初始化 (Windows)
echo ==================================================
echo.

set "PY_CMD="
py -3 --version >nul 2>&1
if not errorlevel 1 set "PY_CMD=py -3"
if not defined PY_CMD (
    python --version >nul 2>&1
    if not errorlevel 1 set "PY_CMD=python"
)

if "%PY_CMD%"=="" (
    echo [错误] 未检测到 Python 3.10+，请先从 https://www.python.org/downloads/ 安装 Python（勾选 Add to PATH）。
    if not defined NO_PAUSE pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo [1/4] 正在创建独立虚拟环境 .venv ...
    %PY_CMD% -m venv .venv
    if errorlevel 1 (
        echo [错误] 创建虚拟环境失败，请检查 Python 安装。
        if not defined NO_PAUSE pause
        exit /b 1
    )
) else (
    echo [1/4] 已检测到现有 .venv 虚拟环境。
)

echo [2/4] 正在安装 TranslateCraft 与依赖 (生成无黑框入口 translatecraft-gui) ...
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul 2>&1
".venv\Scripts\python.exe" -m pip install -e .
if errorlevel 1 (
    echo [错误] 安装失败，请检查网络或代理后重试。
    if not defined NO_PAUSE pause
    exit /b 1
)

echo [3/4] 正在生成无黑框快捷方式 TranslateCraft.lnk ...
".venv\Scripts\python.exe" -c "from pathlib import Path; from translatecraft.win32_integration import create_project_shortcut; print('   快捷方式已生成:', create_project_shortcut(Path.cwd()))"
if errorlevel 1 (
    echo [错误] 生成 TranslateCraft.lnk 失败。
    if not defined NO_PAUSE pause
    exit /b 1
)

echo [4/4] 正在校验运行环境与 Codex CLI ...
".venv\Scripts\python.exe" -c "import PIL, tkinter, translatecraft; print('   Python + Pillow + Tkinter OK (TranslateCraft v' + translatecraft.__version__ + ')')"
".venv\Scripts\python.exe" -c "from translatecraft.config import AppConfig, resolve_codex_path; print('   Codex CLI OK:', resolve_codex_path(AppConfig.load(db_path=False).codex_path))" 2>nul
if errorlevel 1 (
    echo    [提示] 暂未自动检测到 codex.exe。
    echo    请先安装并登录 Codex CLI，或在 config.json 的 codex_path 字段中填写 codex.exe 的绝对路径。
)

echo.
echo 初始化完成！现在可以：
echo   1. 双击本目录下的 TranslateCraft.lnk 启动后台托盘（无黑框，含 Alt+Q 悬浮窗 + 网页扩展后端）
echo   2. 右键系统托盘图标勾选「开机自启」，即可开机自动静默启动
echo   3. 在 Edge/Chrome 扩展页开启开发者模式，加载本目录下的 extension 文件夹
echo.
if not defined NO_PAUSE pause
exit /b 0

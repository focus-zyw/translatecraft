@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo ==================================================
echo   TranslateCraft 一键环境初始化 (Windows)
echo ==================================================
echo.

set "PY_CMD="
where py >nul 2>&1
if %ERRORLEVEL%==0 (
    set "PY_CMD=py -3"
) else (
    where python >nul 2>&1
    if %ERRORLEVEL%==0 (
        set "PY_CMD=python"
    )
)

if "%PY_CMD%"=="" (
    echo [错误] 未检测到 Python 3.10+，请先从 https://www.python.org/downloads/ 安装 Python（勾选 Add to PATH）。
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo [1/3] 正在创建独立虚拟环境 .venv ...
    %PY_CMD% -m venv .venv
    if errorlevel 1 (
        echo [错误] 创建虚拟环境失败，请检查 Python 安装。
        pause
        exit /b 1
    )
) else (
    echo [1/3] 已检测到现有 .venv 虚拟环境。
)

echo [2/3] 正在安装依赖 (Pillow) ...
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul 2>&1
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 (
    echo [错误] 依赖安装失败，请检查网络后重试。
    pause
    exit /b 1
)

echo [3/3] 正在校验运行环境与 Antigravity CLI ...
".venv\Scripts\python.exe" -c "import PIL, tkinter, translatecraft; print('   Python + Pillow + Tkinter OK (TranslateCraft v' + translatecraft.__version__ + ')')"
".venv\Scripts\python.exe" -c "from translatecraft.config import resolve_agy_path; print('   Antigravity CLI OK:', resolve_agy_path())" 2>nul
if errorlevel 1 (
    echo    [提示] 暂未自动检测到 agy.exe。
    echo    请先安装并登录 Antigravity CLI，或在 config.json 的 agy_path 字段中填写 agy.exe 的绝对路径。
)

echo.
echo 初始化完成！现在可以：
echo   1. 双击 start_translatecraft.vbs 启动后台托盘（含 Alt+Q 悬浮窗 + 网页扩展后端）
echo   2. 在 Edge/Chrome 扩展页开启开发者模式，加载本目录下的 extension 文件夹
echo.
pause
exit /b 0

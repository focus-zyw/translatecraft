# TranslateCraft (v0.3.1)

基于本机 **Codex CLI (`codex.exe`)** 常驻 App Server 的极客中英互译三端工具：**沉浸式双语网页浏览器扩展（Edge / Chrome MV3）** + **Ghost HUD 桌面悬浮小窗** + **本地 Web 翻译工作台 & 守护进程直连 CLI (`tc.cmd`)**，完整支持 **Markdown / GFM 无损翻译与安全渲染**。

## 场景分工（三端共用同一本机引擎、术语锁与 SQLite 缓存）
- **浏览器网页阅读（Edge / Chrome 扩展 `extension/`）**：
  - 直接在原网页段落下方插入 **双语对照译文**（不破坏页面布局、链接与代码块），支持 **双语对照 / 仅看译文 / 还原原文** 零损瞬切；
  - **视口懒加载 + 双路隔离沙箱并发流式 (`POST /api/translate/batch`)**：按下 `Alt+A` 当帧同步提取首屏，已译段落 `0ms` 命中 SQLite / 页内缓存，未命中段落以极简 `@@N@@` 协议打包流式回填（支持段内实时吐字），且不污染个人历史记录；
  - 通用叶子内联块发现（兼容技术文档、GitHub、MediaWiki / 游戏维基、X / Reddit 与各类卡片门户），支持 `Alt+A` 整页开关、`Alt+S` 切换双语/仅译文、鼠标悬停按 `Alt+T` 单段即译、4 种自适应亮/暗网页样式及域名自动翻译白名单；
  - 网页内若需对某句话做「2 档三版润色」或「变量命名建议」，依然可直接选中按 `Alt+Q` 呼出桌面悬浮窗。
- **任意非浏览器桌面应用（IDE / 终端 / 微信 / PDF / Notion）**：
  - **三层免复制划词即译 (`Alt+Q`) + 语义比重智能中英识别**：优先通过 Windows UI Automation (`TextPattern.GetSelection`) 无损读取选中文本，回退路径经 `0xE8` 菜单掩码与扫描码 `Ctrl+C`（还原原剪贴板）；
  - **完整 Markdown / GFM 翻译与渲染**：代码围栏占位符零误差隔离、防 XSS 的 GFM 渲染器、`Alt+M` 渲染/源码切换、`.md` 拖入导入与导出；
  - **SQLite 跨重启持久化缓存与收藏检索**：内存 LRU + `%USERPROFILE%\.translatecraft\translatecraft.db` WAL 模式，支持关键词搜索、星标收藏与跳过缓存重译（悬浮窗 `Ctrl+R` / 工作台 `Ctrl+Shift+R` / CLI `--no-cache`）；
  - **在线运行设置与守护进程直连 CLI (`tc.cmd`)**：工作台「运行设置」面板支持热键校验与 1/2 档模型热切换，`tc.cmd` 自动复用运行中的本机守护进程。

---

## 环境要求
- **操作系统**：Windows 10 / 11（桌面悬浮窗与全局划词依赖 Win32 API）
- **Python**：Python 3.10+（Windows 官方安装包自带 `tkinter`），唯一第三方依赖为 `Pillow`
- **翻译引擎**：本机已安装并登录 **Codex CLI (`codex.exe`)**（可用 `codex login status` 查看登录状态。自动探测 `PATH` 和 Windows 桌面版，也可在 `config.json` 中设置 `codex_path`）

两档默认使用 GPT‑6.2 Sol，推理强度分别为 Low 和 Medium。可在工作台更改模型，或在 `config.json` 更改推理强度。
翻译复用本机 Codex CLI 的登录状态，需要联网。

---

## 1 分钟安装与启动

### 方式一：一键初始化脚本（推荐）
1. 下载或克隆本仓库到本地任意目录。
2. 双击运行 [setup.cmd](setup.cmd)（自动创建独立 `.venv` 虚拟环境、以 editable 方式安装 TranslateCraft 与 `Pillow`、生成无黑框入口 `translatecraft-gui.exe`，并在项目根目录生成 **`TranslateCraft.lnk`** 快捷方式，同时校验 `codex.exe`）。
3. 双击项目根目录生成的 **`TranslateCraft.lnk`**（无黑框驻留系统托盘，同时启动桌面悬浮窗、Web 工作台与浏览器扩展本地服务）。如需开机自动运行，右键右下角托盘图标勾选 **「开机自启」**（或在 Web 工作台「运行设置」中勾选）即可。

### 方式二：使用已有 Python 环境（`pyproject.toml` GUI 入口）
```powershell
pip install -e .
translatecraft-gui
```
（也可用 `python -m translatecraft` 或 `translatecraft` 命令行入口直接启动。）

### 安装 Edge / Chrome 双语网页扩展
1. 确保 TranslateCraft 桌面守护进程正在运行（右下角托盘图标在线）。
2. 在 Edge 打开 `edge://extensions/`（或 Chrome 打开 `chrome://extensions/`），开启 **「开发人员模式」**。
3. 点击 **「加载解压缩的扩展」**，选择本项目目录下的 **`extension`** 文件夹。
4. 打开任意英文技术文档、GitHub 或 Wiki 页面，按 **`Alt+A`**（若 Windows 微信等软件占用了 `Alt+A`，可点击浏览器工具栏扩展图标或网页右键菜单触发，或在 `edge://extensions/shortcuts` 自定义热键）即可开始沉浸式双语阅读。

---

## 常用快捷键
- **浏览器扩展**：`Alt+A` 开关整页双语翻译 · `Alt+S` 切换双语/仅译文 · 悬停段落按 `Alt+T` 单段即译
- **桌面全局**：`Alt+Q` 选中即译 · `Alt+Shift+Q` 输入互译
- **悬浮窗内**：`Enter` 复制 Markdown 并关闭 · `Tab` 切 1/2 档 · `Alt+M` 切换渲染/源码 · `Ctrl+R` 强制重译 · `Alt+←/→` 翻阅历史 · `1/2/3` 复制精修版 · `Alt+D` 换向 · `Ctrl+E` 编辑原文 · `Esc` 收起
- **工作台内**：`Ctrl+Enter` 开始互译 · `Ctrl+Shift+R` 强制重译 · `Alt+G` 切 1/2 档 · `Alt+M` 切换渲染/源码 · `Alt+D` 换向 · `Alt+1/2/3` 复制精修版

## 命令行直调 (`tc.cmd` / `python -m translatecraft`)
```powershell
.\tc.cmd "这个接口存在并发竞态条件"
.\tc.cmd --polish --no-cache "先把底座跑稳，再考虑扩展功能。"
python -m translatecraft --web
python -m translatecraft --file docs/ideas/translatecraft.md -o docs/ideas/translatecraft.en.md
python -m translatecraft --self-test
```

## 领域文档与架构决策
- 领域统一语言词典：[GLOSSARY.md](GLOSSARY.md)
- 架构决策记录（ADR）：
  - [0001-persistent-stream-json-workers.md](docs/adr/0001-persistent-stream-json-workers.md)（原 Antigravity 后端的历史设计）
  - [0002-hookless-three-tier-selection-capture.md](docs/adr/0002-hookless-three-tier-selection-capture.md)

## License
本项目采用 [MIT License](LICENSE) 开源。

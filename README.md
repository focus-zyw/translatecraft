# TranslateCraft (v0.2.0)

基于本机 **Antigravity CLI (`agy.exe`)** 常驻 `stream-json` 管道的极客中英互译双端工具：**Ghost HUD 桌面悬浮小窗** + **本地 Web 翻译工作台（独立窗口模式）** + **守护进程直连 CLI (`tc.cmd`)**，完整支持 **Markdown / GFM 无损翻译与安全渲染**。

## 核心特性
- **三层免复制划词即译 (`Alt+Q`) + 语义比重智能中英识别**：
  - 优先通过 Windows UI Automation (`TextPattern.GetSelection`) 无损读取选中文本；回退路径发送 `0xE8` 菜单掩码键并分步模拟扫描码 `Ctrl+C`（捕获后还原原剪贴板）；
  - 剥离代码块、URL、CLI 参数及 `camelCase`/`snake_case`/全大写缩写后按语义比重自动判定 `zh2en` / `en2zh`。
- **完整 Markdown / GFM 翻译与渲染**：
  - 自动识别标题（`#`–`######`）、列表与任务清单（`- [ ]`/`- [x]`）、引用与 GitHub Alerts（`[!NOTE]` 等）、GFM 表格（保留对齐）、粗斜体/删除线、行内代码、链接（仅译可见文本、严格锁定 URL）与围栏代码块；
  - 含正文的 Markdown 文档自动对围栏代码块执行 **占位符零误差隔离**，确保代码逐字节不变且显著提速，并自动剥离多余外层 ```` ```markdown ```` 围栏；
  - **Web 工作台** 内置零依赖防 XSS 的 GFM 渲染器，支持 `渲染 / 源码` 切换（`Alt+M`）、原文 Markdown 预览、`.md` 文件导入/拖拽与一键导出，代码块自带「复制代码」按钮；
  - **Ghost HUD 悬浮窗** 原生支持 Markdown 富文本排版与 `MD 渲染 / MD 源码` 切换（`Alt+M`），`Enter` 复制始终保留原始 Markdown 源码。
- **SQLite 跨重启持久化缓存与收藏检索 (`v0.2.0`)**：
  - 二级持久化存储（内存 LRU + `~/.translatecraft/translatecraft.db` WAL 模式）：应用重启后相同查询依然 `0ms` 命中缓存；
  - 支持关键词检索互译记录、星标收藏常用译文（清空历史时自动保护收藏项）及单条删除；
  - 支持跳过缓存强制重译（悬浮窗 `Ctrl+R` / 工作台 `Ctrl+Shift+R` / CLI `--no-cache`）与悬浮窗内 `Alt+←` / `Alt+→` 历史回溯。
- **Web 运行设置热切换 & 守护进程优先 CLI (`v0.2.0`)**：
  - 工作台内置「运行设置」面板，可直接修改并校验全局热键、在线热切换 1/2 档模型及自动复制开关；
  - 命令行 `tc.cmd` 自动复用本机运行中的守护进程热通道，免除 CLI 冷启动开销（守护进程未运行时自动回退本地直连）。
- **启动无感预热 + 安全沙箱**：后台预热 `gemini-4-hydrogen-low`，每 16 轮静默轮换热进程；强制 `--disable-slash-commands`、禁用工具与写权限、本地服务仅绑定 `127.0.0.1` 并校验同源请求。

## 领域文档与架构决策
- 领域统一语言词典：[GLOSSARY.md](GLOSSARY.md)
- 架构决策记录（ADR）：
  - [0001-persistent-stream-json-workers.md](docs/adr/0001-persistent-stream-json-workers.md)
  - [0002-hookless-three-tier-selection-capture.md](docs/adr/0002-hookless-three-tier-selection-capture.md)

## 快速启动
- **桌面托盘常驻（推荐，含悬浮窗 + 本地 Web 工作台）**：双击 [start_translatecraft.vbs](start_translatecraft.vbs)（无黑框驻留托盘）或 [start_translatecraft.cmd](start_translatecraft.cmd)。
- **直接打开 Web 翻译工作台（Edge 独立应用窗口）**：双击 [start_workbench.cmd](start_workbench.cmd) 或点击托盘菜单「打开 Web 翻译工作台」/ 悬浮窗右上角「工作台」。
- **常用快捷键**：
  - 桌面全局：`Alt+Q` 选中即译 · `Alt+Shift+Q` 输入互译
  - 悬浮窗内：`Enter` 复制 Markdown 并关闭 · `Tab` 切 1/2 档 · `Alt+M` 切换渲染/源码 · `Ctrl+R` 强制重译 · `Alt+←/→` 翻阅历史 · `1/2/3` 复制精修版 · `Alt+D` 换向 · `Ctrl+E` 编辑原文 · `Esc` 收起
  - 工作台内：`Ctrl+Enter` 开始互译 · `Ctrl+Shift+R` 强制重译 · `Alt+G` 切 1/2 档 · `Alt+M` 切换渲染/源码 · `Alt+D` 换向 · `Alt+1/2/3` 复制精修版

## 命令行直调 (`tc.cmd` / `python -m translatecraft`)
```powershell
.\tc.cmd "这个接口存在并发竞态条件"
.\tc.cmd --polish --no-cache "先把底座跑稳，再考虑扩展功能。"
python -m translatecraft --web
python -m translatecraft --file docs/ideas/translatecraft.md -o docs/ideas/translatecraft.en.md
python -m translatecraft --self-test
```

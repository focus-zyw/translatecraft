# TranslateCraft

基于本机 **Antigravity CLI (`agy.exe`)** 常驻 `stream-json` 管道的极客中英互译双端工具：**Ghost HUD 桌面悬浮小窗** + **本地 Web 翻译工作台（独立窗口模式）**，完整支持 **Markdown / GFM 无损翻译与安全渲染**。

## 核心特性
- **完整 Markdown / GFM 翻译与渲染**：
  - 自动识别标题（`#`–`######`）、列表与任务清单（`- [ ]`/`- [x]`）、引用与 GitHub Alerts（`[!NOTE]` 等）、GFM 表格（保留对齐）、粗斜体/删除线、行内代码、链接（仅译可见文本、严格锁定 URL）与围栏代码块；
  - 含正文的 Markdown 文档自动对围栏代码块执行 **占位符零误差隔离**，确保代码逐字节不变且显著提速，并自动剥离多余外层 ```` ```markdown ```` 围栏；
  - **Web 工作台** 内置零依赖防 XSS 的 GFM 渲染器，支持 `渲染 / 源码` 切换（`Alt+M`）、原文 Markdown 预览、`.md` 文件导入/拖拽与一键导出，代码块自带「复制代码」按钮；
  - **Ghost HUD 悬浮窗** 原生支持 Markdown 富文本排版与 `MD 渲染 / MD 源码` 切换（`Alt+M`），`Enter` 复制始终保留原始 Markdown 源码。
- **启动无感预热 + 常驻热通道**：后台预热 `gemini-4-hydrogen-low`，重复查询 LRU 缓存 `0ms` 命中，每 16 轮后台静默轮换热进程。
- **安全沙箱**：强制 `--disable-slash-commands`、禁用工具与写文件权限、`<source_text>` 边界隔离、本地服务仅监听 `127.0.0.1` 并校验同源请求。

## 快速启动
- **桌面托盘常驻（推荐，含悬浮窗 + 本地 Web 工作台）**：双击 [start_translatecraft.vbs](start_translatecraft.vbs)（无黑框驻留托盘）或 [start_translatecraft.cmd](start_translatecraft.cmd)。
- **直接打开 Web 翻译工作台（Edge 独立应用窗口）**：双击 [start_workbench.cmd](start_workbench.cmd) 或点击托盘菜单「打开 Web 翻译工作台」/ 悬浮窗右上角「工作台」。
- **常用快捷键**：
  - 桌面全局：`Alt+Q` 选中即译 · `Alt+Shift+Q` 输入互译
  - 悬浮窗内：`Enter` 复制 Markdown 并关闭 · `Tab` 切 1/2 档 · `Alt+M` 切换渲染/源码 · `1/2/3` 复制精修版 · `Alt+D` 换向 · `Ctrl+E` 编辑原文 · `Esc` 收起
  - 工作台内：`Ctrl+Enter` 开始互译 · `Alt+G` 切 1/2 档 · `Alt+M` 切换渲染/源码 · `Alt+D` 换向 · `Alt+1/2/3` 复制精修版

## 命令行直调
```powershell
python -m translatecraft --web
python -m translatecraft --once "这个接口存在并发竞态条件"
python -m translatecraft --polish "先把底座跑稳，再考虑扩展功能。"
python -m translatecraft --file docs/ideas/translatecraft.md -o docs/ideas/translatecraft.en.md
python -m translatecraft --self-test
```

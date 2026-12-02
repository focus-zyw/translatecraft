# TranslateCraft (v0.3.0)

基于本机 **Antigravity CLI (`agy.exe`)** 常驻 `stream-json` 管道的极客中英互译三端工具：**沉浸式双语网页浏览器扩展（Edge / Chrome MV3）** + **Ghost HUD 桌面悬浮小窗** + **本地 Web 翻译工作台 & 守护进程直连 CLI (`tc.cmd`)**，完整支持 **Markdown / GFM 无损翻译与安全渲染**。

## 场景分工（三端共用同一本机引擎、术语锁与 SQLite 缓存）
- **浏览器网页阅读（Edge / Chrome 扩展 `extension/`，`v0.3.0`）**：
  - 直接在原网页段落下方插入 **双语对照译文**（不破坏页面布局、链接与代码块），支持 **双语对照 / 仅看译文 / 还原原文** 零损瞬切；
  - **视口懒加载 + 批量流式合并 (`POST /api/translate/batch`)**：仅译当前视口及下方预加载区域，已译段落 `0ms` 命中 SQLite 缓存，未命中段落打包送往常驻 `agy.exe` 并边生成边逐段回填，且不污染个人历史记录；
  - 支持 `Alt+A` 整页开关、`Alt+S` 切换双语/仅译文、鼠标悬停段落按 `Alt+T` 单段即译、4 种自适应亮/暗网页的译文样式，以及按域名自动翻译白名单；
  - 网页内若需对某句话做「2 档三版润色」或「变量命名建议」，依然可直接选中按 `Alt+Q` 呼出桌面悬浮窗。
- **任意非浏览器桌面应用（IDE / 终端 / 微信 / PDF / Notion）**：
  - **三层免复制划词即译 (`Alt+Q`) + 语义比重智能中英识别**：优先通过 Windows UI Automation (`TextPattern.GetSelection`) 无损读取选中文本，回退路径经 `0xE8` 菜单掩码与扫描码 `Ctrl+C`（还原原剪贴板）；
  - **完整 Markdown / GFM 翻译与渲染**：代码围栏占位符零误差隔离、防 XSS 的 GFM 渲染器、`Alt+M` 渲染/源码切换、`.md` 拖入导入与导出；
  - **SQLite 跨重启持久化缓存与收藏检索**：内存 LRU + `~/.translatecraft/translatecraft.db` WAL 模式，支持关键词搜索、星标收藏与跳过缓存重译（悬浮窗 `Ctrl+R` / 工作台 `Ctrl+Shift+R` / CLI `--no-cache`）；
  - **在线运行设置与守护进程直连 CLI (`tc.cmd`)**：工作台「运行设置」面板支持热键校验与 1/2 档模型热切换，`tc.cmd` 自动复用运行中的本机守护进程。

## 安装浏览器双语翻译扩展（Edge / Chrome）
1. 确保 TranslateCraft 桌面守护进程正在运行（双击 [start_translatecraft.vbs](start_translatecraft.vbs)）。
2. 在 Edge 打开 `edge://extensions/`（或 Chrome 打开 `chrome://extensions/`），开启右上角/左下角 **「开发人员模式」**。
3. 点击 **「加载解压缩的扩展」**，选择目录 `c:\mineproject\translatecraft\extension`。
4. 打开任意英文技术博客、GitHub 或文档页，按 **`Alt+A`**（或点击扩展图标 →「开始双语翻译此页」）即可开始沉浸式双语阅读！

## 领域文档与架构决策
- 领域统一语言词典：[GLOSSARY.md](GLOSSARY.md)
- 架构决策记录（ADR）：
  - [0001-persistent-stream-json-workers.md](docs/adr/0001-persistent-stream-json-workers.md)
  - [0002-hookless-three-tier-selection-capture.md](docs/adr/0002-hookless-three-tier-selection-capture.md)

## 快速启动与快捷键
- **桌面托盘常驻（推荐，含悬浮窗 + Web 工作台 + 浏览器扩展后端服务）**：双击 [start_translatecraft.vbs](start_translatecraft.vbs) 或 [start_translatecraft.cmd](start_translatecraft.cmd)。
- **直接打开 Web 翻译工作台（Edge 独立窗口）**：双击 [start_workbench.cmd](start_workbench.cmd)。
- **常用快捷键**：
  - 浏览器扩展：`Alt+A` 开关整页双语翻译 · `Alt+S` 切换双语/仅译文 · 悬停段落按 `Alt+T` 单段即译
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

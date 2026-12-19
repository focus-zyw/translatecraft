# Codex 在线性能与工作台验收

在 Windows 项目根目录使用已登录 Codex 的环境运行。以下命令会消耗模型额度。测试使用临时 SQLite、空术语表和固定示例，个人历史不会参与命中。

```powershell
.\.venv\Scripts\python.exe -m tools.benchmark_online
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_codex_integration.py -v
.\.venv\Scripts\python.exe -m tools.benchmark_online --serve
```

最后一条命令打印本机临时地址，服务运行 15 分钟。用浏览器打开该地址即可验收。

## 实测结果

两轮均使用 `gpt-6.2-sol`，1 档 low，2 档 medium。首字以调用引擎到第一次非空流式回调为准，含等待、进程启动和预热，不含浏览器绘制。缓存列采用引擎实际返回耗时。单位为毫秒。

| 场景 | 初测 | 调整预热后 |
| --- | ---: | ---: |
| 1 档冷启动首字 | 5082 | 5478 |
| 1 档热会话首字，3 次中位数 | 1275 | 1653 |
| 内存缓存返回 | 0.13 | 0.23 |
| 清空内存后 SQLite 返回 | 0.38 | 0.62 |
| 两条不同请求并发首字，按返回先后 | 1628 / 4553 | 1326 / 4627 |
| 2 档冷启动首字 | 4385 | 3097 |
| 2 档冷启动完整结果 | 7115 | 5872 |

并发时仅一个会话已热备，第二个会话需要启动。每轮仅一次冷启动，网络和服务负载会影响耗时，不能据此推算稳定提速比例。

## 浏览器回归步骤

1. 输入 `The editor saves the document whenever the connection is restored.`，执行互译，再次提交验证缓存命中。强制重译后中止，确认可以重新提交。
2. 点击语法拆解，确认主句和时间状语从句可见。追问「请用一句话解释 whenever 在这里是什么意思？」。初测两项均报预热失败。取消阅读助手的额外预热轮次后，拆解完成用时 9.63 秒，回答用时 2.02 秒。
3. 切换三版精修，检查版本及措辞点拨。确认历史中两条翻译独立保存，阅读辅导没有新增历史。
4. 清空输入，确认旧译文、语法分析和对话消失，复制按钮禁用。翻译中清空，确认不会被迟到的结果覆盖。
5. 收藏两条记录，筛选收藏并刷新。打开「复习本页收藏」，确认原文先显示。第一条选「还要练」，第二条选「记住了」，确认重练只剩第一条。完成或按 Esc 退出后，焦点回到复习入口。

## P1 工作台与恢复验收

- 在 1440、1280、920、375、320 像素宽度下检查原文与译文。桌面双栏共享工具栏及底栏行高，手机宽度改为上下排列。上述宽度均未出现整页横向溢出。
- 第一条选「还要练」，刷新后点顶部「继续复习」，应回到第二条。第二条选「记住了」，再次刷新只出现「重练 1 条」。重练完成后刷新，续练入口消失，原收藏保留。
- 自动化用例 `test_review_persists_restart_and_tracks_favorites` 关闭并重开同一临时数据库，检查顺序和成绩、错误请求保护、取消收藏及删除记录后的清理行为。

## Edge 扩展实机验收

使用已安装并启用 TranslateCraft 的 Edge，扩展端口设置为 18765。若端口已被占用，测试工具会退出，不会停止已有服务。下列命令会使用已登录 Codex 的模型额度。

```powershell
.\.venv\Scripts\python.exe -m tools.benchmark_online --extension
```

打开终端输出的 Article 地址。工作台和独立文章都只监听本机，测试数据使用临时目录，最长运行 15 分钟。

| 操作 | 本次观察 |
| --- | --- |
| Alt+A | 标题和两段英文正文共 3 处出现双语对照，代码块保持原样 |
| Alt+S | 画面只显示中文译文和原代码。辅助功能树仍可读取原文 |
| 再按 Alt+S、Alt+A | 回到双语后还原为原文，没有残留译文 |
| 悬停第一段按 Alt+T | 只显示第一段译文 |
| 在工作台提交同样的两段文字 | 提交前个人历史为 0，提交后两段均命中缓存 |
| 公开 HTTPS 页面单段验证 | 在 example.com 的英文段落按 Alt+T，译文紧随目标段落，其他语言段落保持原样 |

本轮使用 Edge 现有扩展安装，未检查其与工作区源码是否逐字一致。未在 Chrome 单独复验。

## P1 语音验收

1. 在 Windows 用户会话，用固定中英文样例检查 WAV 格式、有效时长和非静音数据。使用临时目录与虚拟凭据验证 DPAPI 存取。以下测试不会向 Azure 发送请求。

```powershell
$env:TC_WINDOWS_SPEECH_TEST = '1'
.\.venv\Scripts\python.exe -m unittest discover -s tests -p test_speech.py -v
node tests/speech.test.js
```

2. 浏览器实测英文 0.75× 播放，暂停后调到 1.5× 继续，切至中文译文并停止。长文自动从第 1 段播放到第 2 段，清空输入后停止。浏览器播放状态正常，未做主观音质评分。
3. 两条收藏分别使用英译中和中译英。听力模式隐藏原文和译文，答案揭晓前禁止播放译文。第一条标记「还要练」，刷新后恢复第二条，完成后只重练第一条。验证 375 像素宽度下可操作，Esc 退出即停。
4. 在 eastus 实测 Azure Neural TTS。Jenny 英文和晓晓中文分别返回 14,544 与 18,288 字节 MP3，FFmpeg 解码后时长 2.424 秒和 3.048 秒，均有非静音波形。Windows 悬浮窗通过同一服务获取 24 kHz WAV，以 1.25× 朗读英文原文和中文译文，播放器均正常结束。网络等待有波动，未做主观音质评分。
5. 用独立 Chromium 配置加载工作区 MV3 扩展。回环测试页用固定翻译响应，Alt+T 翻译单段，1.25× 本机英文和中文均收到播放完成事件，第三次播放手动停止。可用 `node tests/extension-speech.test.js` 离线验证回调失效、分段与本机音色限制。

已配置凭据时可在 PowerShell 单独复验在线 WAV。此命令会发送两条固定样例，可能产生 Azure 费用。

```powershell
$env:TC_AZURE_SPEECH_TEST = '1'
try { .\.venv\Scripts\python.exe -m unittest discover -s tests -p test_speech.py -k online_neural_audio -v }
finally { Remove-Item Env:TC_AZURE_SPEECH_TEST }
```

### 首播、连续播放与语速同步

基准需要 Python Playwright、Chromium 和已配置的 Azure。每次命令启动独立的工作台、浏览器和临时数据库，使用临时语速文件。完整测试会发送固定中英文短句和英文长文，消耗 Azure 额度。可用 `--chromium` 指定已有浏览器路径。

```powershell
python -m tools.benchmark_speech --azure
python -m tools.benchmark_speech --azure --short-only
```

- 冷启动从选中 Azure 后立即点击「朗读原文」计至 Chromium 的首个 `playing` 事件。每次新建进程，不清除系统 DNS 缓存。三次英文样本为 5136、3010、1940 ms，中位数 3010 ms，三次短句各完成一次 TLS 握手。没有测量扬声器物理输出延迟。
- 完整回归中，复用连接的中文首播为 2210 ms。英文播放完成后重播耗时 34 ms，未再次请求语音接口。中途停止下载的片段不会作为完整音频缓存。
- 相同英文长文以 1.5× 播放，调整前 3 段的间隔为 12879、27 ms。缩短分段并启用流式缓冲后，5 段全部收到一次起播和结束事件，间隔为 26、24、23、27 ms。间隔按前段 `ended` 到后段 `playing` 计算。以上为单机样本，网络波动会影响结果。
- 用临时配置、固定译文、独立 Chromium 扩展和固定显示的 Windows 悬浮窗验证。桌面设 1.25×，工作台连续改至 0.75×，扩展读出 0.75× 后改为 0.9×，工作台和悬浮窗跟随。桌面再改为 1×，扩展连续点击三次，最终保存 0.5×。
- 本机听力模式两张卡片共收到两次合成响应，第二张在第一张播放时预取，切卡后直接播放，译文保持隐藏。

### 弱网和跟读训练回归

运行 `python -m tools.check_practice` 可用独立 Chromium、临时语速文件和临时收藏库验证双语训练。需要 Windows 中英文语音包与 Playwright，可传入 `--chromium`。此脚本模拟 Azure 延迟 8 秒，实际播放本机语音，不使用云端额度。在线测试仍使用上面的 `tools.benchmark_speech`，检测到本机回退会直接报错，避免将本机速度计入 Azure。

- 引入延迟 800 ms 的备用 TLS 握手后，三个新进程的英文冷启动分别为 2922、1781、2455 ms，中位数 2455 ms。备用连接只用于建连，不并行发送合成请求。样本很小，网络条件会影响结果。
- 在线完整测试中，中文为 2500 ms，缓存重播为 29 ms，长文 5 段的间隔为 23、26、25、28 ms。另一轮真实 Azure 双语训练播放 4 次，仅发起 2 次合成。
- 浏览器实测遮盖答案、反向双语训练、375 像素宽度、留白暂停与跳过、关闭即停、手动和自动回退。模拟慢网时，Windows 悬浮窗在 6.02 秒触发本机回退，6.81 秒进入播放，迟到的云端结果未重复播放。

### 悬浮窗和扩展训练回归

在 Windows 用户会话中运行，需提供中文和英文系统音色。扩展用独立的 Chromium 配置、随机回环端口和固定翻译响应，不需要 Codex。浏览器命令可附加 `--chromium` 指定可执行文件。

```powershell
python -m tools.check_practice
python -m tools.check_practice_clients
```

工作台、桌面和扩展均验证了两轮双语、倒序播放、暂停跟读留白、继续、跳过和退出。悬浮窗还验证了只听原文、缓存复用与隐藏即停。扩展还验证了只听译文、停止后无续播及网页移除段落。

### Edge 和三端接力回归

在 Microsoft Edge 159.0.4402.55 下用独立配置加载当前工作区扩展。测试用临时端口、临时语速和训练库，固定翻译响应，使用系统中英文语音。扩展使用键盘事件修改下拉设置。网页脚本生成的合成事件不会被当成用户修改同步到其他端。

```powershell
$edge = "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe"
python -m tools.check_practice_clients --client extension --chromium $edge
python -m tools.check_practice_sync --chromium $edge
```

工作台设置不留白，扩展选择译文优先，悬浮窗设置 3 轮。工作台、Edge 段落和重新打开的悬浮窗各完成一项，依次检查 1/6、2/6、3/6。重新打开工作台后从第二轮原文继续，完成 6/6 后隐藏继续入口。

可选的 `python -m tools.check_practice_clients --client hud --azure` 会发送固定中英文样例，可能消耗 Azure 额度。发生本机回退会使该检查失败。两次 WAV 验证各有一次等待超过 6 秒。改用本机已有的 FFmpeg 解码 MP3 后，两轮双语成功复用两段云端音频，首轮英文约 2.44 秒进入播放，切换到预取的中文约 10 毫秒。时间取自悬浮窗事件队列，未测量设备实际出声时间。

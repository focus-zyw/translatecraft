# Windows 离线桌面验收

在一次性 Windows 虚拟机的交互式桌面执行。使用全新本地测试账户，禁用麦克风和剪贴板共享，断开外网并保留本机回环。不要挂载日常工作目录或复制个人配置、数据库、密钥、浏览器资料。使用只读介质带入已核验的 Git bundle。

## 准备

预装 Git、Python 3.10+（含 py 启动器）、.NET 10 SDK、WebView2 Runtime。准备离线 Pillow 轮子目录和已填充的 NuGet 缓存，含 Microsoft.Web.WebView2 1.0.2903.40、NAudio.WinMM 2.2.1 及其依赖。缓存缺失时停止，单独准备依赖后用新快照重试。

`tools/wpf_smoke.py` 启动临时配置、临时 SQLite、随机回环端口和模拟模型，并重定向语速文件。它没有隔离所有配置。桌面启动会通过 `App.LoadReadings` 读取用户目录中的个人发音，语音设置也使用该目录，WebView2 使用本地应用数据目录。因此仅复制仓库或设置临时工作目录不足以隔离测试。

## 在新 PowerShell 窗口运行

替换介质路径。将输出的提交号与对应备份的独立验收记录核对。仅在全新账户执行，脚本不删除已有数据。

```powershell
$ErrorActionPreference = 'Stop'
$bundle = 'D:\translatecraft-review-scheduling.bundle'
$wheels = 'D:\wheels'
$root = Join-Path $env:TEMP ('tc-smoke-' + [guid]::NewGuid())
if ((Test-Path "$HOME\.translatecraft") -or (Test-Path "$env:LOCALAPPDATA\TranslateCraft")) {
    throw 'Use a fresh disposable Windows account'
}
function Assert-Exit { if ($LASTEXITCODE -ne 0) { throw "Exit $LASTEXITCODE" } }
git clone --branch dev/history-restart-guard $bundle $root
Assert-Exit
Set-Location $root
git fsck --full
Assert-Exit
git rev-parse HEAD
Assert-Exit
Get-ChildItem Env:TC_TEST_* | ForEach-Object { Remove-Item "Env:$($_.Name)" }
$env:DOTNET_CLI_TELEMETRY_OPTOUT = '1'
py -3 -m venv .venv
Assert-Exit
$python = '.\.venv\Scripts\python.exe'
& $python -m pip install --no-index --find-links $wheels -r requirements.txt
Assert-Exit
dotnet build desktop -c Release
Assert-Exit
function Invoke-OfflineSmoke([string]$label) {
    & $python -m tools.wpf_smoke
    Assert-Exit
    foreach ($name in 'studio','night','hud','polish') {
        if ((Get-Item "build\wpf-smoke\$name.png").Length -eq 0) { throw "Empty $name" }
    }
    Rename-Item build\wpf-smoke "wpf-smoke-$label"
}
Invoke-OfflineSmoke 'base'
$env:TC_TEST_STUDY = '1'
$env:TC_TEST_READER = '1'
Invoke-OfflineSmoke 'study-reader'
```

## 通过标准

- 两次退出码均为零。脚本自行构建 Debug，只有 Debug 的 `--smoke` 路径执行断言。Release 仅验证编译。
- 基础场景核对同文选区移动、正文修改和光标移动的取消语义，ECDICT 查询、上下文、模拟流式翻译、三版编辑切换与生成稿、材料恢复、一次评分和四级词表。查看两组截图中的工作台、夜间模式、悬浮窗和精修卡片。
- 第二次另查学习页、资料库、WebView2 Markdown 和 Harper 返回结果、原生对话框打开关闭。查看第二组的 today、library、library-night 截图。失败时记录提交号、退出码、控制台以及存在时的 `build/wpf-smoke/smoke-error.log`，不要沿用失败目录的旧截图。
- 不设置 LAB、MIC、HUMAN 或评分相关开关，不运行 `tools.wpf_live`。本检查不验证真人录音、真实语音或模型、全局热键、凭据恢复、安装包和已安装浏览器扩展。验收后丢弃虚拟机快照。

## 收藏复习重启验收

从包含此改动的 bundle 克隆 `dev/history-restart-guard`。上面的 `TC_TEST_STUDY=1` 检查会通过桌面生产客户端提交「再练 → 重练 → 记得」，并核对本机统计增加两次。客户端重启保护可在 Linux 或 Windows 上先跑同一套生产 C# 类：

```powershell
dotnet build tests/DesktopFavoriteChecks -c Release
& $python -m tools.check_desktop_favorite_review --assembly tests/DesktopFavoriteChecks/bin/Release/net10.0/DesktopFavoriteChecks.dll
```

手动验证原生对话框时，仅在一次性 Debug 源码副本中临时将 `Shell.Smoke()` 方法体替换成 `Show(); await Review();`，重新编译。另开一个 PowerShell 窗口，在仓库内启动以下回环夹具：

```powershell
$root = (Get-Location).Path
$python = '.\.venv\Scripts\python.exe'
@'
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlparse
from unittest.mock import patch
from tools.check_desktop_favorite_review import backend, web_server

with TemporaryDirectory() as tmp, patch.object(web_server, "warm_azure"), patch.object(web_server, "azure_available", return_value=False):
    root = Path(tmp)
    with backend(root, "old", source="Original favorite") as (url, _, rev):
        print(url, flush=True)
        input("Press Enter to replace the service: ")
    with backend(root, "new", source="Replacement favorite", port=urlparse(url).port) as (current, engine, revision):
        assert current == url and revision == rev
        input("Press Enter after closing the desktop: ")
        print(engine.store.learning_counts()[0])
'@ | Set-Content (Join-Path $root 'favorite-fixture.py') -Encoding utf8
& $python (Join-Path $root 'favorite-fixture.py')
```

用打印的地址启动 Debug `TranslateCraft.exe --smoke <地址>`，打开「收藏复习」并确认原条目。夹具窗口按 Enter 启动替换服务，再在旧对话框点「记得」。应提示关闭并重新打开，且不会前进到完成页。关闭收藏对话框再打开，确认看到新条目。只对新条目评分一次，退出桌面，再按 Enter 检查夹具统计只有一条「记得」。用独立账户执行，结束后丢弃调试修改。在 Linux 上编译和接口测试不能验证原生窗口行为。

## 今日复习评分重启验收

在上述离线虚拟机执行。先运行生产客户端回环检查，使用两个临时数据库，覆盖同端口重启、旧服务、重定向、并发评分和丢失回执。

```powershell
dotnet build tests/DesktopFavoriteChecks -c Release
& $python -m tools.check_desktop_daily --assembly tests/DesktopFavoriteChecks/bin/Release/net10.0/DesktopFavoriteChecks.dll
```

原生界面另用上面的收藏复习夹具和一次性 Debug 副本。在第一段 `with backend` 中也绑定 `engine`，两段启动后分别调用 `engine.store.material_request(dict(action="save", kind="word", base=0, source_text="original", content="测试"))`，第二段将 `original` 换为 `replacement`。

1. 启动 `TranslateCraft.exe --smoke <地址>`，在「今日复习」显示 original 的答案。按夹具窗口的 Enter 切换服务，再点击「记得」。旧卡应保留并禁止再次评分，提示重新打开。
2. 关闭调试窗口，使用相同地址再次启动。确认 replacement 未评分。仅对新卡评分一次，退出后按 Enter，夹具应只统计一次正确回答。
3. 如需手动模拟回执丢失，在夹具中按 `tools/check_desktop_daily.py` 的 lost 情形丢弃首次已提交的评分响应，让首次核对返回 503。应保留卡片和答案，点击「只读核对评分」后前进，后台只收到一次评分。关闭窗口时不补发提交。

核对只使用本次服务连接中最近 64 个带请求编号的评分回执。过期或重启后请重新打开队列查看实际进度，缺少回执不能证明写入失败。旧客户端仍可调用原接口，不具备实例保护。Linux 回环与交叉编译不验证原生控件行为。

## 桌面材料编辑器重启验收

在隔离的 Windows 测试账户运行以下回环检查。测试直接编译桌面端的材料客户端，不需要打开 WPF 窗口。

```powershell
dotnet build tests/DesktopFavoriteChecks -c Release
& $python -m tools.check_desktop_material --assembly tests/DesktopFavoriteChecks/bin/Release/net10.0/DesktopFavoriteChecks.dll
```

手动界面验收使用上面的两阶段回环夹具。在两段 `with backend` 中绑定 `engine`，并分别调用 `tools.check_desktop_material.seed(engine.store, "original")` 与 `seed(engine.store, "replacement")`，生成两个同 ID、同版本的生词。

1. 在一次性 Debug 副本中，将 `Shell.Smoke()` 方法体临时改为 `Show(); await Browse("materials");`，编译后以 `TranslateCraft.exe --smoke <夹具地址>` 运行。
2. 打开 original 的「材料与版本」，输入临时内容和笔记。夹具切换到 replacement 后，点击保存。编辑器应保留草稿，提示重新打开，并提供复制草稿和只读核对。分开重复恢复和删除测试，可在确认框打开时切换服务。
3. 复制草稿并重新打开材料库。replacement 的内容、版本数应保持原样。确认看到 replacement 的新窗口后，执行一次明确选择的修改。关掉窗口并丢弃测试副本。

若需检查丢包，按回环工具的 lost 情形使服务提交后丢弃响应。只读核对应能查看当前版本，保留本窗口的草稿，并且不再发送保存请求。遇到重启时无法确认旧操作是否提交，请重新打开并核对实际内容。此步骤仍待原生 WPF 界面执行。

## 桌面词书中心重启验收

在隔离的 Windows 测试账户运行生产客户端的回环检查。测试使用两份临时数据库和合成词条。

```powershell
dotnet build tests/DesktopFavoriteChecks -c Release
& $python -m tools.check_desktop_wordbook --assembly tests/DesktopFavoriteChecks/bin/Release/net10.0/DesktopFavoriteChecks.dll
```

原生界面可用上面的两阶段回环夹具，暂将一次性 Debug 副本的 `Shell.Smoke()` 改为 `Show(); await Books(this);`。搜索 focus，切换同端口后台后从旧词书操作。应提示刷新且旧页不可继续写入。点击「刷新」，核对状态后再修改。改变筛选条件时旧条目应消失，查询完成后可继续操作。用回环工具的 lost 情形验证提交成功后响应丢失，界面应提示核对，刷新只读取结果。原生界面步骤仍待 Windows 执行。

## 翻译历史重启验收

使用同一一次性虚拟机及上面的收藏复习夹具。先运行生产客户端的回环检查：

```powershell
dotnet build tests/DesktopFavoriteChecks -c Release
& $python -m tools.check_desktop_history --assembly tests/DesktopFavoriteChecks/bin/Release/net10.0/DesktopFavoriteChecks.dll
```

手动检查时，把一次性 Debug 副本的 `Shell.Smoke()` 方法体替换成 `Show(); await Browse("history");`。夹具中两个数据库各只有一条合成记录，且都设为未收藏。在第一段 `with backend` 中绑定 `engine`，并在每段启动后调用 `engine.set_history_starred(1, False)`。第二段等待退出后打印 `engine.history()`。每种操作使用一次全新的夹具。

1. 打开原记录的列表。在删除或清空未收藏的确认框保持打开时，按夹具窗口的 Enter 替换服务，然后确认。星标操作则先替换服务，再点击旧列表的星标。
2. 应提示服务已重启，并显示替换后的记录。确认该记录仍未收藏且未被删除。对刷新后的列表执行一次同样操作，应成功。
3. 如需检查读取顺序，可在夹具的取消收藏提交前暂停请求，勾选「仅看收藏」，再放行写入。写入完成后列表应保持最新筛选，且已取消收藏的记录消失。还在读取、确认弹窗期间列表已换页，或未成功加载时，均不得使用旧列表清空。

关闭窗口并丢弃调试副本。Linux 回环测试验证 HTTP 更新、重启冲突及读取顺序，原生确认框和控件状态以这次 Windows 操作为准。

## 纠音接口离线检查（独立运行）

使用已安装 Playwright 和 Chromium 的测试环境运行 `python -m tools.check_web_assessment --chromium <浏览器可执行文件路径>`。脚本用临时数据库、合成 PCM 和模拟 HTTPS 服务检查同源接口。未同意时应拒绝发送，缺少有效准确度时应返回错误，显式重试应使用原片段，换录后应使用新片段。另用 `python -m unittest discover -s tests -p test_assessment.py` 检查并发拒绝、超时释放和评分格式。

录音与确认界面位于 WPF。此处 Chromium 只模拟接口客户端，无法验证原生确认框、停止后迟到响应是否被界面丢弃或换录后按钮状态。停止等待无法撤回已经发出的请求。检查无需麦克风、Azure 密钥或联网评分。

## 训练档案持久化（独立运行）

使用 .NET 10 SDK，在仓库根目录运行 `dotnet run --project tests/TrainingLogChecks --artifacts-path <临时构建目录>`。测试直接编译桌面端的 TrainingLog.cs、LabCoach.cs 和 LabDaily.cs 等文件，使用模拟宿主字段和实际内嵌题库检查换日、重启、口音隔离及诊断时间范围，在自动清理的临时目录使用模拟评分，覆盖并发保存、清空后再写、残留临时文件、写入失败、异常记录和最近 500 条上限。无需 WPF、录音或网络服务。

保存和清空共用同目录的 .lock 文件。文件可在退出后保留，锁由系统在句柄关闭时释放。旧版程序不参与加锁，请先关闭旧版再使用新版。遇到只读提示时，先关闭各窗口，备份 training.json，再检查格式、磁盘空间和权限。可解析的数组会显示其中的有效记录，截断文件不会自动重建。请用已知完整的备份恢复并重启。只在本次运行显示的新评分不会自动补写。不要用“清空全部档案”修复损坏。

## 句中辨音推荐交接（待 Windows 验证）

上面的 TrainingLogChecks 在 Linux 上能验证推荐、默认句框选择和答题状态。它没有调用 WPF 的 OpenListeningRecommendation。当前题库的 62 个句中词对各有一个英美通用句框，单句框通过无法证明多句框时仍会选中推荐项。

1. 使用上述断网虚拟机和一次性源码副本。仅在该副本的 Debug 调试中，在 Shell.Smoke 内用专用检查替代整个 TC_TEST_LAB 条件块，保留 Show() 和 ShowLab(true)，不要调用 TestLab。先将 StartQuestionInMode 末尾的 Replay() 临时替换成断点和 return，禁止朗读、录音或提交答案。
2. 用 tests/TrainingLogChecks/ListeningChecks.cs 的 CheckContext 中四条模拟记录和阈值生成两条推荐。先切到相反口音，再依次调用 lab.OpenListeningRecommendation(rec)。在断点检查 Lang、currentPairId、quizState.Mode 和 quizState.FrameId。美音应为 en-US、pair-fill-feel、Context、frame-fill-feel-1，英音应为 en-GB、pair-ship-sheep、Context、frame-ship-sheep-1。检查句子分别为 “You can ___ the difference right away.” 和 “I saw a ___ near the river.”。
3. 仅在副本的 contrast-bank.json 中为 pair-fill-feel 追加第二个句框，复制原项并改为唯一 ID frame-fill-feel-2、句子 “They can ___ it.” 和仅 en-US。将美音最近一条模拟记录的 FrameId 改为该 ID，重新构建并重复上一步。先确认推荐指向第二句，再检查启动时是否仍为第二句，英音不受影响。若退回第一句，记录推荐和实际 ID。当前入口未显式传递 RecommendedFrameId，此项尚未实测。
4. 丢弃整个副本和虚拟机快照，不提交调试替换或模拟句框。

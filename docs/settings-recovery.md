# 设置保存与桌面回归检查点

截至 `7b7f3e9`，`AppConfig.update_settings` 先替换配置文件，再调用
`Fallback.save`。普通写入异常会触发回滚，但进程在两步之间退出会跳过回滚。
已在 Linux 复现新模型配置与旧备用配置（本例为空）同时生效。尚未修复。

## 在仓库根目录复现

用 Python 运行以下脚本。只有子进程会强制退出。临时目录隔离配置和凭据路径，
不需要真实密钥、DPAPI 或网络。当前预期输出为 `77 new True`。

```python
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
from translatecraft.config import AppConfig, Fallback

child = """
import os, sys
from pathlib import Path
from translatecraft.config import AppConfig, Fallback
path = Path(sys.argv[1])
Fallback.path = staticmethod(lambda _: path.with_suffix(".fake"))
Fallback.save = lambda *_: os._exit(77)
AppConfig(config_path=path).update_settings(
    gear1_model="new", fallback=Fallback(model="fake"))
"""
with TemporaryDirectory() as tmp:
    path = Path(tmp) / "config.json"
    with patch.object(Fallback, "path", return_value=path.with_suffix(".fake")):
        AppConfig(config_path=path).update_settings(gear1_model="old")
        result = subprocess.run([sys.executable, "-c", child, str(path)], timeout=10)
        cfg = AppConfig.load(path, db_path=False)
        print(result.returncode, cfg.gear1_model, cfg.fallback == Fallback())
```

## 待验证方案

先用独立进程测试每个写入边界和两个并发写入者。候选方案是沿用现有 DPAPI
加密方式，在用户目录按随机版本号保存新密文，再原子替换含版本号的配置文件。
读取旧格式时继续支持原路径。版本号只作标识，严格校验，不能接受任意路径。
配置可能由多个 Windows 用户共享，评审前需确认用户隔离及旧版客户端兼容性。

验收要求是重启后只能读到完整旧组合或完整新组合。保留旧密文直到确认没有
读者引用它，缺失或无法解密时禁用备用调用并提示用户。不得写明文日志、恢复
副本或密钥到配置文件，也不得自动重放请求。此方案尚未实施。

## Windows 桌面验证（待执行）
一个完整的离线流程见[一次性 Windows 桌面验收](windows-offline-smoke.md)，包括用户目录隔离、清理可选录音开关和逐次截图核对。

使用隔离测试账户、项目 Python 虚拟环境、.NET 10 SDK 和 WebView2 Runtime。
先从托盘退出旧实例，在仓库根目录打开新的 PowerShell 会话，逐条执行，失败即停。

```powershell
dotnet build desktop -c Release
dotnet build desktop -c Debug
$env:TC_TEST_STUDY = "1"
$env:TC_TEST_READER = "1"
.\.venv\Scripts\python.exe -m tools.wpf_smoke
```

`desktop/Smoke.cs` 仅编入 Debug。核对移动同文选区或修改正文会取消旧分析，
仅移动光标不会取消全文分析，切换译文版本后各自的编辑仍保留。
检查 `build/wpf-smoke/` 截图及 WebView2 阅读窗口。使用模拟模型，
不要运行会调用真实模型的 `tools.wpf_live`。这些检查不覆盖真实系统热键、
麦克风或 DPAPI 故障恢复。

## 自动化复现

在仓库根目录执行 `python -m unittest discover -s tests -p test_settings_recovery.py -v`。
发布前退出保留旧组合，发布后退出保留新组合。另两项标记为
`expectedFailure`，分别复现两次写入之间退出时读到新配置与旧备用设置，
以及第一个进程暂停、第二个进程保存完成、第一个进程继续时读到第二份配置与
第一份备用设置。子进程异常退出或模拟凭据无法回读会直接报错。修复后移除对应
标记；若引入跨进程锁，应改用有限等待的竞争测试，避免持锁等待另一写入者完成。

## 兼容性阻塞项（基于 ab461973）

`Fallback.path` 按用户目录和配置路径定位固定文件，旧客户端只读取该文件。
若新客户端仅切换版本号而保留旧文件，用户清除密钥或更换服务后，旧客户端
仍可能加载旧凭据。同步改写旧文件又会重新引入双文件中断窗口。另一个风险是
共享配置中的单个版本号会指向其他 Windows 用户目录中不存在的文件。
现有单用户模拟测试无法证明这些场景安全，暂不迁移凭据。

下一步用两个临时用户目录和一个共享配置文件模拟新旧读取器，覆盖首次保存、
更换地址、清除密钥、降级和中断恢复。确认清除后旧密钥不会重新生效，
用户之间互不影响，且引用缺失时不会发出请求。若无法同时保证旧客户端兼容和
清除语义，先明确支持的升级与回退边界。不得把密钥或可解密的测试外数据写入日志。

## 双用户模拟结果

`SharedConfigTests` 使用同一份配置、两个临时主目录、模拟保护函数与独立的旧路径读取器。
测试确认更换地址会清除原密钥，用户 A 清除密钥后用户 B 的密钥仍在。
另有一项预期失败：A 的两个实例先读取同一密钥，一个清除后，另一个只改备用模型，
旧密钥就被写回。仅改用版本文件无法防止旧实例回写。下一步验证保存时检查凭据
版本并拒绝过期修改，同时明确未升级写入者的兼容边界。测试未验证 Windows DPAPI。

# Apex-Evo Link

在 Apex Legends 启动时，以 **Evo 原生 `--background` 参数**打开 Evo：程序只进入系统托盘，不弹出主窗口。

这是一个可选的 Windows 小工具，只使用系统自带的安全日志、审核策略、任务计划程序和 PowerShell，不需要常驻监控进程，也不需要 Python 依赖。

## 文件

- `Install.ps1`：交互式安装或更新联动任务。
- `Uninstall.ps1`：删除联动任务，并按首次安装前的状态恢复进程审核策略。
- `Test-InstallScript.ps1`：不需要管理员权限的路径识别和 XML/XPath 转义测试，不会创建任务或启动程序。

## 系统要求

- Windows 10 / 11（64 位）。
- Windows PowerShell 5.1 或更高版本。
- 安装和卸载需要管理员权限，用于启用“进程创建”成功审核和注册事件触发任务。
- Evo 版本需支持 `--background` 参数。

## 安装

右键 `Install.ps1`，选择“使用 PowerShell 运行”，批准 UAC 后按提示操作：

1. 输入 Apex 游戏文件夹。脚本优先选择其中的 `r5apex_dx12.exe`，不存在时回退到 `r5apex.exe`。
2. 输入 Evo 所在文件夹。脚本检查其中的 `Evo.exe`。
3. 核对识别出的完整路径，确认创建或更新任务。
4. 可选择立即测试 Evo 托盘启动；测试不会启动 Apex。

可以直接粘贴资源管理器复制的路径，首尾成对的英文单双引号会被去除。中文、空格、`&`、单引号等合法 Windows 文件夹字符均可使用。路径无效或找不到目标程序时会提示重新输入。

如果脚本目录已有 `install-state.json`，提示会显示上次路径，按回车即可沿用。移动 Apex 或 Evo 后，重新运行安装脚本并输入新路径即可。

也可以从 PowerShell 运行：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File ".\tools\apex-evo-link\Install.ps1"
```

### 无交互安装

同时提供两个参数时会跳过路径询问、确认和测试询问：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File ".\tools\apex-evo-link\Install.ps1" `
  -ApexFolder "D:\Games\Apex Legends" `
  -EvoFolder "D:\Tools\Evo"
```

## 任务行为

- 任务名：`Apex-Evo Link`。
- 触发器：Windows Security 日志的事件 `4688`，`NewProcessName` 等于所选 Apex 主程序的完整路径。
- 动作：以当前交互登录用户的普通权限运行 `Evo.exe --background`。
- 工作目录：用户选择的 Evo 文件夹。
- 任务设置为“如果任务已在运行，不启动新实例”；Evo 已在运行时，重复启动还由 Evo 自身的单实例机制处理。

从其他位置启动另一份 Apex 不会触发此任务。直接双击 `Evo.exe` 而不带参数，仍可正常打开主窗口。

## 安全与反作弊边界

联动逻辑仅使用 Windows 的进程创建事件启动一个独立程序：

- 不读取或写入 Apex 进程内存。
- 不注入 DLL、不 hook 渲染、不修改游戏文件。
- 不模拟键盘鼠标、不注册全局键盘钩子。
- 不绕过反作弊，也不需要常驻监控脚本。

Evo 自身的屏幕截图和 OCR 行为不因本工具改变；是否接受相关软件，最终仍以 EA 的规则和判断为准。

### 审核策略影响

安装会开启全系统的“进程创建”成功审核，因此 Security 日志会记录进程启动事件。本工具不会开启“在进程创建事件中包含命令行”。

首次安装前，脚本会备份审核策略并记录原状态；以后修改 Apex/Evo 路径时不会覆盖这份原始记录。卸载时：

- 如果首次安装前成功审核为关闭，恢复为关闭。
- 如果此前已经开启，保持开启。
- 如果原状态未知，不擅自修改。

## 卸载

右键 `Uninstall.ps1`，选择“使用 PowerShell 运行”并批准 UAC，或运行：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File ".\tools\apex-evo-link\Uninstall.ps1"
```

卸载只删除联动任务并按上述规则恢复审核策略，不删除 Apex、Evo 或战绩数据。

## 手动管理

```powershell
# 测试 Evo 托盘启动，不需要启动 Apex
Start-ScheduledTask -TaskName 'Apex-Evo Link'

# 临时禁用 / 重新启用
Disable-ScheduledTask -TaskName 'Apex-Evo Link'
Enable-ScheduledTask -TaskName 'Apex-Evo Link'
```

也可以运行 `taskschd.msc`，在任务计划程序中管理 `Apex-Evo Link`。

## 测试

以下测试不需要管理员权限，不会创建或修改任务，也不会启动 Apex/Evo：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File ".\tools\apex-evo-link\Test-InstallScript.ps1"
```

覆盖：PowerShell 语法、带引号输入、中文/空格/`&`/单引号路径、DX12 优先、DX11 回退、缺失文件校验，以及事件筛选 XML/XPath 转义。

## 本地生成文件

运行安装/卸载后，脚本会在自身目录生成日志、安装状态、事件筛选条件和审核策略备份。这些文件可能包含本机路径，不应提交到公共仓库；本目录的 `.gitignore` 已排除它们。

本工具随 Evo 仓库采用 AGPL-3.0 许可证。

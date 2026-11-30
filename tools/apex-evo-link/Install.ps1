<#
.SYNOPSIS
    交互式创建或更新 Apex-Evo Link：Apex 启动时以托盘模式打开 Evo。
.DESCRIPTION
    用户选择 Apex 和 Evo 文件夹；脚本通过 Windows Security 事件 4688 和
    任务计划程序联动 Evo.exe --background，不注入或读写游戏进程。
    同时提供 ApexFolder、EvoFolder 参数时跳过交互，便于自动化安装。
#>
[CmdletBinding()]
param(
    [string]$ApexFolder,
    [string]$EvoFolder,
    [switch]$Elevated
)

$ErrorActionPreference = 'Stop'
$TaskName = 'Apex-Evo Link'
$ProcessCreationGuid = '{0CCE922B-69AE-11D9-BED3-505054503030}'
$StateFile = Join-Path $PSScriptRoot 'install-state.json'
$LogFile = Join-Path $PSScriptRoot 'install.log'
$NonInteractive = (-not [string]::IsNullOrWhiteSpace($ApexFolder)) -and
    (-not [string]::IsNullOrWhiteSpace($EvoFolder))

function Write-Log {
    param([string]$Message)
    $line = '[{0}] {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $Message
    Write-Host $line
    Add-Content -LiteralPath $LogFile -Value $line -Encoding UTF8
}

function Wait-InteractiveWindow {
    if ($Elevated -and -not $NonInteractive) {
        [void](Read-Host '按 Enter 键关闭此窗口')
    }
}

function ConvertTo-FolderInput {
    param([string]$Value)

    if ($null -eq $Value) {
        return ''
    }
    $result = $Value.Trim()
    if ($result.Length -ge 2) {
        $isDoubleQuoted = $result.StartsWith('"') -and $result.EndsWith('"')
        $isSingleQuoted = $result.StartsWith("'") -and $result.EndsWith("'")
        if ($isDoubleQuoted -or $isSingleQuoted) {
            $result = $result.Substring(1, $result.Length - 2).Trim()
        }
    }
    return $result
}

function Resolve-Folder {
    param([string]$Path)

    $candidate = ConvertTo-FolderInput $Path
    if ([string]::IsNullOrWhiteSpace($candidate)) {
        throw '文件夹路径不能为空。'
    }
    $item = Get-Item -LiteralPath $candidate -Force -ErrorAction Stop
    if (-not $item.PSIsContainer) {
        throw "输入的不是文件夹：$candidate"
    }
    return $item
}

function Resolve-ApexFolder {
    param([string]$Path)

    $folder = Resolve-Folder $Path
    foreach ($name in @('r5apex_dx12.exe', 'r5apex.exe')) {
        $candidate = Join-Path $folder.FullName $name
        if (Test-Path -LiteralPath $candidate -PathType Leaf) {
            $exe = Get-Item -LiteralPath $candidate -Force
            return [pscustomobject]@{
                Folder = $folder.FullName
                Exe = $exe.FullName
            }
        }
    }
    throw "此文件夹中没有 r5apex_dx12.exe 或 r5apex.exe：$($folder.FullName)"
}

function Resolve-EvoFolder {
    param([string]$Path)

    $folder = Resolve-Folder $Path
    $candidate = Join-Path $folder.FullName 'Evo.exe'
    if (-not (Test-Path -LiteralPath $candidate -PathType Leaf)) {
        throw "此文件夹中没有 Evo.exe：$($folder.FullName)"
    }
    $exe = Get-Item -LiteralPath $candidate -Force
    return [pscustomobject]@{
        Folder = $folder.FullName
        Exe = $exe.FullName
    }
}

function New-ApexEventSubscription {
    param([string]$ApexExe)

    # Windows 路径不能包含双引号，因此用双引号作为 XPath 字符串定界符，
    # 可以同时支持文件夹名中的单引号；XML 特殊字符另行转义。
    $apexForXml = [System.Security.SecurityElement]::Escape($ApexExe)
    return @"
<QueryList>
  <Query Id="0" Path="Security">
    <Select Path="Security">*[System[Provider[@Name='Microsoft-Windows-Security-Auditing'] and (EventID=4688)] and EventData[Data[@Name='NewProcessName']="$apexForXml"]]</Select>
  </Query>
</QueryList>
"@
}

function Read-FolderWithDefault {
    param(
        [string]$Prompt,
        [string]$Default
    )

    if ([string]::IsNullOrWhiteSpace($Default)) {
        return Read-Host $Prompt
    }
    $value = Read-Host "$Prompt [$Default]"
    if ([string]::IsNullOrWhiteSpace($value)) {
        return $Default
    }
    return $value
}

function Get-ProcessAuditSuccessState {
    $auditBefore = & auditpol.exe /get "/subcategory:$ProcessCreationGuid" /r 2>&1
    if ($LASTEXITCODE -ne 0) {
        throw "无法读取进程创建审核策略：$($auditBefore | Out-String)"
    }
    $auditBefore | Set-Content -LiteralPath (
        Join-Path $PSScriptRoot 'process-audit-before-install.txt'
    ) -Encoding Unicode

    $auditLine = $auditBefore | Where-Object {
        $_ -match [regex]::Escape($ProcessCreationGuid)
    } | Select-Object -Last 1
    if (-not $auditLine) {
        return $null
    }

    $fields = $auditLine -split ','
    $numericSetting = 0
    if ([int]::TryParse($fields[-1].Trim(), [ref]$numericSetting)) {
        return ($numericSetting -band 1) -ne 0
    }
    if ($fields.Count -ge 5) {
        # 部分 Windows 版本只返回本地化文本，不返回数值。
        $inclusionSetting = $fields[4].Trim()
        if ($inclusionSetting -match '(?i)Success|成功') {
            return $true
        }
        if ($inclusionSetting -match '(?i)No Auditing|无审核|^Failure$|^失败$') {
            return $false
        }
    }
    return $null
}

$principal = New-Object Security.Principal.WindowsPrincipal(
    [Security.Principal.WindowsIdentity]::GetCurrent()
)
$isAdmin = $principal.IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator
)

if (-not $isAdmin) {
    try {
        Write-Host '需要管理员权限来启用进程创建审核并注册任务，正在请求 UAC 确认……'
        $arguments = @(
            '-NoProfile'
            '-ExecutionPolicy'
            'Bypass'
            '-File'
            ('"{0}"' -f $PSCommandPath)
            '-Elevated'
        )
        if ($PSBoundParameters.ContainsKey('ApexFolder')) {
            $arguments += @('-ApexFolder', ('"{0}"' -f $ApexFolder))
        }
        if ($PSBoundParameters.ContainsKey('EvoFolder')) {
            $arguments += @('-EvoFolder', ('"{0}"' -f $EvoFolder))
        }
        $process = Start-Process -FilePath 'powershell.exe' -Verb RunAs `
            -ArgumentList ($arguments -join ' ') -Wait -PassThru
        if ($process.ExitCode -ne 0) {
            Write-Host "安装未完成。详细日志：$LogFile"
            if (Test-Path -LiteralPath $LogFile) {
                Get-Content -LiteralPath $LogFile -Tail 12
            }
        }
        exit $process.ExitCode
    }
    catch {
        Write-Error "管理员授权未完成：$($_.Exception.Message)"
        exit 1
    }
}

$auditChanged = $false
$taskRegistered = $false
$taskExisted = $false
$successBefore = $null

try {
    Write-Log '开始配置 Apex-Evo Link。'

    $existingState = $null
    if (Test-Path -LiteralPath $StateFile) {
        try {
            $existingState = Get-Content -LiteralPath $StateFile -Raw -Encoding UTF8 |
                ConvertFrom-Json
        }
        catch {
            throw "状态文件无法读取，为防止覆盖原审核策略备份，安装已停止：$StateFile"
        }
    }

    $defaultApexFolder = $ApexFolder
    $defaultEvoFolder = $EvoFolder
    if ($existingState) {
        if ([string]::IsNullOrWhiteSpace($defaultApexFolder) -and $existingState.ApexExe) {
            $defaultApexFolder = Split-Path -Parent $existingState.ApexExe
        }
        if ([string]::IsNullOrWhiteSpace($defaultEvoFolder) -and $existingState.EvoExe) {
            $defaultEvoFolder = Split-Path -Parent $existingState.EvoExe
        }
    }

    if ($NonInteractive) {
        $apex = Resolve-ApexFolder $ApexFolder
        $evo = Resolve-EvoFolder $EvoFolder
    }
    else {
        Write-Host ''
        Write-Host '请输入程序所在的文件夹，可直接粘贴资源管理器中的路径。'
        Write-Host '路径两端的引号会自动去除；留空并按回车可沿用方括号中的路径。'
        while ($true) {
            $candidate = Read-FolderWithDefault 'Apex 游戏文件夹' $defaultApexFolder
            try {
                $apex = Resolve-ApexFolder $candidate
                break
            }
            catch {
                Write-Host "输入无效：$($_.Exception.Message)" -ForegroundColor Yellow
            }
        }
        while ($true) {
            $candidate = Read-FolderWithDefault 'Evo 程序文件夹' $defaultEvoFolder
            try {
                $evo = Resolve-EvoFolder $candidate
                break
            }
            catch {
                Write-Host "输入无效：$($_.Exception.Message)" -ForegroundColor Yellow
            }
        }
    }

    $ApexExe = $apex.Exe
    $EvoExe = $evo.Exe
    $EvoFolder = $evo.Folder

    Write-Host ''
    Write-Host "任务名称：$TaskName"
    Write-Host "Apex 主程序：$ApexExe"
    Write-Host "Evo 启动命令：$EvoExe --background"
    Write-Host '触发方式：Windows 安全日志 4688（进程创建），按 Apex 完整路径匹配。'
    Write-Host '注意：此功能会开启全系统的“进程创建”成功审核。'
    if (-not $NonInteractive) {
        $confirmation = Read-Host '确认创建或更新任务？[Y/n]'
        if ($confirmation -match '^(?i:n|no)$|^否$') {
            Write-Host '已取消，未更改任务或审核策略。'
            Wait-InteractiveWindow
            exit 0
        }
    }

    # 使用交互桌面用户，即使用户在 UAC 中输入了其他管理员账号也一样。
    $consoleUser = (Get-CimInstance Win32_ComputerSystem).UserName
    if ([string]::IsNullOrWhiteSpace($consoleUser)) {
        $consoleUser = [Security.Principal.WindowsIdentity]::GetCurrent().Name
    }
    $userSid = (New-Object Security.Principal.NTAccount($consoleUser)).Translate(
        [Security.Principal.SecurityIdentifier]
    ).Value
    Write-Log "任务将以交互用户身份运行：$consoleUser"

    $subscription = New-ApexEventSubscription $ApexExe

    $eventQuery = New-Object System.Diagnostics.Eventing.Reader.EventLogQuery(
        'Security',
        [System.Diagnostics.Eventing.Reader.PathType]::LogName,
        $subscription
    )
    $eventQuery.ReverseDirection = $true
    $eventReader = New-Object System.Diagnostics.Eventing.Reader.EventLogReader($eventQuery)
    try {
        $null = $eventReader.ReadEvent()
    }
    finally {
        $eventReader.Dispose()
    }
    Write-Log '安全日志事件筛选条件验证通过。'
    $subscription | Set-Content -LiteralPath (
        Join-Path $PSScriptRoot 'event-filter.xml'
    ) -Encoding UTF8

    $installedAt = (Get-Date).ToString('o')
    if ($existingState) {
        $successBefore = $existingState.ProcessCreationSuccessPreviouslyEnabled
        if ($existingState.InstalledAt) {
            $installedAt = $existingState.InstalledAt
        }
        Write-Log '保留首次安装时记录的审核策略状态。'
    }
    else {
        $auditBackup = Join-Path $PSScriptRoot 'audit-policy-before-install.csv'
        $backupOutput = & auditpol.exe /backup "/file:$auditBackup" 2>&1
        if ($LASTEXITCODE -ne 0) {
            throw "审核策略备份失败：$($backupOutput | Out-String)"
        }
        $successBefore = Get-ProcessAuditSuccessState
        Write-Log "首次安装审核策略已备份；原成功审核状态：$successBefore"
    }

    $auditOutput = & auditpol.exe /set "/subcategory:$ProcessCreationGuid" /success:enable 2>&1
    if ($LASTEXITCODE -ne 0) {
        throw "无法启用进程创建审核：$($auditOutput | Out-String)"
    }
    $auditChanged = $true
    Write-Log '已启用进程创建（事件 4688）成功审核。'

    $existingTask = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($existingTask) {
        $taskExisted = $true
        Export-ScheduledTask -TaskName $TaskName | Set-Content -LiteralPath (
            Join-Path $PSScriptRoot 'task-before-update.xml'
        ) -Encoding Unicode
    }

    $escapedSubscription = [System.Security.SecurityElement]::Escape($subscription)
    $escapedEvoExe = [System.Security.SecurityElement]::Escape($EvoExe)
    $escapedEvoFolder = [System.Security.SecurityElement]::Escape($EvoFolder)
    $taskXml = @"
<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>Starts Evo in tray mode when the selected Apex Legends executable is created. Uses Windows Security event 4688 and does not access or modify the game process.</Description>
    <URI>\$TaskName</URI>
  </RegistrationInfo>
  <Triggers>
    <EventTrigger>
      <Enabled>true</Enabled>
      <Subscription>$escapedSubscription</Subscription>
    </EventTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>$userSid</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>false</AllowHardTerminate>
    <StartWhenAvailable>false</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <IdleSettings>
      <StopOnIdleEnd>false</StopOnIdleEnd>
      <RestartOnIdle>false</RestartOnIdle>
    </IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>7</Priority>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>$escapedEvoExe</Command>
      <Arguments>--background</Arguments>
      <WorkingDirectory>$escapedEvoFolder</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"@

    $null = Register-ScheduledTask -TaskName $TaskName -Xml $taskXml -Force
    $taskRegistered = $true
    Write-Log "任务已注册：$TaskName"

    [pscustomobject]@{
        TaskName = $TaskName
        ApexFolder = $apex.Folder
        ApexExe = $ApexExe
        EvoFolder = $EvoFolder
        EvoExe = $EvoExe
        EvoArguments = '--background'
        InstalledAt = $installedAt
        UpdatedAt = (Get-Date).ToString('o')
        ProcessCreationSuccessPreviouslyEnabled = $successBefore
    } | ConvertTo-Json | Set-Content -LiteralPath $StateFile -Encoding UTF8

    $registeredTask = Get-ScheduledTask -TaskName $TaskName -ErrorAction Stop
    $registeredAction = $registeredTask.Actions[0]
    if ($registeredAction.Execute -ne $EvoExe -or
        $registeredAction.Arguments -ne '--background' -or
        $registeredAction.WorkingDirectory -ne $EvoFolder) {
        throw '任务已注册，但动作配置核对失败。'
    }
    Write-Log "配置核对通过，任务状态：$($registeredTask.State)。"
    Write-Host ''
    Write-Host '安装完成。下次 Apex 启动时，Evo 将以托盘模式联动启动。' -ForegroundColor Green

    if (-not $NonInteractive) {
        $test = Read-Host '是否立即测试 Evo 托盘启动？（不会启动 Apex）[y/N]'
        if ($test -match '^(?i:y|yes)$|^是$') {
            Start-ScheduledTask -TaskName $TaskName -ErrorAction Stop
            Write-Host '测试任务已运行，请查看系统托盘中的 Evo 图标。'
            Write-Log '已按用户选择运行一次 Evo 托盘启动测试。'
        }
    }
    Write-Log 'Apex-Evo Link 配置完成。'
    Wait-InteractiveWindow
    exit 0
}
catch {
    Write-Log "错误：$($_.Exception.Message)"
    Write-Host "安装失败：$($_.Exception.Message)" -ForegroundColor Red
    if (-not $existingState -and -not $taskExisted -and -not $taskRegistered -and
        $auditChanged -and $successBefore -eq $false) {
        & auditpol.exe /set "/subcategory:$ProcessCreationGuid" /success:disable | Out-Null
        Write-Log '首次安装失败，已回滚进程审核策略更改。'
    }
    Write-Host "详细日志：$LogFile"
    Wait-InteractiveWindow
    exit 1
}

<#
.SYNOPSIS
    删除 Apex-Evo Link 任务，并恢复首次安装前的进程创建成功审核状态。
.DESCRIPTION
    不删除 Apex、Evo 或战绩数据。安装前已开启成功审核时保持开启；
    原状态未知时不擅自修改审核策略。
#>
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$TaskName = 'Apex-Evo Link'
$ProcessCreationGuid = '{0CCE922B-69AE-11D9-BED3-505054503030}'
$StateFile = Join-Path $PSScriptRoot 'install-state.json'
$LogFile = Join-Path $PSScriptRoot 'uninstall.log'

function Write-Log {
    param([string]$Message)
    $line = '[{0}] {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $Message
    Write-Host $line
    Add-Content -LiteralPath $LogFile -Value $line -Encoding UTF8
}

$principal = New-Object Security.Principal.WindowsPrincipal(
    [Security.Principal.WindowsIdentity]::GetCurrent()
)
$isAdmin = $principal.IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator
)

if (-not $isAdmin) {
    try {
        Write-Host 'Requesting administrator approval (UAC)...'
        $arguments = @(
            '-NoProfile'
            '-ExecutionPolicy'
            'Bypass'
            '-File'
            ('"{0}"' -f $PSCommandPath)
        )
        $process = Start-Process -FilePath 'powershell.exe' `
            -Verb RunAs -ArgumentList $arguments -Wait -PassThru
        if (Test-Path -LiteralPath $LogFile) {
            Get-Content -LiteralPath $LogFile
        }
        exit $process.ExitCode
    }
    catch {
        Write-Error "Administrator approval was not completed: $($_.Exception.Message)"
        exit 1
    }
}

try {
    Write-Log 'Starting Apex-Evo Link removal.'

    $task = Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
    if ($task) {
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Log "Removed scheduled task: $TaskName"
    }
    else {
        Write-Log 'The scheduled task was already absent.'
    }

    if (Test-Path -LiteralPath $StateFile) {
        $state = Get-Content -LiteralPath $StateFile -Raw | ConvertFrom-Json
        if ($state.ProcessCreationSuccessPreviouslyEnabled -eq $false) {
            $auditOutput = & auditpol.exe /set "/subcategory:$ProcessCreationGuid" /success:disable 2>&1
            if ($LASTEXITCODE -ne 0) {
                throw "Task was removed, but audit policy restoration failed: $($auditOutput | Out-String)"
            }
            Write-Log 'Restored Process Creation success auditing to its pre-installation state (disabled).'
        }
        else {
            Write-Log 'Process auditing was not changed because it was already enabled before installation or its original state is unknown.'
        }
    }
    else {
        Write-Log 'No installation state file was found; existing audit policy was left unchanged.'
    }

    Write-Log 'Removal completed. Evo itself and its data were not removed.'
    exit 0
}
catch {
    Write-Log "ERROR: $($_.Exception.Message)"
    exit 1
}

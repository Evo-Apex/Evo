<#
.SYNOPSIS
    隔离测试 Install.ps1 的语法、路径识别和 XML/XPath 转义。
.DESCRIPTION
    不需要管理员权限，不执行提权、审核策略修改、任务注册或程序启动。
    测试文件放在工具目录的 .test 下，结束后自动清理。
#>
[CmdletBinding()]
param()

$ErrorActionPreference = 'Stop'
$installerPath = Join-Path $PSScriptRoot 'Install.ps1'
$testRoot = Join-Path $PSScriptRoot (
    '.test\{0}' -f [guid]::NewGuid().ToString('N')
)

function Assert-True {
    param(
        [bool]$Condition,
        [string]$Message
    )
    if (-not $Condition) {
        throw $Message
    }
}

# Parse the installer and load only the pure path/query functions. This does not
# execute elevation, auditing changes, task registration, or program launches.
$tokens = $null
$parseErrors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile(
    $installerPath,
    [ref]$tokens,
    [ref]$parseErrors
)
Assert-True ($parseErrors.Count -eq 0) ($parseErrors | Out-String)

$wantedFunctions = @(
    'ConvertTo-FolderInput'
    'Resolve-Folder'
    'Resolve-ApexFolder'
    'Resolve-EvoFolder'
    'New-ApexEventSubscription'
)
$functionAsts = $ast.FindAll({
    param($node)
    $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and
        $wantedFunctions -contains $node.Name
}, $true)
Assert-True ($functionAsts.Count -eq $wantedFunctions.Count) (
    'Not all expected installer functions were found.'
)
foreach ($functionAst in $functionAsts) {
    Invoke-Expression $functionAst.Extent.Text
}

try {
    $fixtureRoot = Join-Path $testRoot "路径 & O'Brien"
    $apexDir = Join-Path $fixtureRoot 'Apex Game'
    $evoDir = Join-Path $fixtureRoot 'Evo App'
    New-Item -ItemType Directory -Path $apexDir, $evoDir -Force | Out-Null
    New-Item -ItemType File -Path (Join-Path $apexDir 'r5apex.exe') -Force | Out-Null
    New-Item -ItemType File -Path (Join-Path $apexDir 'r5apex_dx12.exe') -Force | Out-Null
    New-Item -ItemType File -Path (Join-Path $evoDir 'Evo.exe') -Force | Out-Null

    $quotedApex = '"{0}"' -f $apexDir
    $apex = Resolve-ApexFolder $quotedApex
    Assert-True ($apex.Exe -eq (Join-Path $apexDir 'r5apex_dx12.exe')) (
        'DX12 preference or double-quote handling failed.'
    )

    $quotedEvo = "'{0}'" -f $evoDir
    $evo = Resolve-EvoFolder $quotedEvo
    Assert-True ($evo.Exe -eq (Join-Path $evoDir 'Evo.exe')) (
        'Evo resolution or single-quote handling failed.'
    )

    Remove-Item -LiteralPath (Join-Path $apexDir 'r5apex_dx12.exe') -Force
    $apexFallback = Resolve-ApexFolder $apexDir
    Assert-True ($apexFallback.Exe -eq (Join-Path $apexDir 'r5apex.exe')) (
        'DX11 fallback failed.'
    )

    $missingFileRejected = $false
    try {
        $null = Resolve-EvoFolder $apexDir
    }
    catch {
        $missingFileRejected = $true
    }
    Assert-True $missingFileRejected 'Missing Evo.exe was not rejected.'

    $subscription = New-ApexEventSubscription $apexFallback.Exe
    [xml]$queryXml = $subscription
    $select = $queryXml.QueryList.Query.Select.InnerText
    Assert-True ($select.Contains($apexFallback.Exe)) (
        "Escaped XPath does not contain the original path: $select"
    )

    $escapedForTask = [System.Security.SecurityElement]::Escape($subscription)
    [xml]$taskWrapper = "<Subscription>$escapedForTask</Subscription>"
    Assert-True ($taskWrapper.Subscription -eq $subscription) (
        'Task XML subscription round-trip failed.'
    )

    Write-Host 'PASS: installer syntax and all isolated path/query tests.'
}
finally {
    if (Test-Path -LiteralPath $testRoot) {
        Remove-Item -LiteralPath $testRoot -Recurse -Force
    }
}

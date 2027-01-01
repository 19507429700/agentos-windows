# Repair only an existing personal installation. Do not run install.ps1, a
# collection, a model, a backup, powercfg, or any unrelated scheduled task.
[CmdletBinding()]
param([ValidateSet('Update','Setup','Check')][string]$Mode='Update')
$ErrorActionPreference='Stop'
$repo=(Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).ProviderPath
$state=Join-Path $env:USERPROFILE '.agentos'
$python=Join-Path $state 'venv\Scripts\python.exe'
$pythonw=Join-Path $state 'venv\Scripts\pythonw.exe'
$raw=Join-Path $repo 'spaces\me\raw'
$job=Join-Path $repo 'ops\run_job.py'
$collector=Join-Path $repo 'ops\collect_ai_chats.py'
$taskName='AgentOS-collect-ai'
$readOnly=$Mode -eq 'Check'

function Assert-AgentOSRealPath([string]$PathToCheck) {
    $candidate=$PathToCheck
    while ($candidate) {
        if (Test-Path -LiteralPath $candidate) {
            $item=Get-Item -Force -LiteralPath $candidate
            if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) {
                throw '运行环境或归档路径含链接，未改动，需本人核对。'
            }
        }
        $candidate=Split-Path -Parent $candidate
    }
}
function Get-AgentOSAITask {
    # Enumeration must succeed. An access error is not evidence of a missing job.
    $tasks=@(Get-ScheduledTask -TaskPath '\' -ErrorAction Stop)
    $entries=@($tasks | Where-Object { $_.TaskName -eq $taskName })
    if (!$readOnly -and @($tasks | Where-Object { $_.TaskName -eq 'AgentOS-Bridge' -and $_.State -eq 'Running' }).Count -and !$script:bridgeNotice) {
        $script:bridgeNotice=$true
        Write-Host 'BRIDGE RUNNING  保留运行中的本机机器人。若需加载新的机器人程序，等当前任务完成后注销并重新登录。采集不依赖这一步。'
    }
    if ($entries.Count -gt 1) {throw '发现多个同名任务，请核对。'}
    if ($entries.Count -eq 1) {return $entries[0]}
}
function Test-AgentOSAITask($task) {
    $actions=@($task.Actions)
    $arguments=[string]$actions[0].Arguments
    if ($actions.Count -ne 1 -or $actions[0].Execute -ne $pythonw -or
        $actions[0].WorkingDirectory -ne $repo -or
        $arguments -notmatch [regex]::Escape($collector) -or
        $arguments -notmatch [regex]::Escape($job) -or
        !@($task.Triggers | Where-Object { $_.Enabled -ne $false -and $_.Repetition.Interval -eq 'PT10M' }).Count) {
        throw '已有 AI 采集任务的运行路径或时间与本安装不符。已保留原任务，请先核实使用的安装目录。'
    }
}

foreach ($itemPath in $python,$pythonw,$job,$collector,(Join-Path $repo 'ops\member_env.py')) {
    Assert-AgentOSRealPath $itemPath
    if (!(Test-Path -LiteralPath $itemPath -PathType Leaf)) {throw '缺少既有 AgentOS Python 环境或采集程序，请核对原安装。'}
}
$cfg=Join-Path $state 'ai_chats.json'
$paused=$false
if (Test-Path -LiteralPath $cfg) {
    Assert-AgentOSRealPath $cfg
    $prefs=Get-Content -Raw -Encoding UTF8 -LiteralPath $cfg | ConvertFrom-Json
    if ($prefs.PSObject.Properties.Name -contains 'enabled') {
        if ($prefs.enabled -isnot [bool]) {throw 'AI 采集开关格式不正确。'}
        $paused=!$prefs.enabled
    }
}
$task=Get-AgentOSAITask
if ($task -and ($task.State -eq 'Disabled' -or $task.Settings.Enabled -eq $false)) {$paused=$true}
if ($task -and !$paused) {Test-AgentOSAITask $task}
$aiDir=Join-Path $raw 'ai'
Assert-AgentOSRealPath $aiDir
if (!(Test-Path -LiteralPath $raw -PathType Container) -and ($readOnly -or $paused -or
    (Test-Path -LiteralPath (Join-Path $env:LOCALAPPDATA 'AgentOS-TeamSync\binding.dat')) -or
    (Test-Path -LiteralPath (Join-Path $state 'cloud-upload-20261203\private\cloud-sync-profile.json')))) {
    throw '原归档目录缺失，不会新建空目录替换已绑定的资料。'
}
& $python -I -B -X utf8 (Join-Path $repo 'ops\member_env.py') $Mode
if($LASTEXITCODE -ne 0) {throw '本机依赖或采集模块检查未通过。保留配置，处理网络或环境后再运行 Team-Update。'}
if($paused) {Write-Host 'AI PAUSED  保留已暂停的 AI 采集，不自动启用。';return}
if (!$readOnly) {
    [void][IO.Directory]::CreateDirectory($aiDir)
    [void][IO.Directory]::CreateDirectory((Join-Path $state 'logs'))
}
if (!$task) {
    if ($readOnly) {throw '未安装 AI 采集任务，请运行 Team-Update。'}
    $arg='-X utf8 "'+$job+'" collect-ai 8 -- python "'+$collector+'"'
    $action=New-ScheduledTaskAction -Execute $pythonw -Argument $arg -WorkingDirectory $repo
    $trigger=New-ScheduledTaskTrigger -Daily -At '00:00'
    $trigger.Repetition=(New-ScheduledTaskTrigger -Once -At '00:00' -RepetitionInterval (New-TimeSpan -Minutes 10) -RepetitionDuration (New-TimeSpan -Days 1)).Repetition
    $principal=New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited
    $settings=New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 13)
    Register-ScheduledTask -TaskPath '\' -TaskName $taskName -Action $action -Trigger $trigger -Principal $principal -Settings $settings -ErrorAction Stop | Out-Null
    $task=Get-AgentOSAITask
    if (!$task -or $task.State -eq 'Disabled' -or $task.Settings.Enabled -eq $false) {throw '未能确认新采集任务。'}
    Test-AgentOSAITask $task
    Write-Host '已补齐本机 AI 采集任务。'
}
Write-Host 'AI READY  本机 AI 采集程序与 10 分钟任务已核实。实际新增资料以采集日志为准。'

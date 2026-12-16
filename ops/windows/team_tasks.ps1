param([Parameter(Mandatory)][ValidateSet('Install','RetireSharing','StopBridge','RestoreBridge','Status','Pause','Snapshot')][string]$Action)
$ErrorActionPreference='Stop'
$repoPath=(Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
$state=Join-Path $env:LOCALAPPDATA 'AgentOS-TeamSync'
$marker=Join-Path $state 'bridge-cutover.json'
$taskName='AgentOS-MemberSync'
$me=[Security.Principal.WindowsIdentity]::GetCurrent()
$python=Join-Path $env:USERPROFILE '.agentos\venv\Scripts\pythonw.exe'
$entry=Join-Path $PSScriptRoot 'team_cloud.py'
function Get-OwnAgentTask([string]$Name,[string]$Script) {
    $list=@(Get-ScheduledTask -TaskPath '\' -ErrorAction Stop | Where-Object {$_.TaskName -eq $Name})
    if(!$list.Count){return}
    $t=$list[0]
    $id=$t.Principal.UserId
    if ($id -ne $me.Name -and $id -ne $me.User.Value) {
        $owner=([Security.Principal.NTAccount]::new($id)).Translate([Security.Principal.SecurityIdentifier]).Value
        if($owner -ne $me.User.Value){throw "任务 $Name 属于其他人，已停止操作。"}
    }
    if($list.Count -ne 1 -or @($t.Actions).Count -ne 1 -or $t.Actions[0].Arguments -notmatch ('(?i)(?:^|[\s"])'+[regex]::Escape($Script)+'(?:$|[\s"])')){
        throw "任务 $Name 指向其他程序或其他目录，保留原设置。"
    }
    return $t
}
function Stop-OwnAgentTask($Task) {
    if (!$Task){return}
    $name=$Task.TaskName
    Disable-ScheduledTask -TaskPath '\' -TaskName $name | Out-Null
    Stop-ScheduledTask -TaskPath '\' -TaskName $name
    for($i=0;$i -lt 10;$i++){
        $current=Get-ScheduledTask -TaskPath '\' -TaskName $name
        if ($current.State -eq 'Disabled'){return}
        Start-Sleep -Milliseconds 500
    }
    throw "未确认 $name 停止。"
}
if ($Action -eq 'Snapshot'){
    function Get-ReportedState([string]$Name,[string]$Script) {
        try {
            $job=Get-OwnAgentTask $Name $Script
            if (!$job) {return 'absent'}
            if ($job.State -eq 'Disabled') {return 'disabled'}
            if ($job.State -in @('Ready','Running','Queued')) {return 'enabled'}
        } catch {}
        return 'unknown'
    }
    $sharing=Get-ReportedState 'AgentOS-TeamChat' (Join-Path $repoPath 'ops\team_chat_server.py')
    $cfg=Join-Path $env:USERPROFILE '.agentos\team-sharing.json'
    try {
        if ((Test-Path -LiteralPath $cfg) -and (Get-Content -LiteralPath $cfg -Raw -Encoding UTF8 | ConvertFrom-Json).enabled) {$sharing='enabled'}
    } catch {$sharing='unknown'}
    $syncState=Get-ReportedState $taskName $entry
    $bridgeState=Get-ReportedState 'AgentOS-Bridge' (Join-Path $repoPath 'ops\bridge\bridge.py')
    [ordered]@{scheduler=$syncState;sharing=$sharing;bridge=$bridgeState} | ConvertTo-Json -Compress
    return
}
if($Action -eq 'Install'){
    if(!(Test-Path -LiteralPath $python) -or !(Test-Path -LiteralPath (Join-Path $state 'binding.dat'))){throw '缺少本机 Python 或成员绑定。'}
    $existing=Get-OwnAgentTask $taskName $entry
    $run=New-ScheduledTaskAction -Execute $python -Argument ('-I -B -X utf8 "' + $entry + '" once') -WorkingDirectory $repoPath
    $login=New-ScheduledTaskTrigger -AtLogOn -User $me.Name
    $timer=New-ScheduledTaskTrigger -Daily -At '00:00'
    $timer.Repetition=(New-ScheduledTaskTrigger -Once -At '00:00' -RepetitionInterval (New-TimeSpan -Minutes 10) -RepetitionDuration (New-TimeSpan -Days 1)).Repetition
    $settings=New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 4)
    $principal=New-ScheduledTaskPrincipal -UserId $me.Name -LogonType Interactive -RunLevel Limited
    Register-ScheduledTask -TaskName $taskName -TaskPath '\' -Principal $principal -Action $run -Trigger @($login,$timer) -Settings $settings -Force | Out-Null
    Start-ScheduledTask -TaskName $taskName -TaskPath '\'
    return
}
if ($Action -eq 'Status' -or $Action -eq 'Pause'){
    $sync=Get-OwnAgentTask $taskName $entry
    if($Action -eq 'Pause'){Stop-OwnAgentTask $sync}
    elseif($sync){Write-Host "AgentOS-MemberSync  $($sync.State)"}
    return
}
if ($Action -eq 'RetireSharing'){
    Stop-OwnAgentTask (Get-OwnAgentTask 'AgentOS-TeamChat' (Join-Path $repoPath 'ops\team_chat_server.py'))
    return
}
$bridge=Get-OwnAgentTask 'AgentOS-Bridge' (Join-Path $repoPath 'ops\bridge\bridge.py')
if ($Action -eq 'StopBridge'){
    if(!(Test-Path -LiteralPath $marker)){
        if(!$bridge){throw '未找到原 AgentOS-Bridge 任务，请核对当前安装目录及接收端。'}
        $snapshot=@{enabled=($bridge.State -ne 'Disabled');running=($bridge.State -eq 'Running');repo=$repoPath}
        $snapshot | ConvertTo-Json | Set-Content -LiteralPath $marker -Encoding UTF8
    }
    $saved=Get-Content -LiteralPath $marker -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($saved.repo -ne $repoPath){throw '切换记录来自其他目录。'}
    Stop-OwnAgentTask $bridge
    $active=Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" | Where-Object {$_.CommandLine -match '[\\/]bridge[\\/]bridge\.py(?:["\s]|$)'}
    if ($active){throw '仍有本机飞书接收程序运行。请关闭手工启动的 bridge.py 后重试。'}
    return
}
if ($Action -eq 'RestoreBridge'){
    if(!(Test-Path -LiteralPath $marker)){throw '没有原任务状态，未操作。'}
    $saved=Get-Content -LiteralPath $marker -Raw -Encoding UTF8 | ConvertFrom-Json
    if(!$bridge -or $saved.repo -ne $repoPath){throw '请在原安装目录检查本机任务。'}
    if($saved.enabled){
        Enable-ScheduledTask -TaskName 'AgentOS-Bridge' -TaskPath '\' | Out-Null
        if($saved.running){Start-ScheduledTask -TaskName 'AgentOS-Bridge' -TaskPath '\'}
    }
    Remove-Item -LiteralPath $marker
}

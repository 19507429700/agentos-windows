# Fetch retries never repeat the merge. No global network or proxy changes.
[CmdletBinding()]
param([string]$InstallDir, [switch]$Bootstrap)
$source='https://github.com/19507429700/agentos-windows.git'
if ($Bootstrap) {
    $seed=(Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
    if (!$PSBoundParameters.ContainsKey('InstallDir')) {
        $InstallDir=if ($env:AGENTOS_INSTALL_DIR) {$env:AGENTOS_INSTALL_DIR} else {Join-Path $env:USERPROFILE 'AgentOS'}
    }
    if (![IO.Path]::IsPathRooted($InstallDir)) {throw '请指定原安装目录的完整路径。'}
    if (!(Test-Path -LiteralPath (Join-Path $InstallDir '.git') -PathType Container) -or
        !(Test-Path -LiteralPath (Join-Path $InstallDir 'ops\collect_feishu.py') -PathType Leaf) -or
        ((Get-Item -LiteralPath $InstallDir -Force).Attributes -band [IO.FileAttributes]::ReparsePoint) -or
        $seed -eq (Resolve-Path -LiteralPath $InstallDir).Path) {
        throw '未找到可补齐的原 Git 安装。请保留原目录，不要在安装目录内运行 bootstrap。'
    }
    $origin=git -C $seed config --local --get remote.origin.url
    if ($LASTEXITCODE) {throw '无法确认更新来源。'}
    $offline=$origin -cne $source
    if ($offline) {
        if (!$env:AGENTOS_UPDATE_BUNDLE -or $env:AGENTOS_UPDATE_COMMIT -cnotmatch '^[a-f0-9]{40}$' -or
            $origin -notmatch '^[a-zA-Z]:[\\/]' -or $env:AGENTOS_UPDATE_BUNDLE -notmatch '^[a-zA-Z]:[\\/]') {throw '更新来源与 Windows 原仓库不符。'}
        $artifact=Get-Item -LiteralPath $env:AGENTOS_UPDATE_BUNDLE -ErrorAction Stop
        if ($artifact.PSIsContainer -or ($artifact.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
            [IO.Path]::GetFullPath($origin) -ne $artifact.FullName) {throw '离线来源不一致。'}
    }
    $expected=git -C $seed rev-parse --verify 'refs/remotes/origin/main^{commit}'
    if ($LASTEXITCODE -or $expected -notmatch '^[a-f0-9]{40}$') {throw '无法确认来源 main。'}
    if ($offline -and $expected -cne $env:AGENTOS_UPDATE_COMMIT) {throw '离线提交不符，未合并。'}
    $seedHead=git -C $seed rev-parse --verify 'HEAD^{commit}'
    if ($LASTEXITCODE -or $expected -ne $seedHead) {throw '临时副本不是原仓库 main。'}
    git -C $seed diff --quiet HEAD -- Team-Cloud.cmd Team-Update.cmd ops/windows/team_update.ps1
    if ($LASTEXITCODE) {throw '临时更新入口已改变，请重新获取。'}
} elseif (!$PSBoundParameters.ContainsKey('InstallDir')) {
    $InstallDir = Join-Path $PSScriptRoot '..\..'
}
$ErrorActionPreference='Stop'
Set-Location -LiteralPath $InstallDir
if(!(Test-Path -LiteralPath '.git') -or (!$Bootstrap -and !(Test-Path -LiteralPath 'ops\windows\team_update.ps1' -PathType Leaf))){
    throw '未找到 Windows 团队版安装目录，请核对 AgentOS 文件夹。'
}

# Preserve Unicode, spaces and newlines. Only pass internal Git arguments here.
function Read-AgentOSGitPaths([string]$GitArgs) {
    $proc = New-Object System.Diagnostics.Process
    $proc.StartInfo.FileName='git.exe'
    $proc.StartInfo.Arguments=$GitArgs
    $proc.StartInfo.WorkingDirectory=(Get-Location).Path
    $proc.StartInfo.UseShellExecute=$false
    $proc.StartInfo.RedirectStandardOutput=$true
    $proc.StartInfo.StandardOutputEncoding=[System.Text.UTF8Encoding]::new($false,$true)
    try {
        if (!$proc.Start()) {throw '无法检查 Git 路径。'}
        $paths=$proc.StandardOutput.ReadToEnd()
        $proc.WaitForExit()
        if ($proc.ExitCode -ne 0) {throw '无法核对 Git 路径。'}
    } finally { $proc.Dispose() }
    return [string]$paths
}

# Use Git pathspecs instead of parsing localized filenames or quoted Git output.
function Assert-AgentOSNotesOnly {
    param([string[]]$Revisions = @())
    # Case-insensitive file suffixes only. Never widen the knowledge base root.
    $exclude = @(
        ':(top,glob,exclude)spaces/me/kb/**/.gitkeep'
        ':(top,glob,exclude)spaces/me/kb/**/?*.[mM][dD]'
        ':(top,glob,exclude)spaces/me/kb/**/?*.[tT][xX][tT]'
        ':(top,glob,exclude)spaces/me/kb/**/?*.[cC][sS][vV]'
        ':(top,glob,exclude)spaces/me/kb/**/?*.[jJ][sS][oO][nN]'
        ':(top,glob,exclude)spaces/me/kb/**/?*.[pP][dD][fF]'
        ':(top,glob,exclude)spaces/me/kb/**/?*.[dD][oO][cC]'
        ':(top,glob,exclude)spaces/me/kb/**/?*.[dD][oO][cC][xX]'
        ':(top,glob,exclude)spaces/me/kb/**/?*.[xX][lL][sS]'
        ':(top,glob,exclude)spaces/me/kb/**/?*.[xX][lL][sS][xX]'
        ':(top,glob,exclude)spaces/me/kb/**/?*.[pP][pP][tT]'
        ':(top,glob,exclude)spaces/me/kb/**/?*.[pP][pP][tT][xX]'
        ':(top,glob,exclude)spaces/me/kb/**/?*.[pP][nN][gG]'
        ':(top,glob,exclude)spaces/me/kb/**/?*.[jJ][pP][gG]'
        ':(top,glob,exclude)spaces/me/kb/**/?*.[jJ][pP][eE][gG]'
        ':(top,glob,exclude)spaces/me/kb/**/?*.[gG][iI][fF]'
        ':(top,glob,exclude)spaces/me/kb/**/?*.[wW][eE][bB][pP]'
        ':(top,glob,exclude)spaces/me/kb/**/?*.[sS][vV][gG]'
    )
    git diff --quiet --no-renames --no-ext-diff --ignore-submodules=none @Revisions -- . @exclude
    if ($LASTEXITCODE -ne 0) {throw '发现知识库白名单以外的改动或无法核对差异，已停止更新。'}
    $files = @(git diff --raw --no-renames --no-ext-diff --ignore-submodules=none @Revisions -- spaces/me/kb)
    if ($LASTEXITCODE -ne 0) {throw '无法核对个人笔记，未合并更新。'}
    foreach ($item in $files) {
        if ($item -notmatch '^:(?:100644 (?:100644|000000)|000000 100644) ') {
            throw '个人知识库中有链接、执行权限或文件类型变化，请先核对。'
        }
    }
    if (!$Revisions.Count) {
        $other = @(git ls-files --others --exclude-standard -- spaces/me/kb @exclude)
        if ($LASTEXITCODE -ne 0 -or $other.Count) {throw '知识库有未跟踪的非白名单文件，请先核对。'}
        $names = Read-AgentOSGitPaths 'ls-files --others --exclude-standard -z -- spaces/me/kb'
        foreach ($name in ([string]$names).Split([char]0)) {
            if (!$name) {continue}
            $item = Get-Item -Force -LiteralPath (Join-Path (Get-Location).Path $name)
            if ($item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
                throw '知识库有未跟踪的目录或链接，请先核对。'
            }
        }
    }
}
function Assert-AgentOSUpdateReady {
    $gitDir=git rev-parse --git-dir
    if ($LASTEXITCODE -ne 0 -or !$gitDir) {throw '无法读取 Git 安装信息。'}
    foreach ($marker in 'MERGE_HEAD','MERGE_AUTOSTASH','rebase-merge','rebase-apply','REBASE_HEAD','CHERRY_PICK_HEAD','REVERT_HEAD','sequencer') {
        if (Test-Path -LiteralPath (Join-Path $gitDir $marker)) {throw '还有未完成的 Git 操作，请保留现场，未合并更新。'}
    }
    git diff --cached --quiet --no-ext-diff --ignore-submodules=none HEAD --
    if ($LASTEXITCODE -ne 0) {throw '发现已暂存的改动或合并冲突，未合并更新。'}
    Assert-AgentOSNotesOnly
}

$startHead=git rev-parse --verify 'HEAD^{commit}'
if ($LASTEXITCODE -ne 0 -or !$startHead) {throw '无法核对本机版本。'}
Assert-AgentOSUpdateReady
if ($Bootstrap) {
    # Reuse the official clone rather than fetching a second time over the network.
    git fetch --no-tags --no-recurse-submodules $seed refs/heads/main
    if ($LASTEXITCODE) {throw '无法读取临时仓库，未合并。'}
    $target=git rev-parse --verify 'FETCH_HEAD^{commit}'
    if ($LASTEXITCODE -or $target -ne $expected) {throw '来源版本变化，未合并。'}
} elseif ($env:AGENTOS_UPDATE_BUNDLE) {
    if ($env:AGENTOS_UPDATE_BUNDLE -notmatch '^[a-zA-Z]:[\\/]') {throw '请提供离线文件的本地完整路径。'}
    $bundle=Get-Item -LiteralPath $env:AGENTOS_UPDATE_BUNDLE
    $pin=$env:AGENTOS_UPDATE_COMMIT
    if ($bundle.PSIsContainer -or ($bundle.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
        $pin -cnotmatch '^[a-f0-9]{40}$') {throw '离线数据必须有独立核实的完整提交号。'}
    git bundle verify $bundle.FullName
    if ($LASTEXITCODE) {throw '离线数据校验失败。'}
    git fetch --no-tags --no-recurse-submodules $bundle.FullName refs/heads/main
    if ($LASTEXITCODE) {throw '没有从离线数据取得 main。'}
    $target=git rev-parse --verify 'FETCH_HEAD^{commit}'
    if ($LASTEXITCODE -or $target -cne $pin) {throw '离线提交不符，未合并。'}
    Write-Host '正在使用指定的离线版本。网络恢复后请再检查最新版本。'
} else {
    $net=@('-c','http.lowSpeedLimit=100','-c','http.lowSpeedTime=20')
    $target=$null
    foreach($attempt in 1..3){
        Write-Host "正在从 GitHub 获取团队更新，第 $attempt 次。"
        if($attempt -eq 2){$net+=@('-c','http.version=HTTP/1.1')}
        git @net fetch --no-tags --no-recurse-submodules $source refs/heads/main
        if(!$LASTEXITCODE){
            $target=git rev-parse --verify 'FETCH_HEAD^{commit}'
            if($LASTEXITCODE){throw '未能核实最新版本。'}
            break
        }
        if($attempt -lt 3){Start-Sleep -Seconds $attempt}
    }
    if(!$target){
        # Web updates may never fall back to a local mirror, even if config changes mid-fetch.
        if ($env:AGENTOS_UPDATE_OFFICIAL_ONLY -eq '1') {throw 'GitHub 连接失败，网页更新只使用原仓库，未合并。'}
        $mirror=git config --local --get agentos.mirrorUrl
        $pin=git config --local --get agentos.mirrorCommit
        if(!$mirror -or $mirror -notmatch '^https://[a-zA-Z0-9.-]+(:[0-9]+)?/[\w./-]+$' -or !$pin -or $pin -notmatch '^[0-9a-f]{40}$'){
            throw 'GitHub 连接失败，尚无已核实的团队镜像。请检查网络或代理后重试。没有合并代码。'
        }
        Write-Host '正在从团队镜像获取管理员指定的版本。'
        git @net fetch --no-tags --no-recurse-submodules $mirror refs/heads/main
        if($LASTEXITCODE){throw '镜像连接失败。'}
        $target=git rev-parse --verify 'FETCH_HEAD^{commit}'
        if($LASTEXITCODE -or $target -ne $pin){throw '镜像与指定版本不符，不合并。'}
    }
}
if($target -notmatch '^[0-9a-f]{40}$'){throw '版本格式不正确。'}
# Compare just the team's changes to the common ancestor. Personal backup
# commits can diverge from the team branch without changing any program files.
$bases = @(git merge-base --all $startHead $target)
if ($LASTEXITCODE -ne 0 -or $bases.Count -ne 1) {throw '无法确定唯一共同版本，未合并更新。'}
$ancestor=$bases[0]
git diff --quiet --no-ext-diff --no-renames $ancestor $target -- ':(top,icase)spaces/me/kb' ':(top,icase)spaces/me/raw'
if ($LASTEXITCODE -eq 1) {throw '本次团队更新会更改个人知识库或采集原文，已停止。请保留原文件并联系管理员。'}
if ($LASTEXITCODE -ne 0) {throw '无法核对知识库改动，未合并更新。'}
if ($ancestor -ne $startHead) {
    Assert-AgentOSNotesOnly -Revisions @($ancestor,$startHead)
}
# A diverged Git merge can replace ignored files despite --no-overwrite-ignore.
# Read NUL-separated UTF-8 paths directly even in a legacy PowerShell console.
function Assert-AgentOSNewPathsFree {
    $paths = Read-AgentOSGitPaths "diff --name-only --no-renames --no-ext-diff --diff-filter=A -z $ancestor $target --"
    foreach ($name in $paths.Split([char]0)) {
        if (!$name) {continue}
        $path=Join-Path (Get-Location).Path $name
        if (Test-Path -LiteralPath $path) {throw '团队新增文件与本机已有文件同名，已停止更新，请先核对。'}
        for ($dir=Split-Path -Parent $path; $dir -and $dir -ne (Get-Location).Path; $dir=Split-Path -Parent $dir) {
            if (Test-Path -LiteralPath $dir) {
                $item=Get-Item -Force -LiteralPath $dir
                if (!$item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
                    throw '团队新增目录与本机已有文件或链接冲突，已停止更新。'
                }
            }
        }
    }
}
Assert-AgentOSNewPathsFree
# A scheduled backup may have run while fetching.
Assert-AgentOSUpdateReady
$current=git rev-parse --verify 'HEAD^{commit}'
if ($LASTEXITCODE -ne 0 -or $current -ne $startHead) {throw '获取更新期间本机版本有变化，请重新运行。'}
git -c user.name=AgentOS -c user.email=agentos@localhost merge --ff --no-edit --no-autostash --no-overwrite-ignore $target
if($LASTEXITCODE){throw '合并未完成，请保留现场并联系管理员。不会自动覆盖。'}
git merge-base --is-ancestor $target HEAD
if($LASTEXITCODE){throw '未能核实团队版本，请保留现场。'}
if ($Bootstrap) {
    foreach ($file in 'Team-Cloud.cmd','Team-Update.cmd','ops\windows\team_update.ps1','ops\windows\team_cloud.py','ops\collect_feishu.py') {
        if (!(Test-Path -LiteralPath $file -PathType Leaf)) {throw '更新文件不完整，请保留现场。'}
    }
    git diff --quiet --no-ext-diff $target -- Team-Cloud.cmd Team-Update.cmd ops/windows/team_update.ps1 ops/windows/team_cloud.py ops/collect_feishu.py
    if ($LASTEXITCODE) {throw '本机文件与目标版本不一致，请核对。'}
}
# The Git result alone cannot attest to the interpreter or task on this computer.
try {
    $helper=Join-Path (Get-Location).Path 'ops\windows\team_runtime.ps1'
    git ls-files --error-unmatch -- ops/windows/team_runtime.ps1 | Out-Null
    if ($LASTEXITCODE -or !(Test-Path -LiteralPath $helper -PathType Leaf)) {throw '缺少运行环境检查程序。'}
    git diff --quiet --no-ext-diff --ignore-submodules=none $target -- ops
    if ($LASTEXITCODE) {throw '本机程序与团队版本不一致。'}
    & $helper -Mode Update
} catch {
    Write-Host "UPDATE PARTIAL  已合并代码 $target，运行环境未确认。$($_.Exception.Message)"
    exit 4
}
Write-Host "UPDATE OK  已包含团队版本 $target。已接入的电脑下轮使用新版，无需重新绑定。"
if ($Bootstrap) { Write-Host '两个入口已就绪。仅更新请用 Team-Update.cmd，需要接入云端请本人运行 Team-Cloud.cmd。' }

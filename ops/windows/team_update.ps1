# Fetch retries never repeat the merge. No global network or proxy changes.
$ErrorActionPreference='Stop'
Set-Location -LiteralPath (Join-Path $PSScriptRoot '..\..')
if(!(Test-Path -LiteralPath '.git')){throw '未找到本机 Git 安装目录。'}
$changes=git status --porcelain --untracked-files=no
if($LASTEXITCODE -or $changes){throw '请先处理本地未提交的改动或合并冲突，本次没有更新。'}
$source='https://github.com/19507429700/agentos-windows.git'
$net=@('-c','http.lowSpeedLimit=100','-c','http.lowSpeedTime=30')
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
if($target -notmatch '^[0-9a-f]{40}$'){throw '版本格式不正确。'}
git merge --no-edit --no-autostash $target
if($LASTEXITCODE){throw '合并未完成，请保留现场并联系管理员。不会自动覆盖。'}
Write-Host "已包含版本 $target。已绑定的同步任务下一轮使用更新后的程序。更新不包含授权，核实三项请运行 Team-Cloud.cmd check，补开请本人运行 Team-Cloud.cmd。"

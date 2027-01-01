# AgentOS 交给 AI 操作

先按本人要求区分本机更新、首次接入和补开复盘。目标不明确时先询问。只读核对系统、安装目录和接入状态，不读取密钥内容，不展示私人路径或文件名。使用原登录用户的终端。若 Claude Code、WorkBuddy 或组织策略限制运行 Git、PowerShell、CMD 或 Bash，请在这里停下，把相应操作块交给本人在允许的系统终端执行。不要改权限文件、切换账户或绕过限制。

| 这台电脑的情况 | 本次操作 |
| --- | --- |
| 缺入口、版本早于 3.2.10、更新被笔记拦住或不确定版本 | [A 一次补齐](#a-旧版一次补齐)，成功后跳过 B |
| 已用 3.2.10 或更新版完成本机核实 | 日常只做 [B 本机更新](#b-日常本机更新) |
| 仅登录过网站、刚换电脑，想开始同步 | 先做 A 或 B，再做 [C 接入](#c-首次接入或补开复盘回传) |
| 已绑定且正常使用 | 更新后保留原账号、授权和暂停状态。无需再做 C |
| 原来只选普通同步，现在要复盘和回传 | 更新后先保存个人模型，再做 C |
| 只想在本机使用 | 做 A 或 B 即可，未绑定的电脑不需要网站账号 |

**只操作自己的电脑。** 用安装时的用户打开 Windows PowerShell 或 Mac 终端。复制对应系统的一整块执行，无需进入项目文件夹或登录服务器。用过 A 且结果为 `UPDATE OK` 的电脑，以后直接做 B。

**如何拿到新版**　A 和 B 从对应的原 GitHub 仓库更新。网站若显示「电脑端更新 3.2.8」，那是旧版下载入口，请直接使用本页命令。网站版本与电脑程序版本分开，网页登录成功不代表本机已更新或绑定。

适用于已用 Git 安装的团队版，默认目录为本人用户目录下的 `AgentOS`。自定义目录先在当前终端用 Windows 的 `$env:AGENTOS_INSTALL_DIR='D:\你的目录\AgentOS'` 或 Mac 的 `export AGENTOS_INSTALL_DIR="$HOME/你的目录/AgentOS"` 指向原目录。这只影响当前终端的 A，B、C 和检查命令中的路径也要换成实际目录。全新安装、ZIP 和本地独立版请使用原安装指南。已有独立管理员同步任务的电脑不要再绑成员任务。

**更新前先看**　更新会联网取团队代码，核对专用 Python、补齐缺少的依赖和本机 AI 对话采集任务。旧电脑首次补装后将在后台按原配置采集，默认回看近 30 天，已暂停的任务保持暂停。已绑定的电脑仍按原范围上传。更新程序本身不上传资料，不改微信、共享、个人笔记及模型配置。若有无权采集的记录，先核实本机采集设置。

**更新保护**　`spaces/me/kb/` 下的个人资料可以新增、修改或删除。支持 `.md .txt .csv .json .pdf .doc .docx .xls .xlsx .ppt .pptx .png .jpg .jpeg .gif .webp .svg`（扩展名不分大小写）和 `.gitkeep`。检查发现程序、脚本、链接、执行权限、已暂存改动或冲突时会停止。保留现场，切勿清空或强制覆盖。资料白名单只用于保护更新时的本地改动，不会把 PDF、图片等自动加入云端同步范围。

## A 旧版一次补齐

从原 GitHub 仓库取正式分支。临时目录用后清理。只在下载失败时最多尝试 3 次，合并只执行一次。不要在旧目录先删除文件。执行一次后检查输出和退出码，不能把失败隐藏为成功。

**本机 Windows PowerShell**

~~~powershell
& {
  $ErrorActionPreference='Stop'
  $PSNativeCommandUseErrorActionPreference=$false
  $rc=$null
  $tmp=[IO.Path]::GetFullPath((Join-Path ([IO.Path]::GetTempPath()) ("AgentOS-"+[guid]::NewGuid())))
  $dir=New-Item -ItemType Directory -Path $tmp -ErrorAction Stop
  try {
    foreach($n in 1..3) {
      git -c http.version=HTTP/1.1 -c http.lowSpeedLimit=100 -c http.lowSpeedTime=20 clone -q --single-branch -b main https://github.com/19507429700/agentos-windows.git "$tmp\$n"
      if ($LASTEXITCODE -eq 0) { & "$tmp\$n\Team-Update.cmd" bootstrap; $rc=$LASTEXITCODE; break }
      if ($n -lt 3) { Start-Sleep -Seconds $n }
    }
    if ($null -eq $rc) { throw 'GitHub 连接失败，未更新。请使用管理员核验的离线备用方式。' }
  } finally {
    $dir.Refresh()
    if ($dir.Exists -and $dir.FullName -eq $tmp -and !($dir.Attributes -band [IO.FileAttributes]::ReparsePoint)) { Remove-Item -LiteralPath $tmp -Recurse -Force }
  }
  $global:LASTEXITCODE=$rc
  if ($rc -ne 0) {
    $argvPS=[Environment]::GetCommandLineArgs()
    if ($argvPS -match '^-(c|command|e|enc|encodedcommand|f|file|noninteractive)$' -and !($argvPS -match '^-noexit$')) { exit $rc }
    throw "更新尚未完成，退出码 $rc，请看上方提示。"
  }
}
~~~

**Mac 终端**

~~~bash
(
  root=$(cd "${TMPDIR:-/tmp}" && pwd -P) || exit 1
  t=$(mktemp -d "$root/AgentOS.XXXXXXXX") || exit 1
  trap 'case "$t" in "$root"/AgentOS.????????) [ ! -L "$t" ] && rm -rf -- "$t";; esac' EXIT
  for n in 1 2 3; do
    if git -c http.version=HTTP/1.1 -c http.lowSpeedLimit=100 -c http.lowSpeedTime=20 clone -q --single-branch -b main https://github.com/19507429700/agentos-mac.git "$t/$n"; then
      bash "$t/$n/Team-Update.command" bootstrap
      exit $?
    fi
    if [ "$n" != 3 ]; then sleep "$n"; fi
  done
  echo 'GitHub 连接失败，未更新。请使用管理员核验的离线备用方式。' >&2
  exit 1
)
~~~

`clone` 下载临时副本，`--single-branch -b main` 只取正式分支。HTTP/1.1 与慢速超时只针对本次下载。`bootstrap` 用新入口更新原目录，即使旧电脑完全没有两个入口也可以使用。若网络持续报 443 超时，参阅[核验过的离线备用方式](member-offline.md)，不要从不明网站下载脚本。

## B 日常本机更新

运行原目录内的 `Team-Update`。它会检查正式版本并在本机合并更新，不需要重新登录。请在新的终端执行，避免沿用上次离线更新的临时设置。

**本机 Windows PowerShell**

~~~powershell
& "$env:USERPROFILE\AgentOS\Team-Update.cmd"
~~~

**Mac 终端**

~~~bash
bash "$HOME/AgentOS/Team-Update.command"
~~~

**看结果后再往下走**

- 新版显示 `UPDATE OK`（0）和提交号表示代码、运行环境与任务状态检查已完成。`AI READY` 表示采集程序和任务已核对，实际条数以采集日志为准。`AI PAUSED` 表示按原设置暂停，不能说新增对话已经在采集。
- `UPDATE PARTIAL`（4）表示代码已经合入，运行条件还未核实。先解决提示的依赖、任务或 Mac 运行副本问题，重跑 B，不要重新绑定。旧版单独显示 `UPDATE OK` 只能证明已合入代码，请用 A 完成首次核实。
- `BRIDGE RUNNING` 表示保留正在执行的本机机器人任务。需要让常驻机器人加载新版时，等任务结束后再注销并重新登录。采集器会在下一次运行时加载新版。
- 连接失败检查网络。发现代码改动、冲突、原归档缺失、同名文件或安装目录不匹配时保留现场。不得清空目录、强制覆盖、全量提交或上传私人资料。换行提示 LF/CRLF 本身不表示失败。

## C 首次接入或补开复盘、回传

**开始 C 之前先提醒本人。** 需要复盘和回传时，请本人在网站保存个人模型和 API Key，再继续。提醒本人核对账号、归档范围与可能产生的费用。不要把缺少模型配置当作本人选择了 N。无法交互时交还终端，保留已完成步骤。

**每台电脑首次成功接入一次即可。** 日常更新不重复接入。若之前显示 `SETUP INCOMPLETE`，先按具体提示补齐设置。若提示飞书设备额度权限未确认，保留原绑定，请管理员检查网站。不要反复重填密钥。

1. 本人登录 [AgentOS 网站](https://team.bitflows.cn/)，首次登录修改初始密码。**要启用复盘与回传，先到「设置 → 模型配置 → 个人接口设置」选服务商，填写模型和 API Key，保存。** API Key 来自本人模型服务商。只开普通同步可跳过。
2. 核对账号和上传范围。首次绑定会将已有和新增的获准 AI、微信、飞书会话及匹配附件同步到本人空间。既有共享仍按原范围生效。有无权上传的资料请先移出。已有独立管理员同步任务的电脑继续用原任务，不重复接入。
3. 在本人可交互的系统终端引导本人运行下方命令。账号、密码、密钥、验证码和同意项必须由本人处理，不要管道代填、截图收集、自动选 Y 或默认跳过。

**本机 Windows PowerShell**

~~~powershell
& "$env:USERPROFILE\AgentOS\Team-Cloud.cmd"
~~~

**Mac 终端**

~~~bash
bash "$HOME/AgentOS/Team-Cloud.command"
~~~

**本人核对账号、笔记数，确认其他电脑不会重复复盘后再选择。** 以前有笔记但显示 0 份，先停下检查归档目录。同意移交和回传时输入一次 `Y` 或 `YES`。系统上传个人画像、人物、项目、决策和复盘等笔记，校验后停用本机每日复盘。个人模型处理已同步资料节选，可能计费，不自动增加项目共享。明确只要普通同步才输入 `N`。需要额外启用飞书机器人、飞书文档或私有备份时再看[单独选配](team-cloud.md#单独选配)。不要因为验证码失败反复重绑。已暂停的复盘不会自动恢复。

## 检查这台电脑

仅做本机更新且没有接入需求时，到 `UPDATE OK` 即可结束。需要核实云端同步时再检查。

**先区分设置和检查。** 接入时显示 `SETUP CONFIGURED` 或 `SYNC ONLY`，表示已保存选择并请求同步，仍须等首轮成功。`SETUP INCOMPLETE` 表示设置没完成，请按上方具体提示处理。保持联网，在网站「设置 → 同步范围」看本机最近成功时间，或运行下面的只读检查。检查会查询网站和本机状态，不重传资料、不调用模型、不安装依赖。

**本机 Windows PowerShell**

~~~powershell
& "$env:USERPROFILE\AgentOS\Team-Cloud.cmd" check
~~~

**Mac 终端**

~~~bash
bash "$HOME/AgentOS/Team-Cloud.command" check
~~~

| `Team-Cloud check` 输出（退出码） | 含义和下一步 |
| --- | --- |
| `WAITING FIRST SYNC`（3） | 选 Y 或 N 都可能出现。本机任务已启用，首次设置后未满 30 分钟，还在等首轮成功。保持联网，约 10 分钟后只重查，不要重接 |
| `SYNC ONLY`（0） | 选 N，本机近 30 分钟内普通同步成功，任务已启用。不检查复盘、回传或模型。需要复盘时再做 C |
| `CHECK OK`（0） | 选 Y，本机近 30 分钟内同步成功，复盘已开，回传副本一致，运行配置检查通过。实际采集和模型额度另看日志 |
| `CHECK INCOMPLETE`（2） | 已绑定且选 N 时，检查同步暂停、任务缺失或停用、首轮等待超时、最近一轮失败或成功记录过期。选 Y 还要核对复盘、回传和运行配置。未绑定的电脑先做 C |

Windows 请完整运行 A 或离线脚本块，保留外层退出码。日常单行命令由 PowerShell 子进程执行时，请把 `$LASTEXITCODE` 传给调用方。`3` 表示等待，`4` 表示更新未全部完成，都不能当作成功。选 N 时复盘和回传标为「本次未检查」。

不要用临时仓库、旧安装包、测试分支或版本猜测代替正式版本。不自动修改 Git 镜像、代理、执行策略或同步范围。不要用 `reset --hard`、`clean`、强推、自动暂存或全量提交来消除报错。

请分项报告版本、本机采集是就绪还是暂停、最近整轮成功时间、复盘开关、回传校验及剩余问题。未经验证的项目明确标出。只报告脱敏结果。

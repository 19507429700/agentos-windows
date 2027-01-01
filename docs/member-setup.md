# AgentOS 成员手动操作

**本人操作**　先按下表核对版本。只更新电脑看 A 或 B，完整接入团队云端再核对 C 和 D。

**交给 AI**　把[AI 操作版](https://github.com/19507429700/agentos-windows/blob/main/docs/member-ai.md)全文或文件发给它即可，开头已写明如何逐步协助。AI 无法打开链接时，把文档作为附件发给它。

**登录网站不会更新电脑上的程序。** 无论是否接入云端，低于 3.2.10 的电脑都要在本机更新。已成功更新到 3.2.10 或更高版本的，无需重复更新。已正常接入的电脑无需重新绑定。

**每人沿用自己的飞书机器人。** 安装 AgentOS 时已经配好的机器人不用重建。完整接入团队云端时，每位成员都要[核对自己的机器人](#d-把自己已有的飞书机器人接到云端)。已启用云端问答的成员直接验证。

| 这台电脑的情况 | 本次操作 |
| --- | --- |
| 缺入口、版本早于 3.2.10、更新被笔记拦住或不确定版本 | [A 一次补齐](#a-旧版一次补齐)，成功后跳过 B |
| 本机已成功升级到 3.2.10 或更高版本 | 本次无需重做。以后有新版再用 [B 本机更新](#b-日常本机更新) |
| 仅登录过网站、刚换电脑，想开始同步 | 确认本机已更新，再做 [C 接入](#c-首次接入或补开复盘回传) |
| 已绑定且正常使用 | 更新后保留原账号、授权和暂停状态。无需再做 C |
| 原来只选普通同步，现在要复盘和回传 | 更新后先保存个人模型，再做 C |
| 完整接入团队云端 | 每人核对 [D 迁移与验证原机器人](#d-把自己已有的飞书机器人接到云端)，已迁移的直接验证 |
| 只想在本机使用 | 按版本判断是否需要更新，无需绑定或迁移机器人 |

**只操作自己的电脑。** 用原登录用户打开 Windows PowerShell 或 Mac 终端。只执行相应系统的一整块，不用进入项目文件夹或登录服务器。首次用 A 且看到新版 `UPDATE OK` 后，以后日常用 B。

**如何拿到新版**　A 和 B 从对应的原 GitHub 仓库更新。网页更新已暂停。请使用本页命令，不要运行以前下载的 3.2.8 文件。网站版本与电脑程序版本分开，网页登录成功不代表本机已更新或绑定。

适用于已用 Git 安装的团队版，默认目录为本人用户目录下的 `AgentOS`。自定义安装要先确认原目录。使用 A 时，在当前终端用 Windows 的 `$env:AGENTOS_INSTALL_DIR='D:\你的目录\AgentOS'` 或 Mac 的 `export AGENTOS_INSTALL_DIR="$HOME/你的目录/AgentOS"` 指向原目录。这只影响当前终端的 A，B、C 和检查命令中的路径也要换成实际目录。全新安装、ZIP 和本地独立版请使用原安装指南。已有独立管理员同步任务的电脑不要再绑成员任务。

**更新前先看**　更新会联网取团队代码，核对专用 Python、补齐缺少的依赖和本机 AI 对话采集任务。旧电脑首次补装后将在后台按原配置采集，默认回看近 30 天，已暂停的任务保持暂停。已绑定的电脑仍按原范围上传。更新程序本身不上传资料，不改微信、共享、个人笔记及模型配置。若有无权采集的记录，先核实本机采集设置。

**更新保护**　`spaces/me/kb/` 下的个人资料可以新增、修改或删除。支持 `.md .txt .csv .json .pdf .doc .docx .xls .xlsx .ppt .pptx .png .jpg .jpeg .gif .webp .svg`（扩展名不分大小写）和 `.gitkeep`。检查发现程序、脚本、链接、执行权限、已暂存改动或冲突时会停止。保留现场，切勿清空或强制覆盖。资料白名单只用于保护更新时的本地改动，不会把 PDF、图片等自动加入云端同步范围。

## A 旧版一次补齐

从原 GitHub 仓库取正式分支。临时目录用后清理。只在下载失败时最多尝试 3 次，合并只执行一次。不要在旧目录先删除文件。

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

`clone` 下载临时副本，`--single-branch -b main` 只取正式分支。HTTP/1.1 与慢速超时只针对本次下载。`bootstrap` 用新入口更新原目录，即使旧电脑完全没有两个入口也可以使用。若网络持续报 443 超时，参阅[核验过的离线备用方式](https://github.com/19507429700/agentos-windows/blob/main/docs/member-offline.md)，不要从不明网站下载脚本。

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

**每台电脑首次成功接入一次即可。** 日常更新不重复接入。若之前显示 `SETUP INCOMPLETE`，先按具体提示补齐设置。若提示飞书设备额度权限未确认，保留原绑定，请管理员检查网站。不要反复重填密钥。

1. 本人登录 [AgentOS 网站](https://team.bitflows.cn/)，首次登录修改初始密码。**要启用复盘与回传，先到「设置 → 模型配置 → 个人接口设置」选服务商，填写模型和 API Key，保存。** API Key 来自本人模型服务商。只开普通同步可跳过。
2. 核对账号和上传范围。首次绑定会将已有和新增的获准 AI、微信、飞书会话及匹配附件同步到本人空间。既有共享仍按原范围生效。有无权上传的资料请先移出。已有独立管理员同步任务的电脑继续用原任务，不重复接入。
3. 运行下方命令，按提示输入本人网站账号和密码。密码不回显。不要把密码、密钥或验证码发给别人或 AI。

**本机 Windows PowerShell**

~~~powershell
& "$env:USERPROFILE\AgentOS\Team-Cloud.cmd"
~~~

**Mac 终端**

~~~bash
bash "$HOME/AgentOS/Team-Cloud.command"
~~~

**本人核对账号、笔记数，确认其他电脑不会重复复盘后再选择。** 以前有笔记但显示 0 份，先停下检查归档目录。同意移交和回传时输入一次 `Y` 或 `YES`。系统上传个人画像、人物、项目、决策和复盘等笔记，校验后停用本机每日复盘。个人模型处理已同步资料节选，可能计费，不自动增加项目共享。明确只要普通同步才输入 `N`。原机器人仍保留在本机，完整接入请继续核对 D。飞书文档归档和私有备份见[单独选配](team-cloud.md#单独选配)。不要因为验证码失败反复重绑。已暂停的复盘不会自动恢复。

## 检查这台电脑

只做本地更新时，核实新版 `UPDATE OK` 和采集状态即可。已绑定且要核实同步时，等本机更新后的下一轮完成，确认成功时间晚于本次更新。下面带 `check` 的命令只读，不要为检查重新绑定。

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

[备用更新与飞书故障说明](https://github.com/19507429700/agentos-windows/blob/main/docs/member-offline.md)只在失败时查阅。若 GitHub 连接失败，保留已有网络设置，按备用说明核实来源，不要为更新关闭安全检查。

## D 把自己已有的飞书机器人接到云端

**先看状态。** 安装时配好的机器人无需重建。用本人账号打开[网站](https://team.bitflows.cn/)的「设置 → 飞书通知」。普通 `Team-Cloud` 保留本机机器人。`CHECK OK` 和「已验证本人接收身份」都不能证明云端问答已开启。若原机器人已开启「启用我的云端飞书问答」，直接做第 3 步。

**仅使用独立管理员同步程序的电脑。** 沿用原任务，跳过成员版 `bot` 命令。若网站尚未绑定，由本人按[手动绑定说明](team-cloud.md)填写原应用的凭据。同一应用已加密保存的 App Secret 留空即可。手动开启云端问答前，先确认本机接收端已停用，再确认问答范围和费用，完成后做第 3 步。普通成员按下方步骤复用本机配置，无需抄密钥。

1. **准备。** 在当初配置机器人的电脑上操作。先完成 C 的电脑绑定，确认网站已保存本人模型和 API Key，等本机机器人任务结束。只做本地更新时不切换接收端。
2. **迁移原机器人。** 用原安装账号在本机终端执行对应的一行。自定义目录替换为原安装路径。末尾的 `bot` 会复用本机保存的 App ID、App Secret 和本人 Open ID。本人同意后，程序按需将凭据交给团队网站，已验证的同一身份无需重复传密钥。验证通过后停用本机接收端，切换到云端接收并开启通知和个人模型问答，可能计费。桌面工具、语音识别、原会话上下文和本机文档授权不会一起迁移。

   | 本机终端 | 仅在尚未迁移时执行 |
   | --- | --- |
   | Windows PowerShell | `& "$env:USERPROFILE\AgentOS\Team-Cloud.cmd" bot` |
   | Mac 终端 | `bash "$HOME/AgentOS/Team-Cloud.command" bot` |

   出现迁移提示时，本人同意才输入 `Y` 并回车，直接回车会取消。若提示验证码，本人在手机飞书查看原机器人发来的 8 位码，填回当前终端，输入不显示。已验证的同一身份可能无需再收码。不要把密钥或验证码交给 AI。
3. **验证。** 用手机私聊自己的原机器人，发一条简短测试消息，可能消耗模型额度。确认收到回复，并在「设置 → 飞书通知 → 最近云端飞书任务」看到对应新记录。没实测就写「待验证」。

**遇到异常。** 本机和网站身份不同先停下，不覆盖。超时先核对网站开关，避免同时启动两个接收端。若本机配置缺失，先核对原安装账号，再按[原应用凭证与手动绑定说明](team-cloud.md)恢复。不要重新创建应用或连续发验证码。

**在线读取飞书云文档单独授权。** 仅聊天和接收通知无需配置重定向 URL。需要在线读原文时，每人进入[飞书开放平台](https://open.feishu.cn/app)选择自己的原应用，核对 App ID，在「安全设置 → 重定向 URL」添加 `https://team.bitflows.cn/`，保留末尾斜杠和原有地址。按需开通用户身份权限并发布生效。本人无管理权限时再请应用管理员协助。已设置的应用无需重复添加。验证本人接收身份后，在网站「飞书云文档 → 连接个人飞书」用同一账号授权。只读无需勾选写入，已连接无需重做。

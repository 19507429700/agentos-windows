# 连接失败时的备用方式与飞书排查

**仅在 GitHub 持续无法连接时使用。** 优先按[手动操作](member-setup.md)或[交给 AI 操作](member-ai.md)从正式仓库更新。若网站仍显示 3.2.8 下载，不能用它验收 3.2.10。网页更新拒绝本机镜像，离线包须在本人电脑手动核验。遇到权限拦截、文件校验失败或提交不符，立即停止，保留个人目录和配置。

## GitHub 持续无法连接

先区分 GitHub 下载失败、Python 下载失败和网站拒绝接入。下面的备用方式仅替代 GitHub 下载。**不要把成员自己的仓库当作离线来源。** 管理员只能从正式公开仓库干净的 main 生成 Git bundle，通过可信渠道提供文件、SHA-256 和完整的 40 位提交号。该方式只更新到指定的版本。恢复联网后用 Team-Update 检查后续版本。

管理员在 **干净的公开发行仓库** 核对远端与本地 main 一致后，用 `git bundle create <文件的完整路径> refs/heads/main` 导出一个分支及其历史，用 `git rev-parse refs/heads/main` 获取提交号。用 Windows 的 `Get-FileHash` 或 Mac 的 `shasum -a 256` 核验文件摘要。这些步骤不推送，也不会安装软件。不能把个人资料、私有提交或个人备份分给别人。

**成员在断网电脑上**，请管理员把三个值按下表填入本人终端，确认来源后再运行对应系统的整块。关闭此终端即可清除临时环境变量。自定义目录先设置主教程的 `AGENTOS_INSTALL_DIR`。

| 变量 | 应填内容 |
| --- | --- |
| `AGENTOS_UPDATE_BUNDLE` | 对应系统的本机 bundle 绝对路径 |
| `AGENTOS_UPDATE_SHA256` | 通过独立可信渠道核实的 64 位小写文件摘要 |
| `AGENTOS_UPDATE_COMMIT` | 对应公开 main 的 40 位小写提交号 |

Windows 在 PowerShell 用 `$env:变量名='值'`，Mac 在终端用 `export 变量名='值'`。**不要在当前目录随便挑一个 bundle，也不要直接用收到的文件算出的摘要代替可信记录。** 以下命令先核对摘要与目标提交再运行两个入口中的更新程序，结束后清理临时副本。若提示缺少依赖，还需连接获准的 Python 软件源。

**本机 Windows PowerShell**

~~~powershell
& {
  $ErrorActionPreference='Stop'
  $PSNativeCommandUseErrorActionPreference=$false
  $rc=$null
  $tmp=[IO.Path]::GetFullPath((Join-Path ([IO.Path]::GetTempPath()) ("AgentOS-"+[guid]::NewGuid())))
  $dir=New-Item -ItemType Directory -Path $tmp -ErrorAction Stop
  try {
    $file=Get-Item -LiteralPath $env:AGENTOS_UPDATE_BUNDLE -ErrorAction Stop
    if ($file.Attributes -band [IO.FileAttributes]::ReparsePoint -or $env:AGENTOS_UPDATE_COMMIT -cnotmatch '^[0-9a-f]{40}$' -or (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash -ne $env:AGENTOS_UPDATE_SHA256) { throw '离线文件核验失败' }
    git clone -q --no-checkout --single-branch -b main "$($file.FullName)" "$tmp\repo"
    if ($LASTEXITCODE -ne 0) { throw '无法读取离线文件' }
    $hash=git -C "$tmp\repo" rev-parse HEAD
    if ($LASTEXITCODE -or $hash -cne $env:AGENTOS_UPDATE_COMMIT) { throw '离线提交与正式版本不符' }
    git -C "$tmp\repo" checkout -q --detach $hash
    if ($LASTEXITCODE -ne 0) { throw '离线解包失败' }
    & "$tmp\repo\Team-Update.cmd" bootstrap
    $rc=$LASTEXITCODE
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
  set -eu
  test -f "$AGENTOS_UPDATE_BUNDLE" && test ! -L "$AGENTOS_UPDATE_BUNDLE" || exit 1
  hash=$(shasum -a 256 "$AGENTOS_UPDATE_BUNDLE") || exit 1
  test "${hash%% *}" = "$AGENTOS_UPDATE_SHA256" || { echo '离线文件核验失败'; exit 1; }
  git clone -q --no-checkout --single-branch -b main "$AGENTOS_UPDATE_BUNDLE" "$t/repo"
  rev=$(git -C "$t/repo" rev-parse HEAD)
  test "$rev" = "$AGENTOS_UPDATE_COMMIT" || { echo '离线提交与正式版本不符'; exit 1; }
  git -C "$t/repo" checkout -q --detach "$rev"
  bash "$t/repo/Team-Update.command" bootstrap
)
~~~

结果和[主教程](member-setup.md)相同。`UPDATE OK`（0）表示更新已核实。`UPDATE PARTIAL`（4）表示代码已合入，运行条件仍需处理。核验或合并报错（如 1）请保留现场。不要把非零退出码当作成功。完整离线数据可给没有入口的旧版补齐文件，不适用于全新安装。Windows 依赖按原安装约定优先使用本人设置，未指定来源时用清华 HTTPS 镜像。确认网络允许的来源后可在当前 PowerShell 设置 `$env:AGENTOS_PIP_INDEX='https://pypi.org/simple'` 再运行 Team-Update。不会修改微信设置或全局 Python。

## 飞书报错先看来自哪里

| 提示 | 处理 |
| --- | --- |
| AgentOS 的 `/api/sync/feishu-budget` 返回 HTTP 403 或未确认设备额度权限 | 管理员核对站点版本和设备权限。已绑定电脑保留现状，修好后等下轮。不要删凭据或改成管理员凭据 |
| 飞书 `99991403` | 企业当月额度用尽，采集器退避到下月。请企业管理员核对全部自建应用用量 |
| 飞书 `99991679` | 个人授权缺少当前接口权限。核实接口名称，保留其他已获授权的采集 |
| 飞书 `99991672` | 请应用负责人核对所需权限是否已经开通和发布 |

只有**文档元数据**权限缺失且本人要启用批量查修改时间时才做以下步骤。未开通时可继续有限度地逐文件检查。在[飞书开放平台](https://open.feishu.cn/app)进入自己的应用，在「凭证与基础信息」核对 App ID。App Secret 只在本人原安装需要时填写，普通更新无需重填。负责人在「权限管理 → 用户身份权限」中添加只读的 `drive:drive.metadata:readonly` 并发布。保留本机已有重定向地址 `http://localhost:18080/feishu/callback` 和其他已用地址。不要为此授予整盘写权限。

在安装目录用原用户运行 Windows PowerShell 的 `& "$env:USERPROFILE\.agentos\venv\Scripts\python.exe" -X utf8 .\ops\feishu_auth.py --metadata`，或 Mac 终端的 `/usr/bin/python3 ops/feishu_auth.py --metadata`。这会在本机临时监听回调，打开飞书授权页，请本人核对应用、账号和所列权限。成功后会写回本机个人授权。该步骤与网站登录、机器人验证码、模型 API Key 分开。不要把授权链接或令牌发给 AI。

可参阅[飞书通用错误码](https://open.feishu.cn/document/server-docs/api-call-guide/generic-error-code)和[获取文件元数据](https://open.feishu.cn/document/uAjLw4CM/ukTMukTMukTM/reference/drive-v1/meta/batch_query)。

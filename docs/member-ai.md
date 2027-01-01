# AgentOS 成员操作｜交给电脑上的 AI

**成员可以把整份文件交给自己的 AI，加一句「请帮我更新本机」或「请帮我更新本机并接入云端，开启复盘和回传」。** 密码、密钥、验证码和授权由本人操作。

## 给协助操作的 AI

请按成员的目标完成以下流程。每次只展示本机系统需要的一步，说明在哪里执行、会改变什么和成功标志。可执行的本地检查和更新由你完成，需要本人输入时明确提醒，并核实结果。没有交互终端就给出对应的一行，标记「待本人操作」。只更新时做完第一步就停。

### 1　检查并更新本地程序

- 先只读核对系统、Git、本人用户目录下的 `AgentOS`、`.git`、`ops/collect_feishu.py`、两个入口和是否有未完成合并。无需查看私人正文、绑定文件内容或密钥。Windows 用本机 PowerShell，Mac 用终端，任意目录均可。无需服务器权限。
- 仅适用于默认目录的团队 Git 安装。全新、ZIP、独立版、其他路径或已有冲突请保留现场并说明差异。不要重新克隆覆盖原目录，不要清理、重置、暂存、推送私有资料或关闭系统安全防护。
- **两种方式只执行一种。** 旧版缺文件、版本太旧、旧更新器拦住个人笔记时用 A。已具备正常入口用 B。没有绑定也能只更新程序。

**A　旧版一次补齐并更新。** `clone` 从原仓库取 `main` 到临时目录，`-q` 减少提示，`--single-branch` 限定单分支，HTTP/1.1 仅本次生效。下载成功才运行 `bootstrap`，核对后合并到旧安装。成功后不再执行 B。

**Windows PowerShell**

~~~powershell
$t="$env:TEMP\AgentOS-$(New-Guid)"; git -c http.version=HTTP/1.1 clone -q --single-branch -b main https://github.com/19507429700/agentos-windows.git $t; if ($LASTEXITCODE -eq 0) { & "$t\Team-Update.cmd" bootstrap }
~~~

**Mac 终端**

~~~bash
t=$(mktemp -d) && git -c http.version=HTTP/1.1 clone -q --single-branch -b main https://github.com/19507429700/agentos-mac.git "$t" && bash "$t/Team-Update.command" bootstrap
~~~

**B　已有入口时直接更新。** 本机运行 `Team-Update`。保留原账号、同步范围、笔记与飞书设置，不上传资料。飞书采集降频，微信采集保持原样。

**Windows PowerShell**

~~~powershell
& "$env:USERPROFILE\AgentOS\Team-Update.cmd"
~~~

**Mac 终端**

~~~bash
bash "$HOME/AgentOS/Team-Update.command"
~~~

核对命令退出码、唯一一次 `UPDATE OK`、两个入口及目标提交。不要把下载成功、已排队或换行警告当成升级结论。失败先诊断网络或冲突，不自动循环。若成员只要求本地更新，不要顺带运行接入或修改任务。

### 2　需要上云时，引导本人接入

已绑定并配置完好的电脑直接到第 3 步。仅登录网站不能证明本机已绑定。存在独立管理员同步任务时停止重复接入。

1. 引导本人登录 [团队网站](https://team.bitflows.cn/)，首次登录修改初始密码。**需要复盘、回传时，先带本人到「设置 → 模型配置 → 个人接口设置」选择服务商、填写模型和 API Key，点「保存配置」。** 密钥由本人从模型服务商的控制台获取。 不要让成员发给你。无需为了普通同步配置飞书机器人。
2. 提醒本人核对账号、档案目录和上传权限。首次登录会同步已有和新增的 AI、微信、飞书聊天及关联附件到本人空间，已绑定则沿用原范围。开启复盘可能产生模型费用，不自动新增项目共享。
3. 打开本人可交互的终端，运行下面对应的一行。本人输入账号、密码，密码不回显。**不要传入默认回答、批量输入、用管道代填或擅自跳过授权。**

**Windows PowerShell**

~~~powershell
& "$env:USERPROFILE\AgentOS\Team-Cloud.cmd"
~~~

**Mac 终端**

~~~bash
bash "$HOME/AgentOS/Team-Cloud.command"
~~~

出现复盘确认时，解释这一步并等本人输入。核对笔记数、目录、其他电脑的复盘状态。原有笔记显示 0 份或账号不匹配时停止。

- 本人同意复盘和回传时输入一次 `Y` 或 `YES`。首次移交画像、人物、项目、决策和每日复盘等笔记，校验后停用本机每日复盘，云端复盘使用个人模型，本机接收只读副本。已移交时避免重复上传。
- 本人明确只做普通同步才选 `N`。保留已有暂停、飞书与私有备份设置。不要因接入失败反复注册或重发飞书验证码。

### 3　核实并分项报告

在同一台电脑用 `Team-Cloud check` 只读核实，不触发上传或模型调用。刚设置完成时保持联网，约 10 分钟后再查，也可在网站「设置 → 同步范围」核对本机回执。

**Windows PowerShell**

~~~powershell
& "$env:USERPROFILE\AgentOS\Team-Cloud.cmd" check
~~~

**Mac 终端**

~~~bash
bash "$HOME/AgentOS/Team-Cloud.command" check
~~~

- `SETUP CONFIGURED` 表示已配置。只有 `CHECK OK` 才能报告近期整轮同步、复盘开关和回传校验全部通过。它无法证明未来每次模型调用都会成功。
- `SYNC ONLY` 只核对普通同步。遇到 `SETUP INCOMPLETE` 或 `CHECK INCOMPLETE`，说明具体缺项。缺模型就提醒本人保存并补开，等待同步就说明等待条件。不要把未核实写成成功。
- 最后只报告本机更新结果与提交、本机最近同步成功时间、复盘开关、回传校验及剩余步骤。未检查就写「未验证」。报告中不得包含密钥、验证码或私人资料。

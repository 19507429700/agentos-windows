# AgentOS 成员操作｜自己动手

**记住两个入口就够了。** `Team-Update` 更新本机程序，`Team-Cloud` 接入自己的云端账号。平时只运行前一个。只更新、不上云也可以。

| 我的情况 | 今天怎么做 |
| --- | --- |
| 找不到入口、还用很早的版本，或更新提示有未提交的个人笔记 | 选 A，成功后已完成本地更新 |
| 已有可用的更新入口 | 选 B，成功后就可以关闭窗口 |
| 还没绑定这台电脑，或要补开复盘和回传 | 先用 A 或 B 更新一次，再做 C。已更新直接做 C |
| 只在网站登录过 | 电脑仍需本人接入，按上一行做 |

适用于已用 Git 安装在本人用户目录下 `AgentOS` 的团队版。**在自己的电脑任选一个终端，只复制对应系统的一行，不用切换文件夹，不进服务器。** 更新时需能访问 GitHub。全新安装、ZIP、纯本地独立版和其他目录请先核对安装方式。已有独立管理员同步任务的电脑不要重复绑定。

## A　旧版先补齐两个入口，只需一次

下面这行从团队原仓库取最新程序，核对后合并进原目录。无需下载附件，也不依赖旧电脑里有更新文件。成功后**跳过 B**。

**Windows PowerShell**

~~~powershell
$t="$env:TEMP\AgentOS-$(New-Guid)"; git -c http.version=HTTP/1.1 clone -q --single-branch -b main https://github.com/19507429700/agentos-windows.git $t; if ($LASTEXITCODE -eq 0) { & "$t\Team-Update.cmd" bootstrap }
~~~

**Mac 终端**

~~~bash
t=$(mktemp -d) && git -c http.version=HTTP/1.1 clone -q --single-branch -b main https://github.com/19507429700/agentos-mac.git "$t" && bash "$t/Team-Update.command" bootstrap
~~~

`clone` 取临时副本，`-q` 减少输出，`--single-branch -b main` 只取正式分支。HTTP/1.1 仅本次生效。Windows 用随机名字，Mac 用 `mktemp` 创建临时目录。下载成功才执行 `bootstrap`，用临时副本补齐原安装，保留个人笔记与配置。

## B　日常更新

从原仓库检查并更新本机程序，不上传资料、不打开新权限。已绑定的电脑下轮同步使用新版，不需要重新登录。飞书采集会降低频率，微信采集不变。

**Windows PowerShell**

~~~powershell
& "$env:USERPROFILE\AgentOS\Team-Update.cmd"
~~~

**Mac 终端**

~~~bash
bash "$HOME/AgentOS/Team-Update.command"
~~~

**A、B 的成功标志都是 `UPDATE OK` 和一串 Git 版本标识。** 看见 `LF will be replaced by CRLF` 只是换行提示。连接失败先检查 GitHub 网络。遇到代码改动、同名文件或冲突时保留原目录，别删除、强制覆盖或提交私人资料。没有成功标志先停下。

## C　首次接入云端或补开复盘、回传

1. 用本人账号登录 [AgentOS 网站](https://team.bitflows.cn/)，首次登录修改初始密码。**要复盘和回传，先到「设置 → 模型配置 → 个人接口设置」选择服务商、填写模型和 API Key，点「保存配置」。** 密钥从本人模型服务商的控制台获取。仅普通同步可以跳过模型设置。
2. 确认本机归档都属于自己且有权上传。首次在下方程序登录会开启同步，把已有和新增的 AI、微信、飞书对话及可匹配附件传入本人空间。已绑定会沿用原账号和范围。已有项目共享设置仍有效。
3. 在本人电脑运行对应的一行，按提示输入网站账号和密码。密码不显示是正常的。不要把密钥、密码或验证码发给别人或 AI。

**Windows PowerShell**

~~~powershell
& "$env:USERPROFILE\AgentOS\Team-Cloud.cmd"
~~~

**Mac 终端**

~~~bash
bash "$HOME/AgentOS/Team-Cloud.command"
~~~

**看到确认提示，先核对账号、目录、笔记数和其他电脑是否还在复盘。** 原来有笔记却显示 0 份时先停下。

- 要云端复盘和本地只读副本，本人输入一次 `Y` 或 `YES`。首次移交会上传画像、人物、项目、决策和每日复盘等笔记，校验后停用本机每日复盘。个人模型会处理资料节选，可能计费。不会自动新增项目共享。
- 只要普通同步，本人输入 `N`。已完成配置的电脑通常不会再次询问。暂停的同步或复盘需本人另行核对。
- 飞书机器人、飞书文档和 GitHub 私有备份都可选，已有设置会保留。普通更新无需填写飞书 App Secret。

## 怎么知道接入成功

`SETUP CONFIGURED` 表示已配置。电脑保持联网约 10 分钟，到网站「设置 → 同步范围」看这台电脑的最近成功时间。也可以在刚才的终端给同一个入口加 `check`，只读核对，不重新上传、不调用模型。

**Windows PowerShell**

~~~powershell
& "$env:USERPROFILE\AgentOS\Team-Cloud.cmd" check
~~~

**Mac 终端**

~~~bash
bash "$HOME/AgentOS/Team-Cloud.command" check
~~~

| 输出 | 下一步 |
| --- | --- |
| `CHECK OK` | 最近整轮同步、复盘开关和笔记副本校验都已通过 |
| `SYNC ONLY` | 只同步时核对最近成功时间即可。要补开复盘，回到 C |
| `SETUP INCOMPLETE` | 按提示补齐个人模型等缺项，再运行 C，普通同步可能已启动 |
| `CHECK INCOMPLETE` | 查看哪项未完成。刚接入先等下一轮，仍有问题保留脱敏提示，不要反复绑定 |

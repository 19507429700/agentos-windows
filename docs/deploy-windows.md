> 本页用于本机安装。已安装的团队成员看[单行接入与更新](member-setup.md)。日常只用 `Team-Update`，无需重装。

# AgentOS 部署指南：Windows

写于 2026-11-09。第一到十二步 2026-11-09 已在一台真的 Windows 电脑上从头跑通；
第十三、十四步（微信聊天、公众号文章）2026-11-10 新加：读库的代码在 Mac 的真实微信库上对照验证过，**取钥匙那一步要在 Windows 上实测**。
哪一步卡住了，把屏幕上的报错原样记下来（见最后的「测试记录」）。

---

## 先看懂：它在 Windows 上怎么跑

- 整套系统直接跑在 Windows 上，**不用装 Linux、不用虚拟机**。手机上装飞书当遥控器，手机那头什么都不用装。
- 用到的软件：Python（跑脚本）、Git（拿代码、备份）、LibreOffice（出 Word / PDF），加上一个「底座」。
- **底座**就是真正干活的 AI，三选一：
  - **A. Claude 订阅**：效果最好，国内要代理；
  - **B. Claude Code + 其他公司的接口**（DeepSeek 等）：国内直连，不用代理，按用量付费；
  - **C. WorkBuddy**（腾讯的 CodeBuddy Code）：国内直连。
- 定时任务（采集、复盘、备份）和飞书机器人，都放在 Windows 自带的「**任务计划程序**」里，开机登录后自动在后台运行，不弹窗口。
- **微信聊天、公众号文章是可选的**（第十三、十四步）：只读你自己电脑上的微信聊天记录，不发消息。不需要的话做完第十二步就够了。

**大概要多久**：第一次装 1.5～2.5 小时。其中装软件 20 分钟，飞书后台点权限 30～60 分钟。

### 和 Mac 版在安全上的一个区别（要知道）

Mac 版专门建了一个 agentos 账号给 AI 用，AI **在系统层面**就读不到你的钥匙。Windows 上这样做太麻烦，所以这一版 **AI 和你用同一个 Windows 账号**，靠下面几道限制护住钥匙：
- 钥匙都放在 `C:\Users\你的用户名\.agentos`，**权限规则禁止 AI 读这个文件夹**，也禁止它读 Claude、CodeBuddy、Git 的登录信息，以及微信的钥匙（`.wechat-cli`）和微信的数据文件夹；讯飞录音笔的授权也存在 `.agentos` 里；
- AI 能运行的命令只有「搜索」和「出文件」两个，出文件只能读项目文件夹里的文件；
- AI 不能改代码、不能改自己的规则；
- 对外发邮件，照样要你在飞书卡片上点「发送」。

---

## 第零步：准备

**电脑**
- Windows 10（较新的版本）或 Windows 11；
- 电脑要**一直开着、插着电**，安装脚本会帮你把「插电时睡眠」关掉。

**账号和钥匙**（提前准备好，**不要发在任何聊天里**）
- **底座**（三选一）：
  - A：Claude Pro 或 Max 订阅，加上代理软件；
  - B：比如 DeepSeek 开放平台的 API 密钥（充一点钱），再看一下它文档里「Anthropic API」那一页写的**接口地址**和**模型名**；
  - C：腾讯 CodeBuddy 的 API 密钥，在 https://copilot.tencent.com/profile/ 生成。
- **飞书**：能进飞书开放平台（open.feishu.cn），建「企业自建应用」。
- **邮箱**：QQ 邮箱或 163 邮箱的 **IMAP 授权码**（在邮箱网页版「设置」里开启 IMAP 后生成，不是登录密码）。
- **GitHub**：能看到模板仓库 `19507429700/agentos-windows`；再在**自己的** GitHub 上建一个空的私有仓库 `my-agentos-windows`（建的时候什么都不勾），用来备份知识库。

> **怎么打开 PowerShell**：开始菜单搜「PowerShell」，点开就行（不用管理员）。下面所有命令都在这里运行。
> **怎么粘贴**：在 PowerShell 窗口里点右键。

---

## 第一步：装软件

**已经装过的可以跳过。** 先查一下：

```powershell
py --version
```

```powershell
git --version
```

```powershell
Test-Path "C:\Program Files\LibreOffice\program\soffice.exe"
```

- Python 显示 3.10 到 3.14 都行（最低 3.9），Git 能显示版本号就行，LibreOffice 显示 `True` 就是装过了；
- **`py --version` 报错**（比如 `Unable to create process using ...`）：说明默认的那个 Python 坏了。运行 `py -0p` 看看电脑上还有哪些 Python，挑一个能用的设成默认（下面以 3.12 为例），关掉 PowerShell 重新打开再查：

```powershell
[Environment]::SetEnvironmentVariable("PY_PYTHON", "3.12", "User")
```

```powershell
[Environment]::SetEnvironmentVariable("PY_PYTHON3", "3.12", "User")
```

（两条都要设：第二条管的是 `py` 遇到「python3」时用哪个版本。）

缺哪个装哪个。一条一条运行，每条装完再下一条（可能弹窗问「是否允许更改」，点「是」；LibreOffice 比较大，要下载几分钟）：

```powershell
winget install -e --id Python.Python.3.12
```

```powershell
winget install -e --id Git.Git
```

```powershell
winget install -e --id TheDocumentFoundation.LibreOffice
```

装完**关掉 PowerShell，重新打开一个**（新装的软件要重新打开才找得到）。检查一下：

```powershell
py --version
```

```powershell
git --version
```

都能显示版本号就对了。

> 提示 `winget` 找不到：在微软商店里搜「应用安装程序」装上；或者去官网手动下载安装 Python（安装时勾上「Add python.exe to PATH」）、Git、LibreOffice。
> LibreOffice 用 winget 下载太慢：去清华镜像 `https://mirrors.tuna.tsinghua.edu.cn/libreoffice/libreoffice/stable/` → 最新版本号 → `win` → `x86_64`，下载 `Win_x86-64.msi` 结尾的那个，双击安装，不要改安装位置。

---

## 第二步：拿代码，设好两个仓库

这一步做三件事：
1. **把代码下载到这台电脑**；
2. **记住以后从哪里拉更新**：模板仓库 `19507429700/agentos-windows`，在这台电脑上叫 `upstream`（更新来源）；
3. **设好知识库备份到哪里**：你自己的私有仓库 `my-agentos-windows`，在这台电脑上叫 `origin`（备份去向）。每天 03:00 把画像、人物页、复盘推上去，电脑坏了也不丢。

**第 3 件是可选的。** 只是试用、不需要云端备份的话，做完「改名为 upstream」那一条就可以直接去第三步，**不用建空仓库**；安装脚本发现没有备份仓库，就不装每天的备份任务。
（就算忘了改名，备份脚本发现备份地址还是模板仓库，也会拒绝备份，不会把你的知识库推进模板。）

拿代码（第一次会弹出 GitHub 登录窗口，用浏览器登录就行）：

```powershell
git clone https://github.com/19507429700/agentos-windows.git $HOME\AgentOS
```

进入项目文件夹（**后面所有命令都在这个文件夹里运行**；重新打开 PowerShell 后要再进一次）：

```powershell
cd $HOME\AgentOS
```

把模板改名为 `upstream`：

```powershell
git remote rename origin upstream
```

**要备份的话**，把你自己的仓库设成 `origin`（先在 GitHub 上建好空的私有仓库 `my-agentos-windows`，建的时候什么都不勾）。**把下面网址里的「你的GitHub用户名」换成你的用户名**（只换这几个字，别的不动）：

```powershell
git remote add origin https://github.com/你的GitHub用户名/my-agentos-windows.git
```

> 比如用户名是 19507429700，就是 `https://github.com/19507429700/my-agentos-windows.git`。

推上去，再检查一下：

```powershell
git push -u origin main
```

```powershell
git remote -v
```

应该看到 `origin` 指向你自己的仓库，`upstream` 指向模板。

设一下提交时用的名字（随便填）：

```powershell
git config --global user.name "AgentOS"; git config --global user.email "agentos@localhost"
```

---

## 第三步：第一次运行安装脚本

```powershell
powershell -ExecutionPolicy Bypass -File ops\windows\install.ps1
```

第一次运行会：
- 建好 `C:\Users\你的用户名\.agentos`，里面有三个空白配置：`bridge.env`（飞书）、`mail.env`（邮箱）、`agent.env`（底座）；
- 建一个专用的 Python 环境，装好飞书 SDK 和读 PDF 的工具；
- 设置 Python 默认用 UTF-8、插电不睡眠；
- 装定时任务。

**第一次跑完，看到这些都是正常的：**
- `用 py -3.12 建专用环境`（或别的版本）：它会自动挑一个能用的 Python，坏掉的会跳过；
- 好几行「**跳过……**」：钥匙都还没填，后面每填好一种就再运行一次本脚本，会自动补装；
- `✅ AgentOS-extract-text`：提取文字的任务，不用钥匙，第一次就装上了；
- `✅ AgentOS-push-kb`：第二步设了自己的备份仓库才会有；没设就是「跳过知识库备份」；
- `⚠️ 底座 claude 还没装`：第四步才装，正常；
- `Git 的 bash：……\bin\bash.exe`：找到了 Git，Claude Code 要用它。如果是「⚠️ 没找到 Git 自带的 bash.exe」，按它的提示处理，或者把这一行发给我。

只要**没有红色的报错**，就可以往下走。

装完**关掉 PowerShell 再重新打开**，然后 `cd $HOME\AgentOS`。

> 安装脚本默认从清华镜像装 Python 包，国内不用另外设置。装包失败的话，多半是网络问题，换个来源重跑：先运行 `$env:AGENTOS_PIP_INDEX="https://mirrors.aliyun.com/pypi/simple"`，再运行安装脚本。在国外用官方源更快：把地址换成 `https://pypi.org/simple`。

---

## 第四步：装底座、填钥匙（三选一）

填钥匙都用 `py ops\set_key.py`，**不用记事本**：粘贴、回车，最后显示「✅ 已填好」就行。令牌、密钥粘贴时**屏幕上不显示，是正常的**。

### A. Claude 订阅

先让 PowerShell 走代理（端口换成你代理软件的，Clash 常见 7890）：

```powershell
$env:HTTPS_PROXY="http://127.0.0.1:7890"; $env:HTTP_PROXY=$env:HTTPS_PROXY
```

装 Claude Code：

```powershell
irm https://claude.ai/install.ps1 | iex
```

装完关掉 PowerShell 重新打开，`cd $HOME\AgentOS`，再设一次上面的代理，然后生成令牌：

```powershell
claude setup-token
```

浏览器登录 Claude、同意，PowerShell 里会打印 `sk-ant-oat01-` 开头的令牌，复制下来：

```powershell
py ops\set_key.py agent CLAUDE_CODE_OAUTH_TOKEN
```

让机器人和定时任务也走代理：

```powershell
Set-Content $HOME\.agentos\proxy "http://127.0.0.1:7890"
```

### B. Claude Code + 其他公司的接口（以 DeepSeek 为例）

装 Claude Code。国内直连官方脚本可能装不上，就用国内镜像经 npm 装：

```powershell
winget install -e --id OpenJS.NodeJS.LTS
```

关掉 PowerShell 重新打开，`cd $HOME\AgentOS`。

**先允许运行脚本（只需要做一次）。** Windows 默认禁止运行脚本，不改的话，下面的 `npm` 会报「**无法加载文件 ……npm.ps1，因为在此系统上禁止运行脚本**」：

```powershell
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```

（问你是否更改时输入 `Y` 回车；没问就是已经改好了。）然后设国内镜像、装 Claude Code：

```powershell
npm config set registry https://registry.npmmirror.com
```

```powershell
npm install -g @anthropic-ai/claude-code
```

装完检查（能显示版本号就装好了）：

```powershell
claude --version
```

> 中间出现几行黄色的 `npm warn install-scripts`，是警告不是错误，`claude --version` 能显示版本号就不用管。

填接口地址、模型名、密钥（地址和模型名**以厂商文档为准**，DeepSeek 看文档里「Anthropic API」那一页）：

```powershell
py ops\set_key.py agent ANTHROPIC_BASE_URL https://api.deepseek.com/anthropic
```

```powershell
py ops\set_key.py agent ANTHROPIC_MODEL 'deepseek-flash[1m]'
```

（DeepSeek 推荐用 `deepseek-flash`：便宜，而且能看图片。`[1m]` 是告诉 Claude Code「上下文有 100 万字」，照 DeepSeek 文档写；**两边的单引号要带上**，不然 PowerShell 会把方括号当成别的意思。用别家的接口，就换成那家文档写的模型名。）

```powershell
py ops\set_key.py agent ANTHROPIC_AUTH_TOKEN
```

（最后这条会让你粘贴 API 密钥。）`CLAUDE_CODE_OAUTH_TOKEN` 那一项留空。

### C. WorkBuddy（CodeBuddy Code）

装 CodeBuddy Code：

```powershell
irm https://www.codebuddy.cn/cli/install.ps1 | iex
```

（装不上的话，按 B 的办法装好 Node.js、允许运行脚本、设好国内镜像，然后 `npm install -g @tencent-ai/codebuddy-code`。）
（报「禁止运行脚本」：先运行 B 里的 `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`。）

关掉 PowerShell 重新打开，`cd $HOME\AgentOS`，然后：

```powershell
py ops\set_key.py agent AGENT_ENGINE codebuddy
```

```powershell
py ops\set_key.py agent CODEBUDDY_API_KEY
```

CodeBuddy 官方文档说「不开界面运行时要加 `-y`（跳过所有权限检查）」。我们**故意没加**，加了就等于拆掉上面说的那几道限制。2026-11-09 在 Windows 上实测：不加 `-y` 也能读文件、运行搜索，钥匙文件读不到（`py ops\check_agent.py --deep` 三项全过）。如果以后报权限相关的错，把报错记下来，**不要自己加 `-y`**。

### 检查底座通了没有

```powershell
py ops\check_agent.py
```

看到 `Agent 回复：OK` 就通了。报错的话看最后几行：
- `OAuth token revoked`、`401`、`authenticate`：钥匙不对，重新填；
- `连不上`、`timeout`、`ECONNRESET`：网络或代理的问题；
- `找不到 claude 命令` / `找不到 codebuddy 命令`：底座没装好，重新打开 PowerShell 再试，还不行就重装；
- `Git`、`bash`：Claude Code 在 Windows 上要用 Git，确认第一步装了 Git。

---

## 第五步：飞书应用（第一部分）

**【模型 API Key 和飞书 App Secret 不同，不能混填】**

模型 API Key 从本人使用的模型服务商控制台获取，飞书 App Secret 从[飞书开放平台](https://open.feishu.cn/app)对应的企业自建应用获取。密钥由本人填写，不要发给他人或 AI。

飞书开放平台 → 创建「企业自建应用」：
- 添加「**机器人**」能力；
- 权限管理里开（**应用身份**）：`im:message.p2p_msg:readonly`、`im:message:send_as_bot`、`im:resource`、`im:message:readonly`（最后这个用来下载你发给机器人的图片和文件，漏了会报「下载附件失败：99991672 Access denied」）；
- 在「基础信息 → 凭证与基础信息」查看 **App ID** 和 **App Secret**，供下一步使用。

> **如果你的 Mac 上也在跑 AgentOS**：这里要**另建一个新应用**（比如叫 agentos-win），不要和 Mac 共用一个机器人。两台电脑连着同一个机器人，飞书会把消息随机交给其中一台。

---

## 第六步：填飞书钥匙，启动机器人

```powershell
py ops\set_key.py bridge FEISHU_APP_ID
```

```powershell
py ops\set_key.py bridge FEISHU_APP_SECRET
```

再运行一次安装脚本，这次会启动飞书机器人：

```powershell
powershell -ExecutionPolicy Bypass -File ops\windows\install.ps1
```

看日志，出现 `connected to wss://` 就是连上飞书了（按 `Ctrl + C` 退出查看）：

```powershell
Get-Content $HOME\.agentos\logs\bridge.log -Tail 20 -Wait -Encoding UTF8
```

---

## 第七步：飞书应用（第二部分）——必须在第六步连上之后

- 事件与回调 → 订阅方式选「**使用长连接接收事件**」→ 添加事件 `im.message.receive_v1`；
- 回调配置 → 同样选长连接 → 添加「**卡片回传交互**」（发邮件前的确认卡片要用）；
- 创建版本并发布。

---

## 第八步：绑定你自己

在手机飞书里搜到这个机器人，随便发一句，它会回一个 `open_id`（`ou_` 开头）。填进去，再运行一次安装脚本：

```powershell
py ops\set_key.py bridge OWNER_OPEN_ID
```

```powershell
powershell -ExecutionPolicy Bypass -File ops\windows\install.ps1
```

之后机器人只响应你本人。**发一句「介绍一下你能做什么」，一两分钟内有回复，最核心的部分就通了。**

---

## 第九步：飞书采集（读你的聊天、文档、日程）

开放平台 → 权限管理，开下面这些（**用户身份**）：
`offline_access`、`im:message:readonly`、`im:message.p2p_msg:get_as_user`、`im:message.group_msg:get_as_user`、`im:chat:readonly`、`search:message`、`contact:user.base:readonly`、`contact:contact.base:readonly`、`docx:document:readonly`、`wiki:wiki:readonly`、`calendar:calendar:readonly`、`minutes:minutes.transcript:export`、`docs:document.media:download`、`sheets:spreadsheet:readonly`、`bitable:app:readonly`、`drive:drive:readonly`、`docx:document`、`docx:document.block:convert`、`docs:document.media:upload`

最后三项是让机器人能**建飞书文档、往里补内容**（见本步最后）；不想用这个功能可以不开，其他功能照常。

安全设置 → 重定向 URL 加：`http://localhost:18080/feishu/callback`。发布新版本，审批通过后授权（会自动打开浏览器，登录、点「授权」）：

```powershell
py ops\feishu_auth.py
```

再运行一次安装脚本，装上飞书采集：

```powershell
powershell -ExecutionPolicy Bypass -File ops\windows\install.ps1
```

> 以后每次新开权限，审批通过后都要**重新运行 `feishu_auth.py`**，新权限才生效。

### 可选　接入飞书

普通资料同步、云端复盘、本地回传和微信采集都可以跳过本节。**已迁移成功的成员无需重做。** 客户端 3.2.5 默认保留原有设置。要迁移本机机器人，请在绑定后按[单独选配](member-setup.md#单独选配)运行 `Team-Cloud.cmd bot`。 打开网站「设置 → 飞书通知」，看到「已验证本人接收身份」就跳过下面 4 步。验证后才能点「飞书云文档 → 连接个人飞书」。

1. **找应用凭据。** 应用管理员或有权限的开发者用本人企业账号登录[飞书开放平台](https://open.feishu.cn/app)，选对应的企业自建应用，进「基础信息 → 凭证与基础信息」查看 App ID 和 App Secret。找不到请联系负责人协助，不要互发密钥、发给 AI 或截图。
2. **找自己的 Open ID。** 在[飞书 API 调试台](https://open.feishu.cn/api-explorer)选同一应用，找带 `user_id_type` 的接口，在「查询参数」选 `open_id` →「复制 open_id」→ 选本人 →「复制成员 ID」。应以 `ou_` 开头，换应用后会变。[查看飞书图解](https://open.feishu.cn/document/faq/trouble-shooting/how-to-obtain-openid)
3. **先保存。** 在网站「我的机器人」填 App ID，展开「机器人凭据与任务通知」，填 App Secret 和本人 Open ID。同一应用已加密保存的 App Secret 请留空。勾选「启用我的飞书任务通知」，点「保存个人配置」。
4. **再验证。** 在「确认手机接收身份」点一次「发送绑定验证码到飞书」。本人在 10 分钟内将手机飞书收到的 8 位验证码填回网站，点「验证并启用通知」。

**按需开启以下功能，二者独立。**

- **在线读云文档。** 只有这项需要添加网站回调地址。负责人开通对应的用户身份权限，在「安全设置 → 重定向 URL」新增并保存 `https://team.bitflows.cn/`，保留本机地址 `http://localhost:18080/feishu/callback`。同一 App ID 只配一次，独立应用各配一次。成员各自点「飞书云文档 → 连接个人飞书」并授权，看到「已连接」即可。只读无需勾选写入。报错 `20029` 时核对应用和末尾斜杠。
- **云端飞书问答**需要个人模型。确认同一应用的本机接收端已停用后，勾选「启用我的云端飞书问答」，选择范围、确认停用和计费授权，点「保存云端问答设置」。已启用就不用再切换。

**验证失败**时先核对应用、权限和本人身份，不要反复发码、重装或重新上传资料。同一企业共用飞书月额度，遇到 `99991403` 等待额度恢复。

**飞书采集频率**　每 10 分钟仅做本机检查。实际采集一般间隔 4 小时，空闲最长 12 小时，有变更提示时最快 2 小时。每份本机采集状态每月最多预留 9,000 次请求，企业共用额度另算。已有预算限制继续生效。机器人收消息、微信和普通同步频率保持原样。

### 在本机用机器人写飞书文档

**写飞书文档**（开了最后三项就能用，不用另外装）：在飞书里说「建一个飞书文档，写上……」「往那篇文档里补上……」，AI 写好内容，机器人**以你本人身份**建在你的飞书云盘里，把链接发给你。

- 试一下：手机飞书发「建一个飞书文档，标题叫测试，写三条今天的待办」，过一会儿收到「📄 已建好飞书文档《测试》：链接」；再发「往测试那篇里补一条：明天下午开会」，收到「📄 已把内容补进《测试》」。
- 想建在某个文件夹里（不设就建在「我的空间」根目录）：浏览器打开那个文件夹，复制网址里 `/folder/` 后面那串字符，运行 `py ops\set_key.py bridge FEISHU_DOC_FOLDER 那串字符`，再 `py ops\deploy.py` 重启机器人。
- 只往**机器人自己建的**文档里补内容，而且只加在末尾；你或别人原有的文档不会去改。新文档默认只有你能看，要给别人看在飞书里自己分享。
- 正文里的图片（飞书文档、微信、收件箱里下载过的）会传进文档；网上的图片换成链接。
- 收到「像是缺写文档的权限」：最后三项没开，或者开了没重新运行 `feishu_auth.py`。

---

## 第十步：邮箱（可以换邮箱）

**用哪个邮箱都行**，QQ 邮箱、网易 163 邮箱都支持。和 Mac 上用的不是同一个也没关系，只是各自的复盘里只有各自邮箱的邮件。下面按你用的邮箱，**选一组**照着做。

### 先拿授权码（不是登录密码）

- **QQ 邮箱**：网页登录 QQ 邮箱 →「设置」→「账号」（新版界面在「账号与安全」）→ 找到「POP3/IMAP/SMTP 服务」→ 开启「IMAP/SMTP 服务」→ 按提示发短信验证 → 页面显示一串授权码，复制下来。
- **网易 163 邮箱**：网页登录 163 邮箱 → 上方「设置」→「POP3/SMTP/IMAP」→ 开启「IMAP/SMTP 服务」→ 按提示发短信验证 → 页面显示一串授权码（**只显示一次**），复制下来。

### 用 QQ 邮箱，运行这一组

```powershell
py ops\set_key.py mail MAIL_IMAP_HOST imap.qq.com
```

```powershell
py ops\set_key.py mail MAIL_USER 这里换成你的QQ邮箱地址
```

```powershell
py ops\set_key.py mail MAIL_PASSWORD
```

### 用网易 163 邮箱，运行这一组

```powershell
py ops\set_key.py mail MAIL_IMAP_HOST imap.163.com
```

```powershell
py ops\set_key.py mail MAIL_USER 这里换成你的163邮箱地址
```

```powershell
py ops\set_key.py mail MAIL_PASSWORD
```

（每组最后一条会让你粘贴授权码，屏幕上不显示，是正常的。邮箱地址只换中文那几个字，比如 `py ops\set_key.py mail MAIL_USER abc@163.com`。）

> 想换邮箱：按另一组再运行一遍，新的会覆盖旧的；然后重跑下面的安装脚本。
> 网易邮箱登录时要先报上客户端的名字，不然会报「Unsafe Login」，采集脚本已经处理好了。

再运行一次安装脚本，它会先测试能不能登录邮箱，再装上邮件采集：

```powershell
powershell -ExecutionPolicy Bypass -File ops\windows\install.ps1
```

**检查定时任务**：开始菜单搜「任务计划程序」→ 左边点「任务计划程序库」，应该能看到这几个：
- `AgentOS-Bridge`（飞书机器人，状态「正在运行」）；
- `AgentOS-collect-mail`、`AgentOS-collect-feishu`、`AgentOS-extract-text`（每 10 分钟唤醒，飞书实际采集间隔见第九步）。
- `AgentOS-daily-review`（每天 23:00）、`AgentOS-push-kb`（每天 03:00）。

---

## 第十一步（可选）：告警

两样东西，管两种不同的「出事」，可以只做一样：

| | 什么时候起作用 | 怎么通知你 | 花费 |
|---|---|---|---|
| **PushPlus** | 电脑开着、某个任务出错时 | 告警和每晚复盘，除了飞书，再推一份到你**微信** | 实名认证约 **10 元**（一次性） |
| **healthchecks.io** | 电脑关机、睡着、断网，自己发不出消息时 | 由它的服务器给你发**邮件** | 免费 |

### 11.1 PushPlus：告警和复盘也推到微信（要花约 10 元）

1. 手机或电脑打开 https://www.pushplus.plus ，**微信扫码登录**（会让你关注它的公众号，消息就从这个公众号发给你）。
2. 按提示做**实名认证**，要付约 **10 元**（一次性，以网站当时的价格为准）。不实名发不出消息。
3. 在个人中心（「一对一推送」那里）复制你的 **token**，是一串字母数字。
4. 在项目文件夹里运行，粘贴 token 后回车（屏幕上不显示，正常）：

```powershell
py ops\set_key.py bridge PUSHPLUS_TOKEN
```

5. 测试：

```powershell
py ops\notify.py --test
```

看到 `飞书：✅ 已发出` 和 `微信：✅ 已发出`，手机飞书和微信各收到一条「AgentOS 测试通知」就成了。微信那行是 ❌ 的话，多半是 token 复制错了或还没实名。

不用重跑安装脚本，下一次告警、下一次复盘就会同时推到微信。

### 11.2 healthchecks.io：电脑关机、断网时发邮件提醒（免费）

原理是「打卡」：每个定时任务成功跑完，就访问一次你在网站上建的地址，报一声「还活着」，不带任何内容。超过约定时间没打卡，网站就给你发邮件。

1. 打开 https://healthchecks.io ，用邮箱注册（提醒邮件就发到这个邮箱）。
2. 点 **Add Check**，每个任务建一个检查，名字随便起（建议和任务同名），时间这样设：

| 任务 | 填进配置的名字 | Period（多久打一次卡） | Grace（多等多久才报警） |
|---|---|---|---|
| 邮件采集 | `HC_COLLECT_MAIL` | 10 分钟 | 1 小时 |
| 飞书采集 | `HC_COLLECT_FEISHU` | 10 分钟 | 1 小时 |
| 提取文字 | `HC_EXTRACT_TEXT` | 10 分钟 | 1 小时 |
| 每日复盘 | `HC_DAILY_REVIEW` | 1 天 | 3 小时 |
| 知识库备份 | `HC_PUSH_KB` | 1 天 | 3 小时 |
| 微信采集（做了第十三步才有） | `HC_COLLECT_WECHAT` | 10 分钟 | 1 小时 |
| 公众号抓取（做了第十四步才有） | `HC_FETCH_WECHAT_ARTICLES` | 10 分钟 | 1 小时 |
| 讯飞录音采集（做了第十五步才有） | `HC_COLLECT_IFLYREC` | 10 分钟 | 1 小时 |

Grace 留宽一点，是为了偶尔慢一两轮、网络抖一下不误报。不想建这么多，至少建**邮件采集**一个：它每 10 分钟都跑，电脑一停它就会报。

3. 每建好一个，复制它的打卡地址（`https://hc-ping.com/` 开头），填进配置，一个任务一条：

```powershell
py ops\set_key.py healthchecks HC_COLLECT_MAIL https://hc-ping.com/这里换成你的地址
```

其他任务把 `HC_COLLECT_MAIL` 换成上表里对应的名字，地址换成对应那个检查的地址。

4. 测试：不用重跑安装脚本。等十来分钟，网站上那几个检查从灰色变成**绿色**（Up），就说明打卡通了。每天一次的复盘和备份，要等它们第一次跑完才会变绿。
5. 真出事时：电脑关机、睡着或断网超过 Grace 时间，邮箱会收到一封标题带「DOWN」的邮件；电脑恢复后再收到一封「UP」。

注意：免费账号最多 20 个检查，上面 8 个够用。

---

## 第十二步：验收

1. 手机飞书发「介绍一下你能做什么」，有回复；
2. 发自我介绍、常打交道的人、正在跟的项目，说「整理进我的画像、人物页和项目页」；
3. 问「这周我和某某聊了什么」，每条结论后面有出处；
4. 让它「出一份 Word」，飞书里收到文件，中文不是方框；
5. 发一张带字的截图给机器人，十几分钟后问它截图里的字，能搜到；
6. 当晚 23:00 收到复盘。等不及的话手动跑一次：

```powershell
py ops\daily_review.py
```

7. 手动备份一次，再去 GitHub 上你自己的仓库里看看有没有「知识库备份」：

```powershell
py ops\push_kb.py
```

---

## 第十三步（可选）：微信聊天记录

做完这一步，AI 能读你微信里的私聊和你选的几个群：每 10 分钟把新消息存进 `spaces\me\raw\wechat\`，问它「今天微信里谁找我了」能带出处回答，每晚的复盘也会算上微信。

**先知道这几件事：**
- **只读不发**：只读这台电脑上已经同步下来的聊天记录，不发消息、不改微信的任何东西。读不到手机上有、电脑上没同步的历史。
- **个人自用**：读的是你自己电脑上、你自己的微信。
- **同一个微信同一时间一般只能在一台电脑上登录**：如果你的 Mac 也在采这个微信，Windows 上登录后 Mac 的微信会被挤下线，Mac 那边就采不到了。先想好以后让哪台电脑负责读微信。
- 微信要 **4.0 以上**（「设置 → 关于微信」看版本号），取钥匙时电脑上**登录着、开着**。
- 微信**退出登录、或者更新版本**之后，钥匙可能失效，重跑一次 13.2 就行。

### 13.1 拉更新

在项目文件夹里：

```powershell
git pull --no-rebase --no-edit upstream main
```

`--no-rebase` 的意思：你这边有知识库备份的提交、模板也有新提交时，用「合并」的方式把两边接起来（不加的话新版 git 会报「Need to specify how to reconcile divergent branches」）。`--no-edit` 的意思：你这边有自己的提交（比如每天 03:00 的知识库备份）时，拉更新要把两边合并，git 会自动写好合并说明，不再弹出编辑器。万一还是进了一个满屏 `~` 的编辑器，按 `Esc`，输入 `:wq`，回车就出来了。

### 13.2 取微信的钥匙

微信的聊天库是加密的，先从正在运行的微信里把钥匙取出来，存成一个文件。项目里带了取钥匙的工具，**微信开着、登录着**，用**管理员身份**开一个 PowerShell（开始菜单找到 PowerShell，右键「以管理员身份运行」），进到项目文件夹，运行：

```powershell
py .claude\skills\wechat-key\scripts\get_key.py
```

- 看到 `24/24 salts 找到密钥`（数字是你的数据库个数）就成了，钥匙写到了 `%USERPROFILE%\.wechat-cli\all_keys.json`。**然后关掉这个管理员窗口**，回到普通 PowerShell 做 13.3（在管理员窗口里跑安装脚本，装出来的定时任务以后普通窗口改不了，会报「拒绝访问」）。
- 取钥匙前，最好先让这个微信**收过一条语音**（让别人发一条，或者自己给文件传输助手发一条）。语音的音频存在单独的库里，第一次收到语音才建这个库；库还没建时取的钥匙里就没有它，之后语音全都转不了文字。
- `未检测到 Weixin.exe`：微信没开或没登录，开起来登录上再跑。
- `无法打开进程`：没用管理员身份运行，右键 PowerShell 重开一次。
- `没找到微信数据目录`：把你的 `db_storage` 路径跟在命令后面（「设置 → 文件管理」能看到微信文件夹，一般在 `文档\xwechat_files`）：

```powershell
py .claude\skills\wechat-key\scripts\get_key.py "C:\Users\你的用户名\Documents\xwechat_files\wxid_xxx\db_storage"
```

> 取钥匙要读微信进程的内存，所以这一步要管理员身份、微信开着。取完就不用了：以后读聊天记录不需要管理员、也不需要微信开着。钥匙文件只存在你自己电脑上，别提交进 Git、别发给别人。

### 13.3 运行一次安装脚本

它会装读微信库要用的几个包，检查能不能读出来，能读就装好两个定时任务（采微信、抓公众号文章）：

```powershell
powershell -ExecutionPolicy Bypass -File ops\windows\install.ps1
```

看「检查微信……」下面几行：
- `✅ 读得出来：N 个会话（私聊 N 个，群 N 个）`，后面有 `✅ AgentOS-collect-wechat` 和 `✅ AgentOS-fetch-wechat-articles`：成功了。
- `没找到微信的数据文件夹`：找到你的微信文件夹（「设置 → 文件管理」里能看到，一般是 `文档\xwechat_files`），把里面 `wxid_开头的文件夹\db_storage` 的完整路径告诉 AgentOS，再重跑安装脚本：

```powershell
py ops\set_key.py wechat WECHAT_DB_ROOT "C:\Users\你的用户名\Documents\xwechat_files\wxid_xxx\db_storage"
```

- `钥匙都对不上`：钥匙是别的账号的，或者微信退出登录、更新过。回 13.2 重新取。
- `⚠️ 语音库 media_0.db 没有对得上的钥匙`：取钥匙时这个微信还没收过语音。现在收一条语音，回 13.2 重新取钥匙，再重跑安装脚本。

### 13.4 选要采的群

私聊默认全采；群**只采你点名的**（群太多，全采会很乱）。先看看有哪些群：

```powershell
py ops\collect_wechat.py --groups
```

把要采的群名填进去，多个用逗号隔开；填群名里的一部分也行：

```powershell
py ops\set_key.py wechat WECHAT_GROUPS "第一个群名,第二个群名"
```

再检查一次，看「命中的群」是不是你要的那几个：

```powershell
py ops\collect_wechat.py --check
```

不用重跑安装脚本，下一次采集就按新名单来。

### 13.5 手动采一次

```powershell
py ops\collect_wechat.py
```

最后一行是 `微信采集完成：新存 N 条，涉及 N 个会话`。第一次每个会话往回采 3 天，以后只采新的。到 `spaces\me\raw\wechat\` 里能看到按日期分的文件。

然后在手机飞书里问机器人「今天微信里有谁找我」，回答里应该带 `raw/wechat/…` 的出处。

### 13.6 语音转文字（自动，不用另外操作）

13.3 跑安装脚本时，会顺带装好转写用的包、下载语音模型（约 460MB，只下一次，第一次要等几分钟）。看到 `✅ 语音转文字` 就好了。之后微信里的语音消息会在本机转成文字，写成「[语音 14秒] 转出的文字」，能搜、能进复盘。语音不上传，一条一两秒。

- **已经装好、后来才更新的**：照「日常和排错」里的「拉更新」做，再**重跑一次安装脚本**，就会补上这一项。
- **只能转电脑上有音频的语音**：电脑版微信只存了一部分语音的音频，没有音频的照旧只显示「[语音]」。
- **语音一直只有「[语音]」**：运行 `py ops\collect_wechat.py --voices`，它会列出最近几条语音能不能找到音频、能不能转。显示「media_0.db 没有对得上的钥匙」就回 13.2 重新取钥匙（取完关掉管理员窗口），再用普通 PowerShell 重跑安装脚本。
- 准不准：普通话清楚的基本对；口音重、背景吵的会有错字。
- 模型没下好（显示 `⚠️ 语音模型没下好`）：多半是网络问题，过一会儿重跑安装脚本，会接着下。
- 不想要了：`py ops\set_key.py wechat WECHAT_VOICE 0`。

### 13.7 微信图片（自动）

聊天里的图片，电脑微信上有的会解密存进 `spaces\me\raw\wechat\images\`，聊天记录里写成「[图片] 可看：…」：AI 能看图、图里的字能搜到，也能把图发到飞书。只有电脑微信上有的图才有。

- 图片一直只有「[图片]」：运行 `py ops\collect_wechat.py --images`，它会告诉你解图片的钥匙材料找到没有、最近几张图能不能解开，把输出截图发给作者。
- 不想要：`py ops\set_key.py wechat WECHAT_IMAGES 0`。
- 想采所有群：`py ops\set_key.py wechat WECHAT_GROUPS 全部`。

---

## 第十四步：公众号文章

做了第十三步就已经装好了，不用另外装东西。聊天里（私聊和你选的群）出现的公众号文章，每 10 分钟抓一次正文，存进 `spaces\me\raw\wechat\articles\`，文章里的图片也下载下来。之后问「我存过哪些公众号文章」「总结一下那篇讲 XX 的文章」，AI 能读全文。

**验收**：在微信里给自己（文件传输助手）或者任何一个会被采的聊天发一篇公众号文章，等十分钟左右（采到聊天之后才会抓），或者手动跑：

```powershell
py ops\collect_wechat.py
```

```powershell
py ops\fetch_wechat_articles.py
```

最后一行是 `抓取完成：成功 N，失败 N`。到 `spaces\me\raw\wechat\articles\` 里看有没有这篇文章。

- 只想看看有哪些文章等着抓、不真抓：`py ops\fetch_wechat_articles.py --dry-run`
- **抓失败**：多半是公众号平台临时拦了，下一轮会自动重试；一直失败的话把日志 `$HOME\.agentos\logs\fetch-wechat-articles.log` 最后几行发给我。
- 文章被删了、下架了：记成「失效」，以后不再抓，不算失败。

---

## 第十五步（可选）：讯飞录音笔

用讯飞录音笔（讯飞听见 App）录的会议和谈话，接进来后每 10 分钟把新录音的「讯飞生成的总结」和「带发言人的转写」存进 `spaces\me\raw\iflyrec\<录音日期>\`，问「今天那场会定了什么」能带出处回答，每晚的复盘也会算上。**只有文字，不存录音的声音。**

1. 在项目文件夹里运行（要先拉过更新，见下面「已经装好的：这次怎么更新」）：

```powershell
py ops\install_iflyrec.py
```

它会下载讯飞官方的只读客户端（逐个核对指纹），放进 `.agentos\iflyrec-skill\`（授权凭据放 `.agentos\iflyrec-auth\`，AI 读不到），然后给出一个讯飞的链接和用户码。

2. 在浏览器打开链接，核对用户码，用**录音笔绑定的讯飞账号**登录、点同意。窗口里会自动等，看到 `✅ 讯飞录音笔授权成功` 就好了。权限只有读录音、读转写、读总结，不会上传、修改、删除录音。
3. 再运行一次安装脚本，装上每 10 分钟的采集（任务名 `AgentOS-collect-iflyrec`）：

```powershell
powershell -ExecutionPolicy Bypass -File ops\windows\install.ps1
```

4. 想马上采、不等十分钟：

```powershell
py ops\collect_iflyrec.py
```

最后一行是 `讯飞录音采集完成：新存 N 条`，到 `spaces\me\raw\iflyrec\` 里看。第一次往回取 30 天，每轮最多 15 条；录音多的话，想一次采完可以这样跑（会久一点）：

```powershell
$env:IFLYREC_WINDOW_DAYS=3650; $env:IFLYREC_MAX_PER_RUN=200; py ops\collect_iflyrec.py
```

要知道的：
- 刚录完的要等讯飞转写好（十几分钟到一小时）才进来；2 天后还没有转写，就只存标题和总结。
- 讯飞的授权失效时，`collect-iflyrec.log` 里会写「授权失效」并告警，重跑第 1 步就行。
- 想往回取更久：`$HOME\.agentos\iflyrec.env` 里写一行 `IFLYREC_INITIAL_DAYS=90`，并删掉 `$HOME\.agentos\iflyrec_state.json` 再跑。
- 用法举例：在飞书里问「今天那两场会定了什么、谁负责」「上个月录音里提到商业化的地方都找出来」「把昨天那场会整理成会议纪要 Word」。

---

## 已经装好的：这次怎么更新（讯飞录音笔、写飞书文档）

之前已经按本教程装好、能用的，按下面做，**原来的配置、钥匙、知识库都不用动**。不用讯飞录音笔的跳过第 4 步；不用写飞书文档的跳过第 1、3 步。

1. **补开飞书权限**：第九步的权限清单新加了最后三项。到开放平台 → 你自己的应用 → 权限管理 → 开通权限，切到「用户身份权限」，搜索并勾上 `docx:document`、`docx:document.block:convert`、`docs:document.media:upload`，点「确认开通权限」。都是免审权限，开通就生效。
2. **拉更新**，在项目文件夹里：

```powershell
git pull --no-rebase --no-edit upstream main
```

3. **重新授权**：

```powershell
py ops\feishu_auth.py
```

   看到 `✅ 授权成功`，并且下面**没有** `⚠️ 以下权限没有授予` 就对了。想让文档建在某个文件夹，见第九步最后「写飞书文档」。
4. **接讯飞录音笔**：

```powershell
py ops\install_iflyrec.py
```

   打开它给的链接，登录讯飞账号点同意，等到 `✅ 讯飞录音笔授权成功`。
5. **重跑安装脚本**（装上讯飞的定时任务，同时重启机器人，让写飞书文档生效）：

```powershell
powershell -ExecutionPolicy Bypass -File ops\windows\install.ps1
```

   输出里有 `✅ AgentOS-collect-iflyrec` 和 `✅ AgentOS-Bridge` 就对了。已经装过的部分会自动跳过或原样重装，不会弄坏。
6. **验收**：按第十五步第 4 步、第九步最后「写飞书文档」里的「试一下」各试一次。配了 healthchecks 的，给讯飞采集加一个检查（11.2 表里的 `HC_COLLECT_IFLYREC`）。

---

## 日常和排错

- **日志**都在 `C:\Users\你的用户名\.agentos\logs\`：`bridge.log`（机器人）、`collect-mail.log`、`daily-review.log` 等。
  用 PowerShell 看日志要加 `-Encoding UTF8`，不然中文是乱码，比如 `Get-Content $HOME\.agentos\logs\bridge.log -Tail 50 -Encoding UTF8`；用记事本打开也可以。
- **机器人没反应**：先看 `bridge.log` 最后几行；再跑 `py ops\check_agent.py` 看底座通不通。
- **拉更新**（模板有新版本时），**每次都是这两条**：

```powershell
git pull --no-rebase --no-edit upstream main
```

```powershell
powershell -ExecutionPolicy Bypass -File ops\windows\install.ps1
```

  第二条是重跑安装脚本，可以放心重复运行：新加的 Python 包会装上，新加的定时任务会装上，飞书机器人也会重启、换上新代码。已经装好的部分原样保留，配置、钥匙、知识库都不动。你不用自己判断这次更新改了什么。
- **只重启飞书机器人**（改了 bridge.env 里的设置、机器人卡住时），这条更快：

```powershell
py ops\deploy.py
```
- **电脑重启后**：要**登录一次 Windows**，机器人和定时任务才会开始跑。
- **钥匙失效**（机器人突然不回、复盘写不出来）：回第四步重新填，再跑 `check_agent.py`。
- **安装脚本最后说「有 N 个定时任务没装上」**（或者报 `Register-ScheduledTask : 拒绝访问`）：那几个任务以前是在「管理员」PowerShell 里装的，普通 PowerShell 改不了。照脚本最后打印的命令，在「终端(管理员)」里删掉它们，再回普通 PowerShell 重跑安装脚本。脚本不会因为这个停下，其他任务照装。
- **采集日志里「新存 0 条」**：表示本轮没有新增归档。飞书任务可能仍在等待下一次采集。
- **「文档：新存 N 份，读不了 M 份」**：读不了的多半是：别人的文档没分享给你、文档已删除、云盘里上传的 PDF/Word 这类文件（不是飞书文档）。具体是哪几份、为什么，看 `collect-feishu.log` 里「读不了：标题（原因）」那几行。读不了的一天后自动再试；「N 份留到下一轮」是一次读不完，下一轮接着读。
- **讯飞录音采不到了**（`collect-iflyrec.log` 里写「授权失效」）：重跑 `py ops\install_iflyrec.py` 授权。
- **微信突然采不到了**（日志 `collect-wechat.log` 里说钥匙对不上）：微信退出登录或更新过，回第十三步 13.2 重新取钥匙，再跑 `py ops\collect_wechat.py --check`。
- **知识库**（`spaces\me\kb\`）是 AI 写的，要改就在飞书里让它改，自己改容易和备份冲突。

---

## 测试记录（请照着填，发给我）

每一步做完记一下：✅ 通过；❌ 失败 + 报错原文（截图或复制最后几行）。

- 第一步 装软件：
- 第二步 拿代码、两个仓库：
- 第三步 安装脚本第一次运行（有没有红字报错）：
- 第四步 选的哪种底座、`check_agent.py` 的结果：
- 第六步 机器人连上飞书（日志里有没有 `connected`）：
- 第八步 手机发消息有回复：
- 第九步 飞书授权、建文档和补内容各收到链接没有：
- 第十步 用的哪个邮箱、任务计划程序里的 AgentOS- 任务：
- 第十二步 出 Word 中文正常、截图里的字能搜到、复盘、备份：
- 第十三步 微信版本号、钥匙文件有没有、`--check` 的结果、采到几条：
- 第十四步 公众号文章抓到没有：
- 第十五步 讯飞授权成功没有、`collect_iflyrec.py` 存了几条：

## 可选：本地AI聊天记录（含Grok Bot）

按[本地AI对话教程](ai-chats.md)接入WorkBuddy、Claude Code、Codex及Grok Bot。已有AgentOS-collect-ai任务的用户拉取更新后沿用原任务，Grok Bot不需要额外账号授权或新任务；没有该任务时按该教程注册一次。只采本机已保存的兼容内容，不登录网页，也不代表平台全量历史。Windows有真实缓存验证，Mac候选路径仍需实机核对。

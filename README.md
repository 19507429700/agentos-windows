# AgentOS · Windows

> **电脑端 3.2.10**　首次升级或缺少入口请用[成员教程 A](docs/member-setup.md#a-旧版一次补齐)。以后日常更新只用 Team-Update。已绑定的电脑无需重新接入。网站若仍提供 3.2.8 下载，请使用本页教程。

[打开团队工作台](https://team.bitflows.cn/) · [成员接入与更新](docs/team-cloud.md) · [云端复盘和备份](docs/Cloud-notebooks.md)

**[成员手动操作](docs/member-setup.md) · [交给 AI 操作](docs/member-ai.md)**

只用网页可直接登录。已安装团队版的电脑看下表，选择一项即可。

| 场景 | 操作 |
| --- | --- |
| 缺入口、版本早于 3.2.10 或不确定 | 用[手动版 A](docs/member-setup.md)一次补齐两个文件并完成本机更新 |
| 已核实过新版，日常只更新程序 | 用[手动版 B](docs/member-setup.md)运行 `Team-Update.cmd`，无需重新绑定 |
| 接入云端或补开复盘、回传 | 完成本机更新后用[手动版 C](docs/member-setup.md)运行 `Team-Cloud.cmd` |
| 选配飞书文档、GitHub 备份或迁移机器人 | 沿用原设置无需操作。更改时按[单独选配](docs/team-cloud.md#单独选配)操作 |
| 新电脑需要本机采集 | 查看[Windows 安装指南](docs/deploy-windows.md) |

## 仅供维护本机独立版

已接入云端的成员按上方指南更新。已迁移飞书或每日复盘的电脑请勿重复启动对应的本机任务。

[本机 AI 对话采集](docs/ai-chats.md) · [本机方案](docs/plan.md)

## 它在 Windows 上怎么跑

- 直接跑在 Windows 上，不用装 Linux。手机上装飞书当遥控器。
- 代码、AI 干活的地方、采集的原文，都在项目文件夹 `C:\Users\你的用户名\AgentOS`；原文 `spaces\me\raw\` 不上传 GitHub。
- 钥匙都在 `C:\Users\你的用户名\.agentos`，权限规则禁止 AI 读它（`.claude\settings.json`）。
- 飞书机器人和定时任务在「任务计划程序」里，名字以 `AgentOS-` 开头；日志在 `.agentos\logs\`。

## 底座三选一

在 `.agentos\agent.env` 里选（详见部署文档第四步）：
- **Claude 订阅**（Claude Code + 一年期令牌，国内要代理）
- **Claude Code + 其他公司的接口**（DeepSeek 等，国内直连）
- **WorkBuddy**（腾讯的 CodeBuddy Code + API 密钥，要先实测）

## 和 Mac 版的区别

- 脚本都是 Python 和 PowerShell（Mac 版是 bash）；定时任务用「任务计划程序」（Mac 是 launchd）。
- 没有单独的 agentos 账号，AI 和你用同一个 Windows 账号，靠权限规则护住钥匙。
- 没有「运行副本」：只有一份代码，知识库直接在这里提交、备份。
- 图片识字、读 PDF 用 Windows 自带的识字功能和 pypdf（Mac 用 Vision、PDFKit）。

## 目录

```
CLAUDE.md             AI 的总规则（用 CodeBuddy 时会自动复制一份 CODEBUDDY.md）
.claude\              AI 的权限 settings.json、技能 skills\
spaces\me\kb\         知识库：profile.md、people\、projects\、daily\、decisions.md
spaces\me\raw\        采集原文，不进 Git
ops\                  飞书机器人、采集、复盘、备份、检索、出文件
ops\windows\          安装脚本 install.ps1、识字脚本 ocr.ps1
```

## 日常

- 填或改钥匙：`py ops\set_key.py <bridge|mail|agent|healthchecks> <名字> [值]`
- 检查底座：`py ops\check_agent.py`
- 重启飞书机器人：`py ops\deploy.py`
- [更新本机程序](docs/member-setup.md)　使用 `Team-Update.cmd`，仅需接入云端时运行 `Team-Cloud.cmd`。
- 手动补写某天的复盘：`py ops\daily_review.py 2026-11-09`
- 手动备份知识库：`py ops\push_kb.py`
- 离线测试：`py -m unittest ops\test_windows.py ops\test_extract_text.py ops\test_d2.py`

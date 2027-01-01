"""Interactive Windows upgrade for existing AgentOS members. No changes on git pull."""
import getpass
import json
import os
import re
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'ops'))
from team_portal.member_sync import SITE, OPTIONS, EnrollmentError, enroll, protect, validate, main as sync_main
from team_portal.sync_client import request, linked_path, files_in, FeishuCodeError


class SetupError(Exception):
    pass


REQUIRED_TOOLS = {
    'cloud-search', 'word', 'original-files', 'file-inbox', 'web-research',
    'mail-read', 'confirmed-mail-send', 'xlsx', 'pptx', 'pdf',
}


def check_tools(agent):
    missing = REQUIRED_TOOLS.difference(agent.get('capabilities') or [])
    if not agent.get('processing_receipt'):
        missing.add('processing_receipt')
    if missing:
        raise SetupError('云端未声明以下能力，已停止切换，请联系管理员升级：' + ', '.join(sorted(missing)))


def tasks(action):
    helper = ROOT / 'ops/windows/team_tasks.ps1'
    ps = Path(os.environ['SystemRoot']) / 'System32/WindowsPowerShell/v1.0/powershell.exe'
    subprocess.run([str(ps), '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File',
                    str(helper), '-Action', action], check=True, cwd=ROOT)


def bind(repo, home, ask=input, password=getpass.getpass, existing_only=False):
    raw = repo / 'spaces/me/raw'
    if not existing_only and not raw.is_dir():
        raise SetupError('未找到本机归档。请先检查 AgentOS-collect-ai 等采集任务是否在此安装目录运行。')
    binding = home / 'binding.dat'
    home.mkdir(exist_ok=True, parents=True)
    if binding.exists():
        p = json.loads(protect(binding.read_bytes(), True))
        if Path(p['roots']['raw']) != raw:
            raise SetupError('这台电脑已有其他归档或演示目录绑定。请在原同步包用 scope.cmd 切到当前归档，避免串号。')
        if not existing_only:
            validate(raw, p['sources'])
        print('沿用已有绑定和范围',p['user_id'],p['sources'])
    else:
        if existing_only:
            raise SetupError('尚无绑定，不能切回。')
        validate(raw, OPTIONS)
        found = [k for k in sorted(OPTIONS) if (raw/k).is_dir() and not linked_path(raw/k)]
        print('网站', SITE, '\n归档',raw, '\n现有来源', ', '.join(found) or '尚未采集')
        print('登录将启用每 10 分钟同步。包括已有和新增的 AI、微信、飞书对话及可匹配的关联附件。')
        print('私人保存，AI 归类在网站处理。请核对网站共享范围，3.2.0 起默认固定版本，仅持续共享会跟随新消息。仅限本人有权上传的归档。')
        print('使用加密保存的个人接口凭据，可管理本人同步、复盘、分类与飞书配置，改密码不会撤销。将关闭本机旧版团队互查。')
        uid = ask('网站成员账号（回车退出）\n').strip()
        if not uid:
            return None
        p = enroll(uid, password('网站密码（不显示，不保存）: '))
        p.update(roots={'raw':str(raw)}, sources=sorted(OPTIONS))
        encrypted = protect(json.dumps(p).encode())
        with binding.open('xb') as f:
            f.write(encrypted)
    p.update(url=SITE,include_files=False,state_dir=str(home))
    if request(p,'/api/storage/health').get('instance') != p['expected_instance']:
        raise SetupError('服务实例不一致，未启用。')
    me=request(p,'/api/me')['user']
    if me['id']!=p['user_id'] or me['role'] not in ('member','admin'):
        raise SetupError('绑定账号或角色不匹配。')
    return p


def retire_sharing(state, task):
    config=state/'team-sharing.json'
    if config.exists():
        if linked_path(config):
            raise SetupError('旧互查配置为链接，未修改。')
        cfg=json.loads(config.read_text('utf-8-sig'))
        if cfg.get('enabled'):
            cfg['enabled']=False
            tmp=config.with_suffix('.cloud-tmp')
            with tmp.open('x',encoding='utf8') as f:
                json.dump(cfg,f,ensure_ascii=False,indent=2)
            tmp.replace(config)
    task('RetireSharing')


def bot_fields(path):
    if linked_path(path):
        raise SetupError('本机没有可用的 bridge.env。可在网站「飞书通知」绑定。')
    keys={'FEISHU_APP_ID':'app_id','FEISHU_APP_SECRET':'app_secret','OWNER_OPEN_ID':'open_id'}
    cfg={}
    for line in path.read_text('utf-8-sig').splitlines():
        key,_,value=line.partition('=')
        if key.strip() in keys:
            cfg[keys[key.strip()]]=value.strip().strip('"').strip("'")
    if len(cfg)!=3 or not all(cfg.values()):
        raise SetupError('本机飞书设置不完整，请在网站绑定。保留本机接收端。')
    return cfg


def migrate(state, api, task, code=getpass.getpass):
    if not api('/api/model').get('has_key'):
        raise SetupError('请先在网站「模型配置」保存个人模型，再重新打开接入程序。未停用本机机器人。')
    agent=api('/api/feishu/agent')
    check_tools(agent)
    cloud=api('/api/feishu/config')
    cfg=bot_fields(state/'bridge.env')
    if any(cloud.get(k) and cfg[k]!=cloud[k] for k in ('app_id','open_id')):
        raise SetupError('网站已绑定其他飞书身份，不覆盖。请先核对账号。')
    if agent['enabled'] and not (cloud.get('enabled') and cloud.get('verified') and cloud.get('has_secret')):
        raise SetupError('云端问答状态和绑定不一致，请先在网站核对。')
    if not cloud.get('enabled') or not cloud.get('verified'):
        fields=dict(cfg,enabled=True)
        if cloud.get('has_secret') and cloud.get('verified'):
            fields.pop('app_secret')
        result=api('/api/feishu/config',fields)
        if result['verification_required']:
            api('/api/feishu/send-code',{})
            pin=code('请输入本人手机飞书收到的 8 位验证码（不显示）: ').strip()
            if len(pin)!=8 or not pin.isdigit():
                raise SetupError('请填写手机飞书收到的 8 位数字验证码。本次仅飞书机器人迁移未完成，未停用本机接收端。已配置的普通同步、云端复盘和本地回传保持不变。')
            api('/api/feishu/verify',{'code':pin})
    checked=api('/api/feishu/config')
    if not checked.get('verified') or not checked.get('enabled') or any(checked[k]!=cfg[k] for k in ('app_id','open_id')):
        raise SetupError('飞书身份未核实，未停用本机接收端。')
    try:
        task('StopBridge')
    except subprocess.CalledProcessError:
        if not agent['enabled'] and (Path(os.environ['LOCALAPPDATA'])/'AgentOS-TeamSync/bridge-cutover.json').exists():
            task('RestoreBridge')
        raise
    if not agent['enabled']:
        try:
            api('/api/feishu/agent',dict(enabled=True, scope='personal',
                                         local_receiver_stopped=True, consent=True))
        except (RuntimeError, OSError, ValueError):
            # A timeout does not tell us whether the server committed the switch.
            pass
    try:
        enabled=api('/api/feishu/agent')['enabled']
    except (OSError,RuntimeError,ValueError,KeyError):
        raise SetupError('暂时无法确认是否已切换。为防抢消息，本机接收端保持停止。网络恢复后重新运行并核对网站开关。') from None
    if not enabled:
        task('RestoreBridge')
        raise SetupError('云端问答未启用，已请求恢复原本机状态。')
    print('云端问答开关已确认。请用手机单聊机器人，再到网站「飞书通知」核对最近任务。')


def restore(home, state, api, task):
    if not (home/'bridge-cutover.json').is_file():
        raise SetupError('此设备没有迁移记录，不修改云端开关。')
    cfg=bot_fields(state/'bridge.env')
    cloud=api('/api/feishu/config')
    if any(cloud.get(k)!=cfg[k] for k in ('app_id','open_id')):
        raise SetupError('本机和云端飞书身份不同，不切换。')
    agent=api('/api/feishu/agent')
    if agent['enabled']:
        api('/api/feishu/agent',dict(enabled=False))
    if api('/api/feishu/agent')['enabled']:
        raise SetupError('无法确认云端已经停用，不启动本机接收端。')
    task('RestoreBridge')
    print('云端问答已关闭，本机接收任务已恢复原状态。同步和通知不变。')


def wizard():
    home=Path(os.environ['LOCALAPPDATA'])/'AgentOS-TeamSync'
    state=Path.home()/'.agentos'
    if (state/'cloud-upload-20261203/private/cloud-sync-profile.json').exists():
        raise SetupError('已有原管理员同步程序，无需安装成员任务。')
    from team_portal import onboarding
    from team_portal.device_status import snapshot
    if sys.argv[1:]==['check']:
        if not (home/'binding.dat').is_file():
            print('CHECK INCOMPLETE  本机未绑定，请本人运行 Team-Cloud。')
            raise SystemExit(2)
        p=bind(ROOT,home,existing_only=True)
        raise SystemExit(onboarding.command_check(p,snapshot()['scheduler']))
    action=sys.argv[1] if len(sys.argv)>1 else 'setup'
    if len(sys.argv)>2 or action not in ('setup','local',*onboarding.OPTIONAL):
        raise SetupError('请使用 setup、check、documents、backup、bot、local、status 或 pause。')
    if action in onboarding.OPTIONAL:
        onboarding.require_terminal()
        if not (home/'binding.dat').is_file():
            raise SetupError('请先运行 Team-Cloud 完成本机绑定。')
        p=bind(ROOT,home,existing_only=True)
        def api(path,body=None):
            return request(p,path,body)
        if action=='bot' and (home/'bridge-cutover.json').exists():
            agent=api('/api/feishu/agent')
            if agent['enabled']:
                check_tools(agent)
                print('云端飞书问答已开启，保留原配置。')
                return
        return onboarding.optional(p,action,lambda: migrate(state,api,tasks))
    back=action=='local'
    if not back:onboarding.require_terminal()
    print('管理员可见资料分类数量、最近同步时间、同步任务、旧互查及本机飞书任务状态。状态上报不含聊天内容或文件名。')
    p=bind(ROOT,home,existing_only=back)
    if not p:
        raise SystemExit('未绑定，尚未接入。')
    from team_portal.device_status import report
    try:
        return finish_setup(p,home,state,back)
    finally:
        if not report(p):
            print('设备状态暂未上报，将在下次同步时重试。')

def finish_setup(p,home,state,back):
    def api(path,body=None):
        return request(p,path,body)
    if back:
        return restore(home,state,api,tasks)
    from team_portal import onboarding
    result=onboarding.configure(p)
    tasks('Install')
    retire_sharing(state,tasks)
    print('已请求后台同步。稍后在网站「同步范围」查看最近成功时间。')
    print('已关闭旧 AgentOS 团队互查，保留采集任务和 Tailscale 软件。')
    onboarding.finish(result)


if __name__=='__main__':
    if sys.argv[1:]==['once']:
        sync_main()
    elif sys.argv[1:]==['status']:
        home=Path(os.environ['LOCALAPPDATA'])/'AgentOS-TeamSync'
        print('当前 Windows 用户的同步绑定文件：', '存在' if (home/'binding.dat').is_file() else '未找到')
        sync_main()
        raw=ROOT/'spaces/me/raw'
        try:
            validate(raw, OPTIONS)
            sessions={p.stem for p in files_in(raw,{'ai'}) if p.suffix.lower()=='.md'
                      and re.fullmatch(r'(workbuddy|claude|codex|grokbot|zcode|antigravity)-[0-9a-f]{16}',p.stem)}
            print('当前目录能识别的本机 AI 会话数：',len(sessions))
        except (ValueError,OSError):
            print('未能统计，请检查当前安装目录的归档。')
    else:
        try:
            wizard()
        except (SetupError, EnrollmentError, FeishuCodeError) as e:
            raise SystemExit(str(e))
        except (EOFError,KeyboardInterrupt):
            raise SystemExit('已结束交互。已经启用的同步保持不变。')
        except (ValueError,KeyError,RuntimeError,OSError,subprocess.SubprocessError) as e:
            print('步骤未完成，请检查登录、网络或任务状态，修复后可重新打开。')
            if isinstance(e,RuntimeError) and str(e).startswith('云端接口拒绝请求 HTTP '):
                print(str(e))
            elif hasattr(e,'code'):
                print('HTTP',e.code)
            raise SystemExit(1)

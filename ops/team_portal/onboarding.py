"""Explicit member consent and read-only checks. Never answer a prompt for a member."""
import json
import os
import sys
import time
from pathlib import Path
from . import notebook_mirror as nb, review_transfer as tr
from .sync_client import device_lock, request

NEEDS_OWNER = '待本人确认。请在本人可交互的终端打开 Team-Cloud，不能用管道代填。'
CHOICES = ('configured', 'declined', 'pending', 'failed')


def needs_feishu_budget():
    # The collector uses this file for the current login. Only test existence.
    return os.path.lexists(Path.home()/'.agentos/feishu_user_token.json')


def require_terminal():
    if not (sys.stdin and sys.stdin.isatty() and sys.stdout and sys.stdout.isatty()):
        print(NEEDS_OWNER, 'AI 可先运行 Team-Cloud check 只读检查。未调整同步、复盘或回传。')
        raise SystemExit(2)


def choose():
    for _ in range(3):
        try:
            answer = input('只需确认一次。Y 同意移交或接收笔记副本，N 仅同步普通资料：').strip().upper()
        except (EOFError, KeyboardInterrupt):
            break
        if answer in ('Y', 'YES'):
            return True
        if answer in ('N', 'NO'):
            return False
        print('尚未选择，请核对范围后输入 Y 或 N。')
    print(NEEDS_OWNER)
    return None


def status(p):
    root = nb.home(p)
    try:
        decision = json.loads((root/'setup.json').read_text('utf8'))['setup']
        if decision in CHOICES:
            if decision == 'configured' and not (root/'state.json').is_file():
                return 'pending'
            return decision
    except FileNotFoundError:
        pass
    except (KeyError, TypeError, ValueError, OSError):
        return 'failed'
    return 'configured' if (root/'state.json').is_file() else 'pending'


def _receipt(p):
    try:
        data = json.loads((nb.home(p)/'setup.json').read_text('utf8'))
        return data if isinstance(data, dict) else {}
    except (ValueError, OSError, TypeError, KeyError):
        return {}


def round_result(p, result):
    """Do not hide an actual failure under a first-round grace period."""
    receipt = _receipt(p)
    if result not in ('failed', 'paused', 'ok') or not receipt:
        return
    changed = receipt.pop('await_since', None) is not None
    # A recent *previous* success must not mask a later failed local round.
    if receipt.get('setup') == 'declined':
        failed = result != 'ok'
        if failed != bool(receipt.get('sync_failed')):
            changed = True
            if failed:
                receipt['sync_failed'] = True
            else:
                receipt.pop('sync_failed', None)
    if changed:
        nb.save(nb.home(p)/'setup.json', receipt)


def command_check(p, scheduler):
    """Signal ordinary-only success/wait to the launcher, which maps 10/13 to 0/3."""
    choice = status(p)
    result = _inspect(p, scheduler, choice)
    if (choice == 'declined' and result in (0, 3)
            and os.environ.get('AGENTOS_CHECK_WRAPPER') == '1'):
        return 10 + result
    return result


def inspect(p, scheduler):
    """Do not start sync, pull notes, change settings or contact a model."""
    return _inspect(p, scheduler, status(p))


def _inspect(p, scheduler, choice):
    from .device_round import digest, VERSION
    sync = request(p, '/api/sync/status')
    key = digest(p['user_id']+'\0'+p['device'])[:24]
    last = sync.get('fleet', {}).get('last_success', {}).get(key)
    receipt = _receipt(p)
    since = receipt.get('await_since')
    now = time.time()
    enabled = sync.get('enabled') is True and scheduler == 'enabled'
    recent = type(last) in (int, float) and 0 <= now-last <= 1800
    waiting = (enabled and last is None and type(since) in (int, float)
               and 0 <= now-since < 1800)
    stamp = (time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(last))
             if type(last) in (int, float) and 0 < last <= now else '未核实')
    print('客户端', VERSION, '绑定账号', p['user_id'])
    print('本机设置', {'pending':'待本人确认','declined':'仅普通同步','configured':'已配置','failed':'上次未完成'}[choice])
    print('普通同步', '允许' if sync.get('enabled') else '已暂停', '本机定时任务', scheduler, '最近整轮成功（本机时间）', stamp)
    if choice == 'declined':
        if enabled and not receipt.get('sync_failed'):
            if waiting:
                print('WAITING FIRST SYNC  仅普通同步，正在等本机首轮完成。约 10 分钟后再检查，无需重复接入。')
                return 3
            if recent:
                print('SYNC ONLY  本机普通同步正常。此次检查不包含复盘和回传。')
                return 0
        print('CHECK INCOMPLETE  请检查普通同步是否暂停、本机定时任务以及最近一轮结果。')
        return 2

    review = request(p, '/api/personal-review')
    if not review.get('imported'):
        print('个人模型', '已配置，未发测试请求' if request(p,'/api/model').get('has_key') else '未配置，请先在网站保存')
    active = bool(review.get('imported') and review['enabled'])
    print('云端复盘', '已开启' if active else '已暂停' if review.get('imported') else '未移交', '云端笔记', review['count'])
    state = nb.home(p)/'state.json'
    ready = False
    intact_partial = False
    if state.is_file():
        data = json.loads(state.read_text('utf8'))
        known = data['known']
        intact = sum(matches(state.parent,k,v) for k,v in known.items())
        intact_partial = not data.get('conflicts') and intact == len(known)
        ready = bool(review.get('imported') and not data.get('conflicts')
                     and data.get('stamp') == [review['updated'], review['count']]
                     and intact == len(known) == review['count'])
        print('本地回传', '副本一致' if ready else '待核对或有冲突', intact, '/', review['count'], '页')
    else:
        print('本地回传 未配置')
    if needs_feishu_budget():
        if request(p, '/api/storage/health').get('feishu_device_budget') is not True:
            print('CHECK INCOMPLETE  网站尚未确认飞书额度接口的设备权限。普通同步和复盘见上方，无需重绑。')
            return 2
        print('飞书设备额度接口 已开放，实际采集结果请看采集日志。')
    if waiting and choice == 'configured' and active and intact_partial:
        if os.environ.get('AGENTOS_CHECK_WRAPPER') != '1':
            print('WAITING FIRST SYNC  设置已完成，正在等本机首轮同步和回传。约 10 分钟后再检查，无需重复接入。')
        return 3
    if not (choice == 'configured' and active and enabled and recent and ready):
        print('CHECK INCOMPLETE  请在网站「同步范围」核对，首次接入或补授权请本人打开 Team-Cloud。')
        return 2
    if os.environ.get('AGENTOS_CHECK_WRAPPER') != '1':
        print('CHECK OK')
    return 0


def matches(root, key, digest):
    f = nb.checked(root, key)
    return f.is_file() and tr.digest(f.read_text('utf8')) == digest


def configure(p):
    """Keep a separate local receipt per identity, without note names or contents."""
    root = nb.home(p)
    state = root/'state.json'
    def record(choice):
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        previous = _receipt(p)
        receipt = {'setup':choice}
        if choice in ('configured', 'declined'):
            # Only a new setup starts the 30-minute window, never a repeat check.
            from .device_round import digest
            key = digest(p['user_id']+'\0'+p['device'])[:24]
            if sync.get('fleet', {}).get('last_success', {}).get(key) is None:
                if previous.get('setup') not in ('configured', 'declined'):
                    receipt['await_since'] = time.time()
                elif 'await_since' in previous:
                    receipt['await_since'] = previous['await_since']
            if choice == 'declined' and previous.get('sync_failed'):
                receipt['sync_failed'] = True
        nb.save(root/'setup.json', receipt)
        return choice

    try:
        sync = request(p, '/api/sync/status')
        cloud = request(p, '/api/personal-review')
        if not sync['enabled']:
            print('同步已暂停。请本人在网站确认后恢复，本次未修改本机任务。')
            raise SystemExit(2)
        imported = bool(cloud.get('imported'))
        if imported and not cloud['enabled']:
            print('云端复盘已暂停，保留本人原设置。需要恢复时请先在网站核对。')
        if not imported or not state.is_file():
            if imported:
                print('账号',p['user_id'],'云端已移交。授权后停用本机每日复盘，接收云端只读副本，不重复上传笔记。')
            else:
                kb = Path(p['roots']['raw']).parent/'kb'
                files = tr.read(kb)
                print('账号',p['user_id'],'本机',kb,'共',len(files),'份笔记。请核对账号和数量。')
                print('仅向本人云端移交画像、人物、项目、决策和每日复盘。校验后停用本机复盘，启用云端复盘和本机只读副本。')
                print('已同步资料节选将交给个人模型，可能计费。请确认其他电脑不会重复复盘。不会自动共享给项目。')
                if not files:
                    print('未找到旧笔记。若原来有笔记，请先核对归档目录。继续会从空知识库开始。')
            answer = choose()
            if answer is None:
                return record('pending')
            if not answer:
                print('已明确选择仅普通同步，保留原有授权。可随时重开 Team-Cloud 补办。')
                return record('declined')
            if not imported and not request(p,'/api/model').get('has_key'):
                raise ValueError('请本人先在网站「模型配置」保存个人模型，再运行 Team-Cloud。')
            with device_lock(Path(p['state_dir'])):
                if not imported:
                    if not tr.migrate(p,kb,ask=False,expected=tr.manifest(files)):
                        raise ValueError('未确认移交成功')
                elif not state.exists():
                    tr.stop_local()
                if not state.exists():
                    root.mkdir(mode=0o700,parents=True,exist_ok=True)
                    nb.save(state,dict(known={},pushed={}))
        data=json.loads(state.read_text('utf8'))
        if not isinstance(data.get('known'),dict) or not isinstance(data.get('pushed'),dict):
            raise ValueError('本机副本状态异常，请保留原文件并核对。')
        print('云端复盘', '已暂停' if imported and not cloud['enabled'] else '已开启')
        print('本机云端笔记副本（只读使用）',root/'kb')
        print('本地回传已配置，实际结果请在整轮同步后用 Team-Cloud check 核实。')
        record('configured')
    except Exception as exc:
        print('复盘或回传设置未完成。',str(exc) if isinstance(exc,(ValueError,RuntimeError)) else type(exc).__name__,getattr(exc,'code',''))
        return record('failed')
    return 'configured'


OPTIONAL = ('documents', 'backup', 'bot')


def optional(p, action, migrate_bot):
    """Run just the requested option on a verified existing binding."""
    if action == 'documents':
        if 'feishu' not in p.get('sources', ()):
            raise RuntimeError('这台电脑的同步范围不含飞书，请先核对归档和绑定。')
        from .sync_client import configure_documents
        configure_documents(p)
    elif action == 'backup':
        root = nb.home(p)
        state = root/'state.json'
        if status(p) != 'configured' or not state.is_file():
            raise RuntimeError('请先运行 Team-Cloud 完成笔记移交和本地回传。')
        try:
            with device_lock(Path(p['state_dir'])):
                nb.configure_backup(root, state)
        except Exception as exc:
            print('GitHub 备份设置未完成，原复盘和回传设置保留。',str(exc) if isinstance(exc,(ValueError,RuntimeError)) else type(exc).__name__)
            raise SystemExit(3) from None
    elif action == 'bot':
        print('将本机飞书 App ID、App Secret 和本人 Open ID 交给团队网站，验证手机后停用本机接收端。')
        print('启用任务通知和个人模型云端问答，可回复文件并产生费用。共用应用请先协调切换。')
        print('请先等本机任务完成。桌面工具、个人飞书文档和日历、语音识别及原会话上下文不会迁移。')
        if input('确认迁移本人机器人请输入 Y，回车取消：').strip().upper() in ('Y','YES'):
            migrate_bot()
        else:
            print('已取消，保留原机器人设置。')
    else:
        raise RuntimeError('未知选项，请使用 documents、backup 或 bot。')


def finish(result):
    if result in ('failed','pending'):
        print('SETUP INCOMPLETE  普通同步已请求。复盘及回传未完成，请重新打开 Team-Cloud。')
        raise SystemExit(2)
    print('SETUP CONFIGURED' if result=='configured' else 'SYNC ONLY', '普通同步需等待网站确认本机完成记录。')
    tool = 'Team-Cloud.cmd' if sys.platform=='win32' else 'Team-Cloud.command'
    print(f'已保留飞书和备份设置。按需另行运行 {tool} documents（飞书文档）、{tool} backup（私有备份）或 {tool} bot（机器人迁移）。')

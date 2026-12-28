"""Explicit member consent and read-only checks. Never answer a prompt for a member."""
import json
import sys
import time
from pathlib import Path
from . import notebook_mirror as nb, review_transfer as tr
from .sync_client import device_lock, request

NEEDS_OWNER = '待本人确认。请在本人可交互的终端打开 Team-Cloud，不能用管道代填。'
CHOICES = ('configured', 'declined', 'pending', 'failed')


def require_terminal():
    if not (sys.stdin and sys.stdin.isatty() and sys.stdout and sys.stdout.isatty()):
        print(NEEDS_OWNER, 'AI 可先运行 Team-Cloud check 只读检查。未调整同步、复盘或回传。')
        raise SystemExit(2)


def choose():
    for _ in range(3):
        try:
            answer = input('本人同意移交或接收副本请输入 Y，明确只同步请输入 N（回车不会跳过）：').strip().upper()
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


def inspect(p, scheduler):
    """Do not start sync, pull notes, change settings or contact a model."""
    from .device_round import digest, VERSION
    sync = request(p, '/api/sync/status')
    review = request(p, '/api/personal-review')
    key = digest(p['user_id']+'\0'+p['device'])[:24]
    last = sync.get('fleet', {}).get('last_success', {}).get(key)
    stamp = time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(last)) if last else '未核实'
    print('客户端', VERSION, '绑定账号', p['user_id'])
    print('本机设置', {'pending':'待本人确认','declined':'仅普通同步','configured':'已配置','failed':'上次未完成'}[status(p)])
    if not review.get('imported'):
        print('个人模型', '已配置，未发测试请求' if request(p,'/api/model').get('has_key') else '未配置，请先在网站保存')

    print('普通同步', '允许' if sync['enabled'] else '已暂停', '本机定时任务', scheduler, '最近整轮成功（本机时间）', stamp)
    active = bool(review.get('imported') and review['enabled'])
    print('云端复盘', '已开启' if active else '已暂停' if review.get('imported') else '未移交', '云端笔记', review['count'])
    state = nb.home(p)/'state.json'
    ready = False
    if state.is_file():
        data = json.loads(state.read_text('utf8'))
        known = data['known']
        intact = sum(matches(state.parent,k,v) for k,v in known.items())
        ready = bool(review.get('imported') and not data.get('conflicts')
                     and data.get('stamp') == [review['updated'], review['count']]
                     and intact == len(known) == review['count'])
        print('本地回传', '副本一致' if ready else '待核对或有冲突', intact, '/', review['count'], '页')
    else:
        print('本地回传 未配置')
    if not (status(p)=='configured' and active and sync['enabled'] and scheduler == 'enabled' and last
            and 0 <= time.time()-last <= 1800 and ready):
        print('CHECK INCOMPLETE  请在网站「同步范围」核对，首次接入或补授权请本人打开 Team-Cloud。')
        return 2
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
        nb.save(root/'setup.json', {'setup':choice})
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
    try:
        nb.configure_backup(root,state)
    except (EOFError, KeyboardInterrupt):
        print('已保留备份设置，未新增 GitHub 授权。')
    except Exception as exc:
        print('可选 GitHub 备份未确认，复盘设置已保存。', type(exc).__name__)
        return 'backup_error'
    return 'configured'


def finish(result):
    if result=='backup_error':
        print('普通同步已请求，复盘设置已保存。请单独核对 GitHub 备份。')
        raise SystemExit(3)
    if result in ('failed','pending'):
        print('SETUP INCOMPLETE  普通同步已请求。复盘及回传未完成，请重新打开 Team-Cloud。')
        raise SystemExit(2)
    print('SETUP CONFIGURED' if result=='configured' else 'SYNC ONLY', '普通同步需等待网站确认本机完成记录。')

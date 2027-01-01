"""Aggregate sync metrics only. Requests are optional on pre-3.0.12 portals."""
import hashlib,json,os,re,sqlite3,sys,uuid
from pathlib import Path
from collections import Counter
from contextlib import closing

VERSION='3.2.10'
def digest(s):return hashlib.sha256(s.encode()).hexdigest()
def error(e):
    msg=str(e)
    if '401' in msg or '403' in msg:return 'auth'
    if '超限' in msg or '100MB' in msg or '413' in msg:return 'size'
    if 'HTTP 400' in msg or 'HTTP 409' in msg or '冲突' in msg:return 'conflict'
    if 'HTTP ' in msg:return 'http'
    if isinstance(e,(FileNotFoundError,UnicodeError,ValueError)):return 'archive'
    if isinstance(e,(ConnectionError,TimeoutError)) or hasattr(e,'reason'):return 'network'
    if isinstance(e,OSError):return 'storage'
    return 'unknown'

def inspect(items,status,info):
    from .dialogues import KEY
    counts=Counter()
    ids=set()
    texts=Counter()
    missing=odd=0
    for item in items:
        if item['kind']!='chat':continue
        key=item['external_id']
        if item['source'] in ('wechat','feishu'):counts[item['source']]+=1
        if not KEY.fullmatch(key):continue
        counts[item['source']]+=1
        ids.add(key)
        turns=re.findall(r'^- \d\d:\d\d:\d\d (用户|AI 回复[^：\n]*)：(.*)$',item['content'],re.M)
        if not turns or turns[0][0]!='用户':missing+=1
        if turns:texts[digest(json.dumps(turns,ensure_ascii=False))]+=1
        if re.search(r'(?i)<html|403 forbidden|默认使用中文|AGENTS\.md|· 会话 [a-f0-9]{8}',item['title']):odd+=1
    hashes={digest(k) for k in ids}
    cloud=set(status['keys'])
    info.update(sources=dict(counts),local_only=len(hashes-cloud),cloud_only=len(cloud-hashes),missing_start=missing,suspect_title=odd,duplicates=sum(v-1 for v in texts.values()))
    state=Path(os.environ.get('AGENTOS_STATE_DIR',str(Path.home()/'.agentos')))
    db=state/'ai_chats.db'
    if db.is_file() and not db.is_symlink():
        with closing(sqlite3.connect(db.resolve().as_uri()+'?mode=ro',uri=True,timeout=1)) as d:
            index={'conversation:'+src+':'+digest(sid)[:16] for src,sid in d.execute('SELECT DISTINCT src,session FROM messages')}
        info.update(index_missing=len(ids-index),index_only=len(index-ids))

def reconcile(profile,approvals,detect,job,ctx):
    from .approval_cleanup import cleanup,signature
    raw=Path(profile['roots']['raw']).resolve()
    base=Path(profile['state_dir']).resolve()
    state=Path(os.environ.get('AGENTOS_STATE_DIR',str(Path.home()/'.agentos'))).expanduser()
    matches={signature(f.stem[6:]) for f in (raw/'ai').glob('*/codex-*.md') if re.fullmatch('codex-[a-f0-9]{16}',f.stem)}
    todo={k:v for k,v in approvals.items() if k in matches}
    info=ctx['info']
    info.update(remaining=len(todo),removed=0)
    if not job:return dict(removed=0,remaining=len(todo))
    jid=job['job']
    if not re.fullmatch('[0-9a-f]{32}',jid):raise ValueError('任务无效')
    receipt=base/('approval-'+jid+'.json')
    apply=job['state']=='apply'
    if apply and receipt.exists():
        ctx['ack']=json.loads(receipt.read_text('utf8'))
        return dict(removed=0,remaining=len(todo))
    ack=dict(job=jid,n=0,removed=0,state='failed',fingerprint=digest(''))
    ctx['ack']=ack
    args=(raw,state,base/'conversation-cache',todo,detect,state/'approval-recovery')
    chosen=cleanup(*args,preview=True) if todo else []
    fp=digest(json.dumps(sorted((k,todo[k]) for k in chosen)))
    n=len(chosen)
    info['eligible']=n
    ack.update(n=n,fingerprint=fp)
    if not apply:ack['state']='ready'
    elif n!=job['n'] or fp!=job['fingerprint'] or not n:ack['state']='changed'
    else:
        done=cleanup(*args,expected=n,confirmed=set(chosen))
        info.update(removed=done,remaining=len(todo)-done)
        if done==n:
            ack.update(removed=n,state='done')
            tmp=receipt.with_suffix('.tmp')
            tmp.write_text(json.dumps(ack),'utf8')
            os.replace(tmp,receipt)
    return dict(removed=info['removed'],remaining=info['remaining'])

def start(profile,send,status,ctx):
    if 'fleet' not in status:return
    # run_locked already checked the cloud instance and the account for this round.
    ctx['client_update']=(status.get('enabled') is True
                          and status['fleet'].get('client_update') is True)
    info=dict(version=VERSION,platform={'win32':'Windows','darwin':'macOS'}.get(sys.platform,'other'))
    key=digest(profile['user_id']+'\0'+profile['device'])[:24]
    if status['fleet'].get('setup_receipt') is True:
        from . import onboarding
        info['setup']=onboarding.status(profile)
    ctx['info'].update(info)
    ctx.update(job=status['fleet']['jobs'].get(key),run=uuid.uuid4().hex)
    notify(profile,send,ctx,'running')

def notify(profile,send,ctx,result):
    if result in ('ok','paused','failed') and profile.get('_bound_archive') is True:
        try:
            from . import onboarding
            onboarding.round_result(profile, result)
        except (ValueError, KeyError, OSError, TypeError):
            pass  # Never let an unreadable local receipt prevent a fleet report.
    if not ctx.get('run'):return
    body=dict(device=profile['device'],run=ctx['run'],result=result,info=dict(ctx['info']))
    if 'ack' in ctx:body['ack']=ctx['ack']
    try:send(profile,'/api/sync/round',body)
    except (ValueError,OSError,RuntimeError,KeyError):pass

def execute(fn,profile,send,dry_run,*,client_updates=False):
    ctx={'info':{}}
    try:
        return _round(fn,profile,send,dry_run,ctx)
    finally:
        # Last step under device_lock, after all archive and notebook work.
        # Never let a separate update request alter the outcome of a sync.
        if (client_updates and not dry_run and ctx.get('client_update')
                and profile.get('_bound_archive') is True and profile.get('expected_instance')
                and profile.get('url') == 'https://team.bitflows.cn'):
            try:
                from . import client_update
                client_update.process(profile,send,VERSION)
            except Exception:
                pass


def _round(fn,profile,send,dry_run,ctx):
    info=ctx['info']
    try:
        result=fn(profile,send,dry_run,ctx)
    except Exception as exc:
        info.update(reason=error(exc),failed=max(1,info.get('failed',0)))
        notify(profile,send,ctx,'failed')
        raise
    for k in ('objects','files','conversations','uploaded','unchanged','failed','skipped_files'):
        if k in result:info[k]=result[k]
    if 'dialogues' in result:info['copy_conflicts']=result['dialogues']['conflicts']
    if result.get('failed'):info.setdefault('reason','partial')
    notify(profile,send,ctx,'paused' if result.get('paused') else 'failed' if result.get('failed') else 'ok')
    return result

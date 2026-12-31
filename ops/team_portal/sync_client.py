"""Sync explicitly configured AgentOS raw/kb/outbox roots; never upload .agentos."""
import argparse
import sqlite3
import base64
from collections import defaultdict
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import time
from http.client import HTTPException
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request,build_opener,ProxyHandler,HTTPRedirectHandler
import zipfile
import zlib

from .archive_format import CHUNK,MAX_FILE, references
from .classification import apply_rules,normalize_private_chats
import stat

TEXT={'.md','.txt','.json','.jsonl','.csv','.tsv','.log','.html','.xml'}
FORBIDDEN={'.env','.pem','.key','.pfx','.p12','.db','.sqlite','.sqlite3'}
CHAT_LIMIT=32*1024*1024  # UTF-8 bytes, including dated archive headings
CHAT_BLOCK=512*1024

class SyncBusy(RuntimeError): pass

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None

class FeishuCodeError(RuntimeError):
    """Only locally written hints may reach the interactive setup terminal."""


_CODE_STAGES = {'/api/feishu/send-code': '发送飞书验证码', '/api/feishu/verify': '核对飞书验证码'}
# Match the portal's error text exactly, never echo upstream data or infer quota from HTTP 502.
_CODE_HINTS = {
    ('/api/feishu/send-code', 502): {
        '飞书企业月额度已用完': '飞书企业月额度已用完（99991403）。请等待额度恢复，无需重装。',
        '飞书接口未接受请求，请检查应用权限、可用范围及接收身份':
            '请核对应用权限、可用范围、本人 Open ID 以及 App ID 和 App Secret 是否匹配。',
        '飞书未接受请求': '请核对飞书应用权限、可用范围及应用密钥。',
        '飞书连接失败，发送结果待确认': '飞书连接失败，发送结果待确认。请先检查手机飞书和网络。',
        '无法取得飞书应用访问凭据': '请核对飞书应用的 App ID 和 App Secret 是否匹配。',
        '无法解密机器人凭据，请检查服务器密钥备份': '请联系管理员核对服务器密钥备份。',
    },
    ('/api/feishu/send-code', 400): {
        '请先保存并启用自己的机器人配置': '请在网站「飞书通知」保存并启用本人机器人配置。',
        '请等待一分钟再发送验证码': '请先查看手机飞书，至少等待一分钟。',
    },
    ('/api/feishu/verify', 400): {
        '验证码已失效，请重新发送': '验证码已失效。请在网站「飞书通知」重新申请，10 分钟内完成验证。',
        '验证码不正确': '验证码不正确。请核对本人手机飞书收到的最新 8 位验证码。',
        '机器人配置已更改，请重新绑定': '机器人配置已更改。请核对后重新绑定。',
        '此飞书接收身份已绑定其他网站账号，请联系管理员核对':
            '此飞书接收身份已绑定其他网站账号，请联系管理员核对。',
    },
}


def _code_error(path, error=None):
    reason = None
    status = None
    if error is not None:
        status = error.code
        try:
            with error:
                raw = error.read(2049)
            data = json.loads(raw) if len(raw) <= 2048 else None
            if isinstance(data, dict) and isinstance(data.get('error'), str):
                reason = data['error']
        except (OSError, ValueError, RecursionError, HTTPException):
            pass
    hint = _CODE_HINTS.get((path, status), {}).get(reason)
    if not hint:
        hint = '结果待确认，请在网站「飞书通知」核对绑定状态，必要时联系管理员检查服务连接。'
    stage = _CODE_STAGES[path] + (f'（HTTP {status}）' if status is not None else '')
    return FeishuCodeError(stage + '未完成。' + hint + '请勿反复发送验证码。'
                           '本次仅飞书机器人迁移未完成，未停用本机接收端。'
                           '已配置的普通同步、云端复盘和本地回传保持不变。')


def request(profile,path,body=None):
    url=profile['url'].rstrip('/');parsed=urlsplit(url)
    if parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.path not in ('','/') or not (parsed.scheme=='https' or parsed.scheme=='http' and parsed.hostname=='127.0.0.1'):
        raise ValueError('同步地址仅接受 HTTPS 或本机 SSH 转发地址')
    headers={'Content-Type':'application/json'}
    if path!='/api/storage/health': headers['Authorization']='Bearer '+profile['token']
    if profile.get('upstream_host'):
        if parsed.scheme!='http' or parsed.hostname!='127.0.0.1' or not re.fullmatch(r'127\.0\.0\.1:[0-9]{1,5}',profile['upstream_host']):
            raise ValueError('上游主机标头仅用于本机 SSH 转发')
        headers['Host']=profile['upstream_host']
    req=Request(url+path,data=json.dumps(body,ensure_ascii=False).encode() if body is not None else None,headers=headers)
    try:
        with build_opener(ProxyHandler({}),NoRedirect()).open(req,timeout=12 if path=='/api/sync/client-update' else 90) as response: return json.load(response)
    except HTTPError as error:
        if path in _CODE_STAGES:
            raise _code_error(path, error) from None
        raise RuntimeError('云端接口拒绝请求 HTTP '+str(error.code)) from None
    except (OSError, ValueError, RecursionError, HTTPException):
        if path in _CODE_STAGES:
            raise _code_error(path) from None
        raise

def linked_path(path):
    # Also reject Windows junctions on Python versions earlier than 3.12.
    try:
        return path.is_symlink() or bool(getattr(path.lstat(),'st_file_attributes',0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)
    except OSError:
        return True

def files_in(root, sources=None):
    root=root.resolve()
    if root.name.lower()=='.agentos': raise ValueError('禁止把密钥状态目录作为同步资料根目录')
    for directory,dirs,names in os.walk(root,followlinks=False):
        if sources is not None and Path(directory)==root:
            dirs[:]=[name for name in dirs if name in sources]
            names=[]
        dirs[:]=[name for name in dirs if name not in ('.git','.index','.venv','__pycache__','.agentos') and not linked_path(Path(directory)/name)]
        for name in names:
            p=Path(directory)/name
            if linked_path(p) or name.startswith('.env') or p.suffix.lower() in FORBIDDEN or name.endswith(('.tmp','.part')): continue
            if p.is_file(): yield p

def approval_log(text):
    """Require complete review envelopes and reject ordinary user turns."""
    if '>>> APPROVAL REQUEST START' not in text or '>>> APPROVAL REQUEST END' not in text:return False
    found=False
    reviewing=False
    tools=False
    stamp=None
    for ts,line in re.findall(r'^- (\d\d:\d\d:\d\d) 用户：(.*)$',text,re.M):
        line=line.strip()
        if line.startswith(('The following is the Codex agent history whose request action you are assessing.', 'The following is the Codex agent history added since your last approval assessment.')):
            found=reviewing=True
            stamp=ts
        elif ts!=stamp:
            if not found and line.startswith('# AGENTS.md instructions'):stamp=ts
            else:return False
        if tools:
            if line=='</guardian_tool_descriptions>':tools=False
            continue
        if found and not reviewing and line.startswith('<guardian_tool_descriptions>'):
            tools=True
            continue
        if reviewing and line=='>>> APPROVAL REQUEST END':reviewing=False
        elif found and not reviewing and not line.startswith(('<guardian_context_omission>', '<guardian_tool_descriptions>', '</guardian_tool_descriptions>')):return False
    return found and not reviewing and not tools

def inventory(roots,cache,sources=None):
    grouped=defaultdict(list);titles={};plain=[];linked=set()
    for label,value in roots.items():
        root=Path(value).resolve()
        if label not in ('raw','kb','outbox') or not root.is_dir() or root.name!=label: raise ValueError('仅支持明确指定的 raw/kb/outbox 目录')
        for p in files_in(root,sources):
            rel=p.relative_to(root).as_posix(); source=rel.split('/')[0] if label=='raw' else label
            key=None;title=p.stem;platform=source
            if label=='raw' and p.suffix.lower()=='.md':
                if source=='ai':
                    match=re.fullmatch(r'(workbuddy|claude|codex|grokbot|zcode|antigravity)-([0-9a-f]{16})',p.stem)
                    if match: platform=match[1];key='conversation:'+match[1]+':'+match[2];title=match[1]+' · 会话 '+match[2][:8]
                elif source in ('wechat','feishu'):
                    with p.open('r',encoding='utf-8-sig',errors='strict') as f: header=f.read(2048)
                    match=re.search(r'^- 会话:\s*([^\s（(]+)',header,re.M)
                    if match:
                        key='conversation:'+source+':'+match[1]
                        title=re.sub(r'[（(]\d{4}-\d{2}-\d{2}[）)]$','',header.splitlines()[0].lstrip('# '))
            if key:
                grouped[(platform,key)].append((rel,p));titles[(platform,key)]=title
            else: plain.append({'source':re.sub('[^a-zA-Z0-9_-]','_',source)[:40] or label,'external_id':label+'/'+rel,'title':p.name[:180],'kind':'note' if p.suffix.lower() in TEXT else 'file','path':p,'content':None})
    cache.mkdir(parents=True,exist_ok=True)
    for (platform,key),parts in grouped.items():
        title=titles[(platform,key)]
        digest=hashlib.sha256(key.encode()).hexdigest();archive=cache/(digest+'.zip');chunks=[];manifest=[]
        # A single cloud resource per conversation, across all archived dates.
        with zipfile.ZipFile(archive,'w',compression=zipfile.ZIP_DEFLATED) as z:
            for relative,p in sorted(parts):
                data=p.read_bytes();text=data.decode('utf-8-sig')
                chunks.append('\n\n--- '+relative+' ---\n'+text)
                manifest.append([relative,len(text),data.startswith(b'\xef\xbb\xbf')])
                info=zipfile.ZipInfo(relative,date_time=(2020,1,1,0,0,0));info.compress_type=zipfile.ZIP_DEFLATED;z.writestr(info,data)
        combined=''.join(chunks)
        if platform=='codex' and approval_log(combined):continue
        linked.update(entry['reference'] for entry in references(combined) if entry.get('reference'))
        if platform in ('codex','workbuddy','claude','grokbot','zcode','antigravity'):
            for candidate in re.findall(r'^- \d{2}:\d{2}:\d{2} 用户：(.*)$',combined,re.M):
                candidate=candidate.strip()
                if not candidate or candidate.startswith(('#','<','The following is','---','[图片','[截图','[文件')): continue
                title=platform+' · '+' '.join(candidate.split())[:54];break
        plain.append({'source':platform,'external_id':key,'title':title[:180],'kind':'chat','path':archive,'content':combined,'manifest':manifest})
    for item in plain:
        ref=item['external_id']
        item['linked_asset']=ref in linked
        if item['linked_asset'] and ref.startswith('raw/ai/'):
            asset=item['path']
            item['linked_asset']=asset.stat().st_size<=20*1024*1024 and sha_file(asset).startswith(asset.name[:12])
    return plain

def sha_file(path):
    h=hashlib.sha256()
    with path.open('rb') as f:
        while block:=f.read(CHUNK): h.update(block)
    return h.hexdigest()

@contextmanager
def device_lock(state_dir):
    state_dir.mkdir(parents=True,exist_ok=True)
    handle=(state_dir/'sync.lock').open('a+b')
    if handle.tell()==0: handle.write(b'0');handle.flush()
    handle.seek(0)
    try:
        if os.name=='nt':
            import msvcrt
            msvcrt.locking(handle.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(),fcntl.LOCK_EX|fcntl.LOCK_NB)
    except OSError:
        handle.close();raise SyncBusy('已有同步任务在运行') from None
    try: yield
    finally: handle.close()


def feishu_document(item):
    """Allow only collector-format Feishu snapshots, not arbitrary files."""
    if item['source']!='feishu' or item['kind']!='note':return False
    ref=item['external_id']
    if ref=='raw/feishu/日程/最近日程.md':return True
    if not re.fullmatch(r'raw/feishu/\d{4}-\d\d-\d\d/(?:文档|表格|多维表格|妙记)-[^/\\]+\.md',ref):return False
    try:
        with item['path'].open(encoding='utf-8-sig') as f:head=f.read(1800)
    except (UnicodeError,OSError):return False
    return bool(re.match(r'# [^\n]+\n\n- (?:飞书(?:文档|电子表格|多维表格)：[a-zA-Z0-9]{20,64}（版本 |文字记录，)',head))

def configure_documents(profile):
    if 'feishu' not in profile.get('sources',[]):return
    state=Path(profile['state_dir'])
    flag=state/'feishu-docs.enabled'
    current='已开启' if include_documents(profile,state) else '未开启'
    choice=input('同步本人有权上传的飞书文档、表格、妙记和日程到私人小窝（含历史及后续归档）。当前'+current+'，Y 开启，N 停止新增，回车保持：').strip().upper()
    if choice in ('Y','YES'):
        state.mkdir(parents=True,exist_ok=True)
        flag.write_text(profile['user_id'],encoding='utf8')
    elif choice in ('N','NO'):
        if flag.is_file() and flag.read_text('utf8').strip()==str(profile['user_id']):
            flag.unlink()
    elif choice:
        raise RuntimeError('未更改飞书文档设置，请输入 Y 或 N，回车保留。')
    print('飞书文档同步','已开启' if include_documents(profile,state) else '未开启')

def include_documents(profile,state_dir):
    flag=state_dir/'feishu-docs.enabled'
    return profile.get('feishu_documents') is True or (flag.is_file() and flag.read_text('utf8').strip()==str(profile.get('user_id','')) and bool(profile.get('user_id')))

def run(profile,send=request,dry_run=False,*,client_updates=False):
    from .device_round import execute
    with device_lock(Path(profile['state_dir']).resolve()): return execute(run_locked,profile,send,dry_run,client_updates=client_updates)

def sync_key(item):
    return hashlib.sha256((item['source']+'\0'+item['external_id']).encode()).hexdigest()

def chat_upload(profile,send,item,remote,expected):
    """Only the missing suffix crosses the wire; the cloud verifies the complete digest."""
    key=sync_key(item)
    raw=item['content'].encode()
    if len(raw)>CHAT_LIMIT:raise ValueError('会话正文超限 32 MiB')
    fp=hashlib.sha256(raw).hexdigest()
    expected[key]=fp
    old=remote.get(key,{})
    if old.get('fp')==fp and old.get('file'):return {'status':'unchanged'}
    prefix=old.get('size',0)
    if not 0<prefix<=len(raw) or hashlib.sha256(raw[:prefix]).hexdigest()!=old.get('fp'):
        prefix=0  # Historical backfill; server also checks for dropped turns.
    data=raw[prefix:]
    delta=hashlib.sha256(data).hexdigest()
    archive=dict(revision=old.get('revision',0),fp=fp,prefix=prefix,parts=item['manifest'],
                 total=len(data),sha256=delta)
    if len(data)<=CHAT_BLOCK:
        archive['inline']=base64.b64encode(zlib.compress(data)).decode()
    else:
        def block(offset,chunk):
            return send(profile,'/api/sync/blob',dict(transcript=True,sha256=delta,total=len(data),
                offset=offset,data=base64.b64encode(zlib.compress(chunk)).decode() if chunk else ''))
        offset=block(0,b'')['offset']
        if not 0<=offset<=len(data):raise ValueError('续传位置无效')
        while offset<len(data):
            nxt=block(offset,data[offset:offset+CHAT_BLOCK])['offset']
            if not offset<nxt<=len(data):raise ValueError('续传位置冲突')
            offset=nxt
    payload={k:item[k] for k in ('source','external_id','title','kind')}
    payload.update(filename=item['path'].name,archive=archive)
    return send(profile,'/api/sync/item',payload)

def normal_upload(profile,send,item,previous):
    p=item['path'];total=p.stat().st_size
    if total>MAX_FILE: raise ValueError('单文件超过100MB')
    content=item['content']
    if content is None: content=p.read_text(encoding='utf-8-sig') if p.suffix.lower() in TEXT else ''
    if len(content)>2*1024*1024: raise ValueError('单个会话正文超限，请先升级云端')
    sha=sha_file(p)
    payload={k:item[k] for k in ('source','external_id','title','kind')}
    payload.update(content=content,filename=p.name[:180],blob_sha256=sha)
    signature=hashlib.sha256(json.dumps(payload,ensure_ascii=False).encode()).hexdigest()
    if previous.get(sync_key(item))==signature:return {'status':'unchanged'}
    progress=send(profile,'/api/sync/blob',{'sha256':sha,'total':total,'offset':0,'data':''})
    with p.open('rb') as f:
        while not progress['complete']:
            offset=progress['offset'];f.seek(offset);block=f.read(CHUNK)
            progress=send(profile,'/api/sync/blob',{'sha256':sha,'total':total,'offset':offset,'data':base64.b64encode(block).decode()})
    result=send(profile,'/api/sync/item',payload)
    result['_signature']=signature
    return result

def run_locked(profile,send=request,dry_run=False,ctx=None):
    from . import device_round as dr
    ctx=ctx or {'info':{}}
    stats=ctx['info']
    state_dir=Path(profile['state_dir']).resolve();state_dir.mkdir(parents=True,exist_ok=True)
    asset_support=dry_run
    if not dry_run:
        health=send(profile,'/api/storage/health')
        asset_support=health.get('chat_attachments') is True
        if health.get('mode')!='cloud' or health.get('instance')!=profile.get('expected_instance'): raise RuntimeError('云端实例与已绑定服务器不匹配，未上传资料')
        identity=send(profile,'/api/me')
        if identity['user']['id']!=profile['user_id']: raise RuntimeError('同步凭据不属于所配置账号，未上传资料')
        sync_status=send(profile,'/api/sync/status')
        dr.start(profile,send,sync_status,ctx)
        if not sync_status['enabled']: return {'paused':True,'uploaded':0,'failed':0}
    if not dry_run and profile.get('_bound_archive'):
        from .member_sync import validate
        root=Path(profile['roots']['raw'])
        validate(root,profile['sources'])
    if not dry_run and profile.get('sources') and 'raw' in profile['roots']:
        root=Path(profile['roots']['raw'])
        if not root.is_dir() or any(linked_path(n) for n in (root,*root.parents)):
            raise ValueError('归档目录缺失或不安全')
    items=inventory(profile['roots'],state_dir/'conversation-cache',profile.get('sources'))
    blocked=set() if dry_run else set(sync_status.get('blocked',[]))
    from .dialogues import separate,mirror
    observed={item['external_id'] for item in items if item['kind']=='chat'}
    items,proof=separate(items,{} if dry_run else sync_status)
    cleanup_result=None
    if not dry_run and 'approval_archives' in sync_status and 'raw' in profile['roots'] and (profile.get('sources') is None or 'ai' in profile['sources']):
        from .approval_cleanup import reconcile
        try:
            approvals={k:v for k,v in sync_status['approval_archives'].items() if k in blocked}
            if 'fleet' in sync_status:
                cleanup_result=dr.reconcile(profile,approvals,approval_log,ctx.get('job'),ctx)
            else:cleanup_result=reconcile(profile,approvals,approval_log)
        except (OSError,ValueError,RuntimeError,zipfile.BadZipFile,sqlite3.Error):
            stats['audit_failed']=1
            print('本机审批归档暂未完成核对，已保留，下一轮重试。')
    stats['internal']=len(observed)-sum(i['kind']=='chat' for i in items)
    before=len(items)
    if blocked:
        items=[i for i in items if hashlib.sha256((i['source']+'\0'+i['external_id']).encode()).hexdigest() not in blocked]
    stats['blocked']=before-len(items)
    total_items=len(items)
    documents=include_documents(profile,state_dir)
    if not profile.get('include_files',False):
        items=[item for item in items if item['kind']=='chat' or (asset_support and item['linked_asset']) or (documents and feishu_document(item))]
    skipped_files=total_items-len(items)
    report={'objects':len(items),'conversations':sum(x['kind']=='chat' for x in items),'files':sum(x['kind']!='chat' for x in items),'source_bytes':sum(x['path'].stat().st_size for x in items),'uploaded':0,'unchanged':0,'failed':0}
    report['skipped_files']=skipped_files
    report['chat_assets']=sum(item['linked_asset'] for item in items)
    if dry_run:
        for item in items:
            try:
                if item['path'].stat().st_size>MAX_FILE: raise ValueError('file limit')
                text=item['content']
                if text is None and item['path'].suffix.lower() in TEXT: text=item['path'].read_text(encoding='utf-8-sig')
                if item['kind']=='chat':
                    if len(text.encode())>CHAT_LIMIT:raise ValueError('会话正文超限')
                elif text is not None and len(text)>2*1024*1024: raise ValueError('text limit')
            except (OSError,ValueError): report['failed']+=1
        return {**report,'dry_run':True,'uploaded':0}
    remote=sync_status.get('transcripts')
    expected={}
    cursor=state_dir/'cursor.json';previous=json.loads(cursor.read_text(encoding='utf-8')) if cursor.exists() else {}
    binding=profile['expected_instance']+':'+profile['user_id']
    if previous.get('__binding')!=binding: previous={'__binding':binding}
    # Make conversations available before large linked files during initial sync.
    items.sort(key=lambda item: item['kind']!='chat')
    for item in items:
        try:
            if remote is not None and item['kind']=='chat':
                result=chat_upload(profile,send,item,remote,expected)
            else:
                result=normal_upload(profile,send,item,previous)
            if result['status']=='inserted' and item['kind']=='chat' and item['source'] in ('wechat','feishu'):
                record=send(profile,'/api/resources/'+result['id'])
                if record['claim']=='pending': send(profile,'/api/classify',{'ids':[result['id']],'action':'private'})
            if '_signature' in result and result['status']!='recycled':
                previous[sync_key(item)]=result['_signature']
                tmp=cursor.with_suffix('.tmp');tmp.write_text(json.dumps(previous),encoding='utf-8');tmp.replace(cursor)
            if result['status'] in ('recycled','unchanged'):
                report['unchanged']+=1
                continue
            report['uploaded']+=1
        except (OSError,ValueError,RuntimeError) as problem:
            report['failed']+=1
            stats.setdefault('reason',dr.error(problem))
        finally:
            stats.update({k:report[k] for k in ('uploaded','unchanged','failed')})
    if remote is not None:
        # Verify after uploads, including retries after the last acknowledgement was lost.
        # Reuse the initial server manifest on unchanged rounds.
        if report['uploaded'] or report['failed']:
            sync_status=send(profile,'/api/sync/status')
        cloud=sync_status['transcripts']
        blocked=set(sync_status.get('blocked',[]))
        missing=sum(1 for key,fp in expected.items() if key not in blocked and
                    (cloud.get(key,{}).get('fp')!=fp or not cloud.get(key,{}).get('file')))
        report['unverified_chats']=missing
        if missing:
            report['failed']=max(report['failed'],missing)
            stats.setdefault('reason','conflict')
            stats['audit_failed']=1
    if ctx.get('run') and (profile.get('sources') is None or 'ai' in profile['sources']):
        try:dr.inspect(items,sync_status['fleet'],stats)
        except (OSError,ValueError,sqlite3.Error):stats['audit_failed']=1
    from .notebook_mirror import cycle
    try:report['notebook']=cycle(profile,send,stats)
    except Exception as exc:
        stats.setdefault('mirror','failed')
        stats.setdefault('backup','failed')
        report['notebook']='回传或备份待重试 '+type(exc).__name__
    rows=send(profile,'/api/resources')
    def classify_request(p,path,body=None):
        if path=='/api/resources' and body is None:return rows
        return send(p,path) if body is None else send(p,path,body)
    report['private_chats_normalized']=normalize_private_chats(profile,classify_request)
    report['classification_rules']=apply_rules(profile,classify_request)
    if not report['failed']:
        summary={'device':profile['device'],'objects':len(items)}
        if cleanup_result is not None:
            summary['approval_cleanup']=report['approval_cleanup']=cleanup_result
        account=hashlib.sha256(binding.encode()).hexdigest()[:24]
        report['dialogues']=mirror(items,state_dir/account,observed-{i['external_id'] for i in items})
        if proof:summary['thread_proof']=dict(list(proof.items())[:500])
        result=send(profile,'/api/sync/complete',summary)
        if proof:report['internal_moved']=(result or {}).get('internal_moved',0)
    (state_dir/'last-result.json').write_text(json.dumps({**report,'at':time.time()},ensure_ascii=False,indent=2),encoding='utf-8')
    return report

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--profile',required=True,type=Path);p.add_argument('--dry-run',action='store_true');p.add_argument('--watch',action='store_true');args=p.parse_args()
    profile=json.loads(args.profile.read_text(encoding='utf-8-sig'))
    while True:
        try:
            report=run(profile,dry_run=args.dry_run);print(json.dumps(report,ensure_ascii=False),flush=True)
            if not args.watch: return 1 if report['failed'] else 0
        except SyncBusy:
            print('已有同步任务在运行，本轮跳过，约10分钟后重试。',flush=True)
            if not args.watch: return 0
        except (OSError,ValueError,RuntimeError):
            print('同步未完成：请检查云端连接、账号绑定或资料格式；没有自动改动分类。',flush=True)
            if not args.watch: return 1
        if args.dry_run: return 0
        # Collection may run every ten minutes; checking uploads more often avoids
        # adding another full ten-minute wait after a collector has finished.
        time.sleep(max(30,min(600,int(profile.get('check_interval_seconds',600)))))

if __name__=='__main__': raise SystemExit(main())

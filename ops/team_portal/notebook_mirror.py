"""Per-binding read-only mirror. Never ingest the mirror as chat input."""
import json,os,re,subprocess,tempfile,base64,hashlib
from pathlib import Path
from urllib.parse import quote
from . import review_transfer as tr

def home(p):
    return Path(p['state_dir'])/'notebooks'/tr.marker(p).stem

def save(path,data):
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as f:
        f.write(json.dumps(data).encode())
    os.replace(f.name,path)

def gh(endpoint,data=None):
    cmd=['gh','api','--hostname','github.com',endpoint]
    if data is not None:cmd+=['-X','PUT','--input','-']
    out=subprocess.run(cmd,input=json.dumps(data).encode(),capture_output=True,check=True,timeout=40)
    return json.loads(out.stdout)

def private(repo):
    if not re.fullmatch(r'[A-Za-z0-9-]+/[A-Za-z0-9_.-]+',repo):raise ValueError('仓库名无效')
    meta=gh('repos/'+repo)
    if not meta['private'] or meta['owner']['id']!=gh('user')['id'] or meta['full_name']!=repo or meta['fork']:
        raise ValueError('只支持本人独立私有仓库')
    return meta['id']

def configure(p):
    try:
        root=home(p)
        state=root/'state.json'
        if not state.exists():
            if input('开启云端人物、项目和每日复盘及本地回传？需要先在网站配置模型。输入 Y 开始，回车跳过 ').strip().upper()!='Y':return
            health=tr.request(p,'/api/storage/health')
            if not health.get('personal_device') or health.get('instance')!=p['expected_instance'] or tr.request(p,'/api/me')['user']['id']!=p['user_id']:
                raise ValueError('请核对账号并先升级网站至 3.0.2')
            if not tr.request(p,'/api/sync/status')['enabled']:raise ValueError('同步已暂停')
            kb=Path(p['roots']['raw']).parent/'kb'
            kb.mkdir(exist_ok=True)
            if not tr.request(p,'/api/personal-review').get('imported'):
                if not tr.migrate(p,kb):return
            else:
                if input('已移交。输入 YES 停用本机复盘并接收本人云端副本，回车取消 ').strip()!='YES':return
                tr.stop_local()
            root.mkdir(mode=0o700,parents=True,exist_ok=True)
            save(state,dict(known={},pushed={}))
        print('本机云端笔记副本（只读使用）',root/'kb')
        data=json.loads(state.read_text('utf8'))
        repo=input('可选 GitHub 备份（需 gh 已登录）。输入本人私有仓库 用户名/仓库名，回车保持，N 停用 ').strip()
        if repo=='N':
            data.pop('repo',None)
            save(state,data)
        elif repo:
            ident=private(repo)
            if input('将本人云端知识库持续上传到 '+repo+'，输入 YES 授权 ').strip()=='YES':
                data.update(repo=repo,repo_id=ident,pushed={})
                save(state,data)
    except Exception as exc:
        print('复盘或私有备份设置未完成，普通同步继续。',str(exc) if type(exc)==ValueError else type(exc).__name__,getattr(exc,'code',''))

def checked(root,key):
    if not re.fullmatch(r'(?:profile|decisions|daily/\d{4}-\d\d-\d\d|(?:people|projects)/[^/\\:*?"<>|\x00-\x1f]{1,140})\.md',key):
        raise ValueError('笔记名称不受支持')
    f=root/'kb'/key
    for node in (root.parent,root,root/'kb',f.parent,f):
        if node.is_symlink() or (node.exists() and getattr(node.lstat(),'st_file_attributes',0)&1024):
            raise ValueError('笔记路径含链接')
    if not f.resolve().is_relative_to(root.resolve()):raise ValueError('非法路径')
    return f

def install(root,key,body,old):
    f=checked(root,key)
    f.parent.mkdir(exist_ok=True,parents=True,mode=0o700)
    current=tr.digest(f.read_text('utf8')) if f.exists() else None
    if current==tr.digest(body):return True
    if old!=current:return False
    with tempfile.NamedTemporaryFile(dir=f.parent,delete=False) as tmp:tmp.write(body.encode())
    if f.exists():
        if tr.digest(f.read_text('utf8'))!=old:return False
        os.replace(tmp.name,f)
    else:
        os.link(tmp.name,f)
        Path(tmp.name).unlink()
    return True

def backup(root,data,state):
    repo=data.get('repo')
    pending=[k for k,h in data['known'].items() if data['pushed'].get(k,{}).get('digest')!=h]
    if not repo or not pending:return
    if private(repo)!=data['repo_id']:raise ValueError('仓库已变更')
    for key in pending[:12]:
        body=checked(root,key).read_bytes()
        if hashlib.sha256(body).hexdigest()!=data['known'][key]:raise ValueError('备份前发现修改')
        payload=dict(message='AgentOS notebook backup',content=base64.b64encode(body).decode())
        if key in data['pushed']:payload['sha']=data['pushed'][key]['sha']
        url='repos/'+repo+'/contents/AgentOS/'+root.name+'/kb/'+quote(key)
        try:sha=gh(url,payload)['content']['sha']
        except (subprocess.SubprocessError,OSError):
            existing=gh(url)
            if base64.b64decode(existing['content'])!=body:raise ValueError('远端有不同版本')
            sha=existing['sha']
        data['pushed'][key]=dict(sha=sha,digest=data['known'][key])
        save(state,data)

def cycle(p,send,metrics=None):
    if metrics is None:metrics={}
    root=home(p)
    state=root/'state.json'
    if not state.exists():
        metrics.update(mirror='off',backup='off')
        return '未启用'
    data=json.loads(state.read_text('utf8'))
    known=data['known']
    status=send(p,'/api/personal-review')
    stamp=[status['updated'],status['count']]
    conflicts=[]
    for k,h in list(known.items()):
        f=checked(root,k)
        if not f.exists():
            del known[k]
            data.pop('stamp',None)
            continue
        if tr.digest(f.read_text('utf8'))!=h:conflicts.append(k)
    for _ in range(8):
        if stamp==data.get('stamp'):break
        before=dict(known)
        result=send(p,'/api/personal-review',dict(op='pull',known=known))
        for key,body in result['files'].items():
            if install(root,key,body,known.get(key)):known[key]=tr.digest(body)
            elif key not in conflicts:conflicts.append(key)
        if not result['more'] and not conflicts:data['stamp']=stamp
        if not result['more'] or before==known:break
    data['conflicts']=conflicts
    if json.loads(state.read_text('utf8'))!=data:save(state,data)
    metrics.update(pages=len(known),mirror='conflict' if conflicts else 'pending' if data.get('stamp')!=stamp else 'ok')
    if conflicts:return '保留本机改动，冲突 '+str(len(conflicts))
    backup(root,data,state)
    pending=sum(data['pushed'].get(k,{}).get('digest')!=h for k,h in known.items())
    metrics['backup']=('pending' if pending else 'ok') if data.get('repo') else 'off'
    return '本机副本 '+str(len(known))+' 页，'+('待备份 '+str(pending) if data.get('repo') else 'GitHub 未启用')
